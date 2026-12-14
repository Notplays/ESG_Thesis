"""Recuperação configurável — os três estágios da ablação da H3 (§7.1).

    HyDE (opcional) -> recuperação (densa | híbrida RRF) -> rerank (opcional)

As quatro condições da §7.1 são combinações destes interruptores, por variável
de ambiente e nunca por um fork de código — é isso que torna a ablação
reproduzível a partir de um único binário:

    C0  baseline            RETRIEVAL_MODE=dense   RERANK_ENABLED=false
    C1  + reranker          RETRIEVAL_MODE=dense   RERANK_ENABLED=true
    C2  + híbrido (RRF)     RETRIEVAL_MODE=hybrid  RERANK_ENABLED=true
    C3  + HyDE              RETRIEVAL_MODE=hybrid  RERANK_ENABLED=true  HYDE_ENABLED=true

NÃO é um nó do grafo. Era, no desenho de grafo fixo anterior ao ADR 53, e o
ficheiro ficou com um `run(state)` que levantava NotImplementedError — o que
descrevia uma arquitetura que já não existia. Depois do ADR 53 a recuperação é
uma DECISÃO do agente: acontece dentro de `search_esg_documents`
(tools_registry.py), quando e se o modelo a chamar. É o objeto da H2.

**Confinamento do HyDE ao caminho da pergunta.** A resposta hipotética que o
HyDE gera é texto INVENTADO por um LLM, cujo único uso legítimo é aproximar o
vetor da pergunta do vetor dos documentos. Se alguma vez chegasse ao caminho da
resposta, o sistema estaria a citar uma alucinação com aparência de fonte. O
tipo `HydeRewrite` existe para tornar isso visível: nunca é devolvido por esta
função, nunca entra no estado, e um teste verifica que nenhum módulo do
caminho da resposta o importa.
"""

import logging
import os
import re

from pydantic import BaseModel

from src.models.contracts import HydeRewrite, RankedChunk
from src.tools import llm, qdrant, reranker

logger = logging.getLogger(__name__)

# Quantos candidatos o estágio 1 traz. Dez quando há rerank, que é o número
# sobre o qual a §7.1 reporta Recall@10; cinco quando não há, porque nesse caso
# o que o estágio 1 devolve vai INTEIRO para o contexto do modelo, e dez folhas
# de até 512 tokens mais o resto do ciclo aproximam o teto de 50.000 TPM da
# implantação (ADR 127).
STAGE1_TOP_K_WITH_RERANK = 10
STAGE1_TOP_K_WITHOUT_RERANK = 5
# O corte final. Três é o que a §7.1 mede (Recall@3, MRR) depois do rerank.
FINAL_TOP_K = 3

# §6.8: abaixo disto o contexto é fraco. CALIBRADO contra o conjunto-ouro e as
# perguntas de Knowledge Mode, com o reranker a pontuar o CONTEXTO e o excerto
# (ADR 342) e com o filtro de país da produção, na v4 (12 documentos, ADR 347;
# `scripts/thesis/measure_rerank_context.py`): a pior pergunta COM resposta (K-02) dá
# 0.718 e a melhor SEM resposta (K-03) 0.376. 0.547 fica no meio.
#
# Foi 0.55 (ADR 168, só o excerto) e 0.775 (ADR 342, na v2 SEM filtro de país e
# com o K-02 mal classificado como sem resposta). Revisto com CINCO perguntas sem
# resposta (ADR 356): a melhor é o K-06 a 0.418, a pior com resposta o K-02 a
# 0.694–0.783 conforme a tradução — 0.547 fica dentro, com ~0.13 de cada lado, e
# não se mexe por ruído de tradução. Amostra pequena (16 perguntas), declarada.
LOW_CONTEXT_THRESHOLD = 0.547


# A pontuação do reranker é feita sobre a pergunta em INGLÊS. Medido (ADR 168):
# a tradução não melhora a ordem (Recall@3 0.792 -> 0.808, MRR igual) — melhora
# a ESCALA, ao derrubar os falsos positivos. Uma pergunta que o corpus não
# responde passava de 0.821 para 0.378, porque a penalização cross-lingual
# estava a inflacionar uma passagem do mesmo tema que não responde.
#
# Configurável porque é a variável que torna o limiar defensável: desligá-la
# exige voltar ao "zero excertos" como único gatilho.
def translate_for_scoring() -> bool:
    return os.environ.get("RERANK_TRANSLATE", "true").strip().lower() in {"1", "true", "yes"}


class _Translation(BaseModel):
    english: str


# Uma tradução literal não precisa de raciocínio (ADR 349): no padrão gastava
# ~2.8 s por pergunta, em minimal ~0.9 s, com traduções equivalentes nas 10
# perguntas não-inglesas da calibração. Corre duas vezes por pesquisa (a consulta
# do modelo e a pergunta do turno, ADR 348).
TRANSLATE_REASONING_EFFORT = os.environ.get("RERANK_TRANSLATE_REASONING_EFFORT", "minimal").strip()

_TRADUCAO_PROMPT = (
    "Translate this question into English. Translate literally: keep the same specificity "
    "and the same words, add no technical terms the original does not have, and do not "
    "rephrase it into a better question.\n\nQuestion: {question}"
)


async def in_english(query: str) -> str:
    """A pergunta em inglês, ou ela mesma se já o for ou se a tradução falhar.

    Literal de propósito: medido que acrescentar termos técnicos ("drivers",
    "barriers") vale mais 0.3 de pontuação (ADR 166) — uma tradução que
    "melhore" a pergunta mede outra pergunta, e o limiar calibrado deixa de se
    aplicar.

    Degrada para a original: uma falha de tradução não pode custar a
    recuperação. O custo de a pontuação ficar na língua original é um limiar
    menos fiável naquele turno, não uma resposta perdida."""
    if not translate_for_scoring():
        return query
    from src.i18n.detect import detect_locale

    if (detect_locale(query) or "en") == "en":
        return query
    try:
        completion = await llm.complete(
            _TRADUCAO_PROMPT.format(question=query),
            response_model=_Translation,
            prompt_version="rerank_translation:1.0.0",
            reasoning_effort=TRANSLATE_REASONING_EFFORT or None,
        )
    except Exception:  # noqa: BLE001 - a recuperação continua com a pergunta original
        logger.exception("rerank_translation_failed")
        return query
    return completion.parsed.english.strip() or query


def retrieval_mode() -> str:
    return os.environ.get("RETRIEVAL_MODE", "hybrid").strip().lower()


def hyde_enabled() -> bool:
    return os.environ.get("HYDE_ENABLED", "false").strip().lower() in {"1", "true", "yes"}


def force_retrieval() -> bool:
    """A recuperação corre em TODAS as perguntas, em vez de ser o agente a
    escolher quando a invoca.

    É a única variável da H2a (§7.1): "duas configurações do MESMO grafo —
    recuperação escolhida pelo agente vs. recuperação forçada em todas as
    perguntas". A pergunta que separa as duas é se a seletividade compensa, e
    ela só tem resposta se o custo de recuperar quando não era preciso for
    medido — latência e tokens nas factuais — contra o que se ganha nas
    interpretativas.

    Desligada por omissão: a configuração que serve pedidos é a seletiva."""
    return os.environ.get("FORCE_RETRIEVAL", "false").strip().lower() in {"1", "true", "yes"}


def condition() -> dict:
    """A condição da ablação em que este processo está a correr.

    Vai no resultado da ferramenta e daí para a auditoria: um número de
    Recall@3 sem a condição ao lado não é interpretável, e reconstruí-la a
    partir da data de uma corrida é como se perdem resultados."""
    rerank = reranker.is_enabled()
    return {
        "retrieval_mode": retrieval_mode(),
        "rerank": rerank,
        "hyde": hyde_enabled(),
        "rerank_translate": translate_for_scoring(),
        "stage1_top_k": STAGE1_TOP_K_WITH_RERANK if rerank else STAGE1_TOP_K_WITHOUT_RERANK,
        # A condição da H2a vai no mesmo sítio que as da H3, e pela mesma razão:
        # um groundedness sem a configuração ao lado não é interpretável.
        "force_retrieval": force_retrieval(),
    }


_HYDE_PROMPT = (
    "Write a short, factual paragraph that would answer this question if it appeared in a "
    "sustainability or climate report. Invent no numbers and name no source: the paragraph is "
    "used only to find real documents, never shown to anyone.\n\nQuestion: {question}"
)


async def _hyde(query: str) -> str:
    """A pergunta reescrita como se fosse uma resposta.

    Porque ajuda: a pergunta e o documento estão em registos diferentes — uma
    interrogativa curta contra prosa de relatório — e o vetor de uma
    interrogativa fica longe do vetor de um parágrafo que a responde. Pontuar
    parágrafo-contra-parágrafo aproxima os registos.

    Degrada para a pergunta original se falhar: uma condição da ablação que
    não corre é um resultado em falta, mas uma pergunta sem resposta é um turno
    perdido para quem perguntou."""
    try:
        completion = await llm.complete(
            _HYDE_PROMPT.format(question=query),
            response_model=HydeRewrite,
            prompt_version="hyde:1.0.0",
            reasoning_effort=TRANSLATE_REASONING_EFFORT or None,
        )
    except Exception:  # noqa: BLE001 - a recuperação continua sem o HyDE
        logger.exception("hyde_failed")
        return query
    # A reescrita é usada AQUI e morre aqui — nunca é devolvida.
    return completion.parsed.hypothetical_answer or query


async def retrieve(
    question: str,
    *,
    countries: list[str] | None = None,
    final_top_k: int | None = None,
    collection: str | None = None,
    alternative_query: str | None = None,
) -> tuple[list[RankedChunk], bool]:
    """(excertos, low_context) para a pergunta do turno.

    Um fluxo, uma pontuação (ADR 351):

      pergunta em inglês -> [HyDE] -> pesquisa híbrida (filtro de país)
        -> reranker UMA vez, contra a pergunta -> ordem + low_context

    `question` é a pergunta do TURNO, em inglês (o Contextualizador escreve-a,
    `standalone_question_en`); se não vier em inglês, traduz-se aqui. É contra
    ela que o reranker pontua, e foi assim que o limiar foi calibrado — a
    consulta que o modelo escreve dava 0.84–0.96 em palavras-chave onde a
    pergunta dava 0.35 (T-04, ADR 348).

    `alternative_query` é a consulta do modelo, e serve de NOVA TENTATIVA: só
    quando nada da primeira passa o limiar, o estágio 1 corre outra vez com ela
    e os candidatos novos são pontuados contra a MESMA pergunta. Encontra
    material que a redação da pergunta não alcançou, sem deixar a redação do
    modelo decidir o regime, e sem uma ida ao modelo.

    `low_context` é verdadeiro quando NENHUM candidato passa o limiar — o ramo
    da §6.8 que leva ao Knowledge Mode (ADR 155). Sem reranker é sempre falso:
    o RRF funde POSIÇÕES, e a posição 1 de um conjunto irrelevante continua a
    ser a posição 1. Os excertos são devolvidos mesmo com `low_context`: quem
    chama decide, e a §7.1 precisa de saber o que foi recuperado."""
    # `final_top_k` e `collection` existem para a AVALIAÇÃO (a janela de
    # Recall@10; a coleção adversarial do X-08). Quem serve perguntas não os passa.
    corte = final_top_k or FINAL_TOP_K
    rerank = reranker.is_enabled()
    stage1 = STAGE1_TOP_K_WITH_RERANK if rerank else STAGE1_TOP_K_WITHOUT_RERANK
    pergunta = await in_english(question)

    async def _estagio1(texto: str) -> list[dict]:
        return await qdrant.search_corpus(
            _com_os_nomes_oficiais(texto, countries),
            top_k=stage1,
            hybrid=retrieval_mode() != "dense",
            countries=countries,
            **({"collection": collection} if collection else {}),
        )

    # O HyDE dirige a RECUPERAÇÃO, nunca a pontuação (ADR 158): julgar contra
    # um texto inventado premiaria o excerto que se parece com a invenção.
    texto_do_estagio1 = await _hyde(pergunta) if hyde_enabled() else pergunta
    brutos = await _estagio1(texto_do_estagio1)
    if not countries:
        brutos = _juntar(
            brutos, await _dos_documentos_de_varios_paises(texto_do_estagio1, stage1, collection)
        )
    if not brutos and not alternative_query:
        return [], False
    if not rerank:
        return [_as_ranked(bruto, rerank_score=0.0) for bruto in brutos], False

    try:
        ordenados = await _pontuar(pergunta, brutos)
        # Só com país. Sem ele a primeira pesquisa já correu o corpus inteiro e a
        # síntese de vários países; a nova tentativa (tradução, embedding, mais
        # reranker) custava ~2 s nas perguntas gerais que acabam em Knowledge
        # Mode (medido 2026-12-09), e a ADR 351 mediu-a em perguntas com país.
        if (
            countries
            and (not ordenados or ordenados[0].rerank_score < LOW_CONTEXT_THRESHOLD)
            and alternative_query
            and alternative_query.strip() != question.strip()
        ):
            vistos = {b.get("chunk_id") for b in brutos}
            novos = [
                b
                for b in await _estagio1(await in_english(alternative_query))
                if b.get("chunk_id") not in vistos
            ]
            if novos:
                ordenados = sorted(
                    [*ordenados, *await _pontuar(pergunta, novos)],
                    key=lambda chunk: chunk.rerank_score,
                    reverse=True,
                )
    except Exception:  # noqa: BLE001 - sem rerank a ordem do estágio 1 ainda serve
        logger.exception("rerank_failed")
        return [_as_ranked(bruto, rerank_score=0.0) for bruto in brutos[:corte]], False

    if not ordenados:
        return [], False
    return ordenados[:corte], ordenados[0].rerank_score < LOW_CONTEXT_THRESHOLD


# A etiqueta de país dos documentos que tratam vários países (a síntese dos
# CCDR). Sem país na pergunta, são eles as fontes naturais.
_VARIOS_PAISES = "multi"


async def _dos_documentos_de_varios_paises(
    texto: str, top_k: int, collection: str | None
) -> list[dict]:
    """Os candidatos dos documentos de vários países, numa pesquisa só deles.

    Uma pergunta sem país ("que medidas se repetem entre países em
    desenvolvimento?") pesquisava o corpus inteiro, e os onze relatórios de um
    país enchiam o top-10: a síntese, o único documento que lhe responde, nunca
    chegava ao reranker (HI-10 no retido, 0/3, ADR 366). Pesquisada à parte,
    entra na competição. É o reranker que decide se serve, como em tudo o resto."""
    try:
        return await qdrant.search_corpus(
            texto,
            top_k=top_k,
            hybrid=retrieval_mode() != "dense",
            countries=[_VARIOS_PAISES],
            **({"collection": collection} if collection else {}),
        )
    except Exception:  # noqa: BLE001 - a pesquisa principal já correu e basta
        logger.exception("multi_country_search_failed")
        return []


def _juntar(primeiros: list[dict], outros: list[dict]) -> list[dict]:
    """Os candidatos das duas pesquisas, sem repetir um excerto."""
    vistos = {b.get("chunk_id") for b in primeiros}
    return [*primeiros, *(b for b in outros if b.get("chunk_id") not in vistos)]


def _com_os_nomes_oficiais(texto: str, countries: list[str] | None) -> str:
    """O texto do estágio 1 com o nome OFICIAL do Banco Mundial no lugar de outra
    grafia do MESMO país (ADR 355).

    Os relatórios escrevem o nome oficial ("Cabo Verde") e a tradução para
    inglês escreve o comum ("Cape Verde"): medido no I-01, o ramo BM25 perdia um
    chunk-ouro por isso. SUBSTITUIR e não acrescentar: acrescentar "Brazil" a uma
    pergunta sobre a Amazónia desviou a pesquisa (R@10 0.813 -> 0.773). Uma
    pergunta que não nomeia o país fica como está. Medido na v4: R@10 0.813 ->
    0.830 (I-01 recupera o chunk-ouro; um do I-10 desce de 8.º para 11.º com
    "Viet Nam"), R@3 normalizado e MRR iguais. Pôr os dois nomes lado a lado não
    recuperava o I-01. Só o ESTÁGIO 1 — o reranker
    julga a pergunta tal como foi feita, que é o que o limiar calibrou."""
    if not countries:
        return texto
    from src.tools import resolution

    _, variantes = resolution._load_countries()
    for code in countries:
        nomes = variantes.get(code) or []
        if not nomes or nomes[0].lower() in texto.lower():
            continue
        for variante in sorted(nomes[1:], key=len, reverse=True):
            encontrado = re.search(rf"\b{re.escape(variante)}\b", texto, flags=re.IGNORECASE)
            if encontrado:
                texto = texto[: encontrado.start()] + nomes[0] + texto[encontrado.end() :]
                break
    return texto


async def _pontuar(pergunta: str, brutos: list[dict]) -> list[RankedChunk]:
    if not brutos:
        return []
    notas = await reranker.score(pergunta, [_o_que_o_reranker_le(b) for b in brutos])
    return sorted(
        (_as_ranked(b, rerank_score=n) for b, n in zip(brutos, notas, strict=True)),
        key=lambda chunk: chunk.rerank_score,
        reverse=True,
    )


def _o_que_o_reranker_le(bruto: dict) -> str:
    """A frase de contexto da ingestão e o excerto — o MESMO texto que o estágio
    1 embebeu (`embedding_text`, ADR 52) — e não só o excerto (ADR 342).

    Medido no T-04 ("porque é que o desemprego da África do Sul é tão alto?"): o
    excerto que responde começa "This weak performance is explained by…", e o
    que é essa "performance" só está no contexto ("discussing South Africa's
    weak growth performance and structural constraints"). Só com o excerto, o
    reranker dava-lhe 0.011 e punha no topo, a 0.727, um excerto sobre CAUSAS DE
    MORTE, pela palavra "causes". No conjunto-ouro, Recall@3 0.583 → 0.633 e a
    separação entre perguntas com e sem resposta de 0.022 para 0.116."""
    texto = bruto.get("text", "")
    contexto = bruto.get("context")
    return f"{contexto}\n\n{texto}" if contexto else texto


def _as_ranked(bruto: dict, *, rerank_score: float) -> RankedChunk:
    """O `score` do estágio 1 fica GUARDADO ao lado do rerank, não substituído:
    a §7.1 reporta Recall@10 sobre um e Recall@3/MRR sobre o outro, e
    sobrescrevê-lo tornaria as duas fases inseparáveis na auditoria."""
    return RankedChunk(
        chunk_id=bruto.get("chunk_id") or "",
        text=bruto.get("text", ""),
        metadata={k: v for k, v in bruto.items() if k not in ("text", "score", "chunk_id")},
        score=bruto.get("score") or 0.0,
        rerank_score=rerank_score,
    )
