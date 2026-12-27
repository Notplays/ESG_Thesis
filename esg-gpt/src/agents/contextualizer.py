"""Contextualizer — rewrites a follow-up question into a standalone one
when the thread has history, before it reaches the tool-calling agent.
history_window (token-capped ~2000 chars) is read ONLY here — it never
reaches the agent loop. used_history=True surfaces interpretation_note in
the answer; confidence <0.75 triggers a resumable confirmation
(interrupt()).

Two nodes, not one: `run` makes the LLM call, `confirm_low_confidence`
calls interrupt(). Resuming from an interrupt() re-executes the entire
LangGraph node body it was called in — if the LLM call lived in the same
node, it would repeat on every resume (cost, non-determinism).

History is capped by a character-count heuristic (~4 chars/token), not a
real tokenizer — good enough to bound prompt growth; exact token counts
come from response.usage after the call.
"""

import asyncio
import logging
import os
import re

from langgraph.types import interrupt

from src.agents.clarification import record_clarification_chosen, record_clarification_offered
from src.i18n import catalog
from src.i18n.catalog import SUPPORTED_LOCALES
from src.i18n.detect import detect_locale
from src.models.contracts import ClarificationOption, ClarificationRequest, RewrittenQuestion, Turn
from src.models.state import ESGQueryState
from src.tools import audit, llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "contextualizer_rewrite"
# "low", not "minimal": the deterministic path reads its operation, window
# and criterion, so a cheaper guess here is a wrong answer later. Default
# effort spent ~900 output tokens (8.8s) to write a ~150-token JSON (ADR 300).
REASONING_EFFORT = os.environ.get("CONTEXTUALIZER_REASONING_EFFORT", "low").strip()
CONFIDENCE_THRESHOLD = 0.75
HISTORY_TOKEN_BUDGET = 2000
_CHARS_PER_TOKEN_ESTIMATE = 4


def _cap_history(history: list[Turn]) -> list[Turn]:
    """Keeps the most recent turns within the ~2000-token budget, dropping
    the oldest first. The most recent turn is always kept, even if it alone
    exceeds the budget."""
    budget_chars = HISTORY_TOKEN_BUDGET * _CHARS_PER_TOKEN_ESTIMATE
    kept: list[Turn] = []
    used = 0
    for turn in reversed(history):
        cost = len(turn.content)
        if used + cost > budget_chars and kept:
            break
        kept.append(turn)
        used += cost
    kept.reverse()
    return kept


def _format_history(history: list[Turn]) -> str:
    return "\n".join(f"{turn.role}: {turn.content}" for turn in history)


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    await audit.record_event(trace_id, event_type, details)


def _nome_da_interface(locale: str | None) -> str:
    """O locale declarado pelo cliente como o prompt o lê: "English (en)"."""
    from babel import Locale, UnknownLocaleError

    # Uma língua que o catálogo não escreve conta como não declarada: o modelo cai
    # para o inglês, como o resto do sistema, em vez de escrever numa língua em que
    # as notas do servidor sairiam em inglês.
    if not locale or not _lingua_servivel(str(locale)):
        return "not declared"
    codigo = str(locale).strip().replace("-", "_")
    try:
        nome = Locale.parse(codigo).get_display_name("en")
    except (ValueError, TypeError, UnknownLocaleError):
        return "not declared"
    return f"{nome} ({codigo.split('_')[0].lower()})"


def _lingua_servivel(declarada: str | None) -> str | None:
    """A língua que o contextualizador leu, se o catálogo a souber escrever.

    O `detect_locale` fica como recurso, não como decisor: um modelo de
    n-gramas não tem sinal num seguimento curto, e dois casos a dois
    caracteres de distância exigem respostas opostas (ADR 252) — "De onde veio
    esse valor?" dá nl:0.99999 e tem de ficar `pt` contra o detetor, "E em
    português, por favor?" dá pt:0.99999 e tem de ficar `pt` contra uma
    interface declarada em inglês. Nenhum limiar de comprimento os separa.

    Filtrado contra SUPPORTED_LOCALES pela mesma razão que no detect.py: uma
    língua que o catálogo não tem cairia para inglês de qualquer modo, e
    deixá-la passar aqui descartava um palpite do detetor que podia ser
    melhor. Também apanha o caso de o modelo escrever um nome em vez de um
    código ("Portuguese") ou um código regional ("pt-PT")."""
    if not declarada:
        return None
    codigo = declarada.strip().lower().replace("_", "-").split("-")[0]
    return codigo if codigo in SUPPORTED_LOCALES else None


def _lingua_da_resposta(declarada: str | None, detetada: str) -> str:
    """A língua em que se responde: a que o modelo leu, se o sistema a escrever.

    Uma língua que o modelo reconheceu e o sistema não escreve (tagalo) vai para o
    inglês, a língua por omissão, e não para o palpite do detetor de n-gramas, que
    escolhia uma vizinha suportada (ADR 456). Sem língua declarada, fica o detetor."""
    if servivel := _lingua_servivel(declarada):
        return servivel
    return "en" if declarada else detetada


async def run(state: ESGQueryState) -> ESGQueryState:
    # Recomputed every turn, never carried over from a prior one — a wrong
    # guess only affects this turn's labels, not the whole thread (ADR 57,
    # src/i18n/detect.py).
    #
    # O histórico entra na DETEÇÃO, não na pergunta: um seguimento curto
    # ("faz os 3") não tem texto suficiente para o langdetect, que responde
    # húngaro com confiança quase total (ADR 139). Isto não viola o
    # invariante #5 — o histórico continua a não chegar ao ciclo de
    # tool-calling; serve aqui para saber em que língua falar.
    locale = detect_locale(
        state["raw_message"],
        # Só os turnos do UTILIZADOR. O nosso próprio texto não é prova da
        # língua dele, e incluí-lo fecha um ciclo: uma deteção errada escreve as
        # opções de clarificação nessa língua, elas entram na janela de
        # histórico, e a mensagem curta seguinte é detetada a partir do nosso
        # output em vez do dele. Observado em uso real a 2026-10-12 — "o
        # segundo" dá `pt` sozinho e `it` com duas opções nossas em italiano
        # atrás (ADR 226).
        context=[
            turn.content
            for turn in (state.get("history_window") or [])
            if getattr(turn, "role", None) == "user"
        ],
        # O que o pedido declarou, quando declarou: o detetor decide entre
        # línguas próximas com confiança espúria, e o cliente sabe uma coisa que
        # ele não sabe (ADR 182).
        preferred=state.get("locale"),
    )

    # No short-circuit for a history-less question any more (ADR 74): this
    # call now also decomposes the message into its distinct requests, and
    # a first question needs that as much as a follow-up does. The cost is
    # one LLM call on questions that previously needed none — accepted so
    # that the decomposition always describes the same text the agent will
    # receive, which a separate step could not guarantee.
    capped = _cap_history(state.get("history_window") or [])
    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    # A língua que o cliente declarou vai ao modelo como valor por omissão (ADR
    # 456): numa pergunta só de palavras-chave ("gdp brasil 2020") ele adivinhava
    # pela grafia do país — "pt" em metade de 20 corridas. Uma versão antiga do
    # prompt sem `{interface_language}` ignora o argumento.
    prompt = loaded.template.format(
        history=_format_history(capped),
        new_message=state["raw_message"],
        interface_language=_nome_da_interface(state.get("locale")),
    )
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt,
            response_model=RewrittenQuestion,
            prompt_version=prompt_version,
            reasoning_effort=REASONING_EFFORT,
        )
    except (TimeoutError, llm.SchemaRefused) as exc:
        # `SchemaRefused` junta-se ao timeout porque o caminho de degradação é o
        # mesmo — seguir com a pergunta em bruto — mas a causa é oposta e fica
        # distinguida na auditoria: ali o modelo não respondeu, aqui respondeu
        # numa forma que o contrato recusa. Observado ao vivo (ADR 173): o
        # gpt-5-mini pôs `{"$comment": ...}` onde `intents[].indicator` pede uma
        # string, e o erro matava o turno inteiro.
        #
        # Degrades to the same shape as the no-history path: use the raw
        # message, never pretend contextualization happened. confidence=1.0
        # on purpose (not <0.75) — confirm_low_confidence would ask to
        # confirm the raw message against itself, which is redundant.
        motivo = "schema_refused" if isinstance(exc, llm.SchemaRefused) else "llm_timeout"
        logger.error(f"contextualizer_{motivo}", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], motivo, {"error": str(exc)})
        rewritten = RewrittenQuestion(
            standalone_question=state["raw_message"],
            used_history=False,
            confidence=1.0,
            # intents stays empty: no decomposition was obtained, and an
            # empty list means "unknown", never "one in-scope request".
            # Sem afirmar a causa: "falha ao contactar" seria falso quando o
            # modelo respondeu e foi a FORMA que não serviu.
            interpretation_note=(
                "A pergunta não foi contextualizada com o histórico (falha do modelo)."
            ),
        )
        return {
            **state,
            "rewritten": rewritten,
            "locale": locale,
            "prompt_versions": {**state["prompt_versions"], "contextualizer": prompt_version},
        }

    lingua = _lingua_da_resposta(completion.parsed.language, locale)
    rewritten, tokens_da_traducao = await _indicadores_em_ingles(
        _previsoes_em_ambito(completion.parsed), lingua, state["trace_id"]
    )
    return {
        **state,
        "rewritten": rewritten,
        # A língua que o agente leu ganha ao palpite do langdetect, quando é
        # uma que o catálogo saiba escrever. Ver `_lingua_servivel`.
        "locale": lingua,
        "prompt_versions": {**state["prompt_versions"], "contextualizer": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "contextualizer": state["token_usage"].get("contextualizer", 0)
            + completion.token_usage["total_tokens"]
            + tokens_da_traducao,
        },
    }


async def _indicadores_em_ingles(rewritten, lingua: str | None, trace_id: str):
    """Todo o indicador nomeado noutra língua tem a sua frase em inglês (ADR 387).

    O catálogo está em inglês e a resolução procura pelo `indicator_en`. Desde
    2026-11-26 o Contextualizador traduziu 220 de 223; no HM2-03 copiou "índice de
    dias de aquecimento", e a procura em português deu o Heat Index em vez dos
    Heating Degree Days. Não se pede ao prompt: o servidor garante — quando a
    tradução falta ou é a frase original, traduz ele, antes de qualquer resolução."""
    if (lingua or "en") == "en":
        return rewritten, 0
    intents = getattr(rewritten, "intents", None) or []
    por_traduzir = [
        i
        for i, intent in enumerate(intents)
        if intent.indicator
        # Um CÓDIGO não se traduz: "AG.LND.FRLS.HA" virava "Agricultural land,
        # forest, hectares" e resolvia para terra agrícola (medido, ADR 387).
        and not _CODIGO.search(intent.indicator)
        and (
            not intent.indicator_en
            or intent.indicator_en.strip().casefold() == intent.indicator.strip().casefold()
        )
    ]
    if not por_traduzir:
        return rewritten, 0
    feitas = await asyncio.gather(*(_em_ingles(intents[i].indicator) for i in por_traduzir))
    novas = list(intents)
    for i, (traducao, _) in zip(por_traduzir, feitas, strict=True):
        if traducao:
            novas[i] = novas[i].model_copy(update={"indicator_en": traducao})
    logger.info(
        "indicator_translated_by_server",
        extra={"trace_id": trace_id, "phrases": [intents[i].indicator for i in por_traduzir]},
    )
    return rewritten.model_copy(update={"intents": novas}), sum(t for _, t in feitas)


# Um prompt para NOMES de indicador, não o das perguntas: com o das perguntas a
# saída vinha às vezes "Question: coal share" (medido nas 158 menções sem
# tradução, ADR 387). Literal pela mesma razão (ADR 166).
_TRADUCAO_DO_INDICADOR = (
    "Translate this name of a statistical indicator into English. Translate literally: "
    "keep the same words and specificity, add nothing. Return only the English name, "
    "with no label or prefix.\n\n{phrase}"
)


async def _em_ingles(frase: str) -> tuple[str | None, int]:
    """A frase traduzida, literal, com o mesmo prompt da tradução para o reranker;
    None se falhar — a resolução segue com a original, como antes."""
    from src.agents import context_rag

    try:
        completion = await llm.complete(
            _TRADUCAO_DO_INDICADOR.format(phrase=frase),
            response_model=context_rag._Translation,
            prompt_version="indicator_translation:1.0.1",
            reasoning_effort=context_rag.TRANSLATE_REASONING_EFFORT or None,
        )
    except Exception:  # noqa: BLE001 - sem tradução, resolve-se com a original
        logger.exception("indicator_translation_failed")
        return None, 0
    traducao = (completion.parsed.english or "").strip() or None
    return traducao, int(completion.token_usage.get("total_tokens", 0))


_CODIGO = re.compile(r"\b[A-Z][A-Z0-9_]*(?:\.[A-Z0-9_]+)+\b")
_ANO = re.compile(r"\b(19|20)\d{2}\b")


def _previsoes_em_ambito(rewritten):
    """Uma PREVISÃO sobre um indicador ESG está em âmbito, só sem ferramenta
    (ADR 386).

    Medido no HF2-04: "What will Brazil's forest area be in 2050?" saiu
    `in_scope: False`, e a resposta dizia "This system only answers questions
    about World Bank ESG indicators" — falso, a área florestal é um. A pergunta
    gémea do retido 1 (Polónia, 2040) ficou em âmbito e a resposta foi a certa:
    não há valor observado, e o último é este. Uma intenção com indicador, país e
    um ano depois do corrente é essa pergunta; o servidor decide."""
    from datetime import UTC, datetime

    agora = datetime.now(UTC).year
    intents = getattr(rewritten, "intents", None) or []
    mudou = False
    novas = []
    for intent in intents:
        futuro = any(int(m.group()) > agora for m in _ANO.finditer(intent.text or ""))
        if not intent.in_scope and intent.indicator and intent.countries and futuro:
            intent = intent.model_copy(update={"in_scope": True})
            mudou = True
        novas.append(intent)
    return rewritten.model_copy(update={"intents": novas}) if mudou else rewritten


async def confirm_low_confidence(state: ESGQueryState) -> ESGQueryState:
    """Only reached when state["rewritten"].confidence < CONFIDENCE_THRESHOLD.
    Rejecting used to silently fall back to the raw message and continue
    into the tool-calling loop — but a message the model itself flagged as
    likely needing history is often incomplete without it ("e a média
    deles?"), so re-running it standalone just moves the confusion
    downstream. Rejecting now ends the turn here and asks the user to
    rephrase, via terminal_reason (report.py owns the actual message)."""
    rewritten = state["rewritten"]
    if rewritten is None:
        raise ValueError("confirm_low_confidence called before run() populated state['rewritten']")

    locale = state.get("locale")
    confirm_label = catalog.get("confirm_rewrite", locale, question=rewritten.standalone_question)
    reject_label = catalog.get("reject_rewrite", locale)

    clarification = ClarificationRequest(
        type="context_confirmation",
        options=[
            ClarificationOption(value="confirm", label=confirm_label),
            ClarificationOption(value="reject", label=reject_label),
        ],
        trace_id=state["trace_id"],
    )

    await record_clarification_offered(state["trace_id"], state["thread_id"], clarification)
    resumed_value = interrupt(clarification.model_dump())
    await record_clarification_chosen(state["trace_id"], state["thread_id"], resumed_value)

    if resumed_value == "confirm":
        return {
            **state,
            "rewritten": rewritten,
        }

    return {
        **state,
        "terminal_reason": "context_rejected",
    }
