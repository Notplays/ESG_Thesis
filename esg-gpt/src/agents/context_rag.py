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

# §6.8: abaixo disto o contexto é fraco. Escala verificada contra o modelo
# (ADR 158): uma passagem que RESPONDE à pergunta pontua ~0.99, uma que é do
# mesmo tema mas não responde ~0.26, uma irrelevante <0.01 — o corte cai na
# fronteira certa. Cinco casos à mão não são uma calibração: continua
# provisório até ao golden dataset, como todos os outros limiares.
LOW_CONTEXT_THRESHOLD = 0.4


def retrieval_mode() -> str:
    return os.environ.get("RETRIEVAL_MODE", "hybrid").strip().lower()


def hyde_enabled() -> bool:
    return os.environ.get("HYDE_ENABLED", "false").strip().lower() in {"1", "true", "yes"}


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
        "stage1_top_k": STAGE1_TOP_K_WITH_RERANK if rerank else STAGE1_TOP_K_WITHOUT_RERANK,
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
) -> tuple[list[RankedChunk], bool]:
    """(excertos, low_context) para uma pergunta.

    `low_context` é verdadeiro quando NENHUM candidato passa o limiar de
    relevância — o ramo da §6.8 que leva ao Knowledge Mode (ADR 155). Sem
    reranker é sempre falso, e declaradamente: a pontuação do estágio 1 não
    serve para o afirmar, porque o RRF funde POSIÇÕES e a posição 1 de um
    conjunto irrelevante continua a ser a posição 1.

    Os excertos são devolvidos mesmo quando `low_context` é verdadeiro: quem
    decide o que fazer com eles é quem chama, e o registo da corrida precisa de
    saber o que foi recuperado para a §7.1 poder medir o Recall@10."""
    # `final_top_k` existe para a AVALIAÇÃO, não para o serviço: a folha de
    # anotação dos chunks-ouro precisa da janela inteira sobre a qual a §7.1
    # reporta Recall@10, e não dos três que chegam ao modelo. Quem serve
    # perguntas nunca o passa.
    corte = final_top_k or FINAL_TOP_K
    rerank = reranker.is_enabled()
    stage1 = STAGE1_TOP_K_WITH_RERANK if rerank else STAGE1_TOP_K_WITHOUT_RERANK

    consulta = await _hyde(query) if hyde_enabled() else query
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

    # A pontuação usa a pergunta ORIGINAL, não a reescrita do HyDE: o HyDE
    # serve para encontrar candidatos, e julgá-los contra um texto inventado
    # premiaria o excerto que se parece com a invenção.
    try:
        pontuacoes = await reranker.score(query, [bruto.get("text", "") for bruto in brutos])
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
    return ordenados[:corte], melhor < LOW_CONTEXT_THRESHOLD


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
