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
# `scripts/measure_rerank_context.py`): a pior pergunta COM resposta (K-02) dá
# 0.718 e a melhor SEM resposta (K-03) 0.376. 0.547 fica no meio.
#
# Foi 0.55 (ADR 168, só o excerto) e 0.775 (ADR 342, na v2 SEM filtro de país e
# com o K-02 mal classificado como sem resposta). Continua uma amostra pequena
# (13 perguntas, uma só sem resposta com candidatos), declarada como tal.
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

    É a única variável da H2b (§7.1): "duas configurações do MESMO grafo —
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
        # A condição da H2b vai no mesmo sítio que as da H3, e pela mesma razão:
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
        )
    except Exception:  # noqa: BLE001 - a recuperação continua sem o HyDE
        logger.exception("hyde_failed")
        return query
    # A reescrita é usada AQUI e morre aqui — nunca é devolvida.
    return completion.parsed.hypothetical_answer or query


async def retrieve(
    query: str,
    *,
    countries: list[str] | None = None,
    final_top_k: int | None = None,
    collection: str | None = None,
    regime_question: str | None = None,
) -> tuple[list[RankedChunk], bool]:
    """(excertos, low_context) para uma pergunta.

    `low_context` é verdadeiro quando NENHUM candidato passa o limiar de
    relevância — o ramo da §6.8 que leva ao Knowledge Mode (ADR 155). Sem
    reranker é sempre falso, e declaradamente: a pontuação do estágio 1 não
    serve para o afirmar, porque o RRF funde POSIÇÕES e a posição 1 de um
    conjunto irrelevante continua a ser a posição 1.

    Os excertos são devolvidos mesmo quando `low_context` é verdadeiro: quem
    decide o que fazer com eles é quem chama, e o registo da corrida precisa de
    saber o que foi recuperado para a §7.1 poder medir o Recall@10.

    `regime_question` é a pergunta do TURNO, já em inglês (ADR 348). Quando
    vem, é a nota DELA que decide `low_context`; a `query` do modelo só escolhe
    e ordena os excertos. Medido no T-04, sobre os mesmos candidatos: a pergunta
    dá 0.407 e as palavras-chave que o modelo escreve dão 0.841–0.963 — o
    limiar foi calibrado sobre perguntas, e a forma da consulta decidia o regime."""
    # `final_top_k` existe para a AVALIAÇÃO, não para o serviço: a folha de
    # anotação dos chunks-ouro precisa da janela inteira sobre a qual a §7.1
    # reporta Recall@10, e não dos três que chegam ao modelo. Quem serve
    # perguntas nunca o passa.
    corte = final_top_k or FINAL_TOP_K
    rerank = reranker.is_enabled()
    stage1 = STAGE1_TOP_K_WITH_RERANK if rerank else STAGE1_TOP_K_WITHOUT_RERANK

    # O estágio 1 pesquisa em INGLÊS, pela mesma razão que o rerank pontua em
    # inglês (ADR 168) — e a tradução já estava paga nesta função. Faltava
    # aplicá-la onde os candidatos são ESCOLHIDOS: o reranker só pode ordenar o
    # que o estágio 1 lhe dá, e numa pergunta não-inglesa não lhe chegava o
    # excerto que responde.
    #
    # Medido sobre o limiar de 0.55 (ADR 257), estágio 1 na língua -> em inglês:
    #   T-04 "porque é que o desemprego da Polónia é tão baixo"  0.095 -> 0.815
    #   K-02 "o papel dos regimes políticos em Angola"           0.378 -> 0.602
    #   I-03 e K-03, que já são em inglês                        inalterados
    # O excerto que responde ao T-04 passa de ausente do top-10 a posição 1.
    #
    # O HyDE, quando ligado, já escreve o documento hipotético em inglês e
    # dispensa isto. Sob o mesmo interruptor que a pontuação: desligar a
    # tradução devolve as duas pontas ao estado anterior, de uma vez.
    if hyde_enabled():
        consulta = await _hyde(query)
    elif translate_for_scoring():
        consulta = await in_english(query)
    else:
        consulta = query
    # `collection` existe para a AVALIAÇÃO, tal como `final_top_k`: o caso X-08
    # do golden dataset corre contra a coleção adversarial, que nunca é a de
    # produção. Quem serve perguntas não o passa e fica no alias.
    brutos = await qdrant.search_corpus(
        consulta,
        top_k=stage1,
        hybrid=retrieval_mode() != "dense",
        countries=countries,
        **({"collection": collection} if collection else {}),
    )
    if not brutos:
        return [], False

    if not rerank:
        return [_as_ranked(bruto, rerank_score=0.0) for bruto in brutos], False

    # A pontuação NÃO usa a reescrita do HyDE: o HyDE serve para encontrar
    # candidatos, e julgá-los contra um texto inventado premiaria o excerto que
    # se parece com a invenção. Usa a pergunta do utilizador, traduzida para
    # inglês quando não o é — o que é uma reescrita do que ele escreveu, não
    # conteúdo novo (ADR 168).
    consulta_pontuada = await in_english(query)
    try:
        pontuacoes = await reranker.score(
            consulta_pontuada, [_o_que_o_reranker_le(bruto) for bruto in brutos]
        )
    except Exception:  # noqa: BLE001 - sem rerank a ordem do estágio 1 ainda serve
        logger.exception("rerank_failed")
        return [_as_ranked(bruto, rerank_score=0.0) for bruto in brutos[:corte]], False

    ordenados = sorted(
        (
            _as_ranked(bruto, rerank_score=pontuacao)
            for bruto, pontuacao in zip(brutos, pontuacoes, strict=True)
        ),
        key=lambda chunk: chunk.rerank_score,
        reverse=True,
    )
    melhor = ordenados[0].rerank_score
    if regime_question and regime_question != consulta_pontuada:
        try:
            melhor = max(
                await reranker.score(
                    regime_question, [_o_que_o_reranker_le(bruto) for bruto in brutos]
                )
            )
        except Exception:  # noqa: BLE001 - sem a segunda passagem, decide a primeira
            logger.exception("rerank_regime_failed")
    return ordenados[:corte], melhor < LOW_CONTEXT_THRESHOLD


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
