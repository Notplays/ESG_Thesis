"""Shared LangGraph state — the tool-calling agent decides, call by call,
which deterministic tool to invoke; each call's result lives in
`tool_call_results`, not a dedicated field per data shape.

Never import agents from here; only the reverse.
"""

from typing import Literal, TypedDict

from src.models.contracts import (
    GroundingReport,
    LineageEntry,
    RewrittenQuestion,
    Turn,
    VerificationReport,
)


class ESGQueryState(TypedDict):
    # input and identity
    raw_message: str
    thread_id: str
    trace_id: str
    user_sub: str  # logical user_id from the validated API key
    # ISO 639-1 code or None (undetected/unsupported). Recomputed by
    # contextualizer.run() via src.i18n.detect on every turn, from that
    # turn's raw_message alone — deliberately not persisted across turns,
    # so a low-confidence guess only affects this turn's labels (ADR 57).
    # Never derived from user_sub (an API key/role, shared by many people).
    locale: str | None

    # contextualization — runs BEFORE the agent loop (invariant #5: thread
    # history never enters the tool-calling loop, only the rewritten
    # question seeds the first `messages` entry).
    history_window: list[Turn] | None
    rewritten: RewrittenQuestion | None
    # No `clarification`/`awaiting_clarification` fields: a pending
    # clarification is carried by LangGraph's own interrupt() payload,
    # which reaches the caller as `__interrupt__[0].value` with the whole
    # ClarificationRequest in it. Both fields existed, were only ever
    # written as None/False, and were never read (ADR 75 extension).

    # tool-calling loop (src/agents/orchestrator.py) — native API message
    # format (system/user/assistant-with-tool_calls/tool).
    messages: list[dict]
    iteration_count: int
    # Quantas iteracoes do loop custaram uma chamada ao LLM. NAO e o
    # `iteration_count`: a recuperacao forcada (ADR 261) e a resolucao
    # antecipada (ADR 269) montam a chamada no servidor e saltam o modelo,
    # logo contam uma iteracao e zero idas. O custo do turno esta nas IDAS
    # (85% da latencia), e sem este campo o artefacto nao as distingue das
    # iteracoes — media-se uma poupanca que nao aparece em numero nenhum.
    orchestrator_llm_calls: int
    # The tool call agent_step just decided on, not yet dispatched — None
    # once the loop ends (submit_final_answer consumed into final_answer/
    # cited_values, or a degradation). Read by graph.py's routing function
    # to pick execute_tool vs. ask_user_to_clarify vs. verify.
    pending_tool_call: dict | None
    # Server-side record: tool_call_id -> the REAL content returned by that
    # call (never what the LLM re-writes in the "tool" message). verifier.py
    # checks every cited value against this, never against the model's own
    # text — neither provider reliably echoes back the exact tool_call_id
    # when asked to cite a source later.
    tool_call_results: dict[str, dict]
    # One entry per FINISHED turn, oldest first, each holding that turn's
    # tool_call_results. A list rather than one flat dict because the unit
    # a follow-up question refers to is a turn ("how did you work out the
    # last answer?"), not an individual tool call — flattening loses the
    # boundary between questions, and with it the ability to say "the last
    # N turns" at all. report.py appends the current turn and clears
    # tool_call_results when a turn ends. Two consequences, both
    # deliberate:
    #
    # 1. verifier.py only ever sees THIS turn's results. Without the split,
    #    a value invented in turn 3 could be "verified" by coincidentally
    #    matching something a tool really returned in turn 1 — the
    #    fallback value search (_matches_anywhere) scans the whole pool.
    # 2. explain_previous_answer can still reach earlier turns, and it is
    #    the ONLY consumer that reads this — nothing here is ever put in
    #    the model's message context unless that tool is actually called.
    history_call_results: list[dict[str, dict]]
    # (tool name, canonicalized arguments) -> the tool_call_id of the FIRST
    # time that exact call was made this conversation — detects repetition
    # without relying on the model noticing it asked the same thing twice.
    tool_call_signatures: dict[str, str]
    # Quantas chamadas deste turno foram REPETIÇÕES exactas. Uma repetição não
    # produz trabalho, pelo que não deve gastar orçamento de iterações — devolve
    # o lugar em vez de o consumir (ADR 237).
    duplicate_calls: int
    # Quantas vezes cada assinatura se repetiu, para a mensagem escalar de aviso
    # para BASTA (ADR 245).
    duplicate_signatures: dict[str, int]
    # Indicator codes returned by a REAL resolve_indicators_in_question
    # call this conversation — fetch_indicator_data rejects any code
    # outside this set (models will invent plausible-but-wrong codes from
    # memory given the chance).
    resolved_indicator_codes: list[str]

    # agent output
    # Why the loop gave up before the model ever wrote an answer
    # (cost_budget_exceeded/llm_timeout/no_tool_call) — only relevant when
    # final_answer is None; otherwise the model already saw and explained
    # any tool failure in its own prose.
    terminal_reason: str | None
    final_answer: str | None
    # Numeric values cited by submit_final_answer, BEFORE verification —
    # verifier.py reads this, never rewrites final_answer directly without
    # first checking against tool_call_results.
    cited_values: list[dict] | None
    # Parts of the request the system cannot answer, declared by the model
    # in submit_final_answer. Only the LIST is the model's; the text shown
    # to the user for them is written by report.py — leaving that to the
    # model is what produced, live, an out-of-scope request answered from
    # its own knowledge as if the system supported it (ADR 74).
    out_of_scope: list[str]
    # Statements the model wrote from its OWN knowledge, with no tool
    # result behind them, declared by it in submit_final_answer. Measured
    # live: asked for a value plus "what are ESG indicators", the agent
    # fetched the value and answered the second half from memory — six
    # paragraphs with no source — and the answer still came out labelled
    # "verified", because the one cited number checked out. The label was
    # true of the numbers and misleading about the answer.
    #
    # Forward-compatible with the corpus (Fase 4): a claim grounded in a
    # retrieved document is NOT unsupported — it gets a citation, and
    # drops out of this list. What stays here is what genuinely came from
    # the model itself.
    # O placeholder que a resposta ELEGE, numa pergunta "qual deles" (ADR 266).
    # None quando a pergunta não pede uma escolha.
    answer_selects: str | None
    # O critério sob o qual essa escolha se faz (ADR 267). O modelo declara a
    # intenção, o servidor aplica o sinal.
    selection_criterion: str | None
    # Quem ganhou, dito pelo SERVIDOR, para a resposta o poder afirmar em
    # palavras — e não só na estrutura (ADR 271). Preenchido apenas quando a
    # selecção do servidor e o `answer_selects` do modelo concordam; se
    # divergirem, a resposta é recusada e aqui fica None.
    selection_verdict: dict | None
    unsupported_parts: list[str]

    # Requests that ARE about ESG indicators but that no tool can serve —
    # a chart, an export, a forced data refresh (ADR 91). Distinct from
    # out_of_scope (outside the domain) and from uncovered requests (the
    # agent could have served it and did not). This is the backlog signal:
    # a human reviews it to decide whether the system should gain a tool.
    unservable_requests: list[str]

    # Follow-ups the model picked from a CLOSED list of real capabilities
    # (ADR 94). The model never writes an offer in prose: it cannot pick
    # "generate a CSV" because the value does not exist, and report.py
    # writes the wording. Same move as the placeholders of ADR 66 — a
    # wrong number became impossible by not letting the model write
    # numbers; a wrong offer becomes impossible by not letting it write
    # offers.
    suggested_follow_ups: list[str]
    # As perguntas que o discovery (`answer_general_question`) propõe, em texto
    # livre e na língua da resposta (ADR 456). Separadas das chaves acima: essas
    # são ofertas fixas que o report redige; estas são perguntas que o leitor
    # envia com um clique, e cada uma volta a passar pelo pipeline todo.
    suggested_questions: list[str]
    # Excertos do corpus que search_esg_documents realmente devolveu, na
    # forma que o RankedChunk espera. Escrito pela ferramenta e lido pelo
    # grounding (4.5): pontuar a prosa contra o que foi recuperado exige
    # saber o que foi recuperado, e `tool_call_results` guarda a cópia que
    # o modelo viu, que omite os chunk_id de propósito.
    # Segundos gastos DENTRO de cada ferramenta, por nome, acumulados no turno
    # (ADR 263). A §7.2 promete decomposição de latência por passo e não havia
    # nenhuma: o tempo de resposta era um número indiferenciado.
    #
    # Importa porque a avaliação corre com `CACHE_ENABLED=false` e produção com
    # o cache ligado: sem saber quanto do tempo é a API do Banco Mundial, o
    # número a frio sobrestima o que um utilizador espera por uma margem que
    # ninguém sabia quantificar.
    tool_latency: dict[str, float]
    # Wall-clock start (time.time()) of the HTTP request now being served,
    # set for a new question and again on a resume (ADR 414).
    request_started_at: float | None
    retrieved_chunks: list[dict]
    verification: VerificationReport | None
    # A fundamentação da prosa contra os excertos recuperados (§5.2, 4.5).
    # Separado de `verification` de propósito: um é determinístico sobre
    # números, o outro é contínuo sobre texto, e a §7.2 reporta-os em métricas
    # diferentes. `skipped` diz por que não foi pontuada — sem corpus é
    # Knowledge Mode, não uma falha (ADR 156).
    grounding: GroundingReport | None
    answer_lineage: list[LineageEntry] | None

    # Mentions the user was offered candidates for and rejected ALL of
    # them (ADR 44, re-sited). The one point in the pipeline where "nothing
    # in the catalog matches this" is known with certainty rather than
    # inferred from a similarity score. Entries: {"phrase", "request"}.
    unmatched_mentions: list[dict]

    # Set once the orchestrator has already been sent back into the loop
    # for dropped requests (ADR 74 extension). One retry only: a question
    # the model cannot cover twice is not going to be covered on a third
    # pass, and each pass costs a full agent iteration.
    coverage_retry_done: bool
    # Uma recusa só por turno, como a de cobertura (ADR 202).
    search_retry_done: bool
    placeholder_retry_done: bool
    # Verifier v2: a citation that resolves to the wrong data point (referencias.py).
    reference_retry_done: bool
    # Prose mode: a number no tool explains goes back to the model (ADR 458).
    unsourced_number_retry_done: bool
    # The judge found that the passages do not support the answer (ADR 471).
    uncovered_retry_done: bool
    # O que a verificação por frase retirou ou reescreveu (ADR 373).
    sentence_check: dict | None
    # As recusas DESTE turno, com a resposta que cada uma rejeitou (ADR 215).
    # É o antes; o `status` final do relatório é o depois, e sem o par não se
    # pode dizer se uma recusa melhorou, deixou igual, ou custou o turno.
    refusals: list[dict]
    # A recusa que o verificador decidiu nesta passagem, ou None (ADR 396).
    recusa_pendente: str | None

    # operational
    fallback_level: Literal["none", "partial", "no_answer"]
    prompt_versions: dict[str, str]
    token_usage: dict[str, int]
    status: Literal[
        "pending",
        "verified",
        # Um estado para as três reservas (ADR 432): parte do que se perguntou
        # ficou por responder, um número não tem fonte, ou o texto veio da
        # memória do modelo fora do Knowledge Mode. A nota na resposta diz qual.
        # Eram três estados (delivered_incomplete, delivered_low_confidence,
        # delivered_unverified_content), com os nomes que a tese usa.
        "delivered_with_caveats",
        # O verificador correu e não tinha nada para verificar: a resposta
        # não cita um único valor e não é um texto RAG que o juiz confirmou
        # (esse é "verified", ADR 432). Distinto de "completed", que é o
        # verificador DESLIGADO — a condição (2) da escada da §7.4 (ADR 142).
        # Knowledge Mode (§5.2): prosa do conhecimento paramétrico DEPOIS de
        # o corpus ter sido pesquisado e não ter devolvido nada. A §7.2
        # segmenta estas respostas FORA da métrica de fundamentação (ADR 155).
        "answered_from_model_knowledge",
        "answered_without_values",
        "completed",
        "degraded",
    ]
