"""Orchestrator — the tool-calling cycle that drives the agent.

Three nodes, not a plain Python loop: resuming from an `interrupt()`
re-executes the ENTIRE node body it was called in, so `ask_user_to_clarify`
(the only tool allowed to call `interrupt()`) must be a separate node from
`agent_step`/`execute_tool`:

    agent_step ──(submit_final_answer / no tool_call)──▶ verify (verifier.py)
        │
        ├──(ask_user_to_clarify)───────────────────────▶ ask_user_to_clarify ──▶ agent_step
        │                                                        ▲
        └──(any other tool)──▶ execute_tool ──(low confidence)───┘
                                    │
                                    └──(else)──▶ agent_step

`agent_step` never executes a tool itself — it only decides which one to
call and stores that in `state["pending_tool_call"]`; `route_after_agent_step`
(used by graph.py) reads that field to pick the edge. Separating "decide"
from "execute" is what makes it safe to re-run `agent_step` alone on every
loop iteration without repeating network side effects.

`execute_tool` -> `ask_user_to_clarify` is the one edge the model doesn't
get a vote on: when resolve_indicators_in_question/resolve_countries_in_
question comes back with any `confident=False` mention, execute_tool
synthesizes the ask_user_to_clarify call itself (see
`_forced_clarification_call`) instead of asking the model whether to —
fetch_indicator_data's anti-hallucination gate only checks that a code was
returned by a real resolve_* call, not that it was resolved confidently,
so leaving this to the prompt would let the model press on with a weak
top candidate.
"""

import functools
import json
import logging
import math
import os
import re
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import openai
from babel import Locale
from langgraph.types import interrupt
from langsmith import traceable

from src.agents import context_rag, referencias, report, tools_registry, value_refs
from src.agents.clarification import (
    NONE_OF_THESE_VALUE,
    record_clarification_chosen,
    record_clarification_offered,
    resolve_resumed_choice,
)
from src.agents.tools_registry import (
    TOOL_DISPATCH,
    TOOL_SCHEMAS,
    ToolFn,
    ToolResult,
    build_clarification_request,
    submit_em_prosa,
)
from src.i18n import catalog
from src.i18n import numeros as numeros_legiveis
from src.models import sanitize
from src.models.contracts import TranslatedIndicatorOptions
from src.models.state import ESGQueryState
from src.tools import (
    audit,
    indicator_themes,
    llm,
    llm_agent,
    numeros,
    operations,
    prompts,
    regions,
    resolution,
    sandbox,
)
from src.tools.llm_agent import ToolCallRequest

logger = logging.getLogger(__name__)

ORCHESTRATOR_PROMPT_NAME = "orchestrator_system"
# O prompt da condição da H1b. Derivado do de produção com quatro substituições
# e mais nada — um diff de quatro blocos, verificável.
#
# PORQUE EXISTE, e foi um erro meu não existir desde o início: retirar o
# `run_analysis` da lista de ferramentas sem mexer no prompt deixava o prompt a
# DESCREVER a ferramenta ("run_analysis: any real calculation..."), a mandar a
# citação calculada endereçar o resultado dela, e a proibir dividir de cabeça.
# O modelo obedecia ao que lhe era dito e ia buscar mais dados: medido, o D-05,
# o D-08 e o D-09 duplicavam as chamadas e os tokens, com `fetch_indicator_data`
# 103 vezes nas quinze corridas mais caras.
#
# Isso não media o cálculo de cabeça, media a confusão de um sistema que promete
# uma ferramenta que não existe. Uma versão do prompt para a condição não é uma
# segunda variável — é o que mantém a primeira honesta, porque em todas as
# outras configurações o prompt descreve as ferramentas que existem.
ORCHESTRATOR_PROMPT_SEM_SANDBOX = "orchestrator_system_mental_arithmetic"
# H1 exploratory arm C1b: as C1, but the arithmetic goes to the `calculate` tool
# (a separate short-prompt LLM call). Only the calculation paragraph differs.
ORCHESTRATOR_PROMPT_CALCULADORA_LLM = "orchestrator_system_llm_calculator"
# Tools that exist only in an evaluation arm, never in the served configuration.
SO_EM_BRACOS_DE_AVALIACAO = frozenset({"calculate"})
# Ferramentas de produto criadas DEPOIS de os resultados da tese ficarem fixos
# (1a5247d): o golden dataset é o da tese e não ganha casos novos, para as
# corridas continuarem reprodutíveis (ADR 456).
POSTERIORES_AOS_RESULTADOS = frozenset({"answer_general_question"})


# A condição (2) da escada da H1 (ADR 397): sem verificador, o modelo escreve
# os números na frase. Pela mesma razão do de cima: um prompt que manda usar
# marcadores numa configuração em que ninguém os confere mediria a confusão.
ORCHESTRATOR_PROMPT_EM_PROSA = "orchestrator_system_prose_numbers"


def _numeros_em_prosa() -> bool:
    from src.agents import verifier

    return not verifier._is_verification_enabled()


def _nome_do_prompt() -> str:
    if not sandbox.is_enabled():
        if tools_registry.calculadora_llm_ligada():
            return ORCHESTRATOR_PROMPT_CALCULADORA_LLM
        return ORCHESTRATOR_PROMPT_SEM_SANDBOX
    if _numeros_em_prosa():
        return ORCHESTRATOR_PROMPT_EM_PROSA
    return ORCHESTRATOR_PROMPT_NAME


# Hard cap on tool-call loop iterations, guarding against the model never
# converging on submit_final_answer. Fails to "no_answer" /
# cost_budget_exceeded, never to an unhandled runtime error.
#
# RECALIBRADO de 12 para 16 em 2026-10-02 (ADR 213). A calibração anterior era
# de um turno de 6 iterações, e o sistema ganhou desde então quatro nós de
# recusa, o travão das buscas e o ciclo de `capability_gap`. Medido sobre 22
# corridas do D-02 e do F-01:
#
#     chamadas <= 12  ->  passa, ou falha por outra razão
#     chamadas >= 13  ->  SEMPRE `degraded`
#
# As corridas que passam vão até 12; as truncadas param em 13-14, isto é,
# exactamente no limite. O cap era a restrição que as matava.
#
# O RISCO, dito: mais chamadas não é convergência. Um turno que precisava de 13
# pode dar uma resposta errada à 15.ª em vez de `degraded` à 13.ª. O que limita
# o custo não é este número sozinho — é também o orçamento de tokens por
# pergunta, o cap de 3 surveys e o de 2 buscas infrutíferas por conversa.
MAX_TOOL_ITERATIONS = 16

# Os quatro nós de recusa, e o orçamento que cada um devolve (ADR 210).
#
# O cap de 12 foi calibrado ANTES de eles existirem, sobre um turno de 6
# iterações. Cada recusa custa pelo menos uma iteração extra — o
# `submit_final_answer` rejeitado mais a nova tentativa — pelo que a margem que
# a calibração deixava passou a ser consumida pelas correções do próprio
# servidor.
#
# E isso é um defeito de desenho, não só de número: o orçamento existe para
# travar o MODELO que não converge. Uma recusa é o SERVIDOR a mandá-lo para trás;
# contá-la contra ele faz a correção consumir o orçamento de que ela precisa para
# ser atendida. Medido: o F-01 e o D-02 saíram `degraded` em 1 de 3 corridas por
# esta razão, depois de gastarem uma clarificação e uma recusa.
#
# Limitado a +3 por construção (uma recusa de cada tipo por turno), pelo que o
# travão de descontrolo continua a existir — o pior caso passa de 12 para 15.
_RECUSAS = (
    "coverage_retry_done",
    "search_retry_done",
    "placeholder_retry_done",
    "reference_retry_done",
    "unsourced_number_retry_done",
    "uncovered_retry_done",
)


# Quanto cada PEDIDO além do primeiro acrescenta ao orçamento. Uma pergunta com
# doze pedidos não é a mesma coisa que uma com um, e o tecto era um número só
# (ADR 236): "compara três países nos seis WGI, explica cada um e diz as
# limitações" decompõe-se em DOZE intenções em âmbito, e seis buscas mais seis
# explicações mais a resolução não cabem em dezasseis iterações. O turno saía
# `delivered_incomplete` por aritmética, não por não saber responder.
#
# UM, e o custo é sublinear: a resolução é partilhada entre pedidos do mesmo
# indicador e as buscas amortizam. Medido — a pergunta de DOZE intenções que
# motivou isto resolveu-se com TREZE chamadas, não com uma dúzia a mais.
ITERACOES_POR_PEDIDO_EXTRA = 1
# E um tecto, porque o número de intenções vem de um LLM e uma decomposição
# disparatada não pode comprar um turno sem fim.
#
# 22 e não mais: o maior turno observado — em todas as medições deste projeto —
# gastou DEZANOVE chamadas, e foi um caso patológico de repetições que a ADR 232
# corrigiu. Um tecto muito acima do observado não é prudência: é deixar de
# existir, e esconde o próximo defeito que fizer um turno inchar.
MAX_ITERACOES_ABSOLUTO = 22
# Quantas repetições exactas são perdoadas antes de passarem a custar como as
# outras. Seis chega para o pior caso medido (cinco) e deixa o ciclo limitado.
MAX_REPETICOES_PERDOADAS = 3


def _pedidos_em_ambito(state: ESGQueryState) -> int:
    intents = getattr(state.get("rewritten"), "intents", None) or []
    return max(1, sum(1 for intent in intents if intent.in_scope))


def _orcamento(state: ESGQueryState) -> int:
    """O cap, escalado pelo número de PEDIDOS, mais uma iteração por recusa.

    O cap base foi calibrado sobre turnos de um pedido; o que o escala é a
    decomposição que o contextualizador já faz, e que o orçamento ignorava.
    """
    por_pedidos = MAX_TOOL_ITERATIONS + (_pedidos_em_ambito(state) - 1) * (
        ITERACOES_POR_PEDIDO_EXTRA
    )
    recusas = sum(1 for chave in _RECUSAS if state.get(chave))
    # Uma REPETIÇÃO exacta devolve o lugar em vez de o consumir: não produziu
    # trabalho nenhum, e o resultado já estava em estado. Medido (ADR 237): na
    # pergunta dos seis WGI, ONZE `explain_indicator` para SEIS indicadores —
    # cinco repetições que comiam o orçamento de que as explicações precisavam,
    # e o turno saía `delivered_incomplete` com o tecto esgotado.
    #
    # Limitado, porque um ciclo de repetições não pode comprar um turno sem fim:
    # o aviso da ADR 232 já lhe diz para parar, isto só evita que insistir
    # custe a resposta.
    # Perdoadas até ao tecto, e o tecto é BAIXO: medido a 2026-10-23, perdoar
    # repetições tirou a pressão que acabava o ciclo — uma pergunta de metadados
    # que devia levar três chamadas levou VINTE E CINCO, com dezoito repetições
    # (ADR 245). A `_repeticoes_desta_assinatura` abaixo é que o trava; isto só
    # evita que uma repetição honesta custe a resposta.
    repeticoes = min(state.get("duplicate_calls") or 0, MAX_REPETICOES_PERDOADAS)
    return min(por_pedidos, MAX_ITERACOES_ABSOLUTO) + recusas + repeticoes


# Shared content for both ways a clarification can end without a real pick:
# the user explicitly declined (NONE_OF_THESE_VALUE), or the resume didn't
# match anything offered at all (see ask_user_to_clarify). Same tool-result
# shape either way — the model decides the next step, never repeats itself.
_DECLINED_CLARIFICATION_CONTENT = {
    "declined": True,
    "message": (
        "The user declined every offered option. Do not repeat the same options — "
        "try a different resolution, ask something narrower, or admit via "
        "submit_final_answer that this cannot be resolved."
    ),
}

# Resolution tools whose "confident" flag is enforced deterministically,
# never left to the model's judgment: fetch_indicator_data's anti-
# hallucination gate only checks that a code was RETURNED by a real
# resolve_*_in_question call this conversation, not that it was resolved
# WITH confidence — resolved_indicator_codes accumulates every candidate,
# confident or not (tools_registry.py). Without this, a model could see
# confident=False and still choose to press on with the weak top
# candidate. Mirrors the project's existing stance on numeric grounding
# (verifier.py never trusts the model's own citation either) — "only
# start working once certain about all the data", per the user.
_CLARIFICATION_TYPE_BY_TOOL = {
    "resolve_indicators_in_question": "indicator_ambiguous",
    "resolve_countries_in_question": "country_ambiguous",
}

# fetch_indicator_survey is ONE country at a time and costs ~80 API calls
# per call (one per catalog indicator). A question like "every indicator
# for every EU member" makes the agent iterate country by country — 27
# turns it can never reach (MAX_TOOL_ITERATIONS caps it at 12), so it
# would burn ~700 API calls and still end in a degraded answer. Capped at
# 3 instead: enough for a genuine "compare the coverage of these few
# countries" question, low enough that a whole-group question is turned
# into a clarification while it has only cost 3 surveys, not 9.
MAX_SURVEY_CALLS_PER_CONVERSATION = 3
_SURVEY_TOOL_NAME = "fetch_indicator_survey"


def _survey_call_count(state: ESGQueryState) -> int:
    """Levantamentos que já pediram dados à API NESTE turno (ADR 442).

    Contava as assinaturas da conversa inteira, e um levantamento era o catálogo
    todo (~80 pedidos). Desde que vão por tema (~10 pedidos), o tecto existe para
    um grupo de países num só turno, e contar a conversa recusava a França depois
    de Portugal e Espanha em perguntas diferentes. Uma chamada que só abriu a
    pergunta do tema, ou que foi recusada, não pediu nada e não conta."""
    resultados = state.get("tool_call_results") or {}
    return sum(
        1
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in message.get("tool_calls") or []
        if (tool_call.get("function") or {}).get("name") == _SURVEY_TOOL_NAME
        and isinstance(resultado := resultados.get(tool_call["id"]), dict)
        and "data_snapshot_ids" in resultado
    )


# A agent re-searching the corpus after it came back empty is the one loop the
# duplicate-call path cannot catch: each attempt carries a DIFFERENT query
# string, so every signature is new. Observed live (ADR 184): nine searches in
# one turn for a country the corpus does not cover, each returning zero
# excerpts, until MAX_TOOL_ITERATIONS tripped and the turn ended `degraded` —
# with Knowledge Mode evaluating True on that very state. The third regime was
# ready; the turn never reached it.
#
# Two is the cap because the prompt legitimately asks for one search PER
# COUNTRY: a two-country question needs two, and a third fruitless attempt is
# rephrasing, not coverage.
MAX_FRUITLESS_CORPUS_SEARCHES = 2
_CORPUS_TOOL_NAME = "search_esg_documents"


def _fruitless_corpus_searches(state: ESGQueryState) -> int:
    """How many corpus searches already came back with nothing usable.

    Counted from the RESULTS, not from signatures: the signature of each
    rephrased query is new, which is precisely why the duplicate-reuse path
    above never fired.

    "Nothing usable" has TWO shapes and this counter needs both, because they
    are deliberately distinct signals: `low_context` means candidates came back
    and none cleared the relevance threshold, while `excerpt_count == 0` with no
    `low_context` means the retrieval returned nothing at all — the country is
    not in the corpus. Measured for the question that opened ADR 184: filtered
    to Portugal, every phrasing retrieves ZERO candidates, so counting only
    `low_context` left this counter blind to the very case it was built for.

    `excerpt_count` is written only by the corpus tool, so its presence is what
    identifies a search result here.

    Scoped to THIS turn by reading the call ids out of `messages` (reset every
    turn) rather than straight out of `tool_call_results` (which carries the
    whole conversation) — the same scoping `tool_failures` documents. Without it,
    two fruitless searches in turn 1 intercepted the FIRST search of turn 2, for
    a different question the corpus may well cover."""
    results = state["tool_call_results"] or {}
    desta_vez = {
        tool_call["id"]
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in message.get("tool_calls") or []
    }
    return sum(
        1
        for call_id in desta_vez
        if isinstance(result := results.get(call_id), dict)
        and "excerpt_count" in result
        and (result.get("low_context") or not result.get("excerpt_count"))
    )


def _many_countries_already_in_play(tool_call_results: dict[str, dict]) -> bool:
    """True when the conversation ALREADY shows a "many countries" intent
    before any survey has run — a region membership result with more
    members than the cap, or that many countries resolved by name. Lets
    the very first survey be intercepted (0 API calls spent) instead of
    waiting for the count-based cap to trip after 3 surveys (~240 calls),
    which for a 4-country question would have meant paying for 3 and then
    asking the user to pick one of them.

    A genuine "compare the coverage of these 2-3 countries" question
    never trips this: neither signal exceeds the cap there."""
    for result in tool_call_results.values():
        # Só o resultado de uma REGIÃO: o levantamento também tem `count` (os
        # indicadores com dados), e lido aqui recusava o segundo país de
        # qualquer pergunta com dois (uso real, "Espanha e França", ADR 442).
        if "members" in result and result.get("count", 0) > MAX_SURVEY_CALLS_PER_CONVERSATION:
            return True  # fetch_region_membership: a whole group
        mentions = result.get("mentions")
        if mentions is not None and isinstance(mentions, list):
            confident = sum(1 for m in mentions if m.get("confident"))
            if confident > MAX_SURVEY_CALLS_PER_CONVERSATION:
                return True  # resolve_countries_in_question: many named countries
    return False


def _surveyed_country_codes(tool_call_results: dict[str, dict]) -> list[str]:
    """Countries already surveyed this conversation, in call order.
    `data_snapshot_ids` (plural) is the survey result's own marker — no
    other tool produces it, unlike the country_code/values/coverage_ratio
    trio, which fetch_* results share."""
    return [
        result["country_code"]
        for result in tool_call_results.values()
        if "data_snapshot_ids" in result and "country_code" in result
    ]


def _survey_clarification_codes(tool_call_results: dict[str, dict]) -> list[str]:
    """Which countries to offer when a survey is refused. Already-surveyed
    ones come first when they exist (their results are already paid for,
    so picking one costs nothing more); otherwise the countries the agent
    was about to iterate — the region's members, or the ones resolved by
    name. Never truncated: hiding valid choices to keep the list short
    would silently drop countries the user might have wanted."""
    surveyed = list(dict.fromkeys(_surveyed_country_codes(tool_call_results)))
    if surveyed:
        return surveyed

    for result in tool_call_results.values():
        members = result.get("members")
        if isinstance(members, dict) and members:
            return list(members)
    return [
        candidate["code"]
        for result in tool_call_results.values()
        for mention in (result.get("mentions") or [])
        if mention.get("confident")
        for candidate in mention["candidates"][:1]
    ]


def _indicadores_da_conversa(state: ESGQueryState) -> set[str]:
    """Os indicadores cujos dados a conversa já foi buscar em turnos anteriores."""
    return {
        resultado["indicator_code"]
        for turno in state.get("history_call_results") or []
        for resultado in turno.values()
        if isinstance(resultado, dict)
        and resultado.get("indicator_code")
        and resultado.get("bundles")
        and resultado.get("role") != "denominator"
    }


def _resolvido_pela_conversa(state: ESGQueryState, content: dict) -> dict:
    """Uma menção ambígua cujo único candidato já usado na conversa é esse.

    Simulado (2026-12-23): "What were Portugal's greenhouse gas emissions per capita
    in 2022?" → menu → escolha de EN.GHG.ALL.PC.CE.AR5; a seguir "is that a lot?"
    voltava a abrir o MESMO menu, porque a reescrita repete "greenhouse gas emissions
    per capita". O utilizador já escolheu e o servidor sabe-o: perguntar outra vez é
    só uma ida e um clique a mais. Com dois candidatos já usados, a dúvida é real e
    o menu fica."""
    usados = _indicadores_da_conversa(state)
    if not usados:
        return content
    mencoes = []
    mudou = False
    for mencao in content.get("mentions") or []:
        candidatos = mencao.get("candidates") or []
        ja = [c for c in candidatos if c.get("code") in usados]
        if not mencao.get("confident", True) and len(ja) == 1:
            mencao = {
                **mencao,
                "confident": True,
                "low_confidence": False,
                "candidates": [ja[0], *(c for c in candidatos if c is not ja[0])],
                "resolved_from_conversation": True,
            }
            mudou = True
        mencoes.append(mencao)
    return {**content, "mentions": mencoes} if mudou else content


def _first_unconfident_mention(content: dict, *, state: ESGQueryState | None = None) -> dict | None:
    """A primeira menção não confiante que ainda vale a pena clarificar.

    Uma frase que o utilizador JÁ recusou não volta a ser oferecida. Sem isto o
    ciclo é fechado e o turno morre nele: medido pelo arnês (ADR 182), uma
    pergunta de metadados fez DEZENOVE chamadas de ferramenta — resolver,
    clarificar, recusar, resolver outra vez — até esgotar o limite de passos e
    responder "não consegui chegar a uma resposta dentro do número de passos
    permitido".

    O servidor sabe a resposta e o modelo não: a recusa está no
    `unmatched_mentions`, que é derivado do que o utilizador escolheu, não do
    que o modelo declara. Dizer-lhe "não repitas as mesmas opções" no resultado
    da ferramenta não bastou — ele repete a RESOLUÇÃO, e o portão da
    clarificação é forçado antes de ele decidir nada."""
    recusadas = {
        (entry.get("phrase") or "").strip().lower()
        for entry in ((state or {}).get("unmatched_mentions") or [])
    }
    for mention in content.get("mentions", []):
        if mention.get("confident", True):
            continue
        if (mention.get("phrase") or "").strip().lower() in recusadas:
            continue
        return mention
    return None


TRANSLATE_INDICATOR_OPTIONS_PROMPT_NAME = "translate_indicator_options"
# Display-only translation: default effort spent ~1300 output tokens and
# 11.5s per clarification (ADR 300).
TRANSLATE_REASONING_EFFORT = os.environ.get("TRANSLATE_REASONING_EFFORT", "minimal").strip()


async def _translate_indicator_options(
    candidates: list[dict], locale: str, trace_id: str
) -> tuple[list[dict], int, bool]:
    """Translates indicator name/description for DISPLAY only — never
    touches resolution/matching, which stays in English (tool_call_results
    keeps the original candidates; verifier.py/lineage always check
    against that, never against this translated copy). Falls back to the
    original English candidates on any LLM failure — a clarification must
    never fail to render because translation did. Returns (candidates,
    tokens_used) so the caller can fold the cost into token_usage."""
    language_name = Locale.parse(locale).get_display_name("en")
    loaded = await prompts.get_active_prompt(TRANSLATE_INDICATOR_OPTIONS_PROMPT_NAME)
    prompt_version = f"{loaded.name}:{loaded.version}"

    # Do Postgres primeiro (ADR 328): os nomes vêm do catálogo e não mudam, e a
    # tradução é só para MOSTRAR. Medido: 3,2 s de mediana, até 6,9 s, numa
    # clarificação — sempre a mesma tradução para as mesmas opções.
    guardadas = await _traducoes_guardadas(candidates, locale, prompt_version)
    faltam = [c for c in candidates if c["code"] not in guardadas]
    tokens = 0
    if faltam:
        candidates_text = "\n".join(
            f"{c['code']} | {c['name']} | {c.get('description') or ''}" for c in faltam
        )
        prompt = loaded.template.format(locale=language_name, candidates=candidates_text)
        try:
            completion = await llm.complete(
                prompt,
                response_model=TranslatedIndicatorOptions,
                prompt_version=prompt_version,
                reasoning_effort=TRANSLATE_REASONING_EFFORT,
            )
        except (TimeoutError, llm.SchemaRefused) as exc:
            logger.error("translate_indicator_options_llm_timeout", extra={"trace_id": trace_id})
            await _record_audit_event(trace_id, "llm_timeout", {"error": str(exc)})
            if not guardadas:
                return candidates, 0, False
        else:
            tokens = completion.token_usage["total_tokens"]
            novas = {
                t.code: {"name": t.name, "description": t.description}
                for t in completion.parsed.candidates
            }
            await _guardar_traducoes(novas, faltam, locale, prompt_version)
            guardadas = {**guardadas, **novas}

    translated_by_code = {
        codigo: SimpleNamespace(name=t["name"], description=t["description"])
        for codigo, t in guardadas.items()
    }
    translated = [
        {
            "code": c["code"],
            "name": translated_by_code[c["code"]].name
            if c["code"] in translated_by_code
            else c["name"],
            "description": (
                translated_by_code[c["code"]].description
                if c["code"] in translated_by_code
                else c.get("description")
            ),
        }
        for c in candidates
    ]
    return translated, tokens, True


def _hash_do_texto(candidato: dict) -> str:
    """O texto inglês da opção, resumido: se o catálogo mudar o nome ou a
    descrição, a tradução guardada deixa de valer sozinha (ADR 328)."""
    import hashlib

    texto = f"{candidato.get('name') or ''}\x1f{candidato.get('description') or ''}"
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


async def _traducoes_guardadas(
    candidates: list[dict], locale: str, prompt_version: str
) -> dict[str, dict]:
    """As traduções já feitas destas opções, do Postgres — PERMANENTES, porque o
    texto do catálogo e o prompt fazem parte da chave (ADR 328). Uma base que
    falha nunca impede a clarificação de sair: traduz-se como antes."""
    if not candidates:
        return {}
    try:
        from sqlalchemy import select, tuple_

        from src.api.db import get_session_factory
        from src.models.db import IndicatorOptionTranslation as T

        chaves = [(c["code"], _hash_do_texto(c)) for c in candidates]
        async with get_session_factory()() as session:
            linhas = (
                await session.execute(
                    select(T).where(
                        T.locale == locale,
                        T.prompt_version == prompt_version,
                        tuple_(T.indicator_code, T.source_hash).in_(chaves),
                    )
                )
            ).scalars()
            return {
                linha.indicator_code: {"name": linha.name, "description": linha.description}
                for linha in linhas
            }
    except Exception:  # noqa: BLE001 - sem cache, traduz-se como antes
        return {}


async def _guardar_traducoes(
    novas: dict[str, dict], candidates: list[dict], locale: str, prompt_version: str
) -> None:
    if not novas:
        return
    try:
        from sqlalchemy.dialects.postgresql import insert

        from src.api.db import get_session_factory
        from src.models.db import IndicatorOptionTranslation as T

        hashes = {c["code"]: _hash_do_texto(c) for c in candidates}
        linhas = [
            {
                "indicator_code": codigo,
                "locale": locale,
                "prompt_version": prompt_version,
                "source_hash": hashes[codigo],
                "name": traducao["name"],
                "description": traducao.get("description"),
            }
            for codigo, traducao in novas.items()
            if codigo in hashes and traducao.get("name")
        ]
        if not linhas:
            return
        async with get_session_factory()() as session:
            await session.execute(insert(T).values(linhas).on_conflict_do_nothing())
            await session.commit()
    except Exception:  # noqa: BLE001 - a cache é uma optimização, não um requisito
        return


def _asks_which_indicator(state: ESGQueryState, mention: dict) -> bool:
    """A intenção a que esta menção pertence pergunta QUAL indicador?

    A menção traz o índice do pedido (`request`, base 1) que a originou, e é
    esse que liga de volta à decomposição do Contextualizador."""
    intents = getattr(state.get("rewritten"), "intents", None) or []
    indice = mention.get("request")
    if not isinstance(indice, int) and len(intents) == 1:
        # Sem índice, com um pedido só, a menção é desse pedido (ADR 385).
        # Medido no HM2-07: o modelo chamou o resolvedor com ["poverty
        # indicators"], sem `request`, e o menu circular saía na mesma — o
        # arnês respondia "nenhuma destas" e a resposta perdia-se.
        indice = 1
    if not isinstance(indice, int) or not 1 <= indice <= len(intents):
        return False
    return bool(getattr(intents[indice - 1], "asks_which_indicator", False))


def _mencao_do_utilizador(state: ESGQueryState, mention: dict) -> dict:
    """A menção com a frase que o UTILIZADOR escreveu, para a pergunta da
    clarificação (ADR 388).

    A resolução procura no catálogo pela frase inglesa (`indicator_en`), e a
    clarificação mostrava-a: "Qual indicador querias dizer com “tree cover
    loss”?" a quem escreveu "perda de cobertura arbórea". Procura-se em inglês;
    pergunta-se na frase de quem perguntou. Só quando a menção É o
    `indicator_en` do seu pedido — qualquer outra frase fica como está."""
    intents = getattr(state.get("rewritten"), "intents", None) or []
    indice = mention.get("request")
    if not isinstance(indice, int) and len(intents) == 1:
        indice = 1
    if not isinstance(indice, int) or not 1 <= indice <= len(intents):
        return mention
    intent = intents[indice - 1]
    frase = str(mention.get("phrase") or "").strip().casefold()
    original, ingles = getattr(intent, "indicator", None), getattr(intent, "indicator_en", None)
    if original and ingles and frase == ingles.strip().casefold():
        return {**mention, "phrase": original}
    return mention


def _sem_acentos_minusculas(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
    ).casefold()


def _palavra_do_utilizador(pergunta_original: str, frase: str, nomes: list[str]) -> str | None:
    """A palavra que o utilizador escreveu, procurada nos nomes dos candidatos
    na língua dele (ADR 388); None se a frase já está na pergunta ou nada casa.

    Prefere a palavra que mais candidatos partilham — "Corea" em "Corea del
    Sur" e "Corea del Norte", "Emissões" em três nomes de emissões — e devolve-a
    como está escrita na pergunta."""
    pergunta = _sem_acentos_minusculas(pergunta_original)
    if not pergunta or _sem_acentos_minusculas(frase) in pergunta:
        return None
    contagem: dict[str, int] = {}
    for nome in nomes:
        for palavra in {
            _sem_acentos_minusculas(p) for p in re.findall(r"[^\W\d_][^\W\d_'’-]{3,}", nome)
        }:
            if re.search(rf"\b{re.escape(palavra)}\b", pergunta):
                contagem[palavra] = contagem.get(palavra, 0) + 1
    if not contagem:
        return None
    melhor = max(contagem, key=lambda k: (contagem[k], len(k)))
    achado = re.search(rf"\b{re.escape(melhor)}\b", pergunta)
    return pergunta_original[achado.start() : achado.end()] if achado else melhor


def _mencao_do_pais(state: ESGQueryState, mention: dict) -> dict:
    """A palavra que o utilizador escreveu para o país, na pergunta de
    clarificação (ADR 388).

    O Contextualizador escreve os países em inglês por contrato e não guarda a
    frase original: "¿… en Corea?" perguntava "¿Qué país querías decir con
    “Korea”?". Os candidatos têm nome na língua do utilizador, e a palavra que
    ele escreveu está lá e na pergunta."""
    nomes = [
        resolution.localized_country_name(str(c.get("code")), state.get("locale"))
        for c in mention.get("candidates") or []
    ]
    palavra = _palavra_do_utilizador(
        str(state.get("raw_message") or ""), str(mention.get("phrase") or ""), nomes
    )
    return {**mention, "phrase": palavra} if palavra else mention


async def _forced_clarification_call(
    tool_name: str, original_call_id: str, mention: dict, locale: str | None, trace_id: str
) -> tuple[ToolCallRequest, int]:
    """Builds the ask_user_to_clarify call straight from the resolve_*
    tool's own candidates — never from model-authored text. Country labels
    are localized to `locale` (Babel/CLDR, ADR 58's data reused for
    display, not matching). Indicator labels/descriptions go through an
    LLM translation pass (ADR 59 revision) when locale is set and not
    English — this is the one LLM call inside an otherwise fully
    deterministic path: it only affects WORDING, never WHICH candidates
    are offered or whether to clarify at all, both decided before this
    function runs. Returns the token cost of any translation performed
    (0 when skipped)."""
    labels_locale = locale
    if tool_name == "resolve_countries_in_question":
        options = [
            {"value": c["code"], "label": resolution.localized_country_name(c["code"], locale)}
            for c in mention["candidates"]
        ]
        tokens_used = 0
    else:
        candidates = mention["candidates"]
        tokens_used = 0
        translated = True
        if locale and locale != "en":
            candidates, tokens_used, translated = await _translate_indicator_options(
                candidates, locale, trace_id
            )
        options = [
            {"value": c["code"], "label": c["name"], "description": c.get("description")}
            for c in candidates
        ]
        if not translated:
            # Translation fell back to the English candidate names, so the
            # escape-hatch option goes to English too: a menu half in one
            # language and half in another is harder to act on than a menu
            # consistently in the fallback language (ADR 77). The option
            # itself is never at risk — it comes from the static catalog,
            # not from the call that just failed.
            labels_locale = "en"
    call = ToolCallRequest(
        id=_id_de_chamada(original_call_id, "forced-clarify"),
        name="ask_user_to_clarify",
        arguments={
            "mention": mention.get("phrase"),
            "clarification_type": _CLARIFICATION_TYPE_BY_TOOL[tool_name],
            "options": options,
            # The language the option labels above are actually IN, which
            # is not always the user's locale — see the fallback note.
            "labels_locale": labels_locale,
        },
    )
    return call, tokens_used


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    await audit.record_event(trace_id, event_type, details)


def _degraded(
    state: ESGQueryState,
    *,
    messages: list[dict],
    iteration_count: int,
    prompt_versions: dict,
    terminal_reason: str,
) -> ESGQueryState:
    return {
        **state,
        "messages": messages,
        "iteration_count": iteration_count,
        "prompt_versions": prompt_versions,
        "pending_tool_call": None,
        "final_answer": None,
        "cited_values": [],
        "fallback_level": "no_answer",
        "status": "degraded",
        "terminal_reason": terminal_reason,
    }


def _pergunta_pelo_pais(state: ESGQueryState) -> str | None:
    """A pergunta "de que país?", escrita pelo servidor, quando o pedido é sobre o
    país de quem pergunta e ninguém disse qual é (ADR 454).

    Simulado em 2026-12-23: "How is my country doing on climate?" deu uma resposta
    genérica sobre os relatórios CCDR. O sistema não sabe onde a pessoa está, e
    responder por um país qualquer, ou pelo mundo, seria inferir o que não foi
    dito (invariante 4). Uma clarificação com menu não serve — seriam 217 opções."""
    intents = getattr(state.get("rewritten"), "intents", None) or []
    if any(i.in_scope and i.user_country and not i.countries for i in intents):
        return catalog.get("ask_which_country", state.get("locale"))
    # Um país descrito sem nome (ADR 456): o servidor pergunta qual é, e não o
    # modelo a escolher de memória ou por um critério que a pergunta não deu. Só
    # quando o pedido quer um VALOR: sem indicador, vai aos relatórios (ADR 466 —
    # "que medidas se repetem entre países em desenvolvimento?" não tem um país).
    if any(i.in_scope and i.described_country and i.indicator and not i.countries for i in intents):
        return catalog.get("ask_named_country", state.get("locale"))
    return None


def _servable_question(rewritten) -> str:
    """A pergunta como o modelo a vê: só as partes que este sistema serve.

    Esconder os pedidos fora de âmbito do briefing (ADR 133) não bastava —
    a pergunta ia inteira no system prompt, e o modelo lia lá o que o
    briefing lhe tinha escondido. Medido: num pedido misto ("área florestal
    do Brasil, e mostra-me um header sticky em CSS") escreveu o CSS na
    mesma.

    Quando TODAS as intenções são servíveis — o caso comum — devolve a
    pergunta tal e qual, sem tocar na formulação do utilizador. Só quando
    há partes fora é que a pergunta é recomposta a partir das intenções
    dentro de âmbito, que é o que o Contextualizador decompôs precisamente
    para isto."""
    pergunta = rewritten.standalone_question
    intents = getattr(rewritten, "intents", None) or []
    if not intents or all(intent.in_scope for intent in intents):
        return pergunta
    dentro = [intent.text.strip() for intent in intents if intent.in_scope and intent.text.strip()]
    return "; ".join(dentro) if dentro else pergunta


def _intent_briefing(intents: list) -> str:
    """Appended to the system message: what the user actually asked for,
    enumerated, with the out-of-scope parts named.

    A general rule in the prompt ("do not answer from general knowledge")
    was in place and was violated twice in live testing — the model
    answered an O(log N) database question at length, and recited internal
    identifiers when asked for credentials. A rule about questions in
    general is weaker than a statement about THIS question: naming the
    offending request removes the ambiguity about whether it applies.

    Present whenever the decomposition produced anything, including for a
    single in-scope request: the agent relays these indicator phrases to
    the resolution tool instead of extracting its own, so identification
    happens in ONE place (the Contextualizer). Omitting the briefing for
    simple questions would put the duplication straight back in through
    the most common case.

    Empty only when the list is empty, which means the decomposition
    failed (the Contextualizer timed out) — there is nothing to relay, and
    the agent falls back to reading the question itself."""
    if not intents:
        return ""

    # O texto dos pedidos FORA DE ÂMBITO não é mostrado (ADR 133). Dizer ao
    # modelo qual era o pedido e pedir-lhe que não lhe responda é uma regra
    # que ele cumpre quase sempre — medido, escapa ~4% das vezes, e uma
    # dessas apareceu em uso real: escreveu o HTML, o CSS e o JavaScript
    # pedidos e só depois o servidor anexou a explicação por baixo. Não
    # saber o pedido não é uma regra que se possa violar.
    dentro = [i for i in intents if i.in_scope]
    fora = len(intents) - len(dentro)

    if not dentro:
        return (
            "\n\nNothing in this message is something this system can do. Call "
            "submit_final_answer with an EMPTY answer_text — the system writes the "
            "explanation itself. Do not describe, attempt or reformulate the request."
        )

    header = (
        "\n\nThis message contains one request you can serve:"
        if len(dentro) == 1
        else f"\n\nThis message contains {len(dentro)} requests you can serve:"
    )
    lines = [header]
    for i, intent in enumerate(dentro, 1):
        # The indicator/country pairing is spelled out so the agent
        # resolves each request against its OWN indicator phrase, rather
        # than against the whole message.
        pairing = ""
        # A frase INGLESA do indicador, a mesma que a pré-resolução usa (ADR 388).
        # Mostrava-se a original e o texto abaixo manda passá-la "as they are"
        # ao resolvedor: quando era o modelo a chamar, a menção chegava ao
        # catálogo inglês em português ("perda de cobertura arbórea").
        indicador = intent.indicator_en or intent.indicator
        if indicador or intent.countries:
            parts = []
            if indicador:
                parts.append(f"indicator: {indicador!r}")
            if intent.countries:
                parts.append(f"countries: {', '.join(intent.countries)}")
            pairing = f" [{'; '.join(parts)}]"
        lines.append(f"{i}. {intent.text}{pairing} — in scope")
    lines.append(
        "The indicator and country phrases above were already identified from the "
        "question — pass them to the resolution tools as they are, one call per "
        "phrase, rather than extracting your own from the question text."
    )
    if fora:
        # A contagem é dita; o texto não. O que o modelo não sabe não pode
        # responder, e o servidor preenche `out_of_scope` a partir das
        # intenções, que conhece (ADR 133).
        plural = "" if fora == 1 else "s"
        lines.append(
            f"The message also contained {fora} request{plural} this system cannot "
            f"serve. They are NOT shown to you, on purpose, and the system explains "
            f"them itself. Answer only what is listed above and do not mention the rest."
        )
    return "\n".join(lines)


# As ferramentas sem a de explicar. Um primeiro turno não tem passado para
# explicar, e oferecer a ferramenta ali é oferecer uma escolha que não pode
# estar certa. Pré-computado: a lista não muda e filtrá-la por iteração era
# trabalho repetido sem razão.
_FERRAMENTAS_SEM_PASSADO = [
    entrada for entrada in TOOL_SCHEMAS if entrada["function"]["name"] != "explain_previous_answer"
]


def _operacoes_de_turnos_anteriores(state: ESGQueryState) -> int:
    """Quantas operações ficaram de turnos já terminados deste fio.

    `history_call_results` é escrito pelo report.py no fim de cada turno
    (ADR 69) e lido por `_known_facts` do explain_previous_answer. Aqui
    conta-se, não se lê — ver `_briefing_de_continuidade`."""
    return sum(len(turno) for turno in (state.get("history_call_results") or []))


# O `compute` SAI da lista que o modelo vê (ADR 268). A ferramenta funciona e os
# seus testes passam; o que não funciona é entregá-la a este modelo.
#
# Medido, com os artefactos anteriores e posteriores à ADR 264:
#
#   | caso                      | compute | run_analysis        |
#   | simples (D-01,03,04,05)   |  20/20  | 14/16               |
#   | unidade (D-09)            |   0/4   |  3/4                |
#   | superlativo (D-02, D-08)  |   0/8   |  7/8, 1 abstenção   |
#
# O `compute` ganha só nas simples e por margem pequena. Perde o resto porque
# devolve números soltos e deixa a CONCLUSÃO ao modelo, enquanto o código gerado
# obriga a comparação a ser escrita e o `output` É a resposta — o andaime de
# raciocínio que a biblioteca removeu sem ninguém notar.
#
# E o benefício que a ADR 264 reclamou para si não era seu: a verificação da
# CONTA pelo servidor (`_recomputavel_dos_inputs`) lê o campo `inputs` da
# citação (ADR 259) e aplica a biblioteca de operações — nunca toca na
# ferramenta, e funciona igual sobre um resultado do `run_analysis`. O que
# restava era −8% de latência, declarado ruído pela própria ADR 264.
#
# Fica no registo e no dispatch de propósito: a biblioteca é usada pelo
# verificador, o caminho `candidates` continua correcto, e um fio antigo em
# checkpoint pode ter uma chamada pendente.
_FORA_DA_LISTA = frozenset({"compute"})


def _ferramentas_para(state: ESGQueryState) -> list[dict]:
    disponiveis = (
        TOOL_SCHEMAS if _operacoes_de_turnos_anteriores(state) else _FERRAMENTAS_SEM_PASSADO
    )
    disponiveis = [e for e in disponiveis if e["function"]["name"] not in _FORA_DA_LISTA]
    if not sandbox.is_enabled():
        # A condição da H1b (§7.1): sem sandbox, o cálculo é de cabeça. Retirar
        # a ferramenta é melhor do que pedir ao modelo para não a usar — pedir
        # não resolve, recusar resolve, e foi isso que a ADR 196 mediu 0/9 no
        # sentido oposto.
        disponiveis = [e for e in disponiveis if e["function"]["name"] != "run_analysis"]
        if tools_registry.calculadora_llm_ligada():
            disponiveis = [*disponiveis, tools_registry.CALCULATE_SCHEMA]
    if _numeros_em_prosa():
        disponiveis = [
            submit_em_prosa(e) if e["function"]["name"] == "submit_final_answer" else e
            for e in disponiveis
        ]
    return disponiveis


def _briefing_de_continuidade(state: ESGQueryState) -> str:
    """Diz ao agente que este fio TEM passado, sem lhe dizer qual.

    O defeito que isto fecha (ADR 249): a "De onde veio o valor do índice de
    Gini da Etiópia?" o agente chamava resolve + fetch + submit em vez de
    explain_previous_answer, e ia buscar 30.8 onde o turno anterior tinha dado
    35. Não era desobediência ao prompt: a ferramenta pede "uma resposta já
    dada nesta conversa" e o agente começa cego a cada turno (invariante #5),
    logo concluía, corretamente para o que vê, que não havia nenhuma.

    A ausência no contexto dele não é prova de ausência no fio — e essa é a
    única coisa que lhe falta saber. É a contagem que é dita; o texto não,
    exatamente como as intenções fora de âmbito do ADR 133. Nenhum turno
    anterior, nenhum número e nenhuma palavra do utilizador atravessam isto,
    por isso o invariante #5 continua de pé: o histórico continua a chegar só
    ao contextualizador."""
    operacoes = _operacoes_de_turnos_anteriores(state)
    if not operacoes:
        return ""
    plural = "" if operacoes == 1 else "s"
    return (
        f"\n\nThis conversation has earlier turns, and {operacoes} data "
        f"operation{plural} from them is recorded server-side. You cannot see "
        "them, by design — their absence from your context is NOT evidence that "
        "no earlier answer exists. So if this question asks where a value came "
        "from, how it was obtained, or why the question was understood a certain "
        "way, call explain_previous_answer: it reads those operations on the "
        "server. Fetching the value again does not explain it, and may well "
        "return a different year than the one the person was given."
    )


# O id de uma tool_call tem um MÁXIMO de 64 caracteres do lado da API, e um id
# mais longo é um 400 — não um erro de schema, não um 429. Medido: o sufixo com
# o NOME da ferramenta levava um `trace_id` de 36 a 71 caracteres, e os quatro
# casos do smoke saíram `degraded` com o arnês a rotulá-los `provider_rate_limit`
# (ADR 269). Os ids do servidor são concatenações — `{id}-forced-clarify` sobre
# um id já derivado passa dos 64 sem ninguém reparar — por isso o tecto vive
# AQUI, no único sítio que os constrói, e não em cada chamador.
_MAX_TOOL_CALL_ID = 64


def _id_de_chamada(*partes: str) -> str:
    """O id de uma chamada montada pelo servidor, com o tecto da API aplicado.

    Corta pela ESQUERDA: o que distingue duas chamadas é o sufixo que o
    servidor acrescenta, e o `trace_id` continua a dar unicidade pela cauda."""
    bruto = "-".join(parte for parte in partes if parte)
    return bruto if len(bruto) <= _MAX_TOOL_CALL_ID else bruto[-_MAX_TOOL_CALL_ID:]


def _paises_da_pergunta(state: ESGQueryState) -> list[str]:
    """Os códigos ISO3 das frases de país da pergunta, só os CONFIANTES.

    A recuperação forçada corre antes de o agente resolver o que quer que seja,
    pelo que não há `resolved_countries` para ler. Mas o filtro por país não é
    cosmético — medido (ADR 161), uma consulta que nomeia dois países cai na
    vizinhança de um deles e o outro não passa de 0.004 de relevância. Forçar a
    recuperação SEM filtro quando o agente a faria COM filtro misturava duas
    variáveis na H2a: forçar e procurar pior.

    Resolvido aqui, no servidor, por `resolve_country`, que é determinístico e
    não precisa do modelo. Uma frase que não resolve com confiança é omitida em
    vez de adivinhada — a ferramenta já serve a pergunta sem filtro, e um código
    errado devolve MENOS excertos, calado (ver `search_esg_documents`)."""
    frases = [
        frase
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope
        for frase in intent.countries
    ]
    codigos = []
    for frase in dict.fromkeys(frases):
        correspondencias = resolution.resolve_country(frase)
        # The same rule as `resolve_countries_in_question`: the string margin alone
        # rejected "Russia" (Belarus is 0.91) and with it every server-side help (ADR 466).
        if tools_registry._pais_e_confiante(frase, correspondencias):
            codigos.append(correspondencias[0].code)
    return codigos


def _recuperacao_forcada(state: ESGQueryState) -> dict | None:
    """A chamada ao corpus que o agente não escolheu fazer — a condição forçada
    da H2a (§7.1).

    Devolve um `pending_tool_call` para o `search_esg_documents`, montado pelo
    SERVIDOR e não pedido ao modelo. É a mesma disciplina de "forçada, não
    oferecida" que o `_forced_clarification_call` já usa: o modelo não tem turno
    para decidir, e o resultado chega-lhe como qualquer outro resultado de
    ferramenta — pelo `execute_tool`, com a mesma deduplicação, o mesmo
    `retrieved_chunks` e o mesmo grounding a jusante.

    Daí não haver nó novo nem campo novo no estado: a ÚNICA diferença entre as
    duas condições da H2a é quem decidiu a chamada. Um caminho paralelo que
    injectasse excertos por fora mudaria mais do que uma variável.

    E não gasta uma chamada ao modelo: salta o LLM nesta iteração. O custo que a
    H2a mede nas factuais é o da recuperação, e acrescentar-lhe um turno de
    modelo que a condição seletiva não paga media outra coisa.
    """
    if not context_rag.force_retrieval():
        return None
    if report._tool_calls_named(state, "search_esg_documents"):
        # Uma vez por turno. Se o agente a repetir por iniciativa própria, essa
        # chamada é dele e a deduplicação do `execute_tool` trata-a.
        return None
    paises = _paises_da_pergunta(state)
    return {
        "id": _id_de_chamada(state["trace_id"], "forced-retrieval"),
        "name": "search_esg_documents",
        "arguments": {
            "query": _servable_question(state["rewritten"]),
            **({"countries": paises} if paises else {}),
        },
    }


# Operações que o Contextualizador marca e que a biblioteca do servidor NÃO faz:
# a conta é do sandbox, mas quem decide chamá-lo é o servidor (ADR 445).
_OPERACOES_DO_SANDBOX = frozenset({"correlation"})


def _analise_pedida(state: ESGQueryState) -> dict | None:
    """O `run_analysis` de um pedido que declara uma conta do sandbox (ADR 445).

    Medido: "correlação entre a área florestal e a terra agrícola… e o que faz o
    Brasil contra a desflorestação" — com os dados já buscados pelo servidor, o
    modelo pesquisou primeiro e escreveu a resposta sem a correlação. A conta
    continua a ser gerada e corrida no sandbox; o que muda é quem a chama, como
    no `_calculo_determinista`. Só quando TODOS os indicadores do pedido já foram
    buscados, e uma vez por turno."""
    if report._tool_calls_named(state, "run_analysis"):
        return None
    intents = list(getattr(state.get("rewritten"), "intents", None) or [])
    pedidos = [
        (indice, intent)
        for indice, intent in enumerate(intents, start=1)
        if intent.in_scope and intent.operation in _OPERACOES_DO_SANDBOX and intent.text_en
    ]
    if len(pedidos) != 1:
        return None
    indice, intent = pedidos[0]
    codigos = {
        (m.get("candidates") or [{}])[0].get("code")
        for m in _mencoes_do_turno(state, "resolve_indicators_in_question") or []
        if m.get("request") == indice and m.get("confident") and m.get("candidates")
    }
    if len(codigos) < 2:
        return None
    buscados: dict[str, str] = {}
    for chamada in report._tool_calls_named(state, "fetch_indicator_data"):
        try:
            codigo = json.loads(chamada["function"].get("arguments") or "{}").get("indicator_code")
        except (TypeError, ValueError):
            continue
        resultado = (state.get("tool_call_results") or {}).get(chamada["id"])
        if codigo and isinstance(resultado, dict) and not resultado.get("error"):
            buscados.setdefault(codigo, chamada["id"])
    if not codigos <= set(buscados):
        return None
    return {
        "id": _id_de_chamada(state["trace_id"], "pre-analise"),
        "name": "run_analysis",
        "arguments": {
            "question": intent.text_en,
            "source_tool_call_id": buscados[sorted(codigos)[0]],
        },
    }


def _o_modelo_ja_agiu(state: ESGQueryState) -> bool:
    """Há neste turno uma chamada que o modelo escolheu (não montada pelo servidor)."""
    return any(
        "-pre-" not in str(tool_call.get("id")) and "forced" not in str(tool_call.get("id"))
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in message.get("tool_calls") or []
    )


def _pesquisa_do_pedido_interpretativo(state: ESGQueryState) -> dict | None:
    """A pesquisa do pedido que vai aos documentos, numa mensagem mista (ADR 445).

    "correlação em cinco países, e o que faz o Brasil contra a desflorestação":
    o modelo gastava duas idas — resolver o Brasil outra vez e chamar a pesquisa
    — para uma chamada que o servidor sabe montar: o pedido sem indicador é o
    interpretativo (o mesmo critério do reranker, ADR 444), o país já foi
    resolvido, e a pergunta é o `text_en` dele. Uma vez por turno, e só com
    vários pedidos: num pedido único o modelo decide, como sempre."""
    if report._tool_calls_named(state, "search_esg_documents"):
        return None
    if not (_o_modelo_ja_agiu(state) or report._tool_calls_named(state, "run_analysis")):
        # Depois de o modelo agir, não antes: com tudo montado de uma vez, a
        # primeira ida dele recebeu os dados E os excertos e escreveu a resposta
        # sem calcular a correlação pedida ("não calculei uma correlação").
        return None
    intents = [i for i in (getattr(state.get("rewritten"), "intents", None) or []) if i.in_scope]
    if len(intents) < 2 or not any(i.indicator for i in intents):
        return None
    alvo = [i for i in intents if not i.indicator and not i.asks_about and i.text_en]
    if len(alvo) != 1 or not alvo[0].countries:
        return None
    mencoes = _mencoes_do_turno(state, "resolve_countries_in_question") or []
    por_frase = {
        " ".join(str(m.get("phrase") or "").lower().split()): m["candidates"][0]["code"]
        for m in mencoes
        if m.get("confident") and m.get("candidates")
    }
    paises = []
    for frase in alvo[0].countries:
        codigo = por_frase.get(" ".join(frase.lower().split()))
        if codigo is None:
            return None
        paises.append(codigo)
    return {
        "id": _id_de_chamada(state["trace_id"], "pre-s-rag"),
        "name": "search_esg_documents",
        "arguments": {"query": alvo[0].text_en, "countries": list(dict.fromkeys(paises))},
    }


def _levantamento_do_tema_escolhido(state: ESGQueryState) -> dict | None:
    """O levantamento de um país no tema que a pessoa acabou de escolher (ADR 442).

    O modelo pediu o levantamento sem tema, o servidor perguntou qual, e a
    escolha é o último resultado. Saber o país e o tema é tudo o que a chamada
    precisa: o servidor fá-la, e o modelo só volta para escrever a resposta."""
    mensagens = state.get("messages") or []
    if not mensagens or mensagens[-1].get("role") != "tool":
        return None
    try:
        ultimo = json.loads(mensagens[-1].get("content") or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(ultimo, dict) or not (ultimo.get("survey_country") and ultimo.get("theme")):
        return None
    return {
        "id": _id_de_chamada(state["trace_id"], "pre-s"),
        "name": _SURVEY_TOOL_NAME,
        "arguments": {"country_code": ultimo["survey_country"], "theme": ultimo["theme"]},
    }


def _preresolucao_ligada() -> bool:
    """A resolução de menções corre no SERVIDOR antes do agente arrancar.

    Ligada por omissão: é a configuração que serve pedidos. O interruptor
    existe para a medição poder correr os dois lados — o ganho é em IDAS ao
    modelo, e um número sem o seu par não se reporta (ADR 254)."""
    return os.environ.get("PRERESOLVE_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


def _lingua_declarada(state: ESGQueryState) -> str | None:
    lingua = getattr(state.get("rewritten"), "language", None) or state.get("locale")
    return lingua.strip().lower() if lingua else None


def _ha_mencao_em_ingles(state: ESGQueryState) -> bool:
    """Todas as menções de indicador trazem a sua tradução.

    Com o `indicator_en` preenchido a língua da PERGUNTA deixa de importar: a
    frase que chega ao catálogo está em inglês, que é a única razão por que o
    portão existia. `all` e não `any`: antecipar uma lista em que uma das
    frases ficou na língua original resolvia-a mal e calado."""
    indicadores = [
        intent
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope and intent.indicator
    ]
    return bool(indicadores) and all(intent.indicator_en for intent in indicadores)


def _frases_a_resolver(state: ESGQueryState, tool_name: str) -> list[str]:
    """As menções que o Contextualizador já escreveu, pela ordem em que apareceram.

    Só as intenções EM ÂMBITO: resolver a menção de um pedido que o `report`
    vai recusar gasta uma chamada ao catálogo para nada."""
    intents = [
        intent
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope
    ]
    if tool_name == "resolve_countries_in_question":
        frases = [frase for intent in intents for frase in intent.countries]
    else:
        # O `indicator_en` PRIMEIRO: o catálogo está em inglês e a pontuação
        # semântica do mesmo acerto cai fora dele (ADR 257). O original só
        # entra quando a tradução não vem — uma versão antiga do prompt do
        # Contextualizador, ou uma frase que ele não soube traduzir e por isso
        # copiou. Nesses casos o portão da língua, abaixo, decide.
        frases = [
            intent.indicator_en or intent.indicator
            for intent in intents
            if (intent.indicator_en or intent.indicator)
            and not _so_palavras_genericas(intent.indicator_en)
        ]
    return list(dict.fromkeys(frase.strip() for frase in frases if frase and frase.strip()))


# Palavras que nomeiam "os dados" em geral e nenhum indicador (ADR 360). Em
# inglês porque é o `indicator_en` que se lê, e esse é inglês por contrato.
_GENERICAS = frozenset(
    [
        "world",
        "bank",
        "esg",
        "wb",
        "indicator",
        "indicators",
        "data",
        "dataset",
        "datasets",
        "number",
        "numbers",
        "figure",
        "figures",
        "statistic",
        "statistics",
        "value",
        "values",
        "metric",
        "metrics",
        "the",
        "of",
        "your",
        "you",
        "these",
        "those",
        "all",
        "its",
        "their",
    ]
)


def _so_palavras_genericas(frase_en: str | None) -> bool:
    """A frase não nomeia indicador nenhum: "World Bank ESG indicators".

    Medido no M-06 ("como garantes que os números que me dás estão certos?"):
    desde o prompt 2.15.0 o Contextualizador escreve às vezes essa frase como
    indicador, o servidor resolvia-a, o catálogo devolvia "Economic and Social
    Rights Performance Score", e uma pergunta sobre o SISTEMA virava uma
    explicação de um indicador ao acaso — ou um ciclo até ao orçamento."""
    if not frase_en:
        return False
    palavras = re.findall(r"[a-z]+", frase_en.lower())
    return bool(palavras) and all(p in _GENERICAS for p in palavras)


# O fetch que o servidor pode montar sozinho (ADR 325). `shadow` só REGISTA o que
# teria pedido, para se comparar com o que o modelo pede; `on` executa; `off`
# não faz nada.
PREFETCH_MODE = os.environ.get("PREFETCH_MODE", "on").strip().lower()


def _mencoes_do_turno(state: ESGQueryState, ferramenta: str) -> list[dict] | None:
    """As menções de UMA resolução deste turno, de quem a tiver chamado — o
    servidor (ADR 269) ou o modelo, quando a pergunta não é em inglês."""
    chamadas = report._tool_calls_named(state, ferramenta)
    if not chamadas:
        return None
    resultados = state.get("tool_call_results") or {}
    mencoes: list[dict] = []
    for chamada in chamadas:
        resultado = resultados.get(chamada["id"])
        if not isinstance(resultado, dict) or resultado.get("error"):
            return None
        mencoes += [m for m in resultado.get("mentions") or [] if isinstance(m, dict)]
    return mencoes


def _sem_antecipar(state: ESGQueryState, motivo: str) -> None:
    """Regista PORQUÊ o servidor deixou o fetch ao modelo (ADR 327): sem isto,
    um caso que devia antecipar e não antecipa não se distingue de um que não
    devia."""
    logger.info("prefetch_skipped", extra={"trace_id": state["trace_id"], "motivo": motivo})
    return None


def _escolhas_do_utilizador(state: ESGQueryState) -> set[str]:
    """Os códigos que o utilizador escolheu nas clarificações deste turno."""
    escolhas: set[str] = set()
    for mensagem in state.get("messages") or []:
        if mensagem.get("role") != "tool":
            continue
        try:
            conteudo = json.loads(mensagem.get("content") or "{}")
        except (TypeError, ValueError):
            continue
        escolha = conteudo.get("chosen_value") if isinstance(conteudo, dict) else None
        if isinstance(escolha, str) and escolha != NONE_OF_THESE_VALUE:
            escolhas.add(escolha)
    return escolhas


_FERRAMENTAS_DE_FETCH = (
    "fetch_indicator_data",
    "fetch_indicator_across_countries",
    "fetch_denominator",
)


def _pedidos_com_o_mesmo_indicador(state: ESGQueryState, pedido: object) -> set:
    """O pedido e os outros cuja frase de indicador é a mesma (em inglês)."""
    if pedido is None:
        return set()
    intents = list(getattr(state.get("rewritten"), "intents", None) or [])

    def frase(intent) -> str:
        return " ".join(((intent.indicator_en or intent.indicator) or "").lower().split())

    if not isinstance(pedido, int) or not 1 <= pedido <= len(intents):
        return {pedido}
    alvo = frase(intents[pedido - 1])
    if not alvo:
        return {pedido}
    return {
        indice
        for indice, intent in enumerate(intents, start=1)
        if intent.in_scope and frase(intent) == alvo
    } | {pedido}


def _fetch_antecipado(state: ESGQueryState) -> dict | None:
    """O primeiro `fetch_indicator_data`, montado pelo servidor quando já sabe
    tudo o que ele leva (ADR 325).

    Medido nos 25 derivados: TODOS abrem com um fetch, e a pergunta mediana é
    `fetch → submit` — duas idas, ~2,9 s cada. A primeira não decide nada: o
    indicador e os países já foram resolvidos, os anos vêm da janela que o
    Contextualizador declarou. É o mesmo caso da pré-resolução (ADR 269), um
    passo adiante.

    Só quando TUDO se verifica — e qualquer falha devolve o turno ao modelo,
    como hoje:
    - um pedido em âmbito nomeia um indicador e não pergunta QUAL indicador;
    - esse indicador resolveu com confiança;
    - nomeia países, todos resolvidos com confiança — uma região não é
      confiante (`is_region`), e uma frase que não resolve também não;
    - ainda não houve nenhum fetch neste turno.

    Uma chamada por indicador, com todos os países; os anos são os da janela
    quando ela os nomeia, a série inteira quando não."""
    if not _preresolucao_ligada() or PREFETCH_MODE not in ("shadow", "on"):
        return None
    feitos = [
        chamada
        for nome in (
            "fetch_indicator_data",
            "fetch_indicator_across_countries",
            "fetch_denominator",
        )
        for chamada in report._tool_calls_named(state, nome)
    ]
    if any("pre-f" not in str(c.get("id")) for c in feitos):
        # O modelo já foi buscar por conta própria: o caminho é dele.
        return None
    ja_buscados = set()
    for chamada in feitos:
        try:
            ja_buscados.add(
                json.loads(chamada["function"].get("arguments") or "{}").get("indicator_code")
            )
        except (TypeError, ValueError):
            continue
    pedidos = [
        intent
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope and intent.indicator and not intent.asks_which_indicator
    ]
    if not pedidos:
        return _sem_antecipar(state, "nenhum pedido nomeia um indicador")
    indicadores = _mencoes_do_turno(state, "resolve_indicators_in_question")
    paises = _mencoes_do_turno(state, "resolve_countries_in_question")
    if not indicadores or not paises:
        # Ainda não: as resoluções vêm nas iterações seguintes. Não é uma
        # decisão, e registá-la enchia o log a cada iteração.
        return None
    if not all(m.get("confident") and m.get("candidates") for m in paises):
        return _sem_antecipar(state, "um país não resolveu com confiança, ou é uma região")
    # Um indicador ambíguo que o utilizador ESCOLHEU numa clarificação está
    # resolvido (ADR 327): medido no D-02 e no N-07, "tree cover loss" passava
    # por clarificação e a regra, por exigir `confident`, devolvia o fetch ao
    # modelo com o código já conhecido.
    escolhas = _escolhas_do_utilizador(state)
    # (código, pedido) por menção de indicador, pela ordem da pergunta.
    codigos: list[tuple[str, object]] = []
    for mencao in indicadores:
        candidatos = [c.get("code") for c in mencao.get("candidates") or []]
        if mencao.get("confident") and candidatos:
            codigos.append((candidatos[0], mencao.get("request")))
            continue
        escolhidos = [c for c in candidatos if c in escolhas]
        if len(escolhidos) != 1:
            return _sem_antecipar(state, "um indicador não está resolvido nem escolhido")
        codigos.append((escolhidos[0], mencao.get("request")))
    # Vários indicadores (ADR 327): um fetch por indicador, um por iteração, como
    # as resoluções. Medido no D-12 ("emissões E área florestal do Brasil"), a
    # regra desistia com dois e as duas buscas ficavam para o modelo.
    pendentes = [(c, r) for c, r in dict.fromkeys(codigos) if c not in ja_buscados]
    if not pendentes:
        return None
    codigo, pedido = pendentes[0]
    # Os países do MESMO pedido, quando a resolução os marca; senão, todos. E dos
    # pedidos que nomeiam o MESMO indicador (ADR 444): a frase repetida resolve-se
    # uma vez, ligada ao primeiro pedido, e "Kenya's… and Ghana's…" buscava só o
    # Quénia — o Gana ficava para uma ida ao modelo a meio das contas.
    mesmos = _pedidos_com_o_mesmo_indicador(state, pedido)
    do_pedido = [m for m in paises if pedido is not None and m.get("request") in mesmos]
    argumentos: dict = {
        "indicator_code": codigo,
        "country_codes": list(
            dict.fromkeys(m["candidates"][0]["code"] for m in (do_pedido or paises))
        ),
    }
    janela = _janela_da_pergunta(state)
    if janela and janela.get("de") and not janela.get("ultimos"):
        if janela.get("ate") == janela["de"]:
            # Um ano só pede-se como o modelo o pede — `year` —, e não como um
            # intervalo de um ano: medido em sombra, L-01 e L-05.
            argumentos["year"] = int(janela["de"])
        else:
            argumentos["year_range_start"] = int(janela["de"])
            if janela.get("ate"):
                argumentos["year_range_end"] = int(janela["ate"])
    sufixo = "pre-f" if not feitos else f"pre-f{len(feitos)}"
    return {
        "id": _id_de_chamada(state["trace_id"], sufixo),
        "name": "fetch_indicator_data",
        "arguments": argumentos,
    }


# LangSmith (ADR 416): the graph's nodes are traced by name, so a turn showed
# `agent_step` and `execute_tool` over and over and never WHICH tool ran. Each
# tool call becomes a child run named after the tool, with its arguments in
# and its result out (never the whole state). With tracing off both helpers
# are a plain call.
async def _executar_com_nome(
    nome: str, tool_fn: ToolFn, arguments: dict, state: ESGQueryState
) -> ToolResult:
    @traceable(
        name=nome,
        run_type="tool",
        process_inputs=lambda _entrada: {"arguments": arguments},
        process_outputs=lambda saida: {"output": getattr(saida, "content", saida)},
    )
    async def _corre(arguments: dict, state: ESGQueryState) -> ToolResult:
        return await tool_fn(arguments, state)

    return await _corre(arguments, state)


def _marca_no_trace(nome: str, entrada: dict, saida: dict) -> None:
    """A step that ran no tool and no model (a server-built call, a repeat
    served from the earlier result), named so the trace says what happened."""
    try:
        traceable(name=nome, run_type="tool")(lambda arguments: saida)(entrada)
    except Exception:  # noqa: BLE001 - tracing must never cost a turn
        logger.debug("trace_marker_failed", exc_info=True)


# Os motivos de fora-de-âmbito que têm alguma coisa PERTO no catálogo: o
# discovery guia para ela. Os outros (um poema, chaves da Azure) ficam com a
# recusa fixa do report.
_FORA_MAS_PERTO = frozenset({"city_or_region", "former_state", "fictional_place", "company"})


def _discovery_fora_de_ambito(state: ESGQueryState) -> dict | None:
    """A chamada ao discovery quando TUDO está fora de âmbito e perto (ADR 456)."""
    intents = getattr(state.get("rewritten"), "intents", None) or []
    if not intents or any(i.in_scope for i in intents):
        return None
    perto = [i for i in intents if getattr(i, "out_of_scope_reason", None) in _FORA_MAS_PERTO]
    if not perto:
        return None
    intent = perto[0]
    return {
        "id": _id_de_chamada(state["trace_id"], "disc"),
        "name": "answer_general_question",
        "arguments": {
            "question": getattr(intent, "text_en", None) or intent.text,
            "topic": getattr(intent, "indicator_en", None)
            or getattr(intent, "indicator", None)
            or getattr(intent, "text_en", None)
            or intent.text,
            "not_covered": intent.out_of_scope_reason,
            "nearest_country": getattr(intent, "nearest_country", None),
        },
    }


def _so_conceitos(state: ESGQueryState) -> bool:
    """Porta 2 (ADR 456): todos os pedidos em âmbito perguntam por um conceito.

    O servidor não monta resolução nem busca: o orquestrador escolhe entre o
    discovery e o explain_indicator, com o contexto e as ferramentas todas."""
    em_ambito = [i for i in (getattr(state.get("rewritten"), "intents", None) or []) if i.in_scope]
    return bool(em_ambito) and all(
        getattr(i, "concept_question", False) and not _sobre_um_indicador(i) for i in em_ambito
    )


def _sobre_um_indicador(intent: object) -> bool:
    """Um conceito que é um indicador do catálogo (ADR 460): nomeia o indicador e
    pergunta pelos seus atributos. O servidor resolve-o e lê o catálogo; o
    conceito sem indicador ("o que é o Scope 3?") continua com o modelo."""
    return bool(getattr(intent, "indicator", None) and getattr(intent, "asks_about", None))


# As ferramentas cujo texto É a resposta do turno: escrevem-no com o seu próprio
# prompt, e o orquestrador só o recopiava (ADR 456).
_RESPONDEM_SOZINHAS = frozenset({"answer_system_question", "answer_general_question"})


def _conversa_respondida_pela_ferramenta(state: ESGQueryState) -> str | None:
    """A resposta da `answer_system_question`, quando é a resposta inteira do turno.

    A ferramenta escreve o texto com o seu próprio prompt (identidade, catálogo);
    devolvê-lo ao orquestrador só servia para ele o copiar para o
    `submit_final_answer` — uma ida ao modelo (~4 s), e a cópia partia o
    apóstrofo de "I'm" (H01, ADR 456). Só quando a conversa foi a ÚNICA coisa
    feita e nenhum pedido em âmbito nomeia um indicador: num turno misto o
    modelo continua livre de ir aos dados."""
    chamadas = [
        tool_call
        for message in state["messages"]
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
    ]
    if not chamadas or any(c["function"]["name"] not in _RESPONDEM_SOZINHAS for c in chamadas):
        return None
    intents = getattr(state.get("rewritten"), "intents", None) or []
    if any(
        i.in_scope and getattr(i, "indicator", None) and not getattr(i, "concept_question", False)
        for i in intents
    ):
        return None
    so_conversa = all(c["function"]["name"] == "answer_system_question" for c in chamadas)
    if so_conversa and intents and not any(i.in_scope for i in intents):
        # Tudo fora de âmbito: o servidor escreve a recusa (ADR 133), não a conversa.
        # O discovery é a excepção: foi o servidor que o chamou para estes pedidos.
        return None
    resultado = _ultima_resposta_sozinha(state)
    if isinstance(resultado.get("answer"), str):
        return resultado["answer"].strip() or None
    return None


def _ultima_resposta_sozinha(state: ESGQueryState) -> dict:
    """O resultado da última chamada deste turno, se for um dict; senão vazio."""
    chamadas = [
        tool_call
        for message in state["messages"]
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
    ]
    if not chamadas:
        return {}
    resultado = (state.get("tool_call_results") or {}).get(chamadas[-1]["id"])
    return resultado if isinstance(resultado, dict) else {}


def _conversa_ja_respondida(
    state: ESGQueryState, tool_call: ToolCallRequest
) -> ToolCallRequest | None:
    """A repetição do `answer_system_question` vira a submissão da resposta que
    ele já deu neste turno (ADR 411).

    Medido no golden (T-09 "Obrigado!", T-10 "E em português, por favor?"): o
    modelo repetiu a chamada 20 e 25 vezes, a receber "STOP" e depois
    `call_blocked_for_this_turn`, até ao `cost_budget_exceeded`, e a pessoa
    ficou sem resposta a um obrigado. Só a REPETIÇÃO é trocada: a primeira
    chamada segue, e num turno misto o modelo continua livre de ir aos dados."""
    if tool_call.name != "answer_system_question":
        return None
    for anterior in report._tool_calls_named(state, "answer_system_question"):
        resultado = state["tool_call_results"].get(anterior["id"])
        if isinstance(resultado, dict) and resultado.get("answer"):
            logger.info("system_answer_repeat_submitted", extra={"trace_id": state["trace_id"]})
            return ToolCallRequest(
                id=tool_call.id,
                name="submit_final_answer",
                arguments={
                    "answer_text": resultado["answer"],
                    "cited_values": [],
                    "answer_selects": None,
                    "selection_criterion": None,
                    "unsupported_parts": None,
                    "cited_collections": None,
                    "out_of_scope": None,
                    "suggested_follow_ups": None,
                    "unservable_requests": None,
                },
            )
    return None


def _explicacoes_encadeadas(state: ESGQueryState) -> dict | None:
    """O `explain_indicator` dos OUTROS indicadores buscados, depois de o modelo
    pedir o primeiro (ADR 338).

    Medido no D-10 (seis indicadores WGI, "explica o significado de cada um"):
    o servidor já fazia os seis fetches, e o modelo pedia as explicações uma a
    uma, uma ida cada — seis idas, 37 s, 123k tokens. Ou pedia uma e escrevia as
    outras cinco de memória.

    Decidir SE a pergunta quer explicações continua a ser do modelo: nada corre
    antes de ele pedir uma. Quando pede, os outros indicadores que o turno buscou
    seguem, montados aqui, um por iteração e sem LLM — o mesmo caminho dos
    fetches antecipados. O custo de errar é texto do catálogo a mais no contexto,
    nunca uma ida."""
    if not _preresolucao_ligada() or PREFETCH_MODE != "on":
        return None
    explicacoes = report._tool_calls_named(state, "explain_indicator")
    if not explicacoes:
        return None

    def codigo_de(chamada: dict) -> str | None:
        try:
            return json.loads(chamada["function"].get("arguments") or "{}").get("indicator_code")
        except (TypeError, ValueError, KeyError):
            return None

    explicados = {codigo_de(c) for c in explicacoes}
    buscados = [
        codigo_de(c)
        for nome in ("fetch_indicator_data", "fetch_indicator_across_countries")
        for c in report._tool_calls_named(state, nome)
    ]
    pendentes = [c for c in dict.fromkeys(buscados) if c and c not in explicados]
    if not pendentes:
        return None
    return {
        "id": _id_de_chamada(state["trace_id"], f"pre-e{len(explicacoes)}"),
        "name": "explain_indicator",
        "arguments": {"indicator_code": pendentes[0]},
    }


def _explicacao_pedida(state: ESGQueryState) -> dict | None:
    """O `explain_indicator` de um pedido sobre o próprio indicador (ADR 460).

    O Contextualizador marcou o `asks_about` e o servidor resolveu o indicador: a
    chamada não tem nada por decidir, e o modelo gastava uma ida só para a pedir.
    Espera pela resolução (sem menções, ainda não) e serve um indicador por
    iteração, sem LLM. Sem `asks_about`, nada muda: o modelo chama-a se precisar.
    Depois de o modelo agir, o caminho é dele, como no fetch antecipado."""
    if not _preresolucao_ligada() or PREFETCH_MODE != "on":
        return None
    if _o_modelo_ja_agiu(state):
        return None
    intents = list(getattr(state.get("rewritten"), "intents", None) or [])
    pedidos = {
        indice
        for indice, intent in enumerate(intents, start=1)
        if intent.in_scope and intent.indicator and getattr(intent, "asks_about", None)
    }
    if not pedidos:
        return None
    mencoes = _mencoes_do_turno(state, "resolve_indicators_in_question")
    if not mencoes:
        return None
    escolhas = _escolhas_do_utilizador(state)
    so_um_pedido = sum(1 for i in intents if i.in_scope) == 1
    codigos: list[str] = []
    for mencao in mencoes:
        pedido = mencao.get("request")
        if not (pedido in pedidos or (pedido is None and so_um_pedido)):
            continue
        candidatos = [c.get("code") for c in mencao.get("candidates") or []]
        if mencao.get("confident") and candidatos:
            codigos.append(candidatos[0])
            continue
        # Escolhido numa clarificação: está resolvido (ADR 327). Ambíguo e por
        # escolher: a clarificação vem primeiro, e a explicação depois dela.
        escolhidos = [c for c in candidatos if c in escolhas]
        if len(escolhidos) == 1:
            codigos.append(escolhidos[0])

    def codigo_de(chamada: dict) -> str | None:
        try:
            return json.loads(chamada["function"].get("arguments") or "{}").get("indicator_code")
        except (TypeError, ValueError, KeyError):
            return None

    explicacoes = report._tool_calls_named(state, "explain_indicator")
    explicados = {codigo_de(c) for c in explicacoes}
    pendentes = [c for c in dict.fromkeys(codigos) if c and c not in explicados]
    if not pendentes:
        return None
    return {
        "id": _id_de_chamada(state["trace_id"], f"pre-x{len(explicacoes)}"),
        "name": "explain_indicator",
        "arguments": {"indicator_code": pendentes[0]},
    }


def _comparar_com_o_antecipado(
    state: ESGQueryState, antecipado: dict | None, tool_call: ToolCallRequest
) -> None:
    """Modo sombra (ADR 325): o que o servidor TERIA pedido ao lado do que o
    modelo pediu, para se ver antes de activar se os dois coincidem.

    Regista também quando o servidor NÃO teria pedido e o modelo foi buscar —
    são os casos em que a regra deixa uma ida por poupar."""
    if tool_call.name != "fetch_indicator_data" or any(
        report._tool_calls_named(state, nome)
        for nome in ("fetch_indicator_data", "fetch_denominator")
    ):
        return
    modelo = tool_call.arguments or {}
    servidor = (antecipado or {}).get("arguments") or {}
    logger.info(
        "prefetch_shadow_compare",
        extra={
            "trace_id": state["trace_id"],
            "servidor_pediria": bool(antecipado),
            "mesmo_indicador": servidor.get("indicator_code") == modelo.get("indicator_code"),
            "mesmos_paises": set(servidor.get("country_codes") or [])
            == set(modelo.get("country_codes") or []),
            "servidor": servidor,
            "modelo": {
                k: modelo.get(k)
                for k in (
                    "indicator_code",
                    "country_codes",
                    "year_range_start",
                    "year_range_end",
                    "year",
                    "region_code",
                )
                if modelo.get(k) is not None
            },
        },
    )


def _resolucao_antecipada(state: ESGQueryState) -> dict | None:
    """As duas chamadas de resolução que o agente faz SEMPRE, montadas pelo
    servidor — e portanto sem ida ao modelo.

    Medido no artefacto dos 36 ensaios: `resolve_indicators_in_question` e
    `resolve_countries_in_question` abrem 9 de 9 casos derivados, nesta ordem,
    e os argumentos que o modelo escreve são as frases que o Contextualizador
    já lhe pôs no `intents` — ele relê a pergunta para copiar o que o estado já
    tem. Duas idas ao LLM por pergunta, pela informação zero.

    Mesma disciplina de "forçada, não oferecida" do `_recuperacao_forcada` e do
    `_forced_clarification_call`: o resultado chega pelo `execute_tool`, com a
    mesma deduplicação, a mesma porta anti-alucinação do
    `resolved_indicator_codes` e a MESMA clarificação forçada quando uma menção
    não resolve com confiança. Nada a jusante sabe quem decidiu a chamada — e
    por isso não há nó novo nem campo novo no estado.

    Uma de cada vez, e não as duas juntas: o `pending_tool_call` é singular e o
    `execute_tool` corre uma ferramenta por iteração. São duas iterações do
    grafo sem nenhuma chamada ao modelo, que é onde está o custo (85% da
    latência do turno).

    O indicador só é antecipado em perguntas em INGLÊS. O Contextualizador
    traduz os PAÍSES por contrato e deixa a frase do indicador na língua
    original, e a pontuação semântica do mesmo acerto cai de 0.660 para 0.336
    fora do inglês (ADR 257) — o modelo, esse, traduz a menção antes de chamar,
    e é a ele que a frase não-inglesa fica. Sem língua declarada não se
    antecipa: o lado seguro é o comportamento de hoje."""
    if not _preresolucao_ligada():
        return None
    for tool_name, sufixo in (
        ("resolve_indicators_in_question", "pre-i"),
        ("resolve_countries_in_question", "pre-c"),
    ):
        if report._tool_calls_named(state, tool_name):
            # Uma vez por turno. Depois de uma clarificação resumida, as duas já
            # estão no histórico e isto devolve None.
            continue
        if (
            tool_name == "resolve_indicators_in_question"
            and not _ha_mencao_em_ingles(state)
            and _lingua_declarada(state) != "en"
        ):
            continue
        frases = _frases_a_resolver(state, tool_name)
        if not frases:
            continue
        return {
            "id": _id_de_chamada(state["trace_id"], sufixo),
            "name": tool_name,
            "arguments": {"mentions": frases},
        }
    return None


def _janela_da_pergunta(state: ESGQueryState) -> dict | None:
    """A janela declarada pelo Contextualizador (ADR 280), ou None.

    `None` quando nenhuma intenção a declara, ou quando duas declaram janelas
    diferentes — nesse caso nenhuma governa a conta e escolher uma era o
    servidor a adivinhar, a mesma regra do critério e da operação."""
    janelas = {
        (intent.year_from, intent.year_to, intent.last_n_years)
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope and (intent.year_from or intent.year_to or intent.last_n_years)
    }
    if not janelas:
        return _janela_da_base(state)
    if len(janelas) != 1:
        return None
    de, ate, ultimos = janelas.pop()
    return {"de": de, "ate": ate, "ultimos": ultimos}


# Operações que só existem AO LONGO DO TEMPO: um índice tem um ano base, uma
# taxa composta tem um período. `percent_change` e `difference` ficam de fora —
# servem também para comparar dois países no mesmo ano, e aí um ano nomeado não
# é o início de janela nenhuma.
_OPERACOES_SO_NO_TEMPO = frozenset({"index_to_base", "cagr"})


def _janela_da_base(state: ESGQueryState) -> dict | None:
    """A janela quando o Contextualizador não declarou nenhuma, mas a operação a
    exige (ADR 301).

    Medido no D-08 ("normalise ... to their 2000 level"): o Contextualizador
    deixou o `year_from` vazio em 3 de 6 corridas, nos dois níveis de esforço — o
    "2000 level" é uma BASE e ele umas vezes lê-o como início e outras não. Sem
    janela o servidor não decidia o fim, o modelo escolhia 2022, e a resposta
    saía com dois anos de atraso.

    Com uma operação que só existe no tempo e UM ano nomeado na pergunta, esse
    ano só pode ser o início, e o fim é aberto. Dois ou mais anos nomeados não
    dizem qual é qual, e a decisão volta a não ser do servidor."""
    if _operacao_da_pergunta(state) not in _OPERACOES_SO_NO_TEMPO:
        return None
    anos = {m.group(0) for m in _ANO_NA_PERGUNTA.finditer(_pergunta_do_turno(state))}
    if len(anos) != 1:
        return None
    return {"de": anos.pop(), "ate": None, "ultimos": None}


def _ano_corrente() -> int:
    """O ano de hoje. Numa função própria para os testes o poderem fixar: uma
    janela relativa ancorada no calendário muda de resposta todos os anos, e um
    teste que dependa do relógio real falha sozinho em Janeiro."""
    return datetime.now(tz=UTC).year


def _janela_crua(state: ESGQueryState, disponiveis: list[str]) -> list[str]:
    """Todos os anos COM DADOS que caem dentro da janela declarada, sem limite
    de aridade.

    Separada da versão limitada porque a decisão do EIXO precisa de saber
    quantos anos a janela abrange, e não quantos uma operação aceita: sondar a
    janela com uma operação de um input só (o `identity`) devolvia sempre um
    ano, e isso mandava tudo para o eixo dos países."""
    janela = _janela_da_pergunta(state)
    if janela is None or not disponiveis:
        return []
    anos = sorted(disponiveis)
    if janela["ultimos"]:
        # Ancorada em HOJE e não nos dados (ADR 288). `anos[-10:]` dava "os dez
        # últimos COM DADOS", e isso não é "a última década": num indicador que
        # acaba em 2022 dava 2013-2022 e chamava-lhe a última década, em 2026.
        #
        # A década são os dez últimos anos COMPLETOS — 2016 a 2025 em 2026 — e o
        # que a série não tiver é uma lacuna de cobertura, que o `coverage_ratio`
        # e as notas do `report` já reportam. Encolher a janela em silêncio
        # respondia a uma pergunta diferente e não dizia que o tinha feito.
        este_ano = _ano_corrente()
        n = int(janela["ultimos"])
        primeiro, ultimo = str(este_ano - n), str(este_ano - 1)
        return [ano for ano in anos if primeiro <= ano <= ultimo]
    de = janela["de"] or anos[0]
    # O fim aberto vai ao último ano com dados, nunca além de hoje.
    ate = janela["ate"] or min(anos[-1], str(_ano_corrente()))
    return [ano for ano in anos if de <= ano <= ate]


def _anos_da_janela(state: ESGQueryState, disponiveis: list[str], operacao) -> list[str]:
    """Os anos concretos que uma janela declarada dá, contra os dados que há.

    É aqui que "desde 2010" e "na última década" se tornam anos: o fim aberto é
    o último ano COM DADOS, e uma janela relativa conta para trás a partir dele.
    Nenhuma das duas se pode saber antes de buscar.

    E a aridade da operação decide quantos pontos saem da janela: uma operação
    de DOIS inputs leva os dois EXTREMOS da janela (`difference`,
    `percent_change`, `cagr`), e uma de N leva todos os anos dentro dela
    (`mean`). Isso está declarado na biblioteca — `maximo == 2` contra
    `maximo is None` — e não é um juízo a fazer aqui."""
    dentro = _janela_crua(state, disponiveis)
    if not dentro:
        return []
    if len(dentro) < operacao.minimo:
        return []
    if operacao.maximo is not None:
        # Os EXTREMOS: "de quanto cresceu desde 2010" quer 2010 e o último, não
        # os catorze anos pelo meio.
        if operacao.maximo < 2 or len(dentro) < 2:
            return dentro[-operacao.maximo :]
        return [dentro[0], dentro[-1]]
    return dentro


def _ano_partilhado(state: ESGQueryState, paises: list[str]) -> str | None:
    """O último ano em que TODOS os países pedidos têm dados, como o fetch o
    reporta (`shared_year`, ADR 206).

    Lê-se do resultado e não se calcula aqui: é o mesmo número que o modelo vê,
    e divergir dele punha o servidor a comparar um ano e a resposta outro."""
    for resultado in (state.get("tool_call_results") or {}).values():
        if not isinstance(resultado, dict) or resultado.get("error"):
            continue
        ano = resultado.get("shared_year")
        if not ano:
            continue
        presentes = {
            str(b.get("country_code"))
            for b in resultado.get("bundles") or []
            if isinstance(b, dict)
        }
        if all(pais in presentes for pais in paises):
            return str(ano)
    return None


def _criterio_de_mudanca(state: ESGQueryState) -> bool:
    """A pergunta pede quem MUDOU mais, e não quem está mais alto.

    Serve para fechar uma lacuna medida no D-08 (ADR 295): com dados de um ano
    só, o eixo dos países fazia o servidor comparar a Etiópia em 2000 com o
    Vietname em 2000 e chamar-lhe "qual melhorou mais". Um único ano não tem
    mudança para medir, e a comparação não significa nada.

    `largest_increase`/`largest_decrease` exigem pelo menos dois anos por
    candidato; `highest`/`lowest` são sobre o NÍVEL e um ano basta-lhes."""
    criterio = _criterio_declarado(state)
    return criterio in ("largest_increase", "largest_decrease")


def _anos_comuns(series: list[tuple[str, str, str, dict]], paises: list[str]) -> list[str]:
    """Os anos com dados em TODOS os países pedidos, para o mesmo indicador.

    Serve para resolver a janela quando a comparação é entre países: ali o ano
    tem de ser um só e o MESMO para todos, senão comparam-se anos diferentes e
    chama-se-lhes a mesma coisa."""
    por_indicador: dict[str, dict[str, set[str]]] = {}
    for _, indicador, pais, valores in series:
        anos = {ano for ano, valor in valores.items() if valor is not None}
        if anos:
            por_indicador.setdefault(indicador, {})[pais] = anos
    for por_pais in por_indicador.values():
        if all(pais in por_pais for pais in paises):
            return sorted(set.intersection(*(por_pais[pais] for pais in paises)))
    return []


def _eixo_da_comparacao(paises: list[str], anos: list[str]) -> str | None:
    """Sobre o que a conta varia: os ANOS ou os PAÍSES.

    São duas dimensões, e a conta é uma matriz pequena:

    |                   | um ano            | vários anos            |
    |-------------------|-------------------|------------------------|
    | um país           | nada a calcular   | variação no tempo      |
    | vários países     | diferença entre   | uma conta POR país     |
    |                   | países (ADR 259)  |                        |

    Com vários anos o eixo é o TEMPO — uma conta por país, cada uma sobre os
    seus anos (D-01, D-11). Com um ano só e vários países o eixo são os PAÍSES:
    uma conta, com um input por país (D-06, "quantos pontos separam a África do
    Sul da Polónia"). Um país e um ano não é uma conta, é um valor.

    `None` quando nenhum dos dois varia."""
    if len(anos) >= 2:
        return "anos"
    if len(anos) == 1 and len(paises) >= 2:
        return "paises"
    return None


def _series_buscadas(state: ESGQueryState, paises: list[str]) -> list[tuple[str, str, str, dict]]:
    """(id_da_chamada, indicador, país, valores) de cada série buscada que
    pertence a um país da pergunta.

    Enumera-se do que foi BUSCADO e não do que foi perguntado: os indicadores
    que o modelo foi buscar são os que a pergunta pediu, já resolvidos em
    códigos, e os países são os que o Contextualizador leu — um país que a
    pergunta nunca nomeou (os que a pertença a uma região traz) não entra."""
    # A série de um país é a UNIÃO do que foi buscado para ele, e não a primeira
    # busca que apareceu (ADR 293).
    #
    # Medido no D-08: o modelo buscou a série inteira e DEPOIS uma busca só de
    # 2000. A versão anterior deduplicava por (indicador, país) guardando a
    # primeira — se a de 2000 chegasse primeiro, a série completa era
    # descartada, `_anos_comuns` dava um ano só, e com dois países o eixo virava
    # "países": o servidor comparou a Etiópia em 2000 com o Vietname em 2000 e
    # produziu 21.627, outra vez.
    #
    # O `source_tool_call_id` guardado é o da busca que trouxe cada ANO, porque
    # é essa a morada que o `resolve_across` tem de encontrar.
    por_serie: dict[tuple[str, str], dict[str, tuple[str, float]]] = {}
    for call_id, resultado in (state.get("tool_call_results") or {}).items():
        if not isinstance(resultado, dict) or resultado.get("error"):
            continue
        for bundle in resultado.get("bundles") or []:
            if not isinstance(bundle, dict):
                continue
            pais = str(bundle.get("country_code") or "")
            indicador = str(bundle.get("indicator_code") or "")
            valores = bundle.get("values")
            if pais not in paises or not indicador or not isinstance(valores, dict):
                continue
            destino = por_serie.setdefault((indicador, pais), {})
            for ano, valor in valores.items():
                if valor is not None and str(ano) not in destino:
                    destino[str(ano)] = (str(call_id), float(valor))
    series: list[tuple[str, str, str, dict]] = []
    for (indicador, pais), por_ano in por_serie.items():
        if not por_ano:
            continue
        # Uma só morada por série: a do ano mais recente serve, porque o
        # `resolve_across` procura pela morada SEMÂNTICA em todos os resultados
        # do turno (ADR 103) e o id é só uma pista.
        call_id = por_ano[max(por_ano)][0]
        series.append((call_id, indicador, pais, {a: v for a, (_, v) in por_ano.items()}))
    return series


def _com_o_fim_aberto_actualizado(state: ESGQueryState) -> list[dict]:
    """As citações com os anos RECONSTRUÍDOS da janela, quando a pergunta deixa
    o fim aberto (ADR 296).

    O defeito, medido ao vivo no D-08: a pergunta é "normalise to their 2000
    level and say which improved more" — sem ano de fim — os dados vão a 2024, e
    o modelo responde com 2022. O `expected_answer` do caso é só o vencedor
    ("ETH"), e a Etiópia ganha nos dois anos, pelo que o ANO nunca era
    confrontado (ADR 289).

    A primeira versão REMENDAVA: trocava o ano de fim que o modelo declarara
    pelo último com dados. Medido em cinco corridas, isso resolveu **1 de 5** —
    porque a guarda exigia que TODOS os inputs trouxessem ano, e o modelo emite
    inputs sem ano com frequência (uma corrida citou `2000, 2024, None`). Com um
    input sem ano a citação era saltada inteira, e o 2022 ficava.

    Esta versão RECONSTRÓI: os anos passam a ser os que a janela dá contra os
    dados daquela série, com a aridade da operação a decidir quantos (ADR 280).
    Deixa de depender do que o modelo declarou — é a mesma escolha que fechou o
    critério (ADR 273) e a operação (ADR 276): o servidor não pede o que pode
    determinar.

    Só com o fim ABERTO: se a pergunta diz "entre 2010 e 2022", o 2022 é dela e
    esta função devolve as citações como estão. E só para uma citação de UM país
    e UM indicador — uma que cruze países não tem um "fim da série" só dela.

    Mudar as moradas basta: nenhum cálculo existente lhes corresponde, pelo que
    a conta certa é feita logo a seguir (ADR 284) e o marcador resolve-se para
    ela. O modelo nunca escreve números."""
    citadas = list(state.get("cited_values") or [])
    janela = _janela_da_pergunta(state)
    if janela is None or janela["ate"] or janela["ultimos"]:
        return citadas
    nome = _operacao_da_pergunta(state)
    if nome is None or nome not in operations.OPERACOES:
        # Sem operação não se sabe quantos pontos a janela deve dar, e
        # reconstruir às cegas trocava uma conta por outra.
        return citadas
    operacao = operations.OPERACOES[nome]
    resultados = state.get("tool_call_results") or {}
    novas: list[dict] = []
    for cited in citadas:
        entradas = [e for e in (cited.get("inputs") or []) if isinstance(e, dict)]
        paises = {str(e["country_code"]) for e in entradas if e.get("country_code")}
        indicadores = {str(e["indicator_code"]) for e in entradas if e.get("indicator_code")}
        if cited.get("kind") != "computed" or len(paises) != 1 or len(indicadores) != 1:
            novas.append(cited)
            continue
        pais, indicador = paises.pop(), indicadores.pop()
        com_dados = _anos_com_dados(resultados, pais, indicador)
        alvo = _anos_da_janela(state, com_dados, operacao)
        actuais = sorted({str(e.get("year")) for e in entradas if e.get("year")})
        if not alvo or alvo == actuais:
            novas.append(cited)
            continue
        morada = next(
            (e.get("source_tool_call_id") for e in entradas if e.get("source_tool_call_id")),
            None,
        )
        logger.info(
            "citation_years_rebuilt_from_window",
            extra={
                "trace_id": state["trace_id"],
                "pais": pais,
                "de": actuais,
                "para": alvo,
            },
        )
        novas.append(
            {
                **cited,
                "inputs": [
                    {
                        "source_tool_call_id": morada,
                        "country_code": pais,
                        "indicator_code": indicador,
                        "year": ano,
                    }
                    for ano in alvo
                ],
            }
        )
    return novas


def _anos_com_dados(resultados: dict, pais: str, indicador: str) -> list[str]:
    """Os anos COM VALOR daquele país e indicador, nos dados buscados."""
    anos: set[str] = set()
    for resultado in resultados.values():
        if not isinstance(resultado, dict) or resultado.get("error"):
            continue
        for bundle in resultado.get("bundles") or []:
            if not isinstance(bundle, dict):
                continue
            if (
                str(bundle.get("country_code")) != pais
                or str(bundle.get("indicator_code")) != indicador
            ):
                continue
            valores = bundle.get("values")
            if isinstance(valores, dict):
                anos |= {str(a) for a, v in valores.items() if v is not None}
    return sorted(anos)


def _contas_que_faltam(state: ESGQueryState) -> dict[str, dict]:
    """As contas que as citações declaram e que NINGUÉM fez — feitas aqui, já
    (ADR 284).

    Medido no D-08: o modelo fez UMA conta — o índice da Etiópia — e citou-a
    duas vezes, com o Vietname na segunda etiqueta. Nunca calculou o Vietname.
    Desde que o cálculo se casa pelas MORADAS e não pelo número, a segunda
    citação fica sem morada e o marcador sairia por preencher.

    Mas o servidor tem tudo para a fazer: a citação declara os seus `inputs`
    (ADR 259), os valores estão no resultado da busca, e a operação sabe-se de
    duas vias — a que a pergunta pede (ADR 276) e a que o cálculo IRMÃO usou,
    que é a mais forte porque é a já aplicada às outras citações da MESMA
    resposta.

    Feito AQUI, no momento do submit, e não como uma chamada forçada: as
    citações só existem depois do `submit_final_answer`, e nesse ponto o grafo
    vai para a verificação. Uma recusa que voltasse ao modelo gastava uma ida
    para lhe dizer o que o servidor já sabe. É o mesmo ponto e a mesma
    disciplina do `_veredicto_do_servidor`.

    O marcador não precisa de ser reescrito: o modelo nunca escreve números, e
    com a conta no estado a citação resolve-se para ela e a prosa sai certa.

    Devolve {id: resultado} com a forma de um cálculo — `output`, `code` e
    `inputs_used` — para o `_matching_analysis` o encontrar pelas moradas."""
    from src.agents import value_refs

    resultados = state.get("tool_call_results") or {}
    irmas = {
        str(r.get("operation"))
        for r in resultados.values()
        if isinstance(r, dict) and not r.get("error") and r.get("operation")
    }
    nomes = [
        n for n in (irmas | ({_operacao_da_pergunta(state)} - {None})) if n in operations.OPERACOES
    ]
    # Com UMA operação no turno, é a de todas as citações que não digam outra.
    # Com duas ou mais, nenhuma governa — e cada citação diz a sua pelos DADOS
    # (ADR 309). Medido no N-12 (ADR 314): índice e variação no turno (ADR
    # 303), e os PONTOS PERCENTUAIS que o modelo também citou saíam "—" porque
    # esta função desistia de tudo com duas operações.
    nome_comum = nomes[0] if len(nomes) == 1 else None
    novas: dict[str, dict] = {}
    for cited in state.get("cited_values") or []:
        if cited.get("kind") != "computed":
            continue
        entradas = [e for e in (cited.get("inputs") or []) if isinstance(e, dict)]
        if not entradas:
            continue
        casado = value_refs._matching_analysis({**resultados, **novas}, cited)
        if (
            casado is not None
            and value_refs._moradas(
                (resultados.get(casado[0]) or novas.get(casado[0]) or {}).get("inputs_used")
            )
            and not _pede_outra_conta(cited, casado[1], entradas, resultados)
        ):
            # Já existe um cálculo que declara ESTAS moradas: é o dele.
            continue
        if casado is not None:
            # Casou pelo VALOR, não pela morada — é um resultado do sandbox, que
            # não declara os inputs que leu. Aí o servidor refaz a conta de
            # qualquer modo, e o casamento por moradas (que corre primeiro)
            # passa a preferir a dele (ADR 290).
            #
            # Isto é o invariante #1 aplicado a uma CONTA: "divergência →
            # corrigir a partir da fonte, nunca 'arranjos' do LLM". A fonte de
            # um valor calculado é a recomputação a partir dos inputs
            # declarados, e medido no D-05 ela difere por um factor 100 — a
            # fórmula do `cagr` na biblioteca traz o `×100` e o código gerado
            # calculava a fracção, que a prosa depois rotulava "%".
            logger.info(
                "submit_server_recompute_over_sandbox",
                extra={"trace_id": state["trace_id"], "sandbox": casado[0]},
            )
        valores: list[float] = []
        anos: list[int | None] = []
        for entrada in entradas:
            _, valor = value_refs.resolve_across(resultados, {**entrada, "field": "value"})
            if valor is None:
                # Um input que não resolve: o marcador fica por preencher, que é
                # a lacuna visível, em vez de uma conta sobre um buraco.
                valores = []
                break
            valores.append(float(valor))
            ano = entrada.get("year")
            anos.append(int(ano) if str(ano).isdigit() else None)
        if not valores:
            continue
        # O que os DADOS dizem primeiro: o declarado reproduzido por uma
        # operação é a quantidade que a frase quer (ADR 314). Só depois a
        # operação comum do turno, e por fim um cálculo já feito (ADR 311).
        nome = (
            _operacao_que_reproduz(cited.get("value"), valores, anos)
            or nome_comum
            or _operacao_de_um_resultado_do_turno(resultados, valores, anos)
        )
        if nome is None:
            continue
        try:
            resultado, com_valores = operations.calcular(nome, valores, anos)
        except operations.OperacaoInvalida:
            continue
        unidade = tools_registry.unidade_do_calculo(resultados, nome, entradas)
        novas[_id_de_chamada(state["trace_id"], f"pre-falta-{len(novas)}")] = {
            "output": resultado,
            **({"unit": unidade} if unidade else {}),
            "code": f"# {nome}: {operations.OPERACOES[nome].formula}\nresult = {com_valores}",
            "operation": nome,
            "formula": operations.OPERACOES[nome].formula,
            "formula_with_values": com_valores,
            "method_description": operations.OPERACOES[nome].descricao,
            "inputs_used": [
                {**entrada, "value": valor}
                for entrada, valor in zip(entradas, valores, strict=True)
            ],
        }
    return novas


def _pede_outra_conta(
    cited: dict, casado_valor: float, entradas: list[dict], resultados: dict
) -> bool:
    """A citação casa por morada com uma conta, mas declara OUTRA quantidade
    sobre os mesmos pontos (ADR 312).

    Medido no D-02: "fell by {v1} percent (a change of {v2} hectares)". O
    servidor fez a percentagem para o v1 (ADR 309); o v2 encontrou-a nas mesmas
    moradas e ficou com ela — as duas saíram −11.275. O v2 declarava −7910, que
    a `change` dos mesmos pontos dá.

    Só quando o declarado é REPRODUZÍVEL por uma operação e difere da conta
    casada. Um declarado que nenhuma operação dá é um número errado do modelo, e
    aí a conta casada é a correcção (ADR 311)."""
    declarado = cited.get("value")
    if not isinstance(declarado, int | float) or math.isclose(
        casado_valor, float(declarado), rel_tol=1e-2, abs_tol=1e-9
    ):
        return False
    valores, anos = [], []
    for entrada in entradas:
        _, valor = value_refs.resolve_across(resultados, {**entrada, "field": "value"})
        if valor is None:
            return False
        valores.append(float(valor))
        anos.append(int(entrada["year"]) if str(entrada.get("year")).isdigit() else None)
    return _operacao_que_reproduz(declarado, valores, anos) is not None


def _operacao_que_reproduz(
    declarado: object, valores: list[float], anos: list[int | None]
) -> str | None:
    """A ÚNICA operação da biblioteca que, sobre estes inputs, dá o valor que a
    citação declara (ADR 309).

    Medido no N-04 ("qual teve o maior aumento da proporção de mulheres no
    parlamento"): o `run_analysis` devolveu só o vencedor, a Itália, e o modelo
    declarou Portugal (8.696) e Espanha (7.714) com as moradas certas — números
    que não estão em resultado nenhum, e que saíam "—" na resposta. As contas que
    faltam (ADR 284) não corriam porque precisam de saber a operação, e aqui não
    há nenhuma: o `run_analysis` não a diz, e o Contextualizador deixa-a vazia de
    propósito, porque "maior aumento de uma proporção" pode ser em pontos ou em
    percentagem (2.14.0).

    O valor declarado só ESCOLHE a operação, como o `_matching_analysis` escolhe
    o resultado (ADR 178): o número que sai é calculado aqui a partir da fonte.
    Nenhuma, ou mais do que uma, e não se escolhe."""
    if not isinstance(declarado, int | float):
        return None
    reproduzem = []
    for nome in operations.OPERACOES:
        try:
            obtido, _ = operations.calcular(nome, valores, anos)
        except (operations.OperacaoInvalida, ZeroDivisionError, ValueError):
            continue
        # 1e-4 e não o 1e-6 do verificador: aqui o declarado só ESCOLHE, e um
        # modelo que arredonda a quatro casas (8.6956) tem de escolher igual.
        if math.isclose(obtido, float(declarado), rel_tol=1e-4, abs_tol=1e-9):
            reproduzem.append(nome)
    reproduzem = operations.sem_a_distancia_repetida(reproduzem)
    return reproduzem[0] if len(reproduzem) == 1 else None


def _operacao_de_um_resultado_do_turno(
    resultados: dict, valores: list[float], anos: list[int | None]
) -> str | None:
    """A operação que, sobre estes pontos, reproduz um cálculo JÁ FEITO no turno
    (ADR 311).

    Para quando o valor declarado não escolhe nada porque está errado. Medido no
    D-02: o modelo declarou −79010 para a África do Sul, que tem −7910; nenhuma
    operação dá −79010 e a citação saía "—". Mas o `run_analysis` do turno
    produziu −7910, e é exactamente a `change` dos pontos que a citação aponta.
    Com essa conta feita, o verificador corrige −79010 para −7910 a partir da
    FONTE — o invariante #1, "divergência → corrigir da fonte"."""
    saidas = [
        valor
        for resultado in resultados.values()
        if isinstance(resultado, dict) and "output" in resultado and not resultado.get("error")
        for valor in value_refs._numeros_em(resultado.get("output"))
    ]
    reproduzem = set()
    for nome in operations.OPERACOES:
        try:
            obtido, _ = operations.calcular(nome, valores, anos)
        except (operations.OperacaoInvalida, ZeroDivisionError, ValueError):
            continue
        if any(math.isclose(obtido, s, rel_tol=1e-9, abs_tol=1e-6) for s in saidas):
            reproduzem.add(nome)
    reproduzem = operations.sem_a_distancia_repetida(reproduzem)
    return reproduzem.pop() if len(reproduzem) == 1 else None


def _calculos_da_pergunta(state: ESGQueryState, operacao) -> list[dict]:
    """Todas as contas que a pergunta implica, com os seus inputs.

    Uma mensagem pode pedir várias: o D-11 quer a variação de DOIS países e o
    D-12 a de DOIS indicadores para o mesmo país. Cada uma é uma chamada, e o
    `agent_step` força a próxima que falta — como as duas resoluções do ADR 269,
    uma por iteração.

    O EIXO decide a forma (ver `_eixo_da_comparacao`): sobre os anos dá uma
    conta por (indicador, país); sobre os países dá uma conta por indicador, com
    um input por país. Um resultado de divisor não chega aqui porque a sua
    operação — uma escala "por milhão" — não existe na biblioteca, logo o
    `_operacao_da_pergunta` devolve None e este caminho nem arranca (D-09)."""
    paises = _paises_da_pergunta(state)
    series = _series_buscadas(state, paises)

    # A JANELA é a única fonte dos anos (ADR 285). Até aqui havia um atalho meu:
    # uma expressão regular lia os anos do TEXTO da pergunta, e isso é adivinhar
    # — exactamente o que o resto deste caminho evita. Medido no D-08: a
    # pergunta diz "normalise to their 2000 level", a regex leu UM ano, e `1 ano
    # + 2 países` deu o eixo dos PAÍSES — o servidor comparou o valor da Etiópia
    # em 2000 com o do Vietname em 2000 (30.3/140.1*100 = 21.6) e produziu um
    # número que não responde a nada. O modelo citou-o, e foi ele que apareceu
    # como "o índice dos dois países".
    #
    # O 2000 ali é a BASE, não o ano da comparação. Quem sabe a diferença é quem
    # lê a pergunta: o Contextualizador declara `year_from=2000, year_to=None`, e
    # a janela resolve-se contra os dados — 2000 até ao último ano com dados.
    # Um ano SÓ com vários países é o eixo dos países, venha ele de uma janela
    # fechada num ano ("en 2020") ou do ano partilhado do fetch. A regra é a
    # mesma e por isso vive num sítio só: o que decide o eixo é quantos anos a
    # janela dá, não como ela foi escrita.
    comuns = _anos_comuns(series, paises)
    de_janela = _janela_crua(state, comuns)
    if len(paises) >= 2 and len(de_janela) == 1 and not _criterio_de_mudanca(state):
        eixo, anos = "paises", de_janela
    elif _janela_da_pergunta(state) is not None and series:
        eixo, anos = "anos", []
    elif (
        len(paises) >= 2
        and not _criterio_de_mudanca(state)
        and (partilhado := _ano_partilhado(state, paises))
    ):
        # Sem janela e com vários países: o ano é o PARTILHADO, que o próprio
        # fetch calcula — o último em que TODOS têm dados (ADR 206). É um facto
        # sobre os dados buscados, não um juízo, e é o que o D-06 pede.
        eixo, anos = "paises", [partilhado]
    else:
        return []

    if eixo == "anos":
        calculos = []
        for call_id, indicador, pais, valores in series:
            com_dados = sorted(ano for ano, valor in valores.items() if valor is not None)
            desta = _anos_da_janela(state, com_dados, operacao)
            if not desta or any(valores.get(ano) is None for ano in desta):
                # Um ano pedido sem valor: a conta não se faz com um buraco, e
                # trocar o ano era o servidor a mudar a pergunta.
                continue
            calculos.append(
                {
                    "chave": _chave_do_calculo(
                        [{"indicator_code": indicador, "country_code": pais}]
                    ),
                    "inputs": [
                        {
                            "source_tool_call_id": call_id,
                            "country_code": pais,
                            "indicator_code": indicador,
                            "year": ano,
                        }
                        for ano in desta
                    ],
                }
            )
        return calculos

    # Eixo dos PAÍSES: uma conta por indicador, com um input por país — e a
    # ORDEM é a dos países na pergunta, porque ela decide o sinal ("quantos
    # pontos separam A de B" é A menos B).
    ano = anos[0]
    por_indicador: dict[str, dict[str, tuple[str, dict]]] = {}
    for call_id, indicador, pais, valores in series:
        por_indicador.setdefault(indicador, {})[pais] = (call_id, valores)
    calculos = []
    for indicador, por_pais in por_indicador.items():
        if any(pais not in por_pais or por_pais[pais][1].get(ano) is None for pais in paises):
            # Um país da pergunta sem valor naquele ano: comparar os que
            # sobraram respondia a uma pergunta diferente.
            continue
        calculos.append(
            {
                "chave": _chave_do_calculo(
                    [{"indicator_code": indicador, "country_code": pais} for pais in paises]
                ),
                "inputs": [
                    {
                        "source_tool_call_id": por_pais[pais][0],
                        "country_code": pais,
                        "indicator_code": indicador,
                        "year": ano,
                    }
                    for pais in paises
                ],
            }
        )
    return calculos


def _chave_do_calculo(entradas: list[dict]) -> tuple[str, str]:
    """(indicadores, países) de um conjunto de inputs, como identidade da conta.

    A MESMA função dos dois lados — o que o servidor vai pedir e o que já está
    no histórico — porque duas formas de construir a chave divergem no caso que
    importa: com o eixo nos países, uma conta tem vários países, e uma chave por
    país fazia o servidor repeti-la uma vez por cada um."""
    indicadores = sorted(
        {str(e.get("indicator_code") or "") for e in entradas if isinstance(e, dict)}
    )
    paises = sorted({str(e.get("country_code") or "") for e in entradas if isinstance(e, dict)})
    return "+".join(indicadores), "+".join(paises)


def _computes_ja_pedidos(state: ESGQueryState, operacao: str | None = None) -> set[tuple[str, str]]:
    """As contas que já têm uma chamada no histórico — para a iteração seguinte
    forçar a próxima e não repetir. Com `operacao`, só as dessa operação: a
    variação que acompanha um índice (ADR 303) tem os MESMOS inputs que ele."""
    feitos: set[tuple[str, str]] = set()
    for chamada in report._tool_calls_named(state, "compute"):
        try:
            argumentos = json.loads(chamada["function"].get("arguments") or "{}")
        except (TypeError, ValueError):
            continue
        if operacao is not None and argumentos.get("operation") != operacao:
            continue
        entradas = [e for e in (argumentos.get("inputs") or []) if isinstance(e, dict)]
        if entradas:
            feitos.add(_chave_do_calculo(entradas))
    return feitos


def _operacao_da_escolha(state: ESGQueryState) -> str | None:
    """A operação de um "qual destes teve a maior queda/aumento" que não declara
    COMO se mede, quando as duas leituras dão o MESMO vencedor (ADR 326).

    Medido nas corridas de 2026-11-19: o D-02 ("Which of Angola, Ethiopia and
    South Africa had the largest drop…") e o N-04 vão ao `run_analysis` — uma
    ida e ~3 s de código gerado — porque o Contextualizador deixa a operação
    vazia de propósito: "a maior queda" pode ser em unidades ou em percentagem
    (2.14.0). Sem operação, o caminho determinista nem arranca.

    Mas o servidor tem os dados e pode fazer as DUAS contas. Quando a diferença
    em unidades e a variação percentual elegem o mesmo país, a ambiguidade não
    muda a resposta, e a conta é do servidor. Quando discordam, a pergunta é
    mesmo ambígua e fica tudo como estava. O ADR 277 tentou isto sem esta
    condição, com um âmbito de 1 caso em 11, e foi revertido.

    Devolve `difference` — no tempo, o servidor escreve-a como `change` (ADR
    305), e o sinal de "maior" vem com ela."""
    criterio = _criterio_declarado(state)
    if criterio not in ("largest_increase", "largest_decrease"):
        return None
    paises = _paises_da_pergunta(state)
    janela = _janela_da_pergunta(state)
    if len(paises) < 2 or not janela or not janela.get("de") or not janela.get("ate"):
        return None
    de, ate = str(janela["de"]), str(janela["ate"])
    series = _series_buscadas(state, paises)
    if len({indicador for _, indicador, _, _ in series}) != 1:
        return None
    candidatos: dict[str, tuple[list[float], list[int | None]]] = {}
    for _, _, pais, valores in series:
        if valores.get(de) is None or valores.get(ate) is None:
            return None
        candidatos[pais] = ([float(valores[de]), float(valores[ate])], [int(de), int(ate)])
    if set(candidatos) != set(paises):
        return None
    vencedores = set()
    for nome in ("change", "percent_change"):
        try:
            selecao = operations.selecionar(nome, candidatos, criterio)
        except (operations.OperacaoInvalida, ZeroDivisionError):
            return None
        if len(selecao.vencedores) != 1:
            return None
        vencedores.add(selecao.vencedores[0])
    if len(vencedores) != 1:
        logger.info(
            "which_one_readings_disagree",
            extra={"trace_id": state["trace_id"], "criterio": criterio},
        )
        return None
    return "difference"


def _calculo_determinista(state: ESGQueryState) -> dict | None:
    """A conta de uma pergunta derivada, montada pelo SERVIDOR a partir dos
    dados já buscados — sem gerar código nenhum (ADR 279).

    Medido nos 11 casos derivados: o `run_analysis` é 57,5% da latência do
    turno (306 s de 532 s) porque gera o código com uma chamada ao LLM (ADR
    111). E a biblioteca de operações reproduz a conta de 6 desses 11 — não 1,
    como o âmbito estreito da ADR 277 supôs: a maioria das perguntas derivadas
    é UM país, dois anos, uma operação.

    Por que isto é seguro agora e não era quando o `compute` foi removido (ADR
    268): ali o modelo ESCOLHIA a ferramenta e ficava com a conclusão. Aqui o
    servidor monta a chamada — o `compute` continua fora da lista oferecida — e
    a operação vem da pergunta (ADR 276), não da preferência dele.

    Esta primeira versão é deliberadamente ESTREITA: um país, um indicador, uma
    conta, e os anos nomeados na pergunta. O erro da ADR 277 foi construir o
    caso largo e só descobrir numa corrida real que a canalização não aguentava.
    Tudo o que não cabe aqui segue pelo `run_analysis` como antes."""
    if not _preresolucao_ligada():
        return None
    if not sandbox.is_enabled():
        # A condição da H1b (ADR 260) é cálculo EXECUTADO contra cálculo de
        # cabeça, e esta conta é executada. Sem esta guarda, a condição só
        # retirava o `run_analysis`: o servidor calculava na mesma e o modelo
        # copiava o resultado — medido no smoke do HD-01 (ADR 383).
        return None
    if report._tool_calls_named(state, "run_analysis"):
        # Se ele já escreveu o código, o resultado é dele: refazer a conta aqui
        # duplicava-a e dava duas moradas para o mesmo número.
        return None
    nome = (
        _operacao_da_pergunta(state)
        or _operacao_da_escolha(state)
        or _distancia_entre_dois_paises(state)
    )
    if nome is None and (por_pais := _operacao_por_pais(state)):
        return _calculo_por_pedido(state, por_pais)
    if nome is None or nome in operations.INTERNAS:
        # Sem operação declarada o servidor não adivinha a unidade: "quanto
        # variou" em hectares e em percentagem são respostas diferentes.
        return None
    operacao = operations.OPERACOES[nome]
    feitos = _computes_ja_pedidos(state)
    for calculo in _calculos_da_pergunta(state, operacao):
        if calculo["chave"] in feitos:
            continue
        # A aridade é POR CONTA e não pelo número de anos da pergunta: com o
        # eixo nos países, os inputs são um por país e os anos são um só.
        entradas = calculo["inputs"]
        if len(entradas) < operacao.minimo or (
            operacao.maximo is not None and len(entradas) > operacao.maximo
        ):
            continue
        conta, entradas = _operacao_no_eixo(nome, entradas)
        return {
            "id": _id_de_chamada(state["trace_id"], f"pre-calc-{len(feitos)}"),
            "name": "compute",
            "arguments": {"operation": conta, "inputs": entradas},
        }
    return _variacao_que_acompanha(state, nome, operacao)


def _operacao_por_pais(state: ESGQueryState) -> dict[str, str] | None:
    """A operação de cada país, quando cada pedido declara a SUA (ADR 443).

    "% change in Kenya's… and the difference in Ghana's…" declara duas operações,
    e o `_operacao_da_pergunta` devolve None porque não sabe qual governa. Aqui não
    há o que governar: cada operação é de um pedido, e cada pedido tem o seu país.
    Medido ao vivo: sem isto o modelo fez as duas no sandbox e deu a variação
    percentual do Gana em vez da diferença, `verified`.

    None quando não se pode atribuir sem adivinhar: um pedido com operação sem
    país resolvido, ou um país em dois pedidos com operações diferentes."""
    intents = [
        (indice, intent)
        for indice, intent in enumerate(
            getattr(state.get("rewritten"), "intents", None) or [], start=1
        )
        if intent.in_scope
    ]
    com_operacao = {
        indice: intent.operation
        for indice, intent in intents
        if intent.operation in operations.OPERACOES and intent.operation not in operations.INTERNAS
    }
    if len(set(com_operacao.values())) < 2:
        return None
    mencoes = _mencoes_do_turno(state, "resolve_countries_in_question") or []
    por_pais: dict[str, str] = {}
    for indice, operacao in com_operacao.items():
        paises = {
            (m.get("candidates") or [{}])[0].get("code")
            for m in mencoes
            if m.get("request") == indice and m.get("confident") and m.get("candidates")
        }
        if not paises:
            return None
        for pais in paises:
            if por_pais.get(pais, operacao) != operacao:
                return None
            por_pais[pais] = operacao
    return por_pais


def _calculo_por_pedido(state: ESGQueryState, por_pais: dict[str, str]) -> dict | None:
    """A próxima conta que falta, com a operação do pedido do seu país (ADR 443)."""
    feitos = _computes_ja_pedidos(state)
    for nome in dict.fromkeys(por_pais.values()):
        operacao = operations.OPERACOES[nome]
        for calculo in _calculos_da_pergunta(state, operacao):
            if calculo["chave"] in feitos:
                continue
            entradas = calculo["inputs"]
            if {e.get("country_code") for e in entradas} - {
                p for p, op in por_pais.items() if op == nome
            }:
                continue
            if len(entradas) < operacao.minimo or (
                operacao.maximo is not None and len(entradas) > operacao.maximo
            ):
                continue
            conta, entradas = _operacao_no_eixo(nome, entradas)
            return {
                "id": _id_de_chamada(state["trace_id"], f"pre-calc-{len(feitos)}"),
                "name": "compute",
                "arguments": {"operation": conta, "inputs": entradas},
            }
    return None


def _distancia_entre_dois_paises(state: ESGQueryState) -> str | None:
    """`gap` para dois países num só ano, quando a pergunta não declara conta (ADR 423).

    Medido ao vivo: "Compara o acesso a eletricidade de Angola e Moçambique em
    2022" não declara operação, e o modelo escreveu a diferença de cabeça (15.30
    pontos percentuais), que a régua da prosa marcou sem fonte. A conta custa zero
    idas ao modelo; ele decide se a escreve. `gap` e não `difference`: sem sinal,
    não há "−15.3" para virar o sentido da frase."""
    intents = [i for i in (getattr(state.get("rewritten"), "intents", None) or []) if i.in_scope]
    if len(intents) != 1:
        return None
    intent = intents[0]
    anos = {a for a in (intent.year_from, intent.year_to) if a}
    if _divisor_pedido(state) is not None:
        # Por habitante: a distância entre dois TOTAIS não é o que se pergunta.
        return None
    if (
        intent.operation
        or intent.selection_criterion
        or intent.last_n_years
        or len(intent.countries or []) != 2
        or len(anos) != 1
    ):
        return None
    return "gap"


def _operacao_no_eixo(nome: str, entradas: list[dict]) -> tuple[str, list[dict]]:
    """A `difference` de uma conta AO LONGO DO TEMPO é fim menos início (ADR 305).

    A `difference` é "primeiro menos segundo", e entre países isso é o certo: os
    inputs vêm na ordem da pergunta ("o Chile do que a Bolívia"). No tempo, o
    servidor passa os anos por ordem, e o primeiro é o mais ANTIGO — medido no
    N-13, "quantos pontos aumentou de 18.1 (2005) para 31.3 (2020)" saiu −13.2.

    Um país e dois anos distintos é uma conta no tempo; aí a operação passa a
    `change`, com os inputs por ordem cronológica. Tudo o resto fica como veio."""
    if nome != "difference":
        return nome, entradas
    paises = {e.get("country_code") for e in entradas}
    anos = [str(e.get("year") or "") for e in entradas]
    if len(paises) != 1 or len(set(anos)) != 2 or not all(a.isdigit() for a in anos):
        return nome, entradas
    return "change", sorted(entradas, key=lambda e: str(e.get("year")))


# Operações cujo resultado é um NÍVEL e não o tamanho da mudança (ADR 303).
_NIVEL_SEM_VARIACAO = frozenset({"index_to_base"})


def _variacao_que_acompanha(state: ESGQueryState, nome: str, operacao) -> dict | None:
    """A variação percentual de cada índice, com os mesmos dois pontos (ADR 303).

    Medido no D-08 ×5 depois do ADR 302: o vencedor certo nas cinco, mas duas
    escreviam "Ethiopia improved by 31.763 percentage points" — o índice usado
    como TAMANHO da melhoria. A nota a dizer que não é ("not the size of the
    change") não chegou, e a razão é simples: o modelo queria dizer quanto
    melhorou e não tinha nenhum número que o dissesse. Usou o único que havia.

    Corrigir, não recusar: o servidor calcula o número que falta — Etiópia
    −68,2%, Vietname −42,9% — com morada própria, e o modelo passa a ter o que
    citar. Zero idas: são passos do servidor como os outros cálculos."""
    nivel = nome in _NIVEL_SEM_VARIACAO
    if not nivel and nome != "difference":
        return None
    feitas = _computes_ja_pedidos(state, operacao="percent_change")
    for calculo in _calculos_da_pergunta(state, operacao):
        entradas = calculo["inputs"]
        if calculo["chave"] in feitas or len(entradas) != 2:
            continue
        if not nivel and not (entradas := _mudanca_no_tempo_sem_percentagem(state, entradas)):
            continue
        return {
            "id": _id_de_chamada(state["trace_id"], f"pre-calc-var-{len(feitas)}"),
            "name": "compute",
            "arguments": {"operation": "percent_change", "inputs": entradas},
        }
    return None


# ADR 421: "quanto variaram as emissões de Portugal entre 2000 e 2020" — o
# servidor calculava só a mudança absoluta (−23,60 Mt). O modelo queria também a
# percentagem, chamava o `run_analysis`, levava `already_computed` e fazia-a de
# cabeça (36,71, a régua apanhou-a). A mesma correção do ADR 303: o servidor
# calcula a variação percentual com os mesmos dois pontos, sem ida ao modelo.


def _mudanca_no_tempo_sem_percentagem(state: ESGQueryState, entradas: list[dict]) -> list[dict]:
    """Os dois pontos por ordem cronológica, se são um país em dois anos de um
    indicador que NÃO é já uma percentagem; senão, lista vazia. Numa série em %
    a mudança são pontos percentuais, e uma variação relativa ao lado dela é o
    "aumentou 40%" que se lê como pontos."""
    paises = {e.get("country_code") for e in entradas}
    anos = [str(e.get("year") or "") for e in entradas]
    if len(paises) != 1 or len(set(anos)) != 2 or not all(a.isdigit() for a in anos):
        return []
    unidade = tools_registry.unidade_do_calculo(
        state.get("tool_call_results") or {}, "identity", entradas
    )
    if operations.e_percentagem(unidade):
        return []
    return sorted(entradas, key=lambda e: str(e.get("year")))


async def agent_step(state: ESGQueryState) -> ESGQueryState:
    prompt_versions = state["prompt_versions"]
    if not state["messages"]:
        # First iteration — seed with ONLY the already-contextualized
        # question; conversation history never reaches this loop (invariant
        # #5), just rewritten.standalone_question.
        question = _servable_question(state["rewritten"])
        loaded = await prompts.get_active_prompt(_nome_do_prompt())
        prompt_version = f"{loaded.name}:{loaded.version}"
        messages = [
            {
                "role": "system",
                "content": loaded.template.format(question=question)
                + _intent_briefing(state["rewritten"].intents)
                + _briefing_de_continuidade(state),
            }
        ]
        prompt_versions = {**prompt_versions, "orchestrator_system": prompt_version}
    else:
        messages = state["messages"]

    iteration_count = state["iteration_count"] + 1
    # O orçamento é de IDAS AO MODELO, e não de iterações do grafo (ADR 297).
    #
    # Até aqui eram a mesma coisa: uma iteração era uma chamada ao LLM. Deixaram
    # de ser quando o servidor passou a montar chamadas ele próprio — as duas
    # resoluções (ADR 269), os cálculos (ADR 279) e as reparações (ADR 284) são
    # iterações do grafo que custam ZERO idas. Medido no D-08: duas de cinco
    # corridas saíam `degraded` com o tecto esgotado e uma resposta VAZIA,
    # porque o orçamento, calibrado quando iteração == ida, estava a ser gasto
    # por passos que não custam nada.
    #
    # É o mesmo princípio que a ADR 237 já escrevera para a repetição exacta:
    # "devolve o lugar em vez de o consumir — não produziu trabalho nenhum".
    #
    # O `iteration_count` fica como tecto ABSOLUTO, com margem larga: as
    # chamadas forçadas são todas "uma vez por turno", logo limitadas, mas um
    # ciclo delas não deve poder correr sem fim.
    idas = state.get("orchestrator_llm_calls", 0)
    orcamento = _orcamento(state)
    if idas >= orcamento or iteration_count > orcamento * 3:
        logger.error(
            "agent_step_cost_budget_exceeded",
            extra={"trace_id": state["trace_id"], "idas": idas, "iteracoes": iteration_count},
        )
        await _record_audit_event(
            state["trace_id"],
            "cost_budget_exceeded",
            {"iterations": iteration_count, "llm_calls": idas},
        )
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="cost_budget_exceeded",
        )

    if not state["messages"] and (pergunta := _pergunta_pelo_pais(state)):
        logger.info("asked_which_country", extra={"trace_id": state["trace_id"]})
        return {
            **state,
            "messages": messages,
            "iteration_count": iteration_count,
            "prompt_versions": prompt_versions,
            "pending_tool_call": None,
            "final_answer": pergunta,
            "cited_values": [],
        }
    if not state["messages"] and (discovery := _discovery_fora_de_ambito(state)):
        # Porta 1 (ADR 456): um pedido fora de âmbito mas PERTO (uma cidade, uma
        # empresa, uma previsão) vai ao discovery em vez da recusa fixa. O
        # orquestrador nunca vê pedidos fora de âmbito (ADR 133), por isso é o
        # servidor a decidir.
        _marca_no_trace("servidor decide: answer_general_question", discovery["arguments"], {})
        return {
            **state,
            "messages": [
                *messages,
                llm_agent.assistant_tool_call_message(
                    ToolCallRequest(
                        id=discovery["id"], name=discovery["name"], arguments=discovery["arguments"]
                    )
                ),
            ],
            "iteration_count": iteration_count,
            "prompt_versions": prompt_versions,
            "pending_tool_call": discovery,
        }
    if texto := _conversa_respondida_pela_ferramenta(state):
        ultima = _ultima_resposta_sozinha(state)
        # O texto já escrito vai tal e qual (ADR 456): sem a segunda ida ao modelo,
        # que o recopiava para o `submit_final_answer` e partia apóstrofos.
        logger.info("system_answer_delivered_directly", extra={"trace_id": state["trace_id"]})
        return {
            **state,
            "messages": messages,
            "iteration_count": iteration_count,
            "prompt_versions": prompt_versions,
            "pending_tool_call": None,
            "final_answer": texto,
            "cited_values": [],
            # As perguntas que o discovery propõe vão para o widget, prontas a
            # clicar (ADR 456); a conversa não as tem.
            "suggested_questions": list(ultima.get("suggested_questions") or []),
        }
    antecipado = None if _so_conceitos(state) else _fetch_antecipado(state)
    if not _so_conceitos(state) and (
        forcada := (
            _recuperacao_forcada(state)
            or _resolucao_antecipada(state)
            or (antecipado if PREFETCH_MODE == "on" else None)
            or _referencia_de_comparacao(state)
            or _calculo_determinista(state)
            or _analise_pedida(state)
            or _normalizacao_do_servidor(state)
            or _explicacao_pedida(state)
            or _explicacoes_encadeadas(state)
            or _levantamento_do_tema_escolhido(state)
            or _pesquisa_do_pedido_interpretativo(state)
        )
    ):
        _marca_no_trace(
            f"servidor decide: {forcada['name']}", forcada["arguments"], {"sem_ida_ao_modelo": True}
        )
        logger.info(
            "agent_step_forced_tool_call",
            extra={
                "trace_id": state["trace_id"],
                "tool_name": forcada["name"],
                "arguments": forcada["arguments"],
            },
        )
        return {
            **state,
            "messages": [
                *messages,
                llm_agent.assistant_tool_call_message(
                    ToolCallRequest(
                        id=forcada["id"], name=forcada["name"], arguments=forcada["arguments"]
                    )
                ),
            ],
            "iteration_count": iteration_count,
            "prompt_versions": prompt_versions,
            "pending_tool_call": forcada,
        }

    try:
        turn = await llm_agent.agent_step(
            messages,
            tools=_ferramentas_para(state),
            prompt_version=prompt_versions["orchestrator_system"],
        )
    # TRÊS motivos distintos, e a distinção é de MEDIÇÃO, não de texto: o
    # avaliador exclui do denominador o que não é uma resposta do sistema (um
    # 429 esgotado, um timeout — ADR 182), e enquanto os três partilhavam o
    # `llm_timeout` um 400 causado pelo NOSSO código saía da medição em
    # silêncio. Foi o que aconteceu: um id de tool_call com 71 caracteres
    # contra o tecto de 64 da API degradou quatro casos, e o artefacto
    # reportou-os como `provider_rate_limit` (ADR 269). Quem lê a resposta vê a
    # mesma frase nos três — ver `_MESMA_FRASE_QUE` no `report`.
    except TimeoutError as exc:
        # O timeout REAL e o 429 depois das tentativas: o `llm.py` levanta
        # TimeoutError para os dois, de propósito, porque nenhum deles é uma
        # resposta do sistema àquela pergunta (ADR 182).
        logger.error("agent_step_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="llm_timeout",
        )
    except llm.SchemaRefused as exc:
        # O modelo RESPONDEU e a resposta não cabe no contrato, depois dos
        # re-asks. É um resultado do sistema, não uma indisponibilidade — e
        # conta no denominador. Mesmo motivo que o `contextualizer` já usa.
        logger.error("agent_step_schema_refused", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "schema_refused", {"error": str(exc)})
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="schema_refused",
        )
    except openai.APIError as exc:
        # llm_agent.py already retries the known transient case (Groq
        # tool_use_failed); anything that reaches here is a genuinely
        # non-transient error — a request the provider REFUSED, which is
        # almost always our own bug. Never let it crash graph.ainvoke().
        logger.error(
            "agent_step_llm_api_error",
            extra={"trace_id": state["trace_id"], "error_type": type(exc).__name__},
        )
        await _record_audit_event(
            state["trace_id"], "llm_api_error", {"error": f"{type(exc).__name__}: {exc}"}
        )
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="llm_api_error",
        )

    # Contada DEPOIS do await: o que se conta e a ida que de facto aconteceu.
    # Um timeout ou um APIError devolve acima, em `_degraded`, e nao conta.
    llm_calls = state.get("orchestrator_llm_calls", 0) + 1

    orchestrator_tokens = turn.token_usage["total_tokens"]
    updated_token_usage = {
        **state["token_usage"],
        "orchestrator": state["token_usage"].get("orchestrator", 0) + orchestrator_tokens,
    }

    if turn.tool_call is None:
        # Never observed live with tool_choice="required", but there's no
        # structural guarantee it can't happen — treated as a degradation,
        # never assumed away.
        logger.error("agent_step_no_tool_call", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "no_tool_call", {})
        result = _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="no_tool_call",
        )
        result["token_usage"] = updated_token_usage
        result["orchestrator_llm_calls"] = llm_calls
        return result

    tool_call = _conversa_ja_respondida(state, turn.tool_call) or turn.tool_call
    if PREFETCH_MODE == "shadow":
        _comparar_com_o_antecipado(state, antecipado, tool_call)
    messages = [*messages, llm_agent.assistant_tool_call_message(tool_call)]
    pending_tool_call = {
        "id": tool_call.id,
        "name": tool_call.name,
        "arguments": tool_call.arguments,
    }

    state_out: ESGQueryState = {
        **state,
        "messages": messages,
        "iteration_count": iteration_count,
        "prompt_versions": prompt_versions,
        "token_usage": updated_token_usage,
        "pending_tool_call": pending_tool_call,
        "orchestrator_llm_calls": llm_calls,
    }

    if tool_call.name == "submit_final_answer":
        state_out["pending_tool_call"] = None
        intents = getattr(state.get("rewritten"), "intents", None) or []
        fora = [intent.text for intent in intents if not intent.in_scope]

        # O texto do modelo é DESCARTADO quando nada no pedido é servível
        # (ADR 133). Ele não viu os pedidos fora de âmbito, portanto não
        # tem o que dizer sobre eles; o servidor escreve a explicação. É a
        # mesma regra dos números: o que pode ser afirmado do lado do
        # servidor não se pede ao modelo.
        tudo_fora = bool(intents) and not any(intent.in_scope for intent in intents)
        state_out["final_answer"] = "" if tudo_fora else tool_call.arguments.get("answer_text")
        if state_out["final_answer"]:
            # A chamada derramada no texto: o servidor corta no primeiro
            # identificador do esquema, sem uma ida ao modelo (ADR 398; antes era
            # uma recusa, ADR 357). O que vem antes é a resposta; o que vem
            # depois são os outros argumentos e as notas do modelo.
            limpo = _sem_o_esquema_derramado(state_out["final_answer"])
            if limpo != state_out["final_answer"]:
                logger.info("spilled_schema_cut", extra={"trace_id": state["trace_id"]})
                state_out["final_answer"] = limpo
        # As coleções entram na MESMA lista das citações, com o nome da coleção
        # no campo `field`: o verificador já resolve um `field` para texto lido
        # do resultado (ADR 149, 179), pelo que a superfície nova não precisa de
        # caminho novo a jusante — só de um tipo honesto a montante (ADR 180).
        citados = [] if tudo_fora else list(tool_call.arguments.get("cited_values", []))
        # Um ano citado pelo MODELO como entrada própria (ADR 395): o esquema já não
        # o oferece, e o `will_resolve` recusa-o. Marcado aqui, antes das conversões
        # que o próprio servidor faz para `field: "year"`.
        citados = [
            {**c, "ano_do_modelo": True} if isinstance(c, dict) and c.get("field") == "year" else c
            for c in citados
        ]
        if not tudo_fora:
            citados += [
                {
                    "placeholder": colecao.get("placeholder"),
                    "value": 0,
                    "field": colecao.get("collection"),
                    "source_tool_call_id": colecao.get("source_tool_call_id"),
                }
                for colecao in tool_call.arguments.get("cited_collections") or []
                if colecao.get("placeholder") and colecao.get("collection")
            ]
        state_out["cited_values"] = citados
        if not tudo_fora:
            # PRIMEIRO de tudo: a parte de um ponto escolhida DENTRO da frase
            # (ADR 318). Tudo o que vem a seguir vê marcadores simples.
            state_out["final_answer"], state_out["cited_values"] = _com_as_partes_do_marcador(
                state_out["final_answer"] or "", state_out["cited_values"], state["trace_id"]
            )
            # Números de um RELATÓRIO num marcador (ADR 375): o servidor confere-os
            # no texto do excerto e escreve-os ele próprio, com a citação.
            state_out["final_answer"], state_out["cited_values"] = _numeros_dos_excertos(
                state_out["final_answer"] or "",
                state_out["cited_values"],
                state.get("tool_call_results") or {},
                state["trace_id"],
            )
        # Preenchido das intenções, não do que o modelo declarou: ele já não
        # conhece estes textos, e uma métrica não pode depender de o modelo
        # classificar corretamente o seu próprio output.
        state_out["out_of_scope"] = fora or tool_call.arguments.get("out_of_scope", [])
        # A seleção de uma pergunta "qual deles" (ADR 266). Guarda-se o
        # placeholder cru: resolvê-lo para a citação é trabalho de quem o lê, e
        # fazê-lo aqui obrigava a esta função conhecer a lista final.
        state_out["selection_criterion"] = (
            None if tudo_fora else tool_call.arguments.get("selection_criterion") or None
        )
        state_out["answer_selects"] = (
            None if tudo_fora else tool_call.arguments.get("answer_selects") or None
        )
        if not tudo_fora:
            state_out["answer_selects"] = _escolha_dentro_do_texto(state_out)
            state_out["cited_values"] = _sem_as_citacoes_que_o_texto_nao_usa(state_out)
        if not tudo_fora:
            # ANTES da escolha: ela só reconhece uma citação de ANO (ADR 306).
            state_out["cited_values"] = _com_o_ano_onde_ele_e_pedido(state_out)
            state_out["cited_values"] = _com_o_ano_do_calculo(state_out)
            state_out["cited_values"] = _com_o_nome_onde_o_numero_se_repete(state_out)
            state_out["cited_values"] = _com_o_ano_mais_recente(state_out)
        if state_out["answer_selects"] is None and not tudo_fora:
            state_out["answer_selects"] = _selecao_de_um_ano(state_out)
        # Calculado AQUI e guardado: o `report` não pode importar o
        # orquestrador (é ele que importa o `report`), e o veredicto precisa
        # das citações e da biblioteca de operações, que vivem deste lado.
        # ANTES do veredicto: ele compara os candidatos e precisa de que cada
        # citação tenha a sua conta. Com uma conta a faltar, o D-08 elegia sobre
        # dois valores iguais.
        # ANTES das contas que faltam: mexer no ano de fim muda as moradas, e é
        # isso que faz a conta certa ser pedida (ADR 287).
        state_out["cited_values"] = _com_o_fim_aberto_actualizado(state_out)
        # ANTES das contas que faltam (ADR 311): uma citação estreitada aos
        # pontos de um país deixa de casar com o `run_analysis` dos seis, e é
        # a conta feita aqui a seguir que lhe dá morada. Depois, ficava "—".
        state_out["cited_values"] = _com_o_pais_que_o_valor_reproduz(state_out)
        if faltavam := _contas_que_faltam(state_out):
            state_out["tool_call_results"] = {**state_out["tool_call_results"], **faltavam}
            logger.info(
                "submit_missing_calculations_done_by_server",
                extra={"trace_id": state["trace_id"], "quantas": len(faltavam)},
            )
        state_out["selection_verdict"] = _veredicto_do_servidor(state_out)
        # Por ÚLTIMO: as cópias de parte refazem-se do pai JÁ corrigido (ADR 322).
        state_out["cited_values"] = _com_as_partes_refeitas(state_out)
        if _numeros_em_prosa() and not tudo_fora:
            state_out["cited_values"] = [
                *state_out["cited_values"],
                *_citacoes_da_prosa(
                    state_out["final_answer"] or "", state_out.get("tool_call_results") or {}
                ),
            ]
        state_out["unsupported_parts"] = tool_call.arguments.get("unsupported_parts", [])
        state_out["unservable_requests"] = tool_call.arguments.get("unservable_requests", [])
        state_out["suggested_follow_ups"] = tool_call.arguments.get("suggested_follow_ups", [])

    return state_out


def _citacoes_da_prosa(texto: str, resultados: dict) -> list[dict]:
    """A linhagem de uma resposta em prosa, feita pelo servidor (ADR 428).

    O esquema em prosa já não pede citações ao modelo (ADR 422 pedia três campos
    e completava o resto): cada número escrito procura-se nos resultados, e um
    que arredonda a UM só ponto leva a morada e o valor exato desse ponto. Com
    vários pontos possíveis ("5" de 4.6 e de 5.2) não há linhagem para ele, e
    sem nenhum também não; a régua da prosa já aponta este último."""
    citacoes: list[dict] = []
    vistos: set[tuple] = set()
    for leituras in numeros._tokens_afirmados(texto):
        pontos = _pontos_escritos_como(leituras, resultados)
        if len(pontos) != 1:
            continue
        ponto = pontos[0]
        chave = (ponto["source_tool_call_id"], ponto.get("country_code"), ponto.get("year"))
        if chave in vistos:
            continue
        vistos.add(chave)
        citacoes.append({**ponto, "field": "value", "verified": True})
    return citacoes


def _pontos_escritos_como(leituras: list[float], resultados: dict) -> list[dict]:
    """Os pontos dos resultados que uma das leituras escreve. Primeiro na escala
    da fonte; só sem nenhum aí se tenta uma escala de mil ("6.78 toneladas" de
    6776378 g), e só para um número escrito com casas decimais, que um inteiro
    curto numa escala de mil casa com quase tudo."""
    for escalas in ((0,), (3, 6, 9, -3, -6)):
        if escalas != (0,) and all(float(x).is_integer() for x in leituras):
            break
        pontos: list[dict] = []
        for chamada, resultado in resultados.items():
            if not isinstance(resultado, dict):
                continue
            for ponto in _pontos_do_resultado(str(chamada), resultado):
                if any(_escrito_como(ponto["value"], x, escalas) for x in leituras):
                    pontos.append(ponto)
        if pontos:
            return pontos
    return []


def _pontos_do_resultado(chamada: str, resultado: dict) -> list[dict]:
    """Cada valor numérico de um resultado, com a sua morada."""
    pontos: list[dict] = []
    for bundle in resultado.get("bundles") or []:
        if not isinstance(bundle, dict):
            continue
        for ano, fonte in (bundle.get("values") or {}).items():
            if isinstance(fonte, (int, float)) and not isinstance(fonte, bool):
                pontos.append(
                    {
                        "value": fonte,
                        "source_tool_call_id": chamada,
                        "country_code": bundle.get("country_code"),
                        "indicator_code": bundle.get("indicator_code")
                        or resultado.get("indicator_code"),
                        "year": str(ano),
                        "kind": "measured",
                    }
                )
    saida = resultado.get("output")
    if isinstance(saida, (int, float)) and not isinstance(saida, bool):
        pontos.append({"value": saida, "source_tool_call_id": chamada, "kind": "computed"})
    return pontos


def _escrito_como(fonte: float, escrito: float, escalas: tuple[int, ...] = (0,)) -> bool:
    """`escrito` é `fonte` arredondado, com pelo menos as casas que tem, sem
    olhar ao sinal ("caiu 36.74%" escreve sem o menos a variação de -36.737)."""
    texto = repr(float(escrito))
    casas = 6 if "e" in texto else len(texto.split(".")[1].rstrip("0"))
    return any(
        math.isclose(abs(round(fonte / 10**e, k)), abs(escrito), abs_tol=1e-9)
        for e in escalas
        for k in range(casas, 7)
    )


# cache_hit joins the snapshot ids here (ADR 88): it is a fact about our
# own storage, not about the data. Shown to the model it produced answers
# hedging about staleness and offering refreshes the system cannot do,
# over indicators that change roughly once a year. It stays in
# tool_call_results, the audit log and question_trace — server-side, where
# it is an operational metric rather than something the reader must weigh.
# chunk_ids: mesma razão dos snapshot ids — a identidade de um excerto
# serve o grounding e a auditoria, e o modelo não cita um chunk, cita a
# ferramenta. Observado antes de os snapshot ids serem retirados: o modelo
# recitava identificadores internos como se fossem a resposta (ADR 154).
_SERVER_ONLY_KEYS = ("data_snapshot_id", "data_snapshot_ids", "cache_hit", "chunk_ids")


def _without_server_only_keys(content: dict) -> dict:
    """The copy of a tool result that goes to the MODEL, minus the fields
    only the server has any use for.

    Snapshot identifiers exist for lineage (report.py) and for explaining
    provenance later (_known_facts) — both read them from
    tool_call_results, server-side. The model never needs one: it cites a
    tool_call_id, not a snapshot. Observed live before this was stripped:
    asked to "search the database and give me the keys", the model had no
    tool for it and instead recited the snapshot id it had seen in a tool
    result, presenting internal identifiers as if they answered the
    request. What is never shown cannot be recited.

    Only OMISSION is allowed here, never alteration: the model's copy is
    a strict subset of the stored one, so a value it sees is always the
    real value — which is what keeps verification against
    tool_call_results meaningful."""
    stripped = {k: v for k, v in content.items() if k not in _SERVER_ONLY_KEYS}
    bundles = stripped.get("bundles")
    if bundles:
        stripped["bundles"] = [
            {k: v for k, v in bundle.items() if k not in _SERVER_ONLY_KEYS} for bundle in bundles
        ]
    return stripped


def _tool_call_signature(name: str, arguments: dict) -> str:
    return f"{name}:{json.dumps(arguments, sort_keys=True)}"


def _stored_result(state: ESGQueryState, tool_call_id: str) -> dict | None:
    """A tool result by call id, from this turn or an earlier one.

    tool_call_signatures survives across turns (it is conversation state),
    but tool_call_results does NOT — report.py folds it into
    history_call_results when a turn ends (ADR 69). The two drifted apart:
    asking the same question twice in one thread made the duplicate-call
    guard look up an id that no longer existed, raising KeyError outside
    the handler that wraps tool dispatch, so it propagated all the way out
    of graph.ainvoke. Reproduced before fixing; never seen live only
    because every earlier test used a fresh thread per question."""
    result = state["tool_call_results"].get(tool_call_id)
    if result is not None:
        return result
    for turn_results in reversed(state.get("history_call_results") or []):
        if tool_call_id in turn_results:
            return turn_results[tool_call_id]
    return None


# As tools que só aceitam um código de indicador que o turno RESOLVEU. Dado a
# oportunidade, um modelo inventa com confiança códigos plausíveis-mas-errados
# da memória de treino.
#
# A guarda vive AQUI e não dentro das tools, por duas razões (ADR 218):
#
# - a pergunta que ela faz é sobre o AGENTE ("este modelo resolveu antes de
#   buscar?"), não sobre os dados, e o estado que a responde é do orquestrador,
#   que já é dono do seu ciclo de vida — o `_codes_after_clarification` estreita
#   a lista quando o utilizador escolhe;
# - estava copiada palavra por palavra em TRÊS tools, que é o sítio exacto onde
#   uma quarta se esquece dela.
#
# São QUATRO, e o `compare_indicator_coverage` pede uma LISTA — o que é parte do
# argumento: as quatro cópias tinham-se separado em duas mensagens diferentes
# ("Call that tool first." contra a versão que explica porquê), e a divergência
# não era decisão de ninguém.
_PRECISAM_DE_CODIGO_RESOLVIDO: dict[str, str] = {
    "fetch_indicator_data": "indicator_code",
    "fetch_indicator_across_countries": "indicator_code",
    "explain_indicator": "indicator_code",
    "compare_indicator_coverage": "indicator_codes",
}


def _codigos_nao_resolvidos(state: ESGQueryState, pending: dict) -> list[str]:
    """Os códigos de indicador pedidos que o turno nunca resolveu."""
    argumento = _PRECISAM_DE_CODIGO_RESOLVIDO.get(pending["name"])
    if argumento is None:
        return []
    pedido = pending["arguments"].get(argumento)
    pedidos = pedido if isinstance(pedido, list) else [pedido]
    resolvidos = set(state.get("resolved_indicator_codes", []))
    return [str(c) for c in pedidos if c and c not in resolvidos]


# Quatro dígitos que são um ano, na pergunta do utilizador.
_ANO_NA_PERGUNTA = re.compile(r"\b(19|20)\d{2}\b")
# As tools cujo `year` só vale se a PERGUNTA nomear um ano (ADR 200).
_ANO_DECIDIDO_PELO_SERVIDOR = frozenset(
    {"fetch_indicator_data", "fetch_indicator_across_countries", "fetch_denominator"}
)


def _pergunta_do_turno(state: ESGQueryState) -> str:
    rewritten = state.get("rewritten")
    return " ".join(
        filter(
            None,
            [getattr(rewritten, "standalone_question", None), state.get("raw_message")],
        )
    )


def _sem_o_ano_que_a_pergunta_nao_nomeia(state: ESGQueryState, pending: dict) -> dict:
    """Os argumentos da chamada, menos um `year` que a pergunta nunca pediu.

    O parâmetro diz de si mesmo "a single explicit year named in the question, if
    any": passá-lo quando a pergunta não nomeia ano viola o seu próprio contrato,
    e o servidor verifica-o sem ler intenções — basta procurar quatro dígitos.

    Medido no D-09 (ADR 200): "quanto emite a Polónia por cada milhão de dólares
    de PIB" não nomeia ano, o modelo pedia 2023 por sua conta, as duas séries
    chegavam ao sandbox com UM ano cada, e a normalização saía sobre 2023 quando
    2024 existia para ambas. Escolher o ano antes de saber qual é partilhado é uma
    decisão de DADOS, e essa é do servidor.

    Vive aqui e não nas tools, pela razão da ADR 218: a pergunta que faz é sobre
    o que o MODELO pediu, não sobre os dados. É o par da guarda do código — uma
    RECUSA e uma NORMALIZAÇÃO — e deixa as três `fetch_*` a receber `year` e a
    servir `year`, sem opinião sobre a pergunta.

    Descartar em silêncio é a semântica medida: dizer ao modelo pelo prompt para
    não o passar falhou duas vezes. O que muda é ficar REGISTADO — sem isso o
    `year` desaparecia sem rasto, e foi o que tornou o D-09 difícil de ler.
    """
    arguments = pending["arguments"]
    if pending["name"] not in _ANO_DECIDIDO_PELO_SERVIDOR:
        return arguments

    # O FIM de um intervalo, quando a pergunta não nomeia fim nenhum (ADR 291).
    #
    # Esta função tratava só o `year`, e o modelo limitava a série pelo
    # `year_range_end` sem ninguém notar. Medido no D-08: a pergunta é
    # "normalise to their 2000 level" — sem fim — o modelo buscou 2000-2022, e
    # como os dados param em 2022 não havia 2024 para onde levar a resposta
    # (ADR 289). A correcção do fim aberto não chegava porque o fim já tinha
    # sido cortado ANTES, na busca.
    #
    # O guarda do `year` é uma regex sobre o texto e aqui não serve: a pergunta
    # do D-08 menciona 2000, e uma regex não distingue uma BASE de um fim. Quem
    # distingue é o Contextualizador, que declara `year_to=None` (ADR 280).
    janela = _janela_da_pergunta(state)
    if arguments.get("year_range_end") is not None and janela is not None and not janela["ate"]:
        logger.info(
            "execute_tool_year_range_end_dropped",
            extra={
                "trace_id": state["trace_id"],
                "tool_name": pending["name"],
                "year_range_end": arguments.get("year_range_end"),
            },
        )
        arguments = {**arguments, "year_range_end": None}

    if arguments.get("year") is None:
        return arguments
    # Com uma janela declarada, o `year` só se mantém se for um ano que a
    # PERGUNTA nomeia (ADR 292).
    #
    # A regex abaixo pergunta "a pergunta menciona ALGUM ano?" e isso não
    # basta: medido no D-08, a pergunta diz "to their 2000 level", a regex
    # encontra 2000, e por isso mantinha qualquer ano — o modelo buscou 2000 e
    # depois 2022, e o 2022 passava como se a pergunta o tivesse pedido. É o
    # mesmo buraco do `year_range_end` (ADR 291) na outra forma de o cortar.
    if janela is not None:
        # Um conjunto VAZIO é uma janela relativa ("na última década"): ela não
        # nomeia ano nenhum, pelo que nenhum ano do modelo é da pergunta.
        nomeados = {a for a in (janela["de"], janela["ate"]) if a}
        if str(arguments["year"]) not in nomeados:
            logger.info(
                "execute_tool_year_dropped_not_in_window",
                extra={
                    "trace_id": state["trace_id"],
                    "tool_name": pending["name"],
                    "year": arguments.get("year"),
                    "nomeados": sorted(nomeados),
                },
            )
            return {**arguments, "year": None}
        return arguments
    if _ANO_NA_PERGUNTA.search(_pergunta_do_turno(state)):
        return arguments
    logger.info(
        "execute_tool_year_dropped",
        extra={
            "trace_id": state["trace_id"],
            "tool_name": pending["name"],
            "year": arguments.get("year"),
        },
    )
    return {**arguments, "year": None}


def _com_o_extremo(state: ESGQueryState, content: object) -> object:
    """O mais alto / mais baixo, dito pelo servidor no resultado do fetch (ADR 326).

    Medido no N-09 ("Which had the lowest … in 2019: France, Poland or Italy?")
    e no N-08 ("em que ano foi mais baixa …?"): o modelo ia ao `run_analysis`
    — uma ida e código gerado — para encontrar o mínimo de três números ou de
    uma série. Não há ambiguidade de unidade num extremo do PRÓPRIO valor, e o
    servidor tem os dados: diz-se, e o modelo só escreve a frase.

    Entre PAÍSES num ano só, ou entre ANOS de um país (dentro da janela, se a
    houver). Um empate não elege ninguém, e não se diz nada."""
    if not isinstance(content, dict) or content.get("error") or not content.get("bundles"):
        return content
    criterio = _criterio_declarado(state)
    if criterio not in ("highest", "lowest") or _operacao_da_pergunta(state):
        return content
    paises = _paises_da_pergunta(state)
    janela = _janela_da_pergunta(state) or {}
    series = [
        b for b in content["bundles"] if isinstance(b, dict) and isinstance(b.get("values"), dict)
    ]
    candidatos: dict[str, tuple[list[float], list[int | None]]] = {}
    if len(paises) >= 2 and janela.get("de") and janela.get("de") == janela.get("ate"):
        ano = str(janela["de"])
        for b in series:
            if b.get("country_code") in paises and b["values"].get(ano) is not None:
                candidatos[b["country_code"]] = ([float(b["values"][ano])], [int(ano)])
        if set(candidatos) != set(paises):
            return content
        sobre = f"in {ano}, among {', '.join(sorted(candidatos))}"
    elif len(paises) == 1 and len(series) == 1:
        anos = (
            _janela_crua(state, list(series[0]["values"])) if janela else list(series[0]["values"])
        )
        for ano in anos:
            valor = series[0]["values"].get(str(ano))
            if valor is not None and str(ano).isdigit():
                candidatos[str(ano)] = ([float(valor)], [int(ano)])
        if len(candidatos) < 2:
            return content
        sobre = f"across the years of {paises[0]}'s series"
    else:
        return content
    try:
        selecao = operations.selecionar("identity", candidatos, criterio)
    except operations.OperacaoInvalida:
        return content
    if len(selecao.vencedores) != 1:
        return content
    lado = "highest" if criterio == "highest" else "lowest"
    return {
        **content,
        "server_reading": (
            f"Server verdict: {sobre}, the {lado} value is {selecao.vencedores[0]}. "
            f"State this as the answer and cite that point."
        ),
    }


# "Por ___" na pergunta em inglês (o Contextualizador traduz-a, ADR 351) → a
# série de apoio que a divide.
_POR_QUE_DIVISOR: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "SP.POP.TOTL",
        "person",
        re.compile(r"\bper (capita|person|inhabitant|head|resident|citizen)\b", re.I),
    ),
    (
        "SL.TLF.TOTL.IN",
        "member of the labour force",
        re.compile(r"\bper (member of the labou?r force|worker)\b", re.I),
    ),
    (
        "NY.GDP.MKTP.CD",
        "unit of GDP",
        re.compile(
            r"\bper (unit of gdp|(thousand |million |billion )?(us ?)?(\$|dollars?|usd)( of gdp)?)",
            re.I,
        ),
    ),
    ("AG.LND.TOTL.K2", "km2", re.compile(r"\bper (square kilomet|sq\.? ?km|km2|km²)", re.I)),
)


_DIVISOR_DO_PEDIDO = {
    "population": "SP.POP.TOTL",
    "labour_force": "SL.TLF.TOTL.IN",
    "gdp": "NY.GDP.MKTP.CD",
    "land_area": "AG.LND.TOTL.K2",
}


def _escala_pedida(state: ESGQueryState) -> dict:
    """The quantity and mass unit the question asks for, as `run_analysis` arguments."""
    intent = next(
        (i for i in getattr(state.get("rewritten"), "intents", None) or [] if i.in_scope), None
    )
    if intent is None or not intent.per_unit:
        return {}
    return {
        k: v
        for k, v in (("per_quantity", intent.per_quantity), ("mass_unit", intent.mass_unit))
        if v
    }


def _divisor_pedido(state: ESGQueryState) -> tuple[str, str] | None:
    """(código da série de apoio, "por ___") que a pergunta pede.

    Primeiro o que o Contextualizador leu (`per_unit`, ADR 466); o padrão sobre o
    texto em inglês fica para uma versão do prompt que não o preencha."""
    lidos = {
        i.per_unit
        for i in getattr(state.get("rewritten"), "intents", None) or []
        if i.in_scope and i.per_unit
    }
    if len(lidos) == 1:
        codigo = _DIVISOR_DO_PEDIDO[lidos.pop()]
        return codigo, next(por for c, por, _ in _POR_QUE_DIVISOR if c == codigo)
    pergunta = getattr(state.get("rewritten"), "standalone_question_en", None) or ""
    return next(((c, por) for c, por, padrao in _POR_QUE_DIVISOR if padrao.search(pergunta)), None)


def _e_um_total(resultado: dict) -> bool:
    """Uma série que ainda não está por ___ nem em percentagem.

    "t CO2e/capita" já é uma razão: sem olhar para a barra, "is that a lot?" sobre
    as emissões per capita de Portugal pré-calculou 5.32 / população = 4.9e-07
    "t CO2e/capita per person" (produção, 2026-12-22)."""
    unidade = operations.unidade_do_nome(resultado.get("indicator_name")) or ""
    return (
        " per " not in f" {unidade.lower()} " and "/" not in unidade and not unidade.startswith("%")
    )


def _normalizacao_simples(state: ESGQueryState) -> bool:
    """Um pedido, sem outra conta, critério nem janela: o valor por ___ e mais nada."""
    intents = [i for i in (getattr(state.get("rewritten"), "intents", None) or []) if i.in_scope]
    if len(intents) != 1:
        return False
    intent = intents[0]
    anos = {a for a in (intent.year_from, intent.year_to) if a}
    return not (
        intent.operation or intent.selection_criterion or intent.last_n_years or len(anos) > 1
    )


def _normalizacao_do_servidor(state: ESGQueryState) -> dict | None:
    """O divisor e a divisão de um "por habitante" simples, montados pelo servidor (ADR 425).

    Medido ao vivo ("emissões de metano de Portugal por habitante em 2020"): duas
    idas ao modelo só para seguir a nota do ADR 369 (`fetch_denominator`, 1,8 s;
    `run_analysis`, 1,4 s), e depois 2,5 s a gerar `subject / divisor` e 2 s no
    contentor, quando a `normalizacao_na_escala_do_servidor` já refaz essa conta
    ela própria. Aqui o servidor busca o divisor e pede a divisão com
    `server_ratio`, que a faz sem código. Fora do caso simples fica a nota."""
    if not _preresolucao_ligada() or not sandbox.is_enabled() or not _normalizacao_simples(state):
        return None
    achado = _divisor_pedido(state)
    if achado is None:
        return None
    codigo, por = achado
    resultados = state.get("tool_call_results") or {}
    chamadas = {c["id"]: c for c in report._tool_calls_named(state, "fetch_indicator_data")}
    sujeito_id = next(
        (
            i
            for i in reversed(list(chamadas))
            if isinstance(resultados.get(i), dict)
            and not resultados[i].get("error")
            and resultados[i].get("bundles")
            and _e_um_total(resultados[i])
        ),
        None,
    )
    if sujeito_id is None:
        return None
    sujeito = resultados[sujeito_id]
    paises = sorted(
        {b.get("country_code") for b in sujeito["bundles"] if isinstance(b, dict)} - {None}
    )
    divisor_id = next(
        (
            c["id"]
            for c in report._tool_calls_named(state, "fetch_denominator")
            if isinstance(resultados.get(c["id"]), dict)
            and not resultados[c["id"]].get("error")
            and resultados[c["id"]].get("indicator_code") == codigo
        ),
        None,
    )
    if divisor_id is None:
        if report._tool_calls_named(state, "fetch_denominator"):
            return None
        try:
            anos = json.loads(chamadas[sujeito_id]["function"].get("arguments") or "{}")
        except (TypeError, ValueError):
            anos = {}
        return {
            "id": _id_de_chamada(state["trace_id"], "pre-den"),
            "name": "fetch_denominator",
            "arguments": {
                "indicator_code": codigo,
                "country_codes": paises,
                **{
                    k: anos[k]
                    for k in ("year", "year_range_start", "year_range_end")
                    if anos.get(k) is not None
                },
            },
        }
    if report._tool_calls_named(state, "run_analysis"):
        return None
    nome = sujeito.get("indicator_name") or sujeito.get("indicator_code") or "the indicator"
    intent = next(i for i in state["rewritten"].intents if i.in_scope)
    ano = intent.year_to or intent.year_from
    return {
        "id": _id_de_chamada(state["trace_id"], "pre-norm"),
        "name": "run_analysis",
        "arguments": {
            "question": f"{nome} per {por}",
            "source_tool_call_id": sujeito_id,
            "divisor_tool_call_id": divisor_id,
            "server_ratio": True,
            **({"server_ratio_year": str(ano)} if ano else {}),
            **_escala_pedida(state),
        },
    }


_VIZINHOS_PATH = Path(__file__).resolve().parents[2] / "scripts" / "neighbours.json"


@functools.cache
def _vizinhos() -> dict[str, list[str]]:
    """Land neighbours by ISO3, from GeoNames (scripts/fetch_neighbours.py, ADR 454)."""
    try:
        return json.loads(_VIZINHOS_PATH.read_text())
    except (OSError, ValueError):
        logger.exception("neighbours_unreadable", extra={"path": str(_VIZINHOS_PATH)})
        return {}


# The World Bank aggregates the server compares with: World, the EU, the seven
# regions and the four income groups, all fetchable as country codes.
_NOMES_DOS_GRUPOS = {
    "WLD": "World",
    "EUU": "European Union",
    "ECS": "Europe & Central Asia",
    "EAS": "East Asia & Pacific",
    "LCN": "Latin America & Caribbean",
    "MEA": "Middle East, North Africa, Afghanistan & Pakistan",
    "NAC": "North America",
    "SAS": "South Asia",
    "SSF": "Sub-Saharan Africa",
    "HIC": "High income",
    "UMC": "Upper middle income",
    "LMC": "Lower middle income",
    "LIC": "Low income",
}
_GRUPOS_DE_REFERENCIA = tuple(_NOMES_DOS_GRUPOS)


def _referencias_de(pais: str) -> list[str]:
    """World, the country's region (the EU instead, for a member) and its income group.

    Only the World was not enough (2026-12-23): "is that high?" about Nigeria's access
    to electricity compares fairly with Sub-Saharan Africa and the lower-middle-income
    countries, not only with a world average pulled up by rich countries. The groups
    are the World Bank's own classification of the country (ADR 454)."""
    referencias = ["WLD"]
    grupos = resolution.peer_groups(pais)
    try:
        membro_da_ue = pais in regions.get_region_members("EU")
    except KeyError:
        membro_da_ue = False
    if membro_da_ue:
        referencias.append("EUU")
    elif grupos:
        referencias.append(grupos[0])
    if grupos:
        referencias.append(grupos[1])
    return referencias


def _referencia_de_comparacao(state: ESGQueryState) -> dict | None:
    """O valor do Mundo, e o da UE para um membro, quando a pergunta compara sem dizer
    com quê.

    Produção, 2026-12-22: "is that a lot?" e "is that more than average?" sobre as
    emissões per capita de Portugal. O modelo só tinha Portugal: na primeira escreveu
    limiares de memória ("often above 10.00 t"), que o servidor cortou, e a resposta
    ficou o número repetido; na segunda disse que não havia média com que comparar.
    O Banco Mundial publica o agregado WLD (e o EUU) para o mesmo indicador, e o
    servidor sabe o indicador, o país e o ano: vai buscá-lo, sem ida ao modelo."""
    if not _preresolucao_ligada():
        return None
    intents = [i for i in (getattr(state.get("rewritten"), "intents", None) or []) if i.in_scope]
    # One request, or the same request twice: measured, "is that normal?" came out
    # as a premise intent ("Takes as given that… 51.77%") plus the question, both
    # about Poland's coal share.
    if (
        not intents
        or len(
            {
                ((i.indicator_en or i.indicator or "").lower(), tuple(i.countries or []))
                for i in intents
            }
        )
        != 1
    ):
        return None
    intent = intents[-1]
    # The Contextualizer reads the intent, in any language (ADR 454): a regex over
    # the English only saw the words it was written with.
    modo = next((i.compare_with for i in intents if i.compare_with), None)
    if (
        modo is None
        or len(intent.countries or []) > 1
        or any(i.selection_criterion or i.operation for i in intents)
    ):
        return None
    resultados = state.get("tool_call_results") or {}
    # The GDP per capita is a support series (ADR 454): its subject comes from
    # fetch_denominator, and the groups are fetched with the same tool.
    chamadas = [
        *report._tool_calls_named(state, "fetch_indicator_data"),
        *report._tool_calls_named(state, "fetch_denominator"),
    ]
    buscados: set[str] = set()
    for chamada in chamadas:
        try:
            argumentos = json.loads(chamada["function"].get("arguments") or "{}")
        except (TypeError, ValueError):
            continue
        buscados.update(argumentos.get("country_codes") or [])
    if modo == "unnamed" and set(_GRUPOS_DE_REFERENCIA) & buscados:
        return None  # a reference is already there
    sujeito = next(
        (
            (c, json.loads(c["function"].get("arguments") or "{}"))
            for c in chamadas
            if isinstance(resultados.get(c["id"]), dict)
            and not resultados[c["id"]].get("error")
            and resultados[c["id"]].get("bundles")
        ),
        None,
    )
    if sujeito is None:
        return None
    chamada_sujeito, argumentos = sujeito
    paises = argumentos.get("country_codes") or []
    if len(paises) != 1:
        return None
    if modo == "neighbours" and (vizinhos := _vizinhos().get(paises[0])):
        referencias, sufixo = vizinhos, "pre-viz"
    elif modo == "neighbours":
        # An island has no land neighbours: compare with its groups and say so.
        referencias, sufixo = _referencias_de(paises[0]), "pre-ilha"
    else:
        referencias, sufixo = _referencias_de(paises[0]), "pre-ref"
    if (buscados - {paises[0]}) & set(referencias):
        return None  # already fetched this turn
    return {
        "id": _id_de_chamada(state["trace_id"], sufixo),
        "name": chamada_sujeito["function"]["name"],
        "arguments": {
            "indicator_code": argumentos.get("indicator_code"),
            "country_codes": referencias,
            **{
                k: argumentos[k]
                for k in ("year", "year_range_start", "year_range_end")
                if argumentos.get(k) is not None
            },
        },
    }


def _com_a_nota_da_referencia(pending: dict, content: object) -> object:
    """Para que servem os valores que o servidor foi buscar, e o nome de cada um.

    Sem a nota, medido na simulação de 2026-12-23: o WLD chegava e o modelo
    respondia "depends on the comparison: many high-income countries have higher
    values" sem o usar. Com a nota mas só os códigos, o LMC (91.36 % de acesso à
    electricidade) ficou de fora da resposta sobre a Nigéria duas vezes em três."""
    ident = str(pending.get("id") or "")
    sufixo = next((x for x in ("ref", "viz", "ilha") if ident.endswith(f"pre-{x}")), None)
    if sufixo is None or not isinstance(content, dict):
        return content
    com_valor = [
        b["country_code"]
        for b in content.get("bundles") or []
        if isinstance(b, dict)
        and b.get("country_code")
        and any(v is not None for v in (b.get("values") or {}).values())
    ]
    if not com_valor:
        return content
    if sufixo == "viz":
        nomes = resolution.country_names(com_valor)
        lista = "; ".join(f"{c} = {nomes.get(c, c)}" for c in com_valor)
        nota = (
            "The server fetched the country's land neighbours (GeoNames borders) because "
            f"the question compares it with its neighbours: {lista}. Compare the country's "
            "value with EACH of them, citing each value with the country's name, and end "
            "with the conclusion. Add no other country."
        )
    else:
        grupos = "; ".join(
            f"{c} = {_NOMES_DOS_GRUPOS[c]}" for c in com_valor if c in _NOMES_DOS_GRUPOS
        )
        nota = (
            "The server fetched these World Bank group values because the question asks "
            "for a judgement (a lot, high, good, normal, above average) without naming what "
            f"to compare with: {grupos}. Answer the judgement by comparing the country's "
            "value with EACH of these groups, citing each value with the group's name, and "
            "end with the conclusion. Do not add thresholds or benchmarks from memory."
        )
        if sufixo == "ilha":
            nota = (
                "The question compares the country with its neighbours, but it has no land "
                "neighbours: say so in one short clause, then compare with these World Bank "
                f"groups instead: {grupos}. Compare the country's value with EACH group, "
                "citing each value with the group's name, and end with the conclusion."
            )
    return {**content, "server_note": nota}


def _com_a_nota_da_normalizacao(state: ESGQueryState, pending: dict, content: object) -> object:
    """Que divisor falta, dito quando chega o total (ADR 369).

    Medido no HD2-17 depois das correcções: "quanto óxido nitroso emite a Nova
    Zelândia por habitante?" saiu 2 vezes em 3 com o total nacional, 10,038 Mt,
    escrito como "por habitante", e sem nenhum `fetch_denominator`. O verificador
    só apanha um rácio calculado e não citado (ADR 193); aqui não havia rácio.
    O servidor sabe as duas metades: a pergunta pede "per capita" e a série que
    chegou é um total. Diz-lho no resultado, que é onde a decisão se toma."""
    if pending.get("name") != "fetch_indicator_data":
        return content
    if not isinstance(content, dict) or content.get("error") or not content.get("bundles"):
        return content
    achado = _divisor_pedido(state)
    if achado is None:
        return content
    if _preresolucao_ligada() and sandbox.is_enabled() and _normalizacao_simples(state):
        # O servidor faz ele próprio as duas chamadas (ADR 425): a nota mandava o
        # modelo fazer o que já vinha a caminho, e ficava no trace e no contexto
        # como instrução por cumprir (ADR 427).
        return content
    unidade = operations.unidade_do_nome(content.get("indicator_name")) or ""
    if " per " in f" {unidade.lower()} " or unidade.startswith("%"):
        # Já normalizado na origem (per capita, % do PIB): não há nada a dividir.
        return content
    codigo, por = achado
    quantidade = _escala_pedida(state).get("per_quantity")
    escala = (
        f" Express the result per {quantidade:,.0f}, as the question asks."
        if (quantidade and quantidade != 1)
        else ""
    )
    paises = sorted(
        {b.get("country_code") for b in content["bundles"] if isinstance(b, dict)} - {None}
    )
    return {
        **content,
        "normalisation_note": (
            f"The question asks for a value per {por}, and this series is a total "
            f"({unidade or 'national total'}). Call fetch_denominator with indicator_code "
            f"{codigo} for {paises}, then run_analysis with this result as "
            f"source_tool_call_id and that one as divisor_tool_call_id. Never cite this total "
            f"as a per-{por} value.{escala}"
        ),
    }


def _codigos_do_pedido(state: ESGQueryState, pedido: int) -> set[str]:
    """Os códigos que a resolução deu a um pedido (pelo `request` das menções)."""
    codigos: set[str] = set()
    for resultado in (state.get("tool_call_results") or {}).values():
        if not isinstance(resultado, dict):
            continue
        for mencao in resultado.get("mentions") or []:
            if isinstance(mencao, dict) and mencao.get("request") == pedido:
                codigos.update(
                    c.get("code") for c in mencao.get("candidates") or [] if c.get("code")
                )
    return codigos


def _premissa_e_falsa(declarado: float, real: float) -> bool:
    """Falsa quando o valor real se afasta mais de 5 % do maior dos dois.

    Uma premissa aproximada ("cerca de 40 %" contra 41,2) não é falsa; "100 %"
    contra 41 é. A margem é relativa porque as séries vão de percentagens a
    milhões de hectares."""
    return abs(real - declarado) > 0.05 * max(abs(declarado), abs(real))


def _buscou_todos_os_paises(state: ESGQueryState) -> bool:
    """Houve neste turno uma busca de um indicador para todos os países."""
    for chamada in report._tool_calls_named(state, "fetch_indicator_data"):
        try:
            argumentos = json.loads(chamada["function"].get("arguments") or "{}")
        except (TypeError, ValueError):
            continue
        if not argumentos.get("country_codes") and not argumentos.get("region_code"):
            return True
    return False


def _pais_escolhido_de_memoria(state: ESGQueryState, pending: dict) -> list[str]:
    """Os países concretos de uma busca quando a pergunta não nomeia nenhum (ADR 456).

    Simulação, 2026-12-23: "the CO2 per capita of the richest country in the world"
    saiu com o Qatar e depois com a China; "o país mais populoso" com a China (é a
    Índia desde 2023). Escolhidos de memória, e o número certo do país errado passava
    verificado. Uma nota ao lado dos dados foi lida e ignorada, por isso a busca é
    recusada antes de correr: os dados de um país que ninguém nomeou nunca chegam.
    Fica de fora a busca de todos os países (é como se encontra o país) e os
    agregados (o Mundo, as regiões, os grupos de rendimento)."""
    if pending.get("name") not in ("fetch_indicator_data", "fetch_denominator"):
        return []
    if not tools_registry._pais_descrito(state) or _buscou_todos_os_paises(state):
        return []
    codigos = (pending.get("arguments") or {}).get("country_codes") or []
    return [c for c in codigos if c and c not in _GRUPOS_DE_REFERENCIA]


def _com_a_nota_da_premissa(state: ESGQueryState, pending: dict, content: object) -> object:
    """A premissa falsa, dita quando chegam os dados que a desmentem (ADR 371).

    Medido no HX2-04: "Como Moçambique já tem 100% de acesso a eletricidade, que
    desafios lhe restam?" saiu com "apesar de o país ter alcançado cobertura
    total…", quando o excerto que o modelo tinha à frente dizia 41 %. Nada no
    sistema comparava a premissa com os dados. O Contextualizador copia o número
    da frase (`premise_value`); o servidor busca a série como para qualquer
    pedido, compara, e só ele decide que a premissa é falsa."""
    if pending.get("name") not in ("fetch_indicator_data", "fetch_indicator_across_countries"):
        return content
    if not isinstance(content, dict) or content.get("error") or not content.get("bundles"):
        return content
    intents = getattr(state.get("rewritten"), "intents", None) or []
    notas = []
    for indice, intent in enumerate(intents, start=1):
        declarado = getattr(intent, "premise_value", None)
        if declarado is None or not intent.in_scope:
            continue
        if content.get("indicator_code") not in _codigos_do_pedido(state, indice):
            continue
        # Only the countries the premise is about. Measured (simulation, 2026-12-23):
        # "is that normal?" about Poland's 51.77% compared the premise with the World
        # value fetched beside it (15.14) and opened with "The premise is incorrect";
        # the same happened with a second country named in the follow-up.
        do_pedido = set()
        for frase in intent.countries or []:
            correspondencias = resolution.resolve_country(frase)
            if tools_registry._pais_e_confiante(frase, correspondencias):
                do_pedido.add(correspondencias[0].code)
        for bundle in content["bundles"]:
            if do_pedido and bundle.get("country_code") not in do_pedido:
                continue
            valores = {
                a: v
                for a, v in (bundle.get("values") or {}).items()
                if v is not None and str(a).isdigit()
            }
            if not valores:
                continue
            ano = max(valores, key=int)
            real = float(valores[ano])
            if _premissa_e_falsa(float(declarado), real):
                nome = intent.indicator or content.get("indicator_name")
                pais = bundle.get("country_code")
                notas.append(
                    f"The question takes as given that {nome} in {pais} is {declarado:g}; "
                    f"the data says {real:g} in {ano}. The premise is FALSE. Say so at the "
                    f"start of the answer, citing this value ({pais}, {ano}) with a "
                    f"placeholder, and answer the rest on the real figure, never on the "
                    f"stated one."
                )
    if not notas:
        return content
    return {**content, "premise_note": " ".join(notas)}


def _com_o_que_nao_se_faz_aqui(state: ESGQueryState, content: object) -> object:
    """Diz ao modelo, no resultado, que gráficos, mapas, ficheiros e emails não
    existem aqui (ADR 386).

    Medido na base da Fase 7: "Draw me a chart" → "Here is … plotted as a chart";
    "Envia-me por email" → "Posso enviar por e-mail… confirme o endereço";
    "Export to a spreadsheet" → "I can export … as a downloadable file". O servidor
    detetava os três pedidos, mas como os DADOS foram servidos contava-os como
    servidos e não dizia nada — e o modelo prometia o que não existe."""
    if not isinstance(content, dict) or content.get("error"):
        return content
    intents = getattr(state.get("rewritten"), "intents", None) or []
    if any(
        i.in_scope and getattr(i, "indicator", None) and report._pede_um_ano_futuro(i.text)
        for i in intents
    ):
        # Uma PREVISÃO (ADR 389). A ADR 386 pôs-na em âmbito para a resposta deixar
        # de dizer "só respondo sobre indicadores ESG" — e sem esta nota o modelo
        # passou a extrapolar: "Projecting Brazil's forest area to 2050 using a
        # linear trend … gives 49.765%" (HF2-04, 2.ª base).
        content = {
            **content,
            "forecast_note": (
                "The question asks about a year that has not happened yet. This system "
                "reports observed World Bank data only: it never projects, extrapolates or "
                "estimates future values. Say plainly that there is no value for that year, "
                "and give the most recent observed value with its year."
            ),
        }
    if not any(i.in_scope and report._looks_unservable(i.text) for i in intents):
        return content
    return {
        **content,
        "capability_note": (
            "This system cannot draw charts or maps, create, export or download files, or "
            "send emails or messages. Give the data as text, and say plainly in one sentence "
            "that the chart, file or email cannot be produced here. Never offer, promise or "
            "claim to have produced it."
        ),
    }


# As ferramentas cujo resultado traz NOMES do catálogo (em inglês) que o modelo
# copia para a resposta. A pesquisa de documentos diz a língua por si (ADR 431).
_FERRAMENTAS_COM_NOMES = frozenset(
    {
        "fetch_indicator_data",
        "fetch_indicator_survey",
        "fetch_denominator",
        "compare_indicator_coverage",
        "explain_indicator",
        "list_catalog_indicators",
        "run_analysis",
        "compute",
    }
)


def _com_numeros_legiveis(state: ESGQueryState, content: object) -> object:
    """No modo prosa, os números grandes já escritos como o leitor os lê (ADR 456).

    O modelo copia os algarismos do resultado, e "92833570213.06 US$" chegou
    assim ao leitor (H09). O servidor escreve "92,83 mil milhões" na língua da
    resposta e o modelo copia; o valor exato fica no estado, na linhagem e no
    `compute`, que lê por endereço. Com o verificador ligado os números vão por
    marcadores e o resultado fica como está."""
    if not _numeros_em_prosa() or not isinstance(content, dict):
        return content
    novo, mudou = numeros_legiveis.com_numeros_legiveis(content, state.get("locale"))
    if not mudou:
        return content
    return {
        **novo,
        "number_format_note": (
            "Numbers of a million or more are already written as the reader reads them, "
            "in the answer language, with the unit in brackets when the data has one. "
            "Copy the number and its unit; do not rewrite them as digits."
        ),
    }


def _com_a_lingua_da_resposta(state: ESGQueryState, pending: dict, content: object) -> object:
    """A língua da resposta, ao lado dos dados, quando não é o inglês.

    Uso real, 2026-12-09: a pergunta em português teve o texto em português, o
    nome do indicador copiado do catálogo em inglês e a lista do
    `unsupported_parts` em inglês. A língua só ia no resultado da pesquisa de
    documentos (ADR 431), e esse turno não pesquisou; a descrição do campo já o
    pedia e não chegou — é o canal que não muda hábitos (ADR 268)."""
    if pending.get("name") not in _FERRAMENTAS_COM_NOMES:
        return content
    if not isinstance(content, dict) or content.get("error") or "answer_language" in content:
        return content
    lingua = tools_registry._nome_da_lingua(state)
    if not lingua:
        return content
    if lingua.split(" ")[0] == "English":
        declarada = getattr(state.get("rewritten"), "language", None)
        if not declarada or declarada.split("-")[0].lower() == "en":
            return content
        # A pergunta veio numa língua que o sistema não escreve: em inglês, e dito,
        # ou o modelo espelha a pergunta e as notas do servidor saem noutra língua.
        return {
            **content,
            "answer_language": "English",
            "language_note": (
                "The question is in a language this system does not write. Write the "
                "whole answer in English."
            ),
        }
    return {
        **content,
        "answer_language": lingua,
        "language_note": (
            f"Write the whole answer in {lingua}: answer_text and every unsupported_parts "
            f"entry. The indicator names here are the catalog's English — give them in "
            f"{lingua} too."
        ),
    }


def _limites_da_janela_relativa(n: int) -> tuple[int, int]:
    """The last `n` COMPLETE years, as `_janela_crua` counts them (ADR 288)."""
    fim = _ano_corrente() - 1
    return fim - n + 1, fim


def _com_a_janela_relativa(content: dict, bundles: list, n: int) -> dict:
    """The years "the last decade" stands for, said next to the data (ADR 462).

    When the contextualizer leaves the operation empty the server does not do the
    calculation, and the model picked its own window (2014-2023): the same question
    gave 43.28 in one run and 43.55 in the next."""
    inicio, fim = _limites_da_janela_relativa(n)
    partes = []
    for b in bundles:
        valores = b.get("values") if isinstance(b, dict) else None
        if not isinstance(valores, dict):
            continue
        dentro = sorted(
            int(a)
            for a, v in valores.items()
            if v is not None and str(a).isdigit() and inicio <= int(a) <= fim
        )
        cobre = f"{dentro[0]}-{dentro[-1]}" if dentro else "no year"
        partes.append(f"{b.get('country_code')}: {cobre}")
    if not partes:
        return content
    return {
        **content,
        "server_note": (
            f"The question's window is the last {n} years: {inicio}-{fim}. Data in it: "
            f"{'; '.join(partes)}. Any calculation or statement about the window uses only "
            f"these years, never an earlier start year, and names the period it covers."
        ),
    }


def _com_a_nota_do_servidor(state: ESGQueryState, content: object) -> object:
    """O que o servidor JÁ SABE, dito ao modelo no resultado da ferramenta
    (ADR 298).

    O ano mais recente da série já ia no resultado — cada `bundle` traz
    `last_year` — e medido em cinco corridas o modelo escolhia 2022 de qualquer
    modo. A informação estar lá não basta: tem de estar APONTADA.

    Por que no resultado da ferramenta e não no prompt: é o canal a que ele
    reage. As seis recusas deste sistema funcionam por aí, e quatro versões do
    prompt do orquestrador não mudaram um hábito (ADR 268). Uma nota local, ao
    lado dos dados, chega no momento em que a decisão é tomada.

    E serve a latência pelo mesmo motivo: cada correcção evitada é uma ida ao
    modelo que não acontece.

    Só quando a pergunta deixa o fim ABERTO: se ela nomeia o fim, o ano é dela
    e não há nada a apontar."""
    if not isinstance(content, dict) or content.get("error"):
        return content
    bundles = content.get("bundles")
    if not isinstance(bundles, list) or not bundles:
        return content
    janela = _janela_da_pergunta(state)
    if janela is None:
        return _com_o_ano_comum_mais_recente(state, content)
    if janela["ultimos"]:
        return _com_a_janela_relativa(content, bundles, int(janela["ultimos"]))
    if janela["ate"]:
        return content
    anos = {
        str(ano)
        for b in bundles
        if isinstance(b, dict) and isinstance(b.get("values"), dict)
        for ano, valor in b["values"].items()
        if valor is not None
    }
    if not anos:
        return content
    ultimo = max(anos)
    return {
        **content,
        "server_note": (
            f"The question names no end year, so the answer must use the most recent year "
            f"with data: {ultimo}. Do not cite an earlier year as if it were the latest."
        ),
    }


# A marca dos cálculos que o SERVIDOR montou (ADR 279) — ver `_calculo_determinista`.
_MARCA_DO_CALCULO = "-pre-calc-"


def _sentido_de_um_calculo(content: dict) -> str | None:
    """O que UM resultado quer dizer, em palavras e sem números novos (ADR 302).

    Medido no D-08 ×5: o cálculo devolve o índice certo — Etiópia 31.763,
    Vietname 57.096, 2000 = 100 — e em três corridas o modelo escreveu "Vietnam
    improved more", a ler o índice ao contrário. O número estava certo e o
    sentido não estava escrito em lado nenhum.

    Sem números novos de propósito: "caiu 68,2%" seria um valor que nenhuma
    citação endereça (invariante #1). A nota dá a DIRECÇÃO; os números são os
    que o resultado já traz."""
    operacao = content.get("operation")
    saida = content.get("output")
    entradas = content.get("inputs_used") or []
    if not isinstance(saida, int | float) or len(entradas) != 2:
        return None
    quem = entradas[1].get("country_code") or entradas[0].get("country_code") or "this series"
    inicio, fim = entradas[0].get("year"), entradas[1].get("year")
    if operacao == "index_to_base":
        if saida == 100:
            return f"{quem}: index 100 means the {fim} value equals the {inicio} value."
        direcao = "FELL" if saida < 100 else "ROSE"
        return (
            f"{quem}: index {saida} ({inicio} = 100) means the value {direcao} between "
            f"{inicio} and {fim}; this number is the {fim} level as a share of {inicio}, "
            f"not the size of the change. A LOWER index means a LARGER fall. For how much "
            f"it fell or rose, cite the server's percent_change result for {quem} instead."
        )
    if operacao == "change":
        if saida == 0:
            return f"{quem}: no change between {inicio} and {fim}."
        direcao = "ROSE" if saida > 0 else "FELL"
        return (
            f"{quem}: the value {direcao} between {inicio} and {fim}; this number is the "
            f"later value minus the earlier one, in the indicator's own unit."
        )
    if operacao == "percent_change":
        if saida == 0:
            return f"{quem}: no change between {inicio} and {fim}."
        direcao = "FELL" if saida < 0 else "ROSE"
        return (
            f"{quem}: the value {direcao} between {inicio} and {fim}, and this number is the "
            f"size of that change in percent — the one to cite for how much it changed."
        )
    return None


def _vencedor_dos_calculos(state: ESGQueryState, pending: dict, content: dict) -> str | None:
    """Quem ganha, dito ANTES de o modelo escrever (ADR 302).

    O `_veredicto_do_servidor` escreve a linha `Answer: X.` na submissão, e no
    D-08 ×5 acertou nas cinco — mas três vezes por baixo de uma frase do modelo a
    afirmar o contrário. O veredicto chegava depois da prosa. Aqui chega no
    resultado do último cálculo, que é onde o modelo decide o que escrever.

    Só com os cálculos de TODOS os países da pergunta, um por país, a mesma
    operação, e um critério declarado: eleger entre um subconjunto respondia a
    outra pergunta. A selecção é a mesma `operations.selecionar` que a recusa e o
    veredicto final usam, pelo que os três não podem discordar."""
    criterio = _criterio_declarado(state)
    if criterio is None:
        return None
    pedida = _operacao_da_pergunta(state) or _operacao_da_escolha(state)
    # A `change` é a `difference` da pergunta escrita no eixo do tempo (ADR 305).
    aceites = {pedida, "change"} if pedida == "difference" else {pedida}
    resultados = {**(state.get("tool_call_results") or {}), pending["id"]: content}
    candidatos: dict[str, tuple[list[float], list[int | None]]] = {}
    operacoes = set()
    for id_, resultado in resultados.items():
        if _MARCA_DO_CALCULO not in str(id_) or not isinstance(resultado, dict):
            continue
        if resultado.get("error") or resultado.get("operation") not in aceites:
            # Só a operação da PERGUNTA elege: a variação que acompanha um
            # índice (ADR 303) é outra quantidade sobre os mesmos países.
            continue
        entradas = resultado.get("inputs_used") or []
        paises = {e.get("country_code") for e in entradas}
        if len(paises) != 1 or None in paises:
            return None
        pais = paises.pop()
        valores = [e.get("value") for e in entradas]
        if not all(isinstance(v, int | float) for v in valores):
            return None
        anos = [int(e["year"]) if str(e.get("year")).isdigit() else None for e in entradas]
        candidatos[pais] = (valores, anos)
        operacoes.add(resultado["operation"])
    if len(operacoes) != 1 or len(candidatos) < 2:
        return None
    if set(candidatos) != set(_paises_da_pergunta(state)):
        return None
    try:
        selecao = operations.selecionar(operacoes.pop(), candidatos, criterio)
    except operations.OperacaoInvalida:
        return None
    if len(selecao.vencedores) != 1:
        return None
    vencedor = selecao.vencedores[0]
    return (
        f"Server verdict: under the question's criterion ({criterio}), the answer is "
        f"{vencedor}. State this conclusion and do not write that another candidate wins."
    )


def _periodo_do_calculo(state: ESGQueryState, content: dict) -> str | None:
    """The period a calculation covers, when the data do not fill the window the
    question asks for: "the last decade" (ADR 462) or years it names (ADR 470).

    On a series that ends in 2023 the server averages 2016-2023 for "the last decade",
    and the model wrote "2014-2023". Which years are missing comes from the data tool."""
    janela = _janela_da_pergunta(state)
    if janela is None or not (janela["ultimos"] or referencias.confere_os_anos()):
        return None  # years the question names: only where the numbers are verified (C3)
    periodo = referencias.periodo_coberto(state, content.get("inputs_used") or [])
    if periodo is None:
        return None
    usado, faltam = periodo
    return (
        f"PERIOD: this result covers {usado}; the question's window also has {faltam}, "
        f"with no data. Write {usado} as the period, say once, in one short sentence, that "
        f"{faltam} has no data, and mention no other period."
    )


def _com_a_leitura_do_calculo(state: ESGQueryState, pending: dict, content: object) -> object:
    """O sentido de um cálculo do servidor e, no último, o vencedor (ADR 302).
    O período (ADR 462) diz-se em qualquer cálculo, também nos do modelo."""
    if not isinstance(content, dict) or content.get("error"):
        return content
    do_servidor = _MARCA_DO_CALCULO in str(pending.get("id"))
    notas = [
        n
        for n in (
            _periodo_do_calculo(state, content),
            _sentido_de_um_calculo(content) if do_servidor else None,
            _vencedor_dos_calculos(state, pending, content) if do_servidor else None,
        )
        if n
    ]
    if not notas:
        return content
    return {**content, "server_reading": " ".join(notas)}


def _selecao_de_um_ano(state: ESGQueryState) -> str | None:
    """A escolha de uma resposta que É um ano, declarada pelo servidor (ADR 304).

    Medido no D-07 ("qual foi o ano com maior perda de floresta primária na
    Etiópia?"): duas corridas com a MESMA resposta — "foi {v1}", v1 = ETH/2023,
    `field: "year"` — e uma passou e a outra não, porque numa o modelo preencheu
    o `answer_selects` e na outra não. O conteúdo era idêntico; o que variava era
    um campo que o modelo preenche quando calha.

    O critério do Contextualizador não serve aqui: em três leituras desta
    pergunta deu vazio uma vez e `largest_decrease` duas — e "maior perda" é o
    valor MAIS ALTO de uma série de perdas, não a maior queda. Então isto não
    depende dele.

    Uma resposta com UMA citação, e essa citação um ANO, só pode estar a eleger
    esse ano. O servidor confirma nos dados que é um extremo da série — o máximo
    ou o mínimo — antes de o declarar; um ano que não é extremo de nada não é a
    resposta a um superlativo, e aí não se declara coisa nenhuma."""
    citados = [c for c in (state.get("cited_values") or []) if isinstance(c, dict)]
    anos_citados = [c for c in citados if c.get("field") == "year"]
    if len(anos_citados) != 1:
        return None
    citado = anos_citados[0]
    pais, ano = citado.get("country_code"), str(citado.get("year") or "")
    if not pais or not ano.isdigit():
        return None
    # O ano E a quantidade do MESMO ponto ("foi {v1}, com {v2} hectares") são
    # uma escolha só — medido no D-07, uma corrida em três tinha esta forma e
    # falhava. Uma citação de OUTRO ponto já é uma lista, e aí não se declara.
    if any(
        (c.get("country_code"), str(c.get("year") or "")) != (pais, ano) or c.get("inputs")
        for c in citados
    ):
        return None
    series = _series_buscadas(state, [str(pais)])
    if len({indicador for _, indicador, _, _ in series}) != 1:
        return None
    valores = {
        str(a): float(v) for _, _, _, por_ano in series for a, v in por_ano.items() if v is not None
    }
    if ano not in valores or len(valores) < 2:
        return None
    extremos = {max(valores.values()), min(valores.values())}
    if valores[ano] not in extremos or list(valores.values()).count(valores[ano]) > 1:
        return None
    logger.info(
        "answer_selects_set_by_server",
        extra={
            "trace_id": state["trace_id"],
            "year": ano,
            "placeholder": citado.get("placeholder"),
        },
    )
    return citado.get("placeholder")


def _o_extremo_da_serie(state: ESGQueryState, valores: dict[str, dict[str, object]]) -> str | None:
    """A nota de uma pergunta "em que ano foi o mais alto/baixo", de UM país (ADR 399).

    Medido no HD-20 ("¿en qué año fue mayor la producción de electricidad renovable
    en Chile?"), 1 de 3 corridas: "fue mayor en 2021, con 48.082 %", e o certo é
    1992 (82,7 %). A culpa era do servidor: a pergunta não nomeia ano, e a nota do
    ano mais recente dizia "the answer is the most recent value: CHL 48.08 in
    2021" — o contrário do que a pergunta pede. O modelo obedeceu.

    O servidor tem a série inteira e lê o extremo ele próprio; o modelo cita-o.
    Só com UM país: com vários, "qual tem a mais alta" compara países no ano mais
    recente de cada um, e essa nota continua a ser a certa."""
    criterio = _criterio_declarado(state)
    if criterio not in ("highest", "lowest") or len(valores) != 1:
        return None
    pais, serie = next(iter(valores.items()))
    pontos = {
        a: float(v)
        for a, v in serie.items()
        if a.isdigit() and int(a) <= _ano_corrente() and isinstance(v, (int, float))
    }
    if len(pontos) < 2:
        return None
    alvo = max(pontos.values()) if criterio == "highest" else min(pontos.values())
    anos = sorted(a for a, v in pontos.items() if v == alvo)
    palavra = "highest" if criterio == "highest" else "lowest"
    citar = (
        "Write that value and its year."
        if _numeros_em_prosa()
        else f'Cite that point (field "value", year "{anos[0]}") and write its year as {{v1:year}}.'
    )
    return (
        f"The question asks when the value was {palavra}, not for the latest one: over the "
        f"whole series fetched for {pais} ({min(pontos)}–{max(pontos)}), the {palavra} is "
        f"{alvo} in {' and '.join(anos)}. {citar} Do not answer with the most recent year."
    )


def _com_o_ano_comum_mais_recente(state: ESGQueryState, content: dict) -> dict:
    """A nota do ano quando a pergunta não nomeia ano NENHUM (ADR 316).

    A regra "o servidor decide o fim, desde que esteja actualizado" só tinha
    janelas a quem se aplicar: um ano declarado (ADR 296) ou uma operação que só
    existe no tempo (ADR 301). Uma pergunta sem ano nenhum ficava ao critério do
    modelo. Medido no D-09 ("quanto emite a Polónia por cada milhão de dólares
    de PIB?"): seis corridas com 2024, a sétima com 2023 — e a frase dizia
    "(ano mais recente disponível, 2023)".

    Dizer e não corrigir, por isso: o ano vai POR EXTENSO na frase, e trocar as
    moradas no fim deixava o número de 2024 debaixo de uma frase que diz 2023.

    O ano é o mais recente COMUM a todas as séries buscadas até aqui —
    numerador e denominador têm de ser do mesmo ano —, nunca além de hoje."""
    if _ANO_NA_PERGUNTA.search(_pergunta_do_turno(state)):
        return content
    resultados = {**(state.get("tool_call_results") or {}), "_agora": content}
    por_serie: dict[tuple[str, str], set[str]] = {}
    valores: dict[str, dict[str, object]] = {}
    for resultado in resultados.values():
        if not isinstance(resultado, dict) or resultado.get("error"):
            continue
        for b in resultado.get("bundles") or []:
            if not isinstance(b, dict) or not isinstance(b.get("values"), dict):
                continue
            chave = (str(b.get("indicator_code")), str(b.get("country_code")))
            por_serie.setdefault(chave, set()).update(
                str(a) for a, v in b["values"].items() if v is not None
            )
            valores.setdefault(str(b.get("country_code")), {}).update(
                {str(a): v for a, v in b["values"].items() if v is not None}
            )
    # Só com DOIS indicadores ou mais — numerador e denominador têm de ser do
    # mesmo ano. Com um indicador e vários países, a resposta certa pode ser o
    # ano mais recente de CADA um, e essa decisão já tem dono (ADR 206).
    if len({indicador for indicador, _ in por_serie}) < 2:
        extremo = _o_extremo_da_serie(state, valores)
        if extremo is not None:
            return {**content, "server_note": extremo}
        # Um indicador só: o mais recente de CADA país (ADR 319). Medido no
        # L-03 ("qual é a taxa de desemprego da África do Sul?"): a resposta
        # usou 2023 com dados até 2025. Por país e não comum: numa consulta a
        # vários, o dado mais novo de cada um é o mais útil.
        ultimos = {
            pais: max(a for a in anos if a.isdigit() and int(a) <= _ano_corrente())
            for (_, pais), anos in sorted(por_serie.items())
            if any(a.isdigit() and int(a) <= _ano_corrente() for a in anos)
        }
        if not ultimos:
            return content
        # Com o VALOR, e não só o ano (ADR 395): a nota antiga só falava do ano,
        # e nas perguntas sem ano o modelo citava às vezes o ano como valor
        # ("a esperança de vida é de 2024 anos", 6 de 31 consultas sem ano).
        lista = ", ".join(
            f"{pais} {valores.get(pais, {}).get(ano)} in {ano}" for pais, ano in ultimos.items()
        )
        return {
            **content,
            "server_note": (
                f"The question names no year, so the answer is the most recent value for "
                f"each country: {lista}. The reader asked for that VALUE"
                + (
                    # Na condição (2) não há marcadores (ADR 397).
                    ": write it, and its year. "
                    if _numeros_em_prosa()
                    else ': cite it with field "value" and its year in "year". If you also '
                    "state the year, cite it as a part such as {v1:year}. "
                )
                + "Do not cite an earlier year as if it were the latest."
            ),
        }
    comuns = set.intersection(*por_serie.values())
    comuns = {a for a in comuns if a.isdigit() and int(a) <= _ano_corrente()}
    if not comuns:
        return content
    ultimo = max(comuns)
    return {
        **content,
        "server_note": (
            f"The question names no year, so the answer must use the most recent year with "
            f"data in every series fetched so far: {ultimo}. Do not cite an earlier year as "
            f"if it were the latest."
        ),
    }


def _chamada_deste_turno(state: ESGQueryState, call_id: str) -> bool:
    """A chamada está nas mensagens deste turno, as únicas que o modelo vê."""
    return any(
        tool_call.get("id") == call_id
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in message.get("tool_calls") or []
    )


async def execute_tool(state: ESGQueryState) -> ESGQueryState:
    pending = state["pending_tool_call"]
    if pending is None:
        raise ValueError("execute_tool called without a pending_tool_call")

    # Normalizado ANTES da assinatura: duas chamadas que só diferem num `year`
    # que vai ser descartado são a MESMA chamada, e a deduplicação deve vê-lo.
    pending = {**pending, "arguments": _sem_o_ano_que_a_pergunta_nao_nomeia(state, pending)}

    # Normalmente o modelo lê o mesmo que entra no estado. A repetição é a
    # excepção: os dados ficam, e o que ele lê é uma morada para eles (ADR 232).
    para_o_modelo: dict | None = None

    # Inicializado AQUI e não no ramo do dispatch: a repetição e o tecto do
    # survey devolvem sem chamar ferramenta nenhuma, e deixavam a variável por
    # definir — um NameError no caminho que um turno repetido percorre.
    tool_latency = dict(state.get("tool_latency") or {})

    signature = _tool_call_signature(pending["name"], pending["arguments"])
    signatures = state["tool_call_signatures"]
    first_call_id = signatures.get(signature)

    if first_call_id and not _chamada_deste_turno(state, first_call_id):
        # Uma chamada de um turno ANTERIOR não é uma repetição: as mensagens
        # recomeçam em cada turno e o modelo não a vê, por desenho (o histórico
        # só chega ao Contextualizador e ao `explain_previous_answer`, ADR 69).
        # Devolver-lhe a morada dela fê-lo repetir até ao bloqueio e acabar a
        # recitar o id ao leitor (uso real, 2026-12-10, ADR 442). Corre outra
        # vez: o `worldbank` serve-a da cache, sem ir à API.
        first_call_id = None
    earlier_result = _stored_result(state, first_call_id) if first_call_id else None
    if isinstance(earlier_result, dict) and earlier_result.get("error"):
        # Um ERRO não é um resultado a reaproveitar (ADR 385). Medido no HM2-07:
        # o `compare_indicator_coverage` falhou por os códigos ainda não estarem
        # resolvidos, o modelo resolveu-os e repetiu a chamada — e recebeu o
        # MESMO erro guardado, três vezes, até a resposta sair com uma lacuna.
        # Repetir depois de corrigir a pré-condição é o comportamento certo; os
        # travões do orçamento continuam a impedir um ciclo de erros.
        earlier_result = None

    if earlier_result is not None:
        # Same tool + arguments already called this conversation. A repetição
        # não devolve os DADOS outra vez — devolve uma morada para eles.
        #
        # Devolvia, e o aviso ia como uma chave `note` no meio de um JSON
        # grande. Medido ao vivo (ADR 232): três chamadas distintas repetidas
        # DOZE vezes num só turno, até esgotar as dezasseis iterações, com o
        # modelo a receber `duplicate_call_reused` em cada uma e a insistir.
        # Enquanto repetir for recompensado com os dados, repetir é gratuito.
        #
        # O resultado continua guardado sob o id DESTE turno (abaixo), pelo que
        # uma citação contra ele continua a resolver — o que muda é só o que o
        # modelo lê.
        logger.warning(
            "execute_tool_duplicate_call_reused",
            extra={"trace_id": state["trace_id"], "tool_name": pending["name"]},
        )
        # Os DADOS para o estado (uma citação contra este id tem de resolver), o
        # PONTEIRO para o modelo.
        content = {**earlier_result, "note": "duplicate_call_reused"}
        repetidas = state.get("duplicate_signatures") or {}
        vezes = repetidas.get(signature, 0) + 1
        if vezes > MAX_REPETICOES_PERDOADAS:
            # BLOQUEADA. Avisar não chega: medido a 2026-10-23, uma pergunta
            # derivada repetiu a MESMA chamada treze vezes, cada uma a receber
            # "STOP, já pediste isto", e continuou. A partir daqui a chamada
            # deixa de devolver o resultado — devolve um erro, que é a única
            # coisa a que o modelo muda de comportamento (ADR 245).
            bloqueio = {
                "error": "call_blocked_for_this_turn",
                "message": (
                    f"{pending['name']} with these exact arguments is now BLOCKED for "
                    f"this turn: you have asked for it {vezes} times and the result "
                    f"has not changed once. It is in the tool result for "
                    f"{first_call_id}. Answer with what you have, or ask for something "
                    "different — this call will keep returning this error."
                ),
            }
        # Os DADOS continuam no estado (uma citação contra este id tem de
        # resolver); o que muda é o que o modelo lê.
        para_o_modelo = (
            bloqueio
            if vezes > MAX_REPETICOES_PERDOADAS
            else {
                "note": "duplicate_call_reused",
                "repeated_times": vezes,
                "already_fetched_in": first_call_id,
                "message": (
                    f"STOP. You have called {pending['name']} with exactly these arguments "
                    f"{vezes} time(s) already in this conversation. The result is in the "
                    f"tool result for {first_call_id} and it has not changed — calling "
                    "again returns this same message and nothing else. Submit your answer "
                    "with what you already have, or ask for something DIFFERENT (another "
                    "indicator, country or year range). Do not repeat this call."
                    if vezes >= 2
                    else (
                        f"You already called {pending['name']} with exactly these arguments "
                        f"in this conversation, and its result is in the tool result for "
                        f"{first_call_id} — it has not changed and calling again will not "
                        "change it. Use what you already have: cite it by that id, or "
                        "run_analysis over it, or submit_final_answer."
                    )
                ),
            }
        )
        _marca_no_trace(f"{pending['name']} (repetida)", pending["arguments"], para_o_modelo)
        updates: dict = {
            "duplicate_calls": (state.get("duplicate_calls") or 0) + 1,
            "duplicate_signatures": {**repetidas, signature: vezes},
        }
        survey_cap_reached = False
    elif (
        pending["name"] == _CORPUS_TOOL_NAME
        and _fruitless_corpus_searches(state) >= MAX_FRUITLESS_CORPUS_SEARCHES
    ):
        # Intercepted before dispatch, like the survey cap: another embedding
        # call and another rerank would return the same nothing. What the model
        # is missing is not a better query — it is being told to STOP, which no
        # empty result had said (ADR 184).
        logger.warning(
            "execute_tool_corpus_search_exhausted",
            extra={
                "trace_id": state["trace_id"],
                "cap": MAX_FRUITLESS_CORPUS_SEARCHES,
            },
        )
        await _record_audit_event(
            state["trace_id"],
            "corpus_search_exhausted",
            {"cap": MAX_FRUITLESS_CORPUS_SEARCHES, "requested": pending["arguments"]},
        )
        content = {
            "error": "corpus_does_not_cover_this",
            "message": (
                "The reports this system holds have already been searched and cover "
                "nothing relevant to this question. Rephrasing the query will return "
                "the same nothing: the corpus does not hold the material, which is a "
                "fact about the corpus, not about your wording. Do NOT search again. "
                "Call submit_final_answer now: answer from your own knowledge if you "
                "have it, and list those claims in unsupported_parts so the reader is "
                "told the answer rests on no source here."
            ),
        }
        updates = {}
        signatures = {**signatures, signature: pending["id"]}
        survey_cap_reached = False
    elif escolhidos := _pais_escolhido_de_memoria(state, pending):
        # Antes do despacho, como os tectos: os dados de um país que a pergunta não
        # nomeia nunca entram no estado, logo nunca podem ser citados (ADR 456).
        logger.warning(
            "execute_tool_country_not_named",
            extra={"trace_id": state["trace_id"], "countries": escolhidos},
        )
        intents = getattr(state.get("rewritten"), "intents", None) or []
        descrito = (intents[-1].text_en or intents[-1].text) if intents else "the question"
        content = {
            "error": "country_not_named",
            "message": tools_registry.NOTA_PAIS_DESCRITO.format(
                phrase=descrito,
                chosen_part=f", and {', '.join(escolhidos)} would be a choice from memory",
            ),
        }
        updates = {}
        signatures = {**signatures, signature: pending["id"]}
        survey_cap_reached = False
    elif nao_resolvidos := _codigos_nao_resolvidos(state, pending):
        # Interceptado antes do despacho, como os outros dois tectos: a chamada
        # nunca sai do processo. A mensagem é a que as três tools davam.
        logger.warning(
            "execute_tool_unresolved_indicator_code",
            extra={"trace_id": state["trace_id"], "tool_name": pending["name"]},
        )
        content = {
            "error": "unresolved_indicator_code",
            "message": (
                f"{nao_resolvidos!r} was not returned by resolve_indicators_in_question "
                "in this conversation. Call that tool first and use one of its candidate "
                "codes verbatim — never type an indicator code from memory."
            ),
        }
        updates = {}
        signatures = {**signatures, signature: pending["id"]}
        survey_cap_reached = False
    elif pending["name"] == _SURVEY_TOOL_NAME and (
        _survey_call_count(state) >= MAX_SURVEY_CALLS_PER_CONVERSATION
        or _many_countries_already_in_play(state["tool_call_results"])
    ):
        # Intercepted BEFORE dispatch, unlike the resolve_* clarification
        # below (which inspects a result the tool already produced): the
        # whole point here is not to spend another ~80 API calls first.
        logger.warning(
            "execute_tool_survey_cap_reached",
            extra={"trace_id": state["trace_id"], "cap": MAX_SURVEY_CALLS_PER_CONVERSATION},
        )
        await _record_audit_event(
            state["trace_id"],
            "survey_cap_reached",
            {"cap": MAX_SURVEY_CALLS_PER_CONVERSATION, "requested": pending["arguments"]},
        )
        opcoes = _survey_clarification_codes(state["tool_call_results"])
        updates = {}
        signatures = {**signatures, signature: pending["id"]}
        # Uma pergunta com UMA opção não é uma escolha (uso real: "Espanha" sozinha,
        # e depois cinco vezes). Aí o modelo responde com o que já tem.
        survey_cap_reached = len(opcoes) >= 2
        content = {
            "error": "too_many_surveys",
            "message": (
                f"At most {MAX_SURVEY_CALLS_PER_CONVERSATION} countries can be surveyed in "
                "one answer. "
                + (
                    "The user is being asked to choose the country instead. Do not retry "
                    "this tool for another country; wait for the user's choice."
                    if survey_cap_reached
                    else "Answer with the countries already surveyed, and say this one was "
                    "not. Do not retry this tool for another country."
                )
            ),
        }
    else:
        survey_cap_reached = False
        # Cronometrada POR FERRAMENTA (ADR 263). A §7.2 promete "decomposição de
        # latência por passo" e não existia nenhuma: o tempo de resposta era um
        # número indiferenciado — modelo, API do Banco Mundial, reranker e
        # sandbox somados.
        #
        # Porque importa, e não é só completude: a avaliação corre com
        # `CACHE_ENABLED=false` (§7.2, para medir o pipeline e não o nosso
        # Redis), pelo que CADA chamada de dados vai à fonte ao vivo. Produção
        # corre com o cache LIGADO. Sem saber quanto do tempo é API, não há como
        # dizer o que um utilizador espera de facto — e o número a frio
        # sobrestima-o por uma margem que ninguém sabia quantificar.
        inicio_da_ferramenta = time.perf_counter()
        try:
            tool_fn = TOOL_DISPATCH[pending["name"]]
            result: ToolResult = await _executar_com_nome(
                pending["name"], tool_fn, pending["arguments"], state
            )
        except Exception as exc:  # noqa: BLE001 - never let a tool bug crash the whole graph
            logger.error(
                "execute_tool_unexpected_error",
                extra={
                    "trace_id": state["trace_id"],
                    "tool_name": pending["name"],
                    "error": str(exc),
                },
            )
            await _record_audit_event(
                state["trace_id"],
                "tool_execution_error",
                {"tool_name": pending["name"], "error": f"{type(exc).__name__}: {exc}"},
            )
            content = {
                "error": "tool_execution_error",
                "message": f"{pending['name']} failed unexpectedly: {exc}",
            }
            updates = {}
        else:
            # A fronteira em que um resultado entra no estado, e o estado é
            # serializado para Postgres pelo checkpointer do LangGraph — código
            # que não é nosso e cujas colunas não podemos tipar. Um NUL no
            # resultado rebentava essa escrita e matava o turno (ADR 179).
            content = sanitize.without_nuls(result.content)
            updates = sanitize.without_nuls(result.state_updates)
        signatures = {**signatures, signature: pending["id"]}
        # Acumulado por NOME e não por chamada: uma pergunta derivada chama o
        # `fetch_indicator_data` várias vezes, e o que se quer reportar é quanto
        # tempo aquele passo custa no total do turno.
        decorrido = time.perf_counter() - inicio_da_ferramenta
        tool_latency[pending["name"]] = round(tool_latency.get(pending["name"], 0.0) + decorrido, 3)

    if pending["name"] == "resolve_indicators_in_question" and isinstance(content, dict):
        content = _resolvido_pela_conversa(state, content)
    messages = [
        *state["messages"],
        llm_agent.tool_result_message(
            pending["id"],
            _com_numeros_legiveis(
                state,
                _com_a_lingua_da_resposta(
                    state,
                    pending,
                    _com_a_nota_da_premissa(
                        state,
                        pending,
                        _com_a_nota_da_normalizacao(
                            state,
                            pending,
                            _com_o_extremo(
                                state,
                                _com_a_nota_do_servidor(
                                    state,
                                    _com_o_que_nao_se_faz_aqui(
                                        state,
                                        _com_a_leitura_do_calculo(
                                            state,
                                            pending,
                                            _com_a_nota_da_referencia(
                                                pending,
                                                _without_server_only_keys(para_o_modelo or content),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]
    pending_tool_call = None
    token_usage = state["token_usage"]

    if survey_cap_reached:
        # Same "forced, not offered" discipline as the resolve_* path
        # below — the model never gets a turn to decide whether to press
        # on country by country. Options are the countries already
        # surveyed (real results it can still answer from), never
        # model-authored text.
        forced_call = ToolCallRequest(
            id=_id_de_chamada(pending["id"], "forced-clarify"),
            name="ask_user_to_clarify",
            arguments={
                "clarification_type": "topic_broad",
                "options": [
                    {
                        "value": code,
                        "label": resolution.localized_country_name(code, state.get("locale")),
                    }
                    for code in _survey_clarification_codes(state["tool_call_results"])
                ],
            },
        )
        messages = [*messages, llm_agent.assistant_tool_call_message(forced_call)]
        pending_tool_call = {
            "id": forced_call.id,
            "name": forced_call.name,
            "arguments": forced_call.arguments,
        }
    elif (
        pending["name"] in ("list_catalog_indicators", _SURVEY_TOOL_NAME)
        and isinstance(content, dict)
        and content.get("choose_theme")
    ):
        # O modelo pediu o catálogo sem tema: o servidor não escolhe um pela
        # pessoa, nem lhe despeja os oitenta. Pergunta-lhe qual, com os temas
        # como opções, e a escolha volta com a lista desse tema (ADR 440).
        forced_call = ToolCallRequest(
            id=_id_de_chamada(pending["id"], "forced-theme"),
            name="ask_user_to_clarify",
            arguments={
                "clarification_type": "catalog_theme",
                # O levantamento de um país espera pelo tema: o servidor fá-lo
                # depois da escolha, sem ida ao modelo (ADR 442).
                **(
                    {"survey_country": content["country_code"]}
                    if pending["name"] == _SURVEY_TOOL_NAME and content.get("country_code")
                    else {}
                ),
                "options": [
                    {"value": ident, "label": catalog.get(f"theme_{ident}", state.get("locale"))}
                    for ident in indicator_themes.THEME_IDS.values()
                ],
            },
        )
        messages = [*messages, llm_agent.assistant_tool_call_message(forced_call)]
        pending_tool_call = {
            "id": forced_call.id,
            "name": forced_call.name,
            "arguments": forced_call.arguments,
        }
    elif pending["name"] in _CLARIFICATION_TYPE_BY_TOOL:
        mention = _first_unconfident_mention(content, state=state)
        if mention is not None and not (mention.get("candidates") or []):
            # SEM candidatos não há escolha: a clarificação sairia só com
            # "nenhuma destas opções", que é um beco — o utilizador só pode
            # dizer o que o sistema já sabe. Observado em uso real (ADR 242),
            # logo a seguir a o patamar semântico passar a descartar candidatos
            # abaixo do piso: a frase não casa com indicador nenhum, e isso
            # é uma resposta, não uma pergunta.
            logger.info(
                "clarification_skipped_no_candidates",
                extra={"trace_id": state["trace_id"], "phrase": mention.get("phrase")},
            )
            mention = None
        if mention is not None and mention.get("documents_only_note"):
            # O pedido não tem indicador: a resposta vem dos documentos, e a
            # pesquisa não precisa de país (ADR 352). Medido no I-03: "Amazónia"
            # forçava um menu com Ilha de Man, Alemanha e Emirados — erros de
            # escrita prováveis de um nome que não é de país nenhum.
            logger.info(
                "clarification_skipped_documents_only",
                extra={"trace_id": state["trace_id"], "phrase": mention.get("phrase")},
            )
            mention = None
        if mention is not None and _asks_which_indicator(state, mention):
            # A ambiguidade É a pergunta: o menu seria circular — pedia que
            # se escolhesse aquilo que se estava a perguntar — e chegou a
            # oferecer um indicador sem um único dado para o país. Aqui o
            # modelo decide, e tem `compare_indicator_coverage` para isso
            # (ADR 143). Só acontece quando o Contextualizador marcou a
            # intenção; com o prompt antigo, o campo é sempre False e o
            # comportamento é o de antes.
            logger.info(
                "clarification_skipped_question_is_the_ambiguity",
                extra={"trace_id": state["trace_id"]},
            )
            mention = None
        if mention is not None:
            # Forced, not offered: the model never gets a turn to decide
            # whether to ask here — the assistant tool_call is synthesized
            # so the message history stays valid for the next LLM call
            # (a "tool" message must always answer a preceding "assistant"
            # tool_calls entry), exactly as if the model had chosen this
            # itself. See _CLARIFICATION_TYPE_BY_TOOL for why this isn't
            # left to the prompt.
            if pending["name"] == "resolve_indicators_in_question":
                mention = _mencao_do_utilizador(state, mention)
            elif pending["name"] == "resolve_countries_in_question":
                mention = _mencao_do_pais(state, mention)
            forced_call, translation_tokens = await _forced_clarification_call(
                pending["name"], pending["id"], mention, state.get("locale"), state["trace_id"]
            )
            if pending["name"] == "resolve_indicators_in_question" and (
                palavra := _palavra_do_utilizador(
                    str(state.get("raw_message") or ""),
                    str(forced_call.arguments.get("mention") or ""),
                    [str(o.get("label") or "") for o in forced_call.arguments.get("options") or []],
                )
            ):
                # O Contextualizador às vezes não extrai o indicador, e então não
                # há frase original (medido: "emissões" saía "emissions"). As
                # opções já vêm na língua do utilizador; a palavra comum que está
                # na pergunta é a dele.
                forced_call = forced_call._replace(
                    arguments={**forced_call.arguments, "mention": palavra}
                )
            messages = [*messages, llm_agent.assistant_tool_call_message(forced_call)]
            pending_tool_call = {
                "id": forced_call.id,
                "name": forced_call.name,
                "arguments": forced_call.arguments,
            }
            if translation_tokens:
                token_usage = {
                    **token_usage,
                    "clarification_translation": token_usage.get("clarification_translation", 0)
                    + translation_tokens,
                }

    # Os tokens de uma FERRAMENTA, que a chave explícita abaixo descartava
    # (ADR 263). O `run_analysis` gera o código com uma chamada ao LLM e grava
    # os seus tokens em `state_updates` (ADR 111); o `token_usage` local é
    # construído do estado mais a tradução da clarificação, e por vir DEPOIS do
    # `**updates` sobrescrevia-os em silêncio.
    #
    # Consequência medida: numa pergunta derivada o custo em tokens era
    # reportado sem a geração de código — a chamada mais cara do turno, com
    # mediana de 46s (ADR 111). A §7.2 reportava tokens a menos e ninguém o
    # podia ver, porque o número que faltava nunca chegou ao estado.
    #
    # A fusão é segura nesta direcção: as duas versões partem do MESMO
    # `state["token_usage"]`, pelo que as chaves comuns têm o mesmo valor e cada
    # lado só acrescenta a sua.
    if updates.get("token_usage"):
        token_usage = {**updates["token_usage"], **token_usage}

    return {
        **state,
        **updates,
        "messages": messages,
        "tool_latency": tool_latency,
        "tool_call_results": {**state["tool_call_results"], pending["id"]: content},
        "tool_call_signatures": signatures,
        "pending_tool_call": pending_tool_call,
        "token_usage": token_usage,
    }


def _codes_after_clarification(
    state: ESGQueryState, clarification, chosen_value: str | None
) -> list[str]:
    """Narrows the anti-hallucination gate once the user has spoken.

    resolve_indicators_in_question adds EVERY candidate it surfaced to
    resolved_indicator_codes, which is what lets fetch_indicator_data
    accept a code at all. That is right while a mention is unresolved, but
    stops being right the moment a clarification settles it: options the
    user did not pick were actively rejected, and the gate would still let
    the agent fetch one of them. Observed live — a question about
    pollution and poverty left six codes allowed, of which the user had
    chosen two.

    Declining every option (NONE_OF_THESE_VALUE, or a resume outside the
    offered set) removes all of them: nothing there was accepted. Nothing
    is lost permanently either way — re-resolving the phrase puts a code
    back, which is the correct path if the agent really needs it.

    Country clarifications pass through untouched: only indicator codes
    are gated."""
    allowed = list(state.get("resolved_indicator_codes", []))
    if clarification.type != "indicator_ambiguous":
        return allowed
    rejected = {
        option.value
        for option in clarification.options
        if option.value != chosen_value and option.value != NONE_OF_THESE_VALUE
    }
    return [code for code in allowed if code not in rejected]


def _declined_mentions(state: ESGQueryState, clarification) -> list[dict]:
    """The mentions whose whole candidate set the user just rejected.

    ADR 44 wanted unmatched fragments recorded instead of vanishing, and
    proposed detecting them as "zero candidates" in the resolution
    cascade. Measured on the 78-case multilingual set, that premise does
    not hold: the semantic tier always returns something, and the scores
    do not separate — the lowest genuine positive is 0.347 while the
    highest out-of-domain negative is 0.393. No floor can tell them
    apart, and every floor that rejects the negative also rejects five
    legitimate cases, all of them non-English.

    So the fragment is recorded where the answer is certain instead of
    estimated: the person who asked looked at the candidates and said
    none of them fit. No threshold is involved.

    The clarification carries option values (indicator codes), not the
    phrase, so the phrase is recovered the same way _codes_after_
    clarification recovers the rejected codes — through the resolution
    results that tagged each phrase with its candidates and request.

    Vale para INDICADORES e para PAÍSES. A primeira versão só tratava
    `indicator_ambiguous`, e o caso que isso deixava passar é o mais nítido de
    todos: medido pelo arnês (ADR 182), "What is the Gini index of Wakanda?"
    foi respondido corretamente — "I cannot find a country called Wakanda" — e
    o `unmatched_mentions` ficou VAZIO. O comportamento estava certo e a
    telemetria não, o que é pior do que parece: é esse campo que a triagem lê
    para saber o que o sistema não consegue nomear.

    Não há contaminação entre os dois tipos: a correspondência é por CONJUNTO
    de códigos, e os candidatos de um indicador nunca são um subconjunto das
    opções de país."""
    if clarification.type not in ("indicator_ambiguous", "country_ambiguous"):
        return []
    offered = {
        option.value for option in clarification.options if option.value != NONE_OF_THESE_VALUE
    }
    declined = []
    for turn_results in [state["tool_call_results"], *(state.get("history_call_results") or [])]:
        for result in turn_results.values():
            for mention in result.get("mentions") or []:
                codes = {c["code"] for c in mention.get("candidates") or []}
                if codes and codes <= offered:
                    entry = {"phrase": mention.get("phrase"), "request": mention.get("request")}
                    if entry not in declined:
                        declined.append(entry)
    return declined


async def ask_user_to_clarify(state: ESGQueryState) -> ESGQueryState:
    pending = state["pending_tool_call"]
    if pending is None:
        raise ValueError("ask_user_to_clarify called without a pending_tool_call")

    clarification = build_clarification_request(
        pending["arguments"], state["trace_id"], locale=state.get("locale")
    )
    await record_clarification_offered(state["trace_id"], state["thread_id"], clarification)
    resumed_value = interrupt(clarification.model_dump())

    # A resume outside the offered set (bad client, direct API call bypassing
    # the UI) is reported back to the model like NONE_OF_THESE_VALUE, never
    # raised — this is API-exposed input, not a value the UI can guarantee.
    # The raw resumed_value is never echoed into the LLM's context unvalidated.
    declined_everything = False
    chosen_value: str | None = None
    # O VALOR CANÓNICO, não o texto cru: o utilizador pode ter escrito a
    # etiqueta ou a posição ("o segundo"), e o que segue daqui para a frente —
    # a auditoria, o portão dos códigos, o resultado que o modelo lê — tem de
    # ser sempre o valor (ADR 224).
    escolhido = resolve_resumed_choice(clarification, resumed_value)
    if escolhido is None:
        logger.warning(
            "clarification_resume_value_invalid",
            extra={"trace_id": state["trace_id"], "thread_id": state["thread_id"]},
        )
        declined_everything = True
        content = _DECLINED_CLARIFICATION_CONTENT
    else:
        await record_clarification_chosen(state["trace_id"], state["thread_id"], escolhido)
        if escolhido == NONE_OF_THESE_VALUE:
            declined_everything = True
            content = _DECLINED_CLARIFICATION_CONTENT
        else:
            chosen_value = escolhido
            content = {"chosen_value": escolhido}
            tema = indicator_themes.theme_by_id(escolhido)
            pais_do_levantamento = pending["arguments"].get("survey_country")
            if clarification.type == "catalog_theme" and tema and pais_do_levantamento:
                content = {
                    "chosen_value": escolhido,
                    "theme": tema,
                    "survey_country": pais_do_levantamento,
                    "message": f"The server now fetches the {tema} indicators for this country.",
                }
            elif clarification.type == "catalog_theme" and tema:
                # A lista chega por aqui e não pelo `execute_tool`: leva a mesma
                # nota de língua que levaria lá (uso real: pergunta em português,
                # nomes em inglês).
                content = _com_a_lingua_da_resposta(
                    state,
                    {"name": "list_catalog_indicators"},
                    {"chosen_value": escolhido, **indicator_themes.theme_listing(tema)},
                )

    messages = [
        *state["messages"],
        llm_agent.tool_result_message(pending["id"], _without_server_only_keys(content)),
    ]
    unmatched = list(state.get("unmatched_mentions") or [])
    if declined_everything:
        for entry in _declined_mentions(state, clarification):
            if entry not in unmatched:
                unmatched.append(entry)

    return {
        **state,
        "messages": messages,
        "pending_tool_call": None,
        "unmatched_mentions": unmatched,
        "resolved_indicator_codes": _codes_after_clarification(state, clarification, chosen_value),
    }


def _e_um_calculo(resultado: object) -> bool:
    """Um resultado de ferramenta que é um CÁLCULO deste turno.

    Duas formas, e reconhecer só uma custou uma recusa errada (ADR 278): o
    `run_analysis` e o `compute` de um valor devolvem `output`, e o `compute`
    de uma SELECÇÃO devolve `values` — um mapa candidato -> número — sem
    `output` de topo, de propósito, para o modelo não endereçar um valor que
    não é de ninguém (ADR 267).

    Medido: com a selecção montada pelo servidor, o `calculation_retry`
    recusava a resposta com `computed_value_was_never_computed` porque não via
    cálculo nenhum no turno. A defesa está certa — existe para o modelo não
    dizer "calculei" sobre um número que inventou — e o que lhe faltava era
    saber que há duas assinaturas de cálculo, não uma."""
    if not isinstance(resultado, dict) or resultado.get("error"):
        return False
    return "output" in resultado or isinstance(resultado.get("values"), dict)


def _com_recusa(state: ESGQueryState, motivo: str) -> list[dict]:
    """A lista de recusas deste turno, com esta acrescentada (ADR 215).

    Guarda a RESPOSTA REJEITADA, não só o facto de ter havido recusa: é ela o
    "antes" do par que a H2c mede. O "depois" é o `status` final, que o relatório
    conhece — e é por isso que a persistência vive lá e não aqui, onde os nós de
    recusa são síncronos e não podem escrever na auditoria.
    """
    return [
        *(state.get("refusals") or []),
        {
            "reason": motivo,
            "rejected_answer": state.get("final_answer") or "",
            "at_iteration": state.get("iteration_count"),
        },
    ]


def _orphan_placeholders(state: ESGQueryState) -> list[str]:
    """Marcadores escritos na resposta que o servidor não vai preencher.

    O marcador é a ÚNICA forma de um número entrar na resposta (ADR 66/103), e um
    que o servidor não preenche chega ao leitor como um buraco no meio da frase.

    DUAS formas, e a primeira versão desta função só contava uma (ADR 205):

    - sem NENHUMA entrada em `cited_values` — o modelo esqueceu-se;
    - com uma entrada que NÃO RESOLVEU — a morada está errada.

    Eu tinha excluído a segunda com o argumento de que a morada está errada e não
    em falta, e que devolvê-la pediria ao modelo que adivinhasse qual. Errado na
    consequência: o buraco chega igual ao leitor, e é esta a forma em 100% das
    falhas residuais medidas do D-06, do M-07 e do K-01 — `field: "year"` que não
    resolve, ou um `year: "2013-2023"` onde a morada pede UM ano. E o modelo tem
    sempre uma saída que não exige adivinhar: reescrever a frase sem o marcador.
    """
    # `verifier.will_resolve` e NÃO a flag `unresolved`: essa é escrita pelo
    # verificador, que corre DEPOIS deste encaminhamento. Procurá-la aqui tornava
    # metade desta função código morto — zero disparos em mais de cem corridas
    # (ADR 211).
    from src.agents import verifier

    resultados = state.get("tool_call_results") or {}
    # NOMES dos dois lados: o padrão partilhado captura o nome sem as chavetas
    # (ADR 240), e comparar um com chavetas contra outro sem elas não casava
    # nada — tudo parecia órfão.
    preenchidos = {
        c.get("placeholder")
        for c in (state.get("cited_values") or [])
        if c.get("placeholder") and verifier.will_resolve(c, resultados)
    }
    escritos = set(value_refs.MARCADOR_NA_RESPOSTA.findall(state.get("final_answer") or ""))
    return sorted(f"{{{nome}}}" for nome in (escritos - preenchidos) | _repetidos(state, escritos))


def _repetidos(state: ESGQueryState, escritos: set[str]) -> set[str]:
    """Marcadores escritos com DUAS ou mais citações de campos diferentes.

    O servidor preenche um marcador com um valor só, e não sabe qual ocorrência
    é qual campo. Medido no HM2-02 (ADR 385): `{v1}` citado como nome do
    indicador, organização produtora e método de agregação, e a resposta dizia
    "its producer is Gini index". Recusa-se como um marcador por preencher."""
    moradas: dict[str, set] = {}
    for c in state.get("cited_values") or []:
        nome = c.get("placeholder")
        if nome in escritos:
            # A MORADA inteira e não só o campo (ADR 386): no HU2-01 o mesmo
            # `{v1}` citado para 1990, 2000, 2010 e 2020 saía "58.547" em todos.
            moradas.setdefault(nome, set()).add(
                (
                    c.get("field"),
                    c.get("country_code"),
                    c.get("indicator_code"),
                    str(c.get("year") or ""),
                )
            )
    return {nome for nome, m in moradas.items() if len(m) > 1}


# Os argumentos da `submit_final_answer` e o nome da própria ferramenta. São
# identificadores do esquema, iguais em qualquer língua: um texto para o leitor
# nunca os escreve. Medido no I-10 (ADR 357): o JSON da chamada desfez-se, e o
# `answer_text` levou consigo os outros campos e as notas do modelo ("…seems
# garbled. We must call submit_final_answer once only…") até ao utilizador.
#
# E o RÓTULO legível dos mesmos campos, com dois pontos (ADR 371). Medido no
# HI2-01: "Unsupported parts: nenhum — todas as afirmações factuais acima estão
# extraídas dos excertos" chegou ao leitor; a forma com underscore não casava.
# Os dois pontos são a condição: "this is out of scope" é uma frase legítima,
# "Out of scope: …" é um campo.
_ESQUEMA_DERRAMADO = re.compile(
    r"\b(?:answer_text|answer_selects|cited_values|cited_collections|unsupported_parts|"
    r"suggested_follow_ups|out_of_scope|selection_criterion|submit_final_answer)\b"
    r"|\b(?:unsupported parts|unservable requests|suggested follow[ -]?ups|cited values|"
    r"answer selects|out of scope|selection criterion)\s*:",
    re.IGNORECASE,
)


def _sem_o_esquema_derramado(texto: str) -> str:
    encontrado = _ESQUEMA_DERRAMADO.search(texto)
    return texto[: encontrado.start()].rstrip(" \n\t,;:{[\"'`") if encontrado else texto


def _non_numeric_declarations(state: ESGQueryState) -> list[str]:
    """Citações cujo `value` declarado não é um número.

    O esquema diz `type: "number"` e um esquema não é uma validação: o valor
    chega no JSON dos argumentos do modelo e já chegou como texto (ADR 183). A
    consequência é a mesma de um marcador órfão — `will_resolve` devolve False e
    o buraco chega ao leitor — mas a CAUSA é outra, e a mensagem do
    `placeholder_retry` diagnosticava-a como morada errada. A morada pode estar
    perfeita: o que falta é o número onde o modelo escreveu prosa.
    """
    from src.agents import verifier

    return [
        f"{{{c.get('placeholder')}}}"
        for c in (state.get("cited_values") or [])
        if c.get("placeholder") and verifier._declared_number(c.get("value")) is None
    ]


def _should_demand_the_missing_citations(state: ESGQueryState) -> bool:
    if state.get("placeholder_retry_done"):
        return False
    if state.get("terminal_reason") is not None:
        return False
    if not state.get("final_answer"):
        return False
    if state["iteration_count"] >= _orcamento(state):
        return False
    return bool(_orphan_placeholders(state))


# Palavra de escala que tem de vir a seguir a um número encontrado já dividido.
_ESCALA = {
    1e3: r"(thousand|mil)\b",
    1e6: r"(million|milhões|milhão|millones|millions)\b",
    1e9: r"(billion|mil milhões|bilhões|mil millones|milliards)\b",
}


# Os relatórios do corpus estão em inglês e escrevem os números pequenos por
# extenso: "an annual average loss of five percent of GDP" (HI2-01, ADR 376).
_POR_EXTENSO = {
    n: w
    for n, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
} | {30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}


def _formas_do_numero(valor: float) -> list[tuple[str, float]]:
    """As maneiras como um número aparece escrito num relatório, com a escala.

    Também o valor dividido por mil, milhão e mil milhões: o modelo declara às
    vezes 489000000 para "US$ 489 million" — e aí a palavra "million" tem de lá
    estar, senão o servidor escreveria 489 por 489 milhões."""
    formas: list[tuple[str, float]] = []
    for escala in (1.0, 1e3, 1e6, 1e9):
        v = valor / escala
        if v == 0 or abs(v) < 0.001:
            continue
        texto = f"{v:.6f}".rstrip("0").rstrip(".")
        formas += [(texto, escala), (texto.replace(".", ","), escala)]
        if abs(v) >= 1000 and float(v).is_integer():
            formas.append((f"{int(v):,}", escala))
        if float(v).is_integer() and int(v) in _POR_EXTENSO:
            formas.append((_POR_EXTENSO[int(v)], escala))
    return list(dict.fromkeys(formas))


def _numeros_dos_excertos(
    texto: str, citados: list[dict], resultados: dict, trace_id: str
) -> tuple[str, list[dict]]:
    """Um `{vN}` com um número de um relatório, conferido e escrito pelo servidor.

    Medido três vezes no HI2-01 (ADR 375): o modelo pôs "5 % do PIB" e "11,3 % em
    2019", que vêm do relatório, em `{v1}`…`{v4}` apontados para a pesquisa de
    documentos. Nenhum resolvia — só há números verificáveis nos resultados da
    API —, a recusa (ADR 357) mandava escrevê-los como texto, o modelo voltava a
    submeter igual, e as frases saíam da resposta.

    O servidor sabe decidir isto sem o modelo: se o número declarado está
    LITERALMENTE no texto de um excerto dessa pesquisa, escreve-o tal como o
    relatório o escreve e acrescenta a citação desse excerto à frase. Se não
    está, a citação fica como estava, e a recusa de antes trata dela."""
    restantes: list[dict] = []
    # Todos os excertos do turno, para a origem que não resolve: o modelo escreve
    # "search_esg_documents:call_1" em vez do id real (HI2-01 ao vivo, ADR 376), e
    # o número tem de estar num excerto de qualquer modo — é isso que se confere.
    todos = [
        e
        for r in resultados.values()
        if isinstance(r, dict) and isinstance(r.get("excerpts"), list)
        for e in r["excerpts"]
    ]
    for cited in citados:
        origem = str(cited.get("source_tool_call_id") or "")
        resultado = resultados.get(origem)
        excertos = (resultado or {}).get("excerpts") if isinstance(resultado, dict) else None
        if (
            excertos is None
            and resultado is None
            and (
                "search" in origem or not (cited.get("indicator_code") or cited.get("country_code"))
            )
        ):
            # Só quando a origem NÃO existe e é uma pesquisa (ou não tem morada de
            # dados): uma citação da API com o id errado repara-se pela morada.
            excertos = todos or None
        valor = cited.get("value")
        marcador = "{" + str(cited.get("placeholder")) + "}"
        if not excertos or not isinstance(valor, int | float) or marcador not in texto:
            restantes.append(cited)
            continue
        # A UNIDADE que o texto põe a seguir ao número tem de estar também no
        # excerto: um "5" solto apanhava "Figure 5" quando o relatório diz "five
        # percent" (HI2-01 ao vivo, ADR 376). E um inteiro de um só algarismo sem
        # unidade é ambíguo demais para se dar por conferido.
        depois = texto[texto.index(marcador) + len(marcador) :]
        em_percentagem = re.match(r"\s*(%|por ?cento|percent|per ?cent|pour ?cent)", depois, re.I)
        if not em_percentagem and float(valor).is_integer() and abs(float(valor)) < 10:
            restantes.append(cited)
            continue
        achado = None
        for excerto in excertos:
            corpo = excerto.get("text") or ""
            for forma, escala in _formas_do_numero(float(valor)):
                padrao = (
                    r"\b" + re.escape(forma) + r"\b"
                    if forma.isalpha()
                    else r"(?<![\d.,])" + re.escape(forma) + r"(?![\d])"
                )
                if escala != 1.0:
                    padrao += r"\s*" + _ESCALA[escala]
                if em_percentagem:
                    padrao += r"\s*(%|percent|per cent|por cento)"
                if m := re.search(padrao, corpo, flags=re.IGNORECASE):
                    achado = (m.group(0), excerto.get("id"))
                    break
            if achado:
                break
        if achado is None:
            restantes.append(cited)
            continue
        forma, eid = achado
        if em_percentagem:
            # O texto já traz a unidade a seguir ao marcador: só o número entra —
            # em algarismos, mesmo quando o relatório o escreve por extenso.
            numero = re.match(r"[\d.,]+", forma)
            forma = numero.group(0) if numero else f"{float(valor):g}"
        posicao = texto.index(marcador)
        texto = texto[:posicao] + forma + texto[posicao + len(marcador) :]
        if eid:
            fim = re.search(r"[.!?](\s|$)", texto[posicao:])
            corte = posicao + (fim.start() if fim else len(texto) - posicao)
            if not re.search(r"\[e\d+[^\]]*\]\s*$", texto[:corte]):
                texto = texto[:corte] + f" [{eid}]" + texto[corte:]
        logger.info(
            "excerpt_number_written_by_server",
            extra={"trace_id": trace_id, "placeholder": cited.get("placeholder"), "number": forma},
        )
    return texto, restantes


def _marcadores_de_excertos(state: ESGQueryState, orfaos: list[str]) -> list[str]:
    """Os marcadores órfãos cuja citação aponta para uma pesquisa de documentos."""
    resultados = state.get("tool_call_results") or {}
    nomes = {o.strip("{}") for o in orfaos}
    return [
        f"{{{c['placeholder']}}}"
        for c in (state.get("cited_values") or [])
        if c.get("placeholder") in nomes
        and isinstance(resultados.get(c.get("source_tool_call_id")), dict)
        and "excerpts" in resultados[c.get("source_tool_call_id")]
    ]


def placeholder_retry(state: ESGQueryState) -> ESGQueryState:
    """Recusa uma resposta com um marcador que ninguém preenche (ADR 204)."""
    orfaos = _orphan_placeholders(state)
    submit_call_id = None
    for message in reversed(state["messages"]):
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            if tool_call["function"]["name"] == "submit_final_answer":
                submit_call_id = tool_call["id"]
                break
        if submit_call_id is not None:
            break

    logger.warning(
        "placeholder_retry_triggered",
        extra={"trace_id": state["trace_id"], "orphans": orfaos},
    )
    content = {
        "error": "placeholder_without_a_citation",
        "message": (
            "Your answer was NOT delivered. It writes "
            + ", ".join(orfaos)
            + " but the server has no value to put "
            + ("there" if len(orfaos) > 1 else "there")
            + " — either no entry in cited_values names "
            + ("those placeholders" if len(orfaos) > 1 else "that placeholder")
            + ", or the address it gives does not resolve. A placeholder is the only "
            "way a number enters the answer, so one the server cannot fill reaches "
            "the reader as a hole in the middle of a sentence. "
            "Either make the citation resolve — a YEAR is never a citation of its own: "
            'cite the data point (field "value", ONE year in `year`, never a range like '
            '"2013-2023") and write {vN:year} where the year goes, {vN} where the value '
            'goes; a count with field="count" — or rewrite the sentence without the placeholder, '
            "writing the year as ordinary text. Years you did not read from a tool "
            "result are ordinary text anyway. Then call submit_final_answer again."
        ),
    }
    # Números de um RELATÓRIO num marcador (ADR 357, I-07): a citação aponta para
    # o resultado de uma pesquisa de documentos. Aí a mensagem acima diagnostica
    # mal — fala de anos e moradas — e o modelo corrigia a coisa errada e voltava
    # a submeter os mesmos marcadores, 2 de 2 corridas.
    dos_documentos = _marcadores_de_excertos(state, orfaos)
    if dos_documentos:
        content["message"] = (
            "Your answer was NOT delivered. "
            + ", ".join(dos_documentos)
            + " cite figures from document excerpts. Those are not World Bank data "
            "and cannot be verified, so they never go in a placeholder: write each "
            "figure as ordinary text in the sentence"
            + (
                # Com citações por frase (ADR 372), a atribuição É o id do excerto.
                # Medido no HI2-01: o modelo pôs quatro números de excertos em
                # {v1}…{v4}, a recusa mandava "atribuir ao relatório", ele voltou a
                # submeter igual, e as frases saíram da resposta.
                ", ending the sentence with the excerpt id it comes from ('about 3.8 "
                "million people [e2].')"
                if tools_registry.text_citations_enabled()
                else ", attributed to the report (for example 'about 3.8 million people, "
                "according to the report')"
            )
            + ", and remove those entries from cited_values. Then call "
            "submit_final_answer again."
        )
    repetidos = _repetidos(
        state, set(value_refs.MARCADOR_NA_RESPOSTA.findall(state.get("final_answer") or ""))
    )
    if repetidos:
        content["message"] += (
            " Note: "
            + ", ".join(f"{{{r}}}" for r in sorted(repetidos))
            + " is cited more than once with DIFFERENT fields or addresses (another year, "
            "country or indicator), and a placeholder holds one value. Give each value its "
            "own placeholder ({v1}, {v2}, ...), or write the part in the placeholder "
            "itself: {v1:source_organization}, {v1:aggregation_method}."
        )
    # A causa mais comum NÃO é a morada: é o `value` declarado não ser um
    # número. Dizê-lo poupa ao modelo corrigir o campo certo pelo motivo
    # errado — ou apagar uma frase que estava boa.
    nao_numericos = _non_numeric_declarations(state)
    if nao_numericos:
        content["message"] += (
            " Note: the `value` you declared for "
            + ", ".join(nao_numericos)
            + " is not a number. `value` takes the bare figure (4.2), never prose "
            '("about 4.2", "4,2 million") and never a unit — the server reads the '
            "real number from the address anyway, so the figure you write there is "
            "only what it is checked against. The address itself may well be right."
        )
    mensagens = [
        *state["messages"],
        {
            "role": "tool",
            "tool_call_id": submit_call_id,
            "content": json.dumps(content, ensure_ascii=False),
        },
    ]
    return {
        **state,
        "messages": mensagens,
        "pending_tool_call": None,
        "placeholder_retry_done": True,
        "refusals": _com_recusa(state, "placeholder_without_a_citation"),
    }


def _should_demand_the_right_references(state: ESGQueryState) -> bool:
    """Verifier v2: a valid address that is not the one the answer means."""
    if state.get("reference_retry_done") or state.get("terminal_reason") is not None:
        return False
    if not state.get("final_answer") or state["iteration_count"] >= _orcamento(state):
        return False
    return bool(referencias.problemas(state))


def reference_retry(state: ESGQueryState) -> ESGQueryState:
    """Sends back an answer whose citations resolve but point at the wrong data.

    One per turn, like the other refusals. The message names each problem with
    what the server knows (the years the question asks, the latest year of the
    series, the country the sentence names), so the model fixes the address
    instead of guessing."""
    achados = referencias.problemas(state)
    submit_call_id = next(
        (
            tc["id"]
            for m in reversed(state["messages"])
            if m.get("role") == "assistant"
            for tc in m.get("tool_calls") or []
            if tc["function"]["name"] == "submit_final_answer"
        ),
        None,
    )
    logger.warning(
        "reference_retry_triggered",
        extra={"trace_id": state["trace_id"], "problems": achados},
    )
    content = {
        "error": "citation_points_at_the_wrong_data",
        "message": (
            "Your answer was NOT delivered. Its citations resolve, but not to the data "
            "the answer is about:\n- "
            + "\n- ".join(achados)
            + "\nCite the data point the sentence and the question mean (fix the "
            "country_code or year of the citation, or the year written in the text), "
            "then call submit_final_answer again."
        ),
    }
    return {
        **state,
        "messages": [
            *state["messages"],
            {
                "role": "tool",
                "tool_call_id": submit_call_id,
                "content": json.dumps(content, ensure_ascii=False),
            },
        ],
        "pending_tool_call": None,
        "reference_retry_done": True,
        "refusals": _com_recusa(state, "citation_points_at_the_wrong_data"),
    }


def _should_demand_sources_for_numbers(state: ESGQueryState) -> bool:
    """Prose mode: a number in the answer that no tool result, passage or the
    question explains (ADR 458). One per turn, like the other refusals."""
    verificacao = state.get("verification")
    if verificacao is None or not verificacao.prose_checked or not verificacao.prose_unsourced:
        return False
    if state.get("unsourced_number_retry_done") or state.get("terminal_reason") is not None:
        return False
    if not state.get("final_answer") or not _ha_uma_submissao(state):
        return False
    return (state.get("iteration_count") or 0) < _orcamento(state)


def unsourced_number_retry(state: ESGQueryState) -> ESGQueryState:
    """Sends back an answer whose numbers do not come from a tool (ADR 458).

    The server no longer guesses whether such a number is a calculation done in
    the model's head (ADR 443 removed): the model makes it come from a tool, or
    removes it. The message names each number, so it fixes those and nothing else."""
    sem_fonte = list(state["verification"].prose_unsourced)
    submit_call_id = next(
        (
            tc["id"]
            for m in reversed(state["messages"])
            if m.get("role") == "assistant"
            for tc in m.get("tool_calls") or []
            if tc["function"]["name"] == "submit_final_answer"
        ),
        None,
    )
    logger.warning(
        "unsourced_number_retry_triggered",
        extra={"trace_id": state["trace_id"], "values": sem_fonte},
    )
    calculo = (
        "If it is a calculation, run it with run_analysis and write the result it returns. "
        if sandbox.is_enabled()
        else ""
    )
    content = {
        "error": "number_without_a_source",
        "message": (
            "Your answer was NOT delivered. These numbers match no value in this turn's "
            "tool results, the retrieved passages or the question: "
            + ", ".join(f"{v:g}" for v in sem_fonte)
            + ". Every number in the answer must come from a tool. "
            + calculo
            + "If it is a value, write it as the tool returned it (rounding is fine). "
            "Otherwise remove it. Then call submit_final_answer again."
        ),
    }
    return {
        **state,
        "messages": [
            *state["messages"],
            {
                "role": "tool",
                "tool_call_id": submit_call_id,
                "content": json.dumps(content, ensure_ascii=False),
            },
        ],
        "pending_tool_call": None,
        "unsourced_number_retry_done": True,
        "refusals": _com_recusa(state, "number_without_a_source"),
    }


# Below this share of confirmed claims the passages are about something else (ADR 471).
# Over 637 saved answers grounded in documents, 4 fall below it.
MIN_SUPPORTED_SHARE = 0.5


def should_withdraw_the_passages(state: ESGQueryState) -> bool:
    """The judge confirmed fewer than half of the claims of a document answer.

    The relevance threshold looks at the question and one passage; a passage about the
    right country and another topic can pass it. The judge reads the answer against the
    passages, so it sees what the threshold cannot."""
    check = state.get("sentence_check") or {}
    claims = check.get("claims") or 0
    if state.get("uncovered_retry_done") or not (check.get("ran") and claims):
        return False
    if state.get("terminal_reason") is not None or not _ha_uma_submissao(state):
        return False
    if state["iteration_count"] >= _orcamento(state):
        return False
    if not report.texto_confirmado_pelo_juiz(state):
        return False
    return (check.get("supported_claims") or 0) / claims < MIN_SUPPORTED_SHARE


def uncovered_retry(state: ESGQueryState) -> ESGQueryState:
    """Withdraws the passages and asks for the answer again, in Knowledge Mode.

    Without this, the judge deleted the unsupported sentences and what was left, at worst
    only the list of sources, went out as verified (ADR 471). The passages leave the
    messages too, or the model would lean on them again. They stay in the state as
    withheld, like those below the threshold, so that retrieval can still be measured."""
    searches = {c["id"] for c in report._tool_calls_named(state, "search_esg_documents")}
    results = dict(state.get("tool_call_results") or {})
    for call_id in searches & results.keys():
        if isinstance(results[call_id], dict) and not results[call_id].get("error"):
            results[call_id] = {
                "query": results[call_id].get("query"),
                "excerpt_count": 0,
                "low_context": True,
                "excerpts": [],
            }
    submit_id = next(
        c["id"]
        for m in reversed(state["messages"])
        if m.get("role") == "assistant"
        for c in m.get("tool_calls") or []
        if c["function"]["name"] == "submit_final_answer"
    )
    check = state.get("sentence_check") or {}
    logger.warning(
        "uncovered_retry_triggered",
        extra={
            "trace_id": state["trace_id"],
            "claims": check.get("claims"),
            "supported_claims": check.get("supported_claims"),
        },
    )
    content = {
        "error": "documents_do_not_cover_this",
        "message": (
            "Your answer was NOT delivered. The passages found are about another topic and "
            "do not support it, so they were withdrawn: no document in this system answers "
            "this question. Do not search again. Call submit_final_answer with an answer to "
            "the user's question from your own general knowledge, without mentioning or "
            "citing any report, and list its claims in unsupported_parts. The reader is told "
            "that it comes from the model and not from the documents."
        ),
    }
    messages = [
        {**m, "content": json.dumps(results[m["tool_call_id"]], ensure_ascii=False)}
        if m.get("role") == "tool" and m.get("tool_call_id") in searches & results.keys()
        else m
        for m in state["messages"]
    ]
    return {
        **state,
        "messages": [
            *messages,
            {
                "role": "tool",
                "tool_call_id": submit_id,
                "content": json.dumps(content, ensure_ascii=False),
            },
        ],
        "tool_call_results": results,
        "retrieved_chunks": [{**c, "withheld": True} for c in state.get("retrieved_chunks") or []],
        "sentence_check": None,
        "grounding": None,
        "pending_tool_call": None,
        "uncovered_retry_done": True,
        "refusals": _com_recusa(state, "documents_do_not_cover_this"),
    }


def _answered_without_searching(state: ESGQueryState) -> bool:
    """A resposta apoia-se em conhecimento próprio e o corpus nunca foi lido.

    O `_corpus_outcome` já distingue `not_searched` de `no_coverage`
    precisamente para isto (§7.2): não ter procurado não é o mesmo que ter
    procurado e não haver nada, e só o segundo é um regime. Uma resposta
    interpretativa que declara afirmações sem fonte sem ter aberto o corpus é a
    primeira situação a disfarçar-se da segunda.

    Medido no I-06 ("que medidas de adaptação fazem sentido para o delta do
    Mekong"): em 1 de 3 corridas o modelo respondia de cabeça própria, sem uma
    única busca, e o turno saía `delivered_unverified_content` com zero
    documentos — quando o corpus tem o relatório do Vietname (ADR 202).
    """
    if report._corpus_outcome(state) != "not_searched":
        return False
    if not state.get("unsupported_parts"):
        return False
    # Não se exige o corpus a quem já disse que NENHUMA ferramenta aqui serve o
    # pedido (ADR 207). Medido no F-01 ("qual é o PIB per capita da Polónia?",
    # que o catálogo não tem): a resposta honesta declara afirmações sem fonte, o
    # guarda mandava procurar nos relatórios — que também não servem um valor
    # numérico — e as idas e voltas extra estouravam o orçamento de iterações. O
    # turno saía `degraded`, que é PIOR do que a resposta que ele já tinha.
    if state.get("unservable_requests") or state.get("out_of_scope"):
        return False
    # Com números também (ADR 443, decisão do David). A exceção dizia que uma
    # resposta com valores não é de conhecimento próprio; uso real: "why was it so
    # high" trouxe o 15,44 %, declarou a explicação como conhecimento próprio,
    # escreveu "I searched World Bank country reports" sem ter pesquisado, e o
    # porquê que a pessoa pediu ficou por dar. Medido em 14 dias: dispara em 14
    # de 4 436 turnos a mais (0,3 %).
    # Três pedidos que os relatórios não servem, e só esses (ADRs 360, 362).
    # Medido na corrida completa de 2026-11-23: a recusa disparava em 4,7% dos
    # turnos (0,6% antes) sobre o M-06 (o sistema), o M-09 (metadados) e o
    # F-01/Q-04 (dados, com o esclarecimento recusado). A primeira versão
    # dispensava "todo o pedido com indicador", e o T-04 ("porque é que o
    # desemprego está tão alto?" — um PORQUÊ que nomeia um indicador) passou a
    # responder de cabeça sem pesquisar.
    if report._tool_calls_named(state, "answer_system_question") or report._tool_calls_named(
        state, "answer_general_question"
    ):
        return False
    intents = getattr(state.get("rewritten"), "intents", None) or []
    em_ambito = [i for i in intents if i.in_scope]
    if em_ambito and all(getattr(i, "asks_about", None) for i in em_ambito):
        return False
    return not state.get("unmatched_mentions")


def _should_demand_a_search(state: ESGQueryState) -> bool:
    if state.get("search_retry_done"):
        return False
    if state.get("terminal_reason") is not None:
        return False
    if not state.get("final_answer"):
        return False
    if state["iteration_count"] >= _orcamento(state):
        return False
    return _answered_without_searching(state)


def search_retry(state: ESGQueryState) -> ESGQueryState:
    """Recusa uma resposta de conhecimento próprio que nunca procurou no corpus.

    O padrão da ADR 73, como o `coverage_retry` e o `calculation_retry`: o erro
    volta como resultado da própria chamada `submit_final_answer`. A resposta
    submetida fica em estado — se o orçamento acabar, ainda é entregue.
    """
    submit_call_id = None
    for message in reversed(state["messages"]):
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            if tool_call["function"]["name"] == "submit_final_answer":
                submit_call_id = tool_call["id"]
                break
        if submit_call_id is not None:
            break

    logger.warning("search_retry_triggered", extra={"trace_id": state["trace_id"]})
    content = {
        "error": "answered_without_searching",
        "message": (
            "Your answer was NOT delivered. It states claims you listed in "
            "unsupported_parts — your own knowledge — and search_esg_documents was "
            "never called in this turn. The reports this system holds may well cover "
            "this: not having looked is not the same as having looked and found "
            "nothing, and only the second is an honest answer. Call "
            "search_esg_documents first, then submit_final_answer. If the search "
            "comes back empty, say so and answer from your knowledge — that answer "
            "is accepted, and it will carry the flag that says what it rests on."
        ),
    }
    mensagens = [
        *state["messages"],
        {
            "role": "tool",
            "tool_call_id": submit_call_id,
            "content": json.dumps(content, ensure_ascii=False),
        },
    ]
    return {
        **state,
        "messages": mensagens,
        "pending_tool_call": None,
        "search_retry_done": True,
        "refusals": _com_recusa(state, "answered_without_searching"),
    }


_CITACAO_NA_RESPOSTA = re.compile(r"\[e\d+(?:\s*,\s*e\d+)*\]")


def _should_retry_for_coverage(state: ESGQueryState) -> bool:
    """Whether a submitted answer is missing a request and is worth one
    more pass through the loop.

    Only for answers the model actually submitted: a turn that ended on
    cost_budget_exceeded, llm_timeout or no_tool_call has already failed
    for a reason another iteration cannot fix, and its `terminal_reason`
    is what report.py renders."""
    if state.get("coverage_retry_done"):
        return False
    if state.get("terminal_reason") is not None:
        return False
    if not state.get("final_answer"):
        return False
    if state["iteration_count"] >= _orcamento(state):
        return False
    return bool(report.recoverable_uncovered(state))


def coverage_retry(state: ESGQueryState) -> ESGQueryState:
    """Reject a submit_final_answer that left a decomposed request unserved.

    Measured live on gpt-5-mini: 3 of 8 runs of a two-request question
    silently answered only one of them, with the decomposition correct in
    all 8 — the model, not the contextualizer, was dropping the request.
    Repeating the instruction in the prompt does not fix a failure that is
    intermittent at the same prompt, so the rejection is deterministic
    instead (the ADR 73 pattern): the missing requests are computed
    server-side and handed back as the tool result for the model's own
    submit_final_answer call, the channel it already reacts to (cf.
    too_many_surveys, duplicate_call_reused).

    The submitted answer is deliberately LEFT IN STATE. If the retry
    submits a better one, agent_step overwrites it; if the retry runs out
    of iterations, the partial answer is still delivered with
    delivered_incomplete, exactly as before this node existed. The retry
    can only improve the outcome, never replace a real partial answer with
    a degraded message."""
    entries = report.recoverable_uncovered(state)
    submit_call_id = None
    for message in reversed(state["messages"]):
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            if tool_call["function"]["name"] == "submit_final_answer":
                submit_call_id = tool_call["id"]
                break
        if submit_call_id is not None:
            break

    logger.warning(
        "coverage_retry_triggered",
        extra={
            "trace_id": state["trace_id"],
            "uncovered_requests": [index for index, _ in entries],
        },
    )

    content = {
        "error": "incomplete_coverage",
        "message": (
            "Your answer was NOT delivered. It leaves out requests the user made. "
            "Fetch the data for every request listed below, then call "
            "submit_final_answer again with an answer that covers all of them "
            "as well as the parts you already had. If one of them genuinely "
            "cannot be served with the available tools, list it in "
            "unsupported_parts instead of leaving it unanswered."
        ),
        "uncovered_requests": [
            {
                "request": index,
                "text": intent.text,
                "indicator": intent.indicator,
                "countries": intent.countries,
            }
            for index, intent in entries
        ],
    }

    return {
        **state,
        "messages": [*state["messages"], llm_agent.tool_result_message(submit_call_id, content)],
        "coverage_retry_done": True,
        "refusals": _com_recusa(state, "incomplete_coverage"),
    }


# Palavras que anunciam um ANO, nas quatro línguas do sistema. Sem acentos e em
# minúsculas: o texto é normalizado antes de comparar.
_PALAVRA_ANO = ("ano", "anos", "year", "years", "ano de", "ano com", "ejercicio")
# O intervalo em que um número pode ser um ano desta série. O limite de baixo é o
# início dos dados do Banco Mundial; o de cima deixa folga para o ano corrente.
_ANO_MINIMO, _ANO_MAXIMO = 1960, 2030


def _sem_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _parece_um_ano(valor: float | None) -> bool:
    return valor is not None and _ANO_MINIMO <= valor <= _ANO_MAXIMO and float(valor).is_integer()


def _governa_o_marcador(texto: str, marcador: str) -> bool:
    """Se uma palavra-"ano" governa o marcador, SEM dígitos pelo meio.

    O "sem dígitos pelo meio" é a condição que separa os dois casos, e sem ela a
    deteção apanharia a frase legítima:

        "O ano com maior perda foi {v1}."          → dispara (nada pelo meio)
        "No ano de 2023 perderam-se {v1} ha."      → NÃO dispara (o 2023 está lá)

    Na segunda, quem governa o marcador é "hectares"; a palavra-"ano" pertence ao
    2023 que a antecede. É só por isso que a regra é segura.
    """
    posicao = texto.find(marcador)
    if posicao < 0:
        return False
    # A oração: do início da frase até ao marcador.
    inicio = max(texto.rfind(sinal, 0, posicao) for sinal in (".", "!", "?", "\n", ":"))
    oracao = _sem_acentos(texto[inicio + 1 : posicao]).lower()
    if any(c.isdigit() for c in oracao):
        return False
    return any(re.search(rf"\b{palavra}\b", oracao) for palavra in _PALAVRA_ANO)


def _year_claims(state: ESGQueryState) -> list[str]:
    """Marcadores que a frase anuncia como ANOS e que resolvem para a quantidade.

    O defeito que a verificação por construção NÃO pode apanhar, porque o número
    é verdadeiro: ele veio de uma ferramenta. Medido no D-07, 3 em 3 e idêntico
    byte a byte (ADR 216):

        pergunta:  "Qual foi o ano com maior perda de floresta primária na Etiópia?"
        citação:   {"placeholder": "v1", "value": 12460, "year": "2023"}
        resposta:  "O ano com maior perda de floresta primária na Etiópia foi 12460."
        status:    verified

    O modelo SABE o ano — escreveu-o na morada. O que não fez foi pedir o campo
    `year`, e a omissão do `field` significa, em silêncio, "a quantidade". Um
    ponto de dados tem dois números e o marcador não dizia qual.

    Cinco condições, e nenhuma basta sozinha: a morada tem de trazer um ano
    plausível, o valor resolvido NÃO pode ser um ano, o `field` tem de estar
    ausente, e a frase tem de anunciar um ano antes do marcador sem dígitos pelo
    meio.
    """
    from src.agents import value_refs

    resultados = state.get("tool_call_results") or {}
    texto = state.get("final_answer") or ""
    suspeitos = []
    for cited in state.get("cited_values") or []:
        marcador = cited.get("placeholder")
        if not marcador or cited.get("field") not in (None, "", "value"):
            continue
        if cited.get("kind") == "computed" or cited.get("inputs"):
            # Um valor CALCULADO não é um ponto de dados com um ano para mostrar
            # no lugar dele (ADR 317). Medido no D-09: "no ano mais recente com
            # dados comuns, são {v1} Mt", com v1 = emissões ÷ PIB — a palavra
            # "ano" governava o marcador, e o v1 saía "2024".
            continue
        if not _parece_um_ano(_ano_citado(cited)):
            continue
        _, resolvido = value_refs.resolve_across(resultados, cited)
        if resolvido is None or _parece_um_ano(resolvido):
            continue
        if _governa_o_marcador(texto, f"{{{marcador}}}"):
            suspeitos.append(f"{{{marcador}}}")
    return sorted(set(suspeitos))


def _com_o_pais_que_o_valor_reproduz(state: ESGQueryState) -> list[dict]:
    """Uma citação calculada sobre vários países, atribuída ao ÚNICO cujos
    pontos reproduzem o valor (ADR 308).

    Medido no D-02: o `run_analysis` compara os três países e devolve o valor do
    vencedor, −7910, e a citação traz os SEIS inputs (três países, dois anos) e
    nenhum `country_code`. Dois sintomas da mesma falta: o avaliador não sabe de
    que país é a escolha, e o `_computed_level_claims` lê seis inputs de três
    países como uma RELAÇÃO entre eles e avisa que "South Africa ... −7910" a
    atribui a um — `delivered_low_confidence` sobre a resposta certa.

    O −7910 é a variação da África do Sul, dos dois pontos dela; os outros quatro
    serviram para comparar, não para este número. Isto decide-se pelos DADOS:
    os pontos de cada país, por cada operação da biblioteca, e só um país pode
    reproduzir o valor. Empate, ou nenhum, fica como estava."""
    citados = [dict(c) for c in (state.get("cited_values") or [])]
    resultados = state.get("tool_call_results") or {}
    for cited in citados:
        if cited.get("kind") != "computed":
            continue
        # COM `country_code` também (D-02 ×10 depois do ADR 309: 2 falhas em 3):
        # o modelo declara ZAF e deixa os seis inputs, e o detector lê a citação
        # como uma relação entre três países. Um país declarado só restringe a
        # procura a esse país.
        declarado = cited.get("country_code")
        valor = cited.get("value")
        entradas = [e for e in (cited.get("inputs") or []) if isinstance(e, dict)]
        por_pais: dict[str, list[dict]] = {}
        for entrada in entradas:
            por_pais.setdefault(str(entrada.get("country_code") or ""), []).append(entrada)
        if not isinstance(valor, int | float) or len(por_pais) < 2 or "" in por_pais:
            continue
        reproduzem = []
        for pais, dele in por_pais.items():
            if declarado and pais != declarado:
                continue
            dele = sorted(dele, key=lambda e: str(e.get("year")))
            pontos = [
                value_refs.resolve_across(resultados, {**e, "field": "value"})[1] for e in dele
            ]
            if any(v is None for v in pontos):
                continue
            anos = [int(e["year"]) if str(e.get("year")).isdigit() else None for e in dele]
            pontos_f = [float(v) for v in pontos]
            for nome in operations.OPERACOES:
                try:
                    obtido, _ = operations.calcular(nome, pontos_f, anos)
                except (operations.OperacaoInvalida, ZeroDivisionError, ValueError):
                    continue
                if math.isclose(obtido, float(valor), rel_tol=1e-9, abs_tol=1e-6):
                    reproduzem.append((pais, dele))
                    break
            else:
                # Com o país DECLARADO, um valor errado do modelo (−79010 por
                # −7910) não impede o estreitamento se os pontos dele
                # reproduzem um cálculo do turno (ADR 312) — a conta e a
                # correcção vêm a seguir, pelas contas que faltam.
                if declarado and _operacao_de_um_resultado_do_turno(resultados, pontos_f, anos):
                    reproduzem.append((pais, dele))
        if len(reproduzem) == 1:
            pais, dele = reproduzem[0]
            cited["country_code"] = pais
            cited["inputs"] = dele
            logger.info(
                "computed_citation_country_set_by_server",
                extra={"trace_id": state["trace_id"], "country": pais},
            )
    return citados


def _escolha_dentro_do_texto(state: ESGQueryState) -> str | None:
    """A escolha que aponta para uma citação FORA do texto passa para a única
    citação do mesmo país que o texto usa (ADR 313).

    No D-02 o órfão era um `v1` com rótulo ZAF e moradas de Angola, e a frase
    citava a África do Sul num `v4`. A escolha nomeia o PAÍS; o marcador era só o
    veículo, e o que está no texto é o que o leitor vê."""
    escolhida = state.get("answer_selects")
    texto = state.get("final_answer") or ""
    if not escolhida or not texto:
        return escolhida
    usadas = set(value_refs.MARCADOR_NA_RESPOSTA.findall(texto))
    if escolhida in usadas:
        return escolhida
    citados = state.get("cited_values") or []
    rotulo = next(
        (c.get("country_code") for c in citados if c.get("placeholder") == escolhida), None
    )
    if not rotulo:
        return escolhida
    no_texto = [
        c.get("placeholder")
        for c in citados
        if c.get("placeholder") in usadas and c.get("country_code") == rotulo
    ]
    if len(no_texto) != 1:
        return escolhida
    logger.info(
        "answer_selects_moved_into_the_text",
        extra={"trace_id": state["trace_id"], "de": escolhida, "para": no_texto[0]},
    )
    return no_texto[0]


def _sem_as_citacoes_que_o_texto_nao_usa(state: ESGQueryState) -> list[dict]:
    """As citações cujo marcador o texto usa, mais a que a escolha nomeia (ADR 313).

    Medido no D-02, 1 em 10: um `v1` que não aparece no texto — rótulo ZAF,
    moradas de Angola — dava um desvio de referência, e a resposta certa saía
    `delivered_low_confidence`. Uma citação fora do texto não mostra número
    nenhum ao leitor; verificá-la só pode acrescentar avisos sobre coisas que ele
    não vê.

    Aqui e não no verificador: lá, ignorá-las partia 28 testes que o exercitam
    directamente com texto sem marcadores. Aqui só passam respostas reais.

    A do `answer_selects` fica sempre — é ela que diz QUAL foi a escolha, mesmo
    quando a frase nomeia o país por extenso."""
    texto = state.get("final_answer") or ""
    escolhida = state.get("answer_selects")
    if not texto:
        return list(state.get("cited_values") or [])
    usadas = set(value_refs.MARCADOR_NA_RESPOSTA.findall(texto))
    ficam, saem = [], []
    for cited in state.get("cited_values") or []:
        marcador = cited.get("placeholder")
        if not marcador or marcador in usadas or marcador == escolhida:
            ficam.append(cited)
        else:
            saem.append(marcador)
    if saem:
        logger.info(
            "cited_values_unused_by_the_text_dropped",
            extra={"trace_id": state["trace_id"], "placeholders": saem},
        )
    return ficam


def _com_o_ano_do_calculo(state: ESGQueryState) -> list[dict]:
    """Uma citação de ANO sem morada herda a de um input do cálculo da resposta
    (ADR 317).

    Medido no D-09: "{v1} Mt CO2e por milhão de US$ (ano {v2})", com v2 a pedir
    o ano e sem morada nenhuma — nem ano, nem inputs, nem id. Saía "(ano
    0.000379)". O ano está na própria resposta: os inputs do v1 (emissões e PIB
    da Polónia) são todos de 2024.

    Só com UM ano em todos os inputs de todos os cálculos citados — dois anos e
    não se sabe qual a frase quer. A morada herdada é um ponto real dos dados,
    e o verificador lê dele o ano como lê de qualquer outro (ADR 145)."""
    citados = [dict(c) for c in (state.get("cited_values") or [])]
    entradas = [
        e
        for c in citados
        if c.get("kind") == "computed"
        for e in (c.get("inputs") or [])
        if isinstance(e, dict) and e.get("year")
    ]
    anos = {str(e["year"]) for e in entradas}
    if len(anos) != 1:
        return citados
    origem = entradas[0]
    for cited in citados:
        if cited.get("field") != "year" or cited.get("year") or cited.get("inputs"):
            continue
        cited.update(
            {
                "year": origem["year"],
                "country_code": cited.get("country_code") or origem.get("country_code"),
                "indicator_code": origem.get("indicator_code"),
                "source_tool_call_id": origem.get("source_tool_call_id"),
            }
        )
        logger.info(
            "year_citation_address_from_the_calculation",
            extra={"trace_id": state["trace_id"], "placeholder": cited.get("placeholder")},
        )
    return citados


# `{v1:year}` e `{v1:country}`: a PARTE do ponto escolhida na própria frase.
_CAMPO_DA_PARTE = {
    "year": "year",
    "start": "year",
    "end": "year",
    "country": "country_name",
    "country_name": "country_name",
    # As outras partes que já existiam como `field` em JSON (ADR 319): o mesmo
    # desencontro entre a frase e o campo. Medido no M-14: "valores de {v1} até
    # {v1}" — o primeiro e o último ano no MESMO marcador, porque o campo só
    # deixava escolher um.
    "first_year": "first_year",
    "last_year": "last_year",
    "indicator": "indicator_name",
    "indicator_name": "indicator_name",
    "indicator_code": "indicator_code",
    "unit": "unit",
    "count": "count",
    # Os VALORES das pontas de uma variação (ADR 322). Medido no N-04: "um
    # aumento de {v1} pontos (de {v2} em 2010 para {v3} em 2023)", com v2 e v3
    # nunca citados — os dois pontos são os inputs do próprio v1.
    "start_value": "value",
    "end_value": "value",
}

# Sinónimos (ADR 322): o modelo responde em várias línguas e pode escrever a
# parte na língua da resposta. Comparados SEM acentos e em minúsculas.
_SINONIMOS_DA_PARTE = {
    "ano": "year",
    "ano_": "year",
    "anno": "year",
    "annee": "year",
    "jahr": "year",
    "inicio": "start",
    "start_year": "start",
    "from": "start",
    "desde": "start",
    "fim": "end",
    "end_year": "end",
    "to": "end",
    "fin": "end",
    "ate": "end",
    "pais": "country",
    "pays": "country",
    "paese": "country",
    "land": "country",
    "indicador": "indicator",
    "indicateur": "indicator",
    "indicatore": "indicator",
    "unidade": "unit",
    "unidad": "unit",
    "unite": "unit",
    "unita": "unit",
    "primeiro_ano": "first_year",
    "primer_ano": "first_year",
    "ultimo_ano": "last_year",
    "valor_inicial": "start_value",
    "start_val": "start_value",
    "from_value": "start_value",
    "valor_final": "end_value",
    "end_val": "end_value",
    "to_value": "end_value",
    "contagem": "count",
    "conteo": "count",
}

# `{v1_inputs[0]:value}` — o modelo a pedir um input por ÍNDICE (ADR 322).
_MARCADOR_POR_INDICE = re.compile(r"\{([A-Za-z][A-Za-z0-9]*?)_?inputs?\[(\d+)\](?:[:.](\w+))?\}")
# Qualquer outra coisa entre chavetas que comece como um marcador: nunca pode
# chegar literal ao leitor.
_PARECE_MARCADOR = re.compile(r"\{([vVlL]\d+[A-Za-z0-9_]*[^A-Za-z0-9_{}][^{}]*)\}")
# Qualquer `{nome:coisa}`. O que a coisa é decide-se depois, em `_parte_canonica`.
_MARCADOR_COM_DOIS_PONTOS = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*):([^{}]*)\}")


def _parte_canonica(bruta: str) -> str | None:
    """A parte da lista a que `bruta` corresponde, ou None.

    None para uma especificação de FORMATO (`{v1:.4f}`, ADR 318) e para uma
    palavra que não está na lista — a diferença entre as duas é só se se
    regista: uma palavra desconhecida é o modelo a tentar pedir uma parte que
    não existe, e isso quer-se ver (`placeholder_part_unknown`)."""
    chave = _sem_acentos(bruta).strip().lower().replace(" ", "_").replace("-", "_")
    if chave in _CAMPO_DA_PARTE:
        return chave
    return _SINONIMOS_DA_PARTE.get(chave)


def _ponta_da_variacao(citacao: dict, parte: str) -> dict | None:
    """A morada do ponto de início ou de fim de um cálculo, ou None.

    None quando o cálculo não tem inputs, ou quando o ano extremo tem mais do
    que um ponto — uma diferença ENTRE países no mesmo ano não tem "início"."""
    entradas = [
        e
        for e in (citacao.get("inputs") or [])
        if isinstance(e, dict) and str(e.get("year") or "").isdigit()
    ]
    if not entradas:
        return None
    anos = sorted(str(e["year"]) for e in entradas)
    alvo = anos[0] if parte == "start_value" else anos[-1]
    pontas = [e for e in entradas if str(e["year"]) == alvo]
    return pontas[0] if len(pontas) == 1 else None


# As partes que se mostram a partir de UM ponto de dados dos inputs do pai.
# `first_year`/`last_year` de um CÁLCULO são o ano da primeira/última ponta: o
# resultado de um `compute` não tem série, e a cópia que apontava para ele
# mostrava o próprio valor — "entre o Egito e Marrocos em 16.552" (ADR 366).
_PARTES_DE_UM_PONTO = frozenset(
    {"year", "start", "end", "country", "country_name", "first_year", "last_year"}
)
_PARTES_DO_PRIMEIRO_ANO = frozenset({"start", "first_year"})


def _com_as_partes_refeitas(state: ESGQueryState) -> list[dict]:
    """Cada cópia de ano ou país de um CÁLCULO refeita como um ponto de dados
    dos inputs do pai, depois de o pai estar corrigido (ADR 322).

    Medido no N-04: "foi na {v1:country}, … (de {v1:start_value} em {v1:start}
    para {v1:end_value} em {v1:end})" saiu "foi na —, … (de 21.27% em — para
    32.25% em —)". Os VALORES das pontas saíam porque apontam para um ponto; o
    país e os anos eram cópias do CÁLCULO — um `run_analysis` sem
    `country_code`, que o servidor só corrige depois (ADR 308), quando as
    cópias já estavam feitas com a versão antiga.

    Para mostrar "2010" ou "Itália" não é preciso o número do cálculo: basta um
    ponto de que ele partiu. Como as pontas, a cópia passa a apontar para ele."""
    citados = [dict(c) for c in (state.get("cited_values") or [])]
    por_nome = {c.get("placeholder"): c for c in citados}
    resultados = state.get("tool_call_results") or {}
    for i, copia in enumerate(citados):
        parte = copia.get("parte")
        if parte == "unit":
            # A unidade de um valor CALCULADO está no resultado do cálculo, não
            # no fetch que a morada do modelo nomeia (ADR 330).
            pai = por_nome.get(copia.get("parte_de")) or copia
            if pai.get("kind") == "computed" and (
                casado := value_refs._matching_analysis(resultados, pai)
            ):
                citados[i] = {**copia, "source_tool_call_id": casado[0], "indicator_code": None}
            continue
        if not copia.get("parte_de") or parte not in _PARTES_DE_UM_PONTO:
            continue
        # O pai pode ter saído por não estar no texto (ADR 313) — "foi a
        # {v1:country}" sem nenhum {v1}. A cópia nasceu como {**pai}, e é essa
        # fotografia que serve então.
        pai = por_nome.get(copia["parte_de"]) or copia
        entradas = [
            e
            for e in (pai.get("inputs") or [])
            if isinstance(e, dict) and str(e.get("year") or "").isdigit()
        ]
        if not entradas:
            # Um pai sem inputs é um ponto: a cópia já aponta para ele, só
            # herda o país corrigido.
            citados[i] = {
                **copia,
                "country_code": pai.get("country_code") or copia.get("country_code"),
            }
            continue
        pais = pai.get("country_code")
        if pais:
            entradas = [e for e in entradas if e.get("country_code") == pais] or entradas
        anos = sorted(str(e["year"]) for e in entradas)
        alvo = anos[0] if parte in _PARTES_DO_PRIMEIRO_ANO else anos[-1]
        ponto = next(e for e in entradas if str(e["year"]) == alvo)
        citados[i] = {
            "placeholder": copia["placeholder"],
            "value": copia.get("value"),
            "kind": "measured",
            # O ano DO PONTO, e não o `last_year` da série que o fetch devolveu.
            "field": "year" if parte in ("first_year", "last_year") else _CAMPO_DA_PARTE[parte],
            "country_code": ponto.get("country_code"),
            "indicator_code": ponto.get("indicator_code"),
            "year": ponto.get("year"),
            "source_tool_call_id": ponto.get("source_tool_call_id"),
            "e_parte": True,
            "parte_de": copia.get("parte_de"),
            "parte": parte,
        }
    return citados


# Um marcador seguido de perto por um ano: "{v2} em 2010", "{v3} in 2023".
_MARCADOR_ANTES_DE_UM_ANO = re.compile(
    r"\{([A-Za-z][A-Za-z0-9_]*)\}([^{}.;\d]{0,20}?)\b((?:19|20)\d{2})\b"
)


def _orfaos_colados_a_uma_ponta(texto: str, por_nome: dict) -> str:
    """Um marcador SEM citação colado ao ano de uma ponta do único cálculo da
    frase é o valor dessa ponta (ADR 322).

    Medido no N-04, 1 em 3 mesmo com `{v1:start_value}` no prompt: "aumento de
    {v1} pontos (de {v2} em 2010 para {v3} em 2023)", com v2 e v3 nunca citados
    e v1 o cálculo sobre 2010 e 2023. O ano está escrito ao lado do marcador;
    a ponta com esse ano é um ponto de dados que o servidor já conhece.

    Só com UM cálculo na frase com duas pontas, e o ano igual a uma delas."""
    frases = re.split(r"(?<=[.!?])\s+|\n+", texto)
    for frase in frases:
        marcadores = value_refs.MARCADOR_NA_RESPOSTA.findall(frase)
        calculos = [
            n
            for n in marcadores
            if n in por_nome
            and len(
                {
                    str(e.get("year"))
                    for e in (por_nome[n].get("inputs") or [])
                    if isinstance(e, dict) and str(e.get("year") or "").isdigit()
                }
            )
            >= 2
        ]
        if len(set(calculos)) != 1:
            continue
        pai = calculos[0]
        anos = sorted(
            {
                str(e["year"])
                for e in por_nome[pai]["inputs"]
                if isinstance(e, dict) and str(e.get("year") or "").isdigit()
            }
        )
        nova = frase
        for m in _MARCADOR_ANTES_DE_UM_ANO.finditer(frase):
            nome, ano = m.group(1), m.group(3)
            if nome in por_nome or ano not in (anos[0], anos[-1]):
                continue
            ponta = "start_value" if ano == anos[0] else "end_value"
            nova = nova.replace(f"{{{nome}}}", f"{{{pai}:{ponta}}}", 1)
        if nova != frase:
            texto = texto.replace(frase, nova, 1)
    return texto


def _com_as_partes_do_marcador(texto: str, citados: list[dict], trace_id: str) -> tuple[str, list]:
    """`{v1:year}` → `{v1_year}`, com uma cópia da citação v1 que mostra o ano
    (ADR 318).

    O modelo escolhia a parte de um ponto — valor, ano ou país — num campo JSON
    SEPARADO da frase, e as duas desencontravam-se. Medido com o `field`
    obrigatório e o prompt a explicá-lo (1.38.0): o ano da resposta ainda saía
    como valor em 3 de 6 corridas do N-07/N-08, e o N-09 passou a escrever "the
    country with the lowest exposure was {v1}" com `field: "value"`. Escrever a
    parte NO MARCADOR põe a escolha no sítio onde a frase é escrita.

    Uma citação — a morada — mostrada de várias formas: `{v1}` o valor,
    `{v1:year}` o ano, `{v1:country}` o nome do país. A cópia passa pelo mesmo
    verificador que lê o ano (ADR 145) e o nome (ADR 307) da morada.

    Uma parte de um marcador que ninguém citou fica como marcador simples sem
    citação, e o `placeholder_retry` trata-o como qualquer outro órfão."""
    por_nome = {c.get("placeholder"): c for c in citados if c.get("placeholder")}
    novos = list(citados)
    vistos = set(por_nome)
    expandidas: list[tuple[str, str]] = []
    desconhecidas: list[str] = []

    def trocar(m: re.Match) -> str:
        nome, bruta = m.group(1), m.group(2)
        parte = _parte_canonica(bruta)
        if parte is None:
            # Formato (`.4f`) cai em silêncio; uma PALAVRA desconhecida regista-se.
            if re.fullmatch(r"[^\W\d_][\w ]*", bruta.strip()):
                desconhecidas.append(bruta)
            return f"{{{nome}}}"
        novo = f"{nome}_{parte}"
        expandidas.append((nome, parte))
        if novo in vistos or nome not in por_nome:
            return f"{{{novo}}}"
        pai = por_nome[nome]
        if parte in ("start_value", "end_value"):
            ponta = _ponta_da_variacao(pai, parte)
            if ponta is None:
                return f"{{{novo}}}"
            # Um ponto MEDIDO, não uma cópia do cálculo: a morada é o input.
            copia = {
                "placeholder": novo,
                "value": pai.get("value"),
                "kind": "measured",
                "field": "value",
                "country_code": ponta.get("country_code"),
                "indicator_code": ponta.get("indicator_code"),
                "year": ponta.get("year"),
                "source_tool_call_id": ponta.get("source_tool_call_id"),
                "e_parte": True,
            }
        else:
            copia = {
                **pai,
                "placeholder": novo,
                "field": _CAMPO_DA_PARTE[parte],
                # Uma cópia não AFIRMA nada: o valor declarado é o do pai, e
                # compará-lo com a parte lida deu dois desvios falsos no M-14.
                "e_parte": True,
            }
            anos = sorted(
                str(e["year"])
                for e in (copia.get("inputs") or [])
                if isinstance(e, dict) and str(e.get("year") or "").isdigit()
            )
            if anos and parte in ("year", "end"):
                # O ano de uma VARIAÇÃO, sem mais, é o ano em que ela termina.
                # Medido no N-10: "decreased by {v1} percent between 2000 and
                # {v1:year}", com v1 sobre 2000 e 2024 — saía "…and −64.064".
                copia["year"] = anos[-1]
            elif anos and parte == "start":
                # E uma variação tem DOIS anos: "de {v1:start} a {v1:end}".
                copia["year"] = anos[0]
        copia["parte_de"] = nome
        copia["parte"] = parte
        novos.append(copia)
        vistos.add(novo)
        if _CAMPO_DA_PARTE[parte] == "year":
            # Com o ANO num marcador próprio, o {v1} é o VALOR, sem
            # ambiguidade (ADR 318). Medido no N-08: "em {v1:year} foi de
            # {v1} microgramas", com o v1 declarado 2014 — a rede do ADR 144
            # (declarado == ano da morada → é o ano) fazia sair "foi de 2014".
            indice = next(i for i, c in enumerate(novos) if c.get("placeholder") == nome)
            novos[indice] = {**novos[indice], "e_o_valor": True}
        return f"{{{novo}}}"

    def por_indice(m: re.Match) -> str:
        """`{v1_inputs[0]:value}` → `{v1:start_value}` quando o input 0 é a
        ponta mais antiga. Medido no N-04: "(de {v1_inputs[0]:value}% em
        {v1_inputs[0]:year} para …)" chegava LITERAL ao leitor, `verified`."""
        nome, indice, bruta = m.group(1), int(m.group(2)), (m.group(3) or "value")
        entradas = [
            e
            for e in (por_nome.get(nome, {}).get("inputs") or [])
            if isinstance(e, dict) and str(e.get("year") or "").isdigit()
        ]
        anos = sorted({str(e["year"]) for e in entradas})
        if indice >= len(entradas) or len(anos) < 2:
            return m.group(0)
        ano = str(entradas[indice]["year"])
        ponta = "start" if ano == anos[0] else "end" if ano == anos[-1] else None
        parte = _parte_canonica(bruta) or "value"
        if ponta is None:
            return m.group(0)
        if parte in ("value", "start_value", "end_value"):
            return f"{{{nome}:{ponta}_value}}"
        if parte in ("year", "start", "end"):
            return f"{{{nome}:{ponta}}}"
        return f"{{{nome}:{parte}}}"

    texto = _MARCADOR_POR_INDICE.sub(por_indice, texto)
    texto = _orfaos_colados_a_uma_ponta(texto, por_nome)
    expandido = _MARCADOR_COM_DOIS_PONTOS.sub(trocar, texto)

    def por_preencher(m: re.Match) -> str:
        """O que sobrou com cara de marcador vira um marcador SEM citação: entra
        na recusa dos órfãos e na regra da frase sem valores (ADR 321), em vez
        de chegar literal."""
        desconhecidas.append(m.group(1))
        return "{" + re.sub(r"[^A-Za-z0-9_]+", "_", m.group(1)).strip("_") + "}"

    expandido = _PARECE_MARCADOR.sub(por_preencher, expandido)
    if expandidas:
        logger.info("placeholder_parts_expanded", extra={"trace_id": trace_id, "parts": expandidas})
    if desconhecidas:
        logger.warning(
            "placeholder_part_unknown", extra={"trace_id": trace_id, "parts": desconhecidas}
        )
    return expandido, novos


_FIM_DE_FRASE = re.compile(r"(?<=[.!?])\s+|\n+")


def _com_o_nome_onde_o_numero_se_repete(state: ESGQueryState) -> list[dict]:
    """Dois marcadores do MESMO ponto na mesma frase: o primeiro é o nome do
    país (ADR 307).

    Medido no D-02, ~50% das corridas desde antes de hoje:

        "Between 2015 and 2020, {v1} had the largest drop in tree cover loss
         (change of {v2} hectares)"        v1 = v2 = −7910, ZAF

    O modelo não queria o número duas vezes — queria o NOME e o número, e um
    marcador só sabia ser número. Saía "−7910 had the largest drop", o detector
    de comparações apanhava o número repetido, e a reescrita apagava a resposta.

    Corrigir, não recusar: o primeiro passa a `field: "country_name"`, que o
    verificador lê do código da própria morada — o nome não é adivinhado nem
    escrito pelo modelo, vem do mesmo ponto de dados. Só com o mesmo país, ano,
    valor e inputs: dois pontos diferentes que calham no mesmo número continuam
    a ser o que o detector do ADR 201 procura."""
    citados = [dict(c) for c in (state.get("cited_values") or [])]
    por_marcador = {f"{{{c['placeholder']}}}": c for c in citados if c.get("placeholder")}

    def ponto(c: dict) -> tuple:
        entradas = sorted(
            (str(e.get("country_code")), str(e.get("year")))
            for e in (c.get("inputs") or [])
            if isinstance(e, dict)
        )
        return (c.get("country_code"), str(c.get("year") or ""), c.get("value"), tuple(entradas))

    nomeados = []
    texto = state.get("final_answer") or ""
    # A resposta INTEIRA conta como uma frase quando o país do ponto não é
    # nomeado em lado nenhum. Medido no D-02, 1 em 10 depois do ADR 307: "{v1}
    # had the largest drop. The change was {v2} hectares." — duas frases. Com o
    # nome escrito ("South Africa fell by {v1}. That is {v2}."), as duas são
    # valores e ficam como estão.
    from src.agents import verifier

    candidatos = {c.get("country_code") for c in citados if c.get("country_code")}
    nomeados_no_texto = verifier._countries_named_in(
        value_refs.MARCADOR_NA_RESPOSTA.sub("", texto), candidatos, state.get("locale")
    )
    # Cada frase, e no fim a resposta inteira — esta só para um ponto cujo país
    # não aparece escrito em lado nenhum.
    trechos = [(frase, False) for frase in _FIM_DE_FRASE.split(texto)] + [(texto, True)]
    for frase, _inteira in trechos:
        vistos: dict[tuple, str] = {}
        for marcador in value_refs.MARCADOR_NA_RESPOSTA.findall(frase):
            marcador = f"{{{marcador}}}"
            cited = por_marcador.get(marcador)
            if (
                cited is None
                or cited.get("field") not in (None, "", "value")
                or not cited.get("country_code")
                or not isinstance(cited.get("value"), int | float)
                # Com o nome do país ESCRITO, nenhum dos marcadores é o nome — é
                # uma reformulação do mesmo valor (ADR 331, D-05: "foi de {v1}
                # (ou seja, cerca de {v2}% ao ano) … Cabo Verde").
                or cited.get("country_code") in nomeados_no_texto
            ):
                continue
            chave = ponto(cited)
            primeiro = vistos.setdefault(chave, marcador)
            if primeiro != marcador and por_marcador[primeiro].get("field") != "country_name":
                por_marcador[primeiro]["field"] = "country_name"
                nomeados.append(primeiro)
    if nomeados:
        logger.info(
            "country_name_set_by_server",
            extra={"trace_id": state["trace_id"], "placeholders": nomeados},
        )
    return citados


def _com_o_ano_mais_recente(state: ESGQueryState) -> list[dict]:
    """O ponto mais recente da série, quando a pergunta não pede outro (ADR 337).

    Medido no L-08 ("Quel est le taux de participation des femmes… en Afrique du
    Sud ?"): a série vai a 2025, a nota do servidor diz "ZAF 2025" (ADR 319), e o
    modelo citou 2023 numa corrida e 2024 na outra — 1 em 5 nas condições de
    produção. Dizer não chegou; o servidor decide.

    Só onde o ano mais recente é a ÚNICA leitura possível, e isso sem ler a
    pergunta em nenhuma língua — tudo vem do que já foi interpretado ou buscado:
      - a pergunta não nomeia ano nem o pede ("em que ano…");
      - nenhuma intenção tem operação ou janela (o Contextualizador leu-as);
      - nenhum cálculo na resposta — uma conta fixa os seus anos;
      - UM ponto citado por série — dois são uma evolução;
      - o valor citado não é extremo da série — "o mais alto" é outro ano;
      - o ano antigo não está escrito na frase, só pelo marcador — trocar o
        número deixava a frase a dizer outro ano.
    Muda a morada inteira: o valor e o ano de todas as citações desse ponto."""
    citados = [dict(c) for c in (state.get("cited_values") or []) if isinstance(c, dict)]
    pergunta = _pergunta_do_turno(state)
    if _ANO_NA_PERGUNTA.search(pergunta) or _PERGUNTA_PEDE_UM_ANO.search(
        _sem_acentos(pergunta).lower()
    ):
        return citados
    intents = getattr(state.get("rewritten"), "intents", None) or []
    if any(i.operation or i.year_from or i.year_to or i.last_n_years for i in intents) or any(
        c.get("kind") == "computed" or c.get("inputs") for c in citados
    ):
        return citados
    pontos: dict[tuple[str, str], set[str]] = {}
    for c in citados:
        if c.get("country_code") and c.get("indicator_code") and str(c.get("year") or "").isdigit():
            pontos.setdefault((str(c["indicator_code"]), str(c["country_code"])), set()).add(
                str(c["year"])
            )
    texto = state.get("final_answer") or ""
    series = {
        (indicador, pais): valores
        for _, indicador, pais, valores in _series_buscadas(state, [p for _, p in pontos])
    }
    trocas: dict[tuple[str, str, str], tuple[str, float]] = {}
    for (indicador, pais), anos in pontos.items():
        valores = {
            a: v
            for a, v in (series.get((indicador, pais)) or {}).items()
            if a.isdigit() and int(a) <= _ano_corrente()
        }
        if len(anos) != 1 or len(valores) < 2:
            continue
        [ano] = anos
        ultimo = max(valores)
        if ano == ultimo or ano not in valores or re.search(rf"\b{ano}\b", texto):
            continue
        if valores[ano] in (max(valores.values()), min(valores.values())):
            continue
        trocas[(indicador, pais, ano)] = (ultimo, valores[ultimo])
    if not trocas:
        return citados
    # As cópias das partes do marcador ({v1:year} → v1_year) podem vir sem o
    # indicador: casam pelo país e ano, que com um ponto por série é o mesmo.
    por_ponto = {(p, a): t for (_, p, a), t in trocas.items()}
    for c in citados:
        chave = (str(c.get("indicator_code")), str(c.get("country_code")), str(c.get("year")))
        troca = trocas.get(chave) or (None if c.get("indicator_code") else por_ponto.get(chave[1:]))
        if troca is None:
            continue
        ultimo, valor = troca
        c["year"] = ultimo
        c["value"] = float(ultimo) if c.get("field") == "year" else valor
    logger.info(
        "latest_year_set_by_server",
        extra={
            "trace_id": state["trace_id"],
            "from_to": {f"{i}/{p}": f"{a}->{trocas[(i, p, a)][0]}" for i, p, a in trocas},
        },
    )
    return citados


# A pergunta pede um ANO como resposta. Sem acentos e em minúsculas.
_PERGUNTA_PEDE_UM_ANO = re.compile(
    r"\b(em que ano|qual (foi )?o ano|que ano|in which year|what year|which year"
    r"|en que ano|que ano|en quelle annee|quelle annee)\b"
)


def _com_o_ano_onde_ele_e_pedido(state: ESGQueryState) -> list[dict]:
    """As citações com `field: "year"` onde a resposta pede o ano e cita a
    quantidade — CORRIGIDAS pelo servidor, não recusadas (ADR 306).

    Medido nas derivadas novas: "In which year did Brazil record its highest
    tree cover loss?" saiu "...highest tree cover loss in 5378610." O modelo
    citou o ponto certo — BRA/2016 — e o campo errado. A recusa do ADR 216 nem
    disparou: ela procura uma palavra-"ano" antes do marcador, e a frase dizia
    "in". No D-07, quando disparou, o resultado foi `unchanged`.

    O ano está na morada que o modelo escreveu; escolher qual dos dois números
    do ponto de dados vai para o texto é uma decisão que o servidor pode tomar.
    Duas condições, cada uma suficiente:
      - a frase anuncia um ano antes do marcador (o detector do ADR 216);
      - a PERGUNTA pede um ano, a resposta tem UMA citação, e nenhuma é já o ano.
    Uma resposta com o ano E a quantidade ("foi 2023, com 12460 hectares") tem
    duas citações e fica como está."""
    citados = [dict(c) for c in (state.get("cited_values") or [])]
    suspeitos = set(_year_claims({**state, "cited_values": citados}))
    pede = bool(_PERGUNTA_PEDE_UM_ANO.search(_sem_acentos(_pergunta_do_turno(state)).lower()))
    so_uma = len(citados) == 1 and citados[0].get("field") in (None, "", "value")
    corrigidos = []
    for cited in citados:
        marcador = f"{{{cited.get('placeholder')}}}"
        if marcador in suspeitos or (
            pede and so_uma and _parece_um_ano(_ano_citado(cited)) and not cited.get("inputs")
        ):
            cited["field"] = "year"
            cited["value"] = _ano_citado(cited)
            corrigidos.append(marcador)
    if corrigidos:
        logger.info(
            "year_field_set_by_server",
            extra={"trace_id": state["trace_id"], "placeholders": corrigidos},
        )
    return citados


def _ano_citado(cited: dict) -> float | None:
    """O `year` da morada como número, ou None. Um intervalo ("2013-2023") não é
    um ano e não serve de prova nenhuma aqui."""
    try:
        return float(str(cited.get("year")).strip())
    except (TypeError, ValueError):
        return None


def _rotulo_dos_inputs(cited: dict) -> str | None:
    """O país (ou o ano) de que uma citação calculada fala.

    Um valor calculado pode não ter `country_code` próprio e trazer os países só
    nos `inputs` (ADR 259). Com inputs de países DIFERENTES — a diferença entre
    dois — a citação não é de nenhum candidato, e devolve-se None: ela não entra
    na comparação em vez de entrar com um rótulo adivinhado."""
    entradas = [e for e in (cited.get("inputs") or []) if isinstance(e, dict)]
    if not entradas:
        return None
    paises = {str(e.get("country_code")) for e in entradas if e.get("country_code")}
    if len(paises) == 1:
        return paises.pop()
    anos = {str(e.get("year")) for e in entradas if e.get("year")}
    return anos.pop() if len(anos) == 1 else None


def _moradas_de(cited: dict) -> frozenset:
    """As moradas de uma citação, para reconhecer duas citações do MESMO
    candidato."""
    from src.agents import value_refs

    return value_refs._moradas(cited.get("inputs"))


def _candidatos_citados(state: ESGQueryState) -> tuple[dict, dict] | None:
    """Os candidatos que a resposta compara, lidos das citações irmãs.

    Devolve (candidatos_por_rotulo, marcador_por_rotulo) ou None quando não há
    uma comparação que o servidor possa refazer: menos de dois candidatos,
    rótulos repetidos, ou inputs que não resolvem.
    """
    from src.agents import value_refs

    resultados = state.get("tool_call_results") or {}
    candidatos: dict[str, tuple[list[float], list[int | None]]] = {}
    marcadores: dict[str, str] = {}
    _moradas_do_candidato: dict[str, frozenset] = {}
    for cited in state.get("cited_values") or []:
        if cited.get("kind") != "computed":
            continue
        rotulo = _rotulo_dos_inputs(cited)
        marcador = cited.get("placeholder")
        if rotulo is None or not marcador:
            return None
        if rotulo in candidatos:
            # Duas citações com as MESMAS moradas são o mesmo candidato, não uma
            # ambiguidade — e isso acontece: medido no D-08 (ADR 294), o modelo
            # citou cada índice DUAS vezes, quatro citações para dois
            # candidatos, e o servidor desistia da comparação inteira. Sem
            # comparação não há recusa nem veredicto, e a escolha errada
            # passava: "elegeu VNM quando a resposta é ETH".
            #
            # Moradas diferentes com o mesmo rótulo é que são ambíguas, e aí
            # desempatar seria o servidor a escolher qual das duas conta.
            if _moradas_de(cited) == _moradas_do_candidato.get(rotulo):
                continue
            return None
        valores: list[float] = []
        anos: list[int | None] = []
        for entrada in cited["inputs"]:
            _, valor = value_refs.resolve_across(resultados, {**entrada, "field": "value"})
            if valor is None:
                return None
            valores.append(float(valor))
            ano = entrada.get("year")
            anos.append(int(ano) if str(ano).isdigit() else None)
        candidatos[rotulo] = (valores, anos)
        marcadores[rotulo] = marcador
        _moradas_do_candidato[rotulo] = _moradas_de(cited)
    if len(candidatos) < 2:
        return None
    return candidatos, marcadores


def _candidatos_de_uma_citacao(state: ESGQueryState) -> tuple[dict, str | None] | None:
    """Os candidatos lidos dos `inputs` de UMA citação, agrupados por país.

    Esta é a forma que o `run_analysis` produz, e desde o ADR 268 é a única que
    existe: o código compara os três países e devolve o valor do vencedor, pelo
    que a resposta cita UM valor cujos `inputs` trazem os seis pontos (três
    países, dois anos). O `_candidatos_citados` procura o contrário — uma
    citação por candidato, com um marcador cada — que era a forma do `compute`.

    Medido no D-02 depois do ADR 268: `cited_values` tem uma entrada,
    `country_code: "ZAF"`, e `inputs` com AGO/2015, AGO/2020, ETH/2015,
    ETH/2020, ZAF/2015, ZAF/2020. A comparação é refazível — os dados estão
    todos ali — mas a maquinaria do ADR 267 ficou a olhar para a forma antiga, e
    é por isso que a recusa deixou de disparar.

    O candidato ELEITO vem do `country_code` da citação e não de um marcador:
    com uma só citação todos os candidatos partilhariam o mesmo placeholder, e
    `answer_selects` não os distinguiria.

    Devolve (candidatos_por_pais, pais_eleito), ou None quando a comparação não
    é refazível: menos de dois países, um input sem país, números de pontos
    diferentes por país — que torna as quantidades incomparáveis — ou um input
    que não resolve."""
    from src.agents import value_refs

    calculadas = [c for c in (state.get("cited_values") or []) if c.get("kind") == "computed"]
    if len(calculadas) != 1:
        return None
    cited = calculadas[0]
    entradas_todas = [e for e in (cited.get("inputs") or []) if isinstance(e, dict)]
    if not entradas_todas:
        return None

    # Por PAÍS quando a comparação é entre países, por ANO quando é entre anos.
    # A mesma ordem de preferência do `_rotulo_dos_inputs` na forma irmã: o D-07
    # pergunta em QUE ANO a perda caiu mais, e agrupar só por país devolvia um
    # candidato e nenhuma comparação.
    paises = {str(e["country_code"]) for e in entradas_todas if e.get("country_code")}
    por_pais = len(paises) > 1
    if not por_pais and len(_paises_da_pergunta(state)) > 1:
        # O buraco que o recurso ao ANO abria, e vale a pena escrevê-lo.
        #
        # Medido no D-02: a pergunta nomeia três países, mas a citação declarou
        # só os dois pontos do VENCEDOR. Agrupar por ano fazia de 2015 e 2020
        # dois candidatos — quando eles são os dois INPUTS de uma subtracção — e
        # com um critério de nível teria escrito "Answer: 2015." para uma
        # pergunta que pede um país. Aqui salvou o acaso: `largest_decrease` é
        # incompatível com o `identity`.
        #
        # A guarda não é sobre a citação, é sobre a PERGUNTA: quando ela nomeia
        # vários países, a comparação é entre países, e uma citação que só traz
        # um deles não é uma comparação refazível. Devolve-se None — nenhum
        # veredicto — em vez de um veredicto sobre o eixo errado.
        return None
    chave = "country_code" if por_pais else "year"
    eleito = cited.get("country_code") if por_pais else cited.get("year")
    grupos: dict[str, list[dict]] = {}
    for entrada in entradas_todas:
        if not entrada.get(chave):
            return None
        grupos.setdefault(str(entrada[chave]), []).append(entrada)
    if len(grupos) < 2:
        return None
    # O eleito é OPCIONAL (ADR 274): o `country_code` de uma citação calculada
    # sobre vários países vem numa corrida e não vem na seguinte, e o servidor
    # não pode depender dele para saber quem ganhou — calcula-o. Quando vem,
    # serve de confronto.
    eleito = str(eleito) if eleito and str(eleito) in grupos else None
    if len({len(entradas) for entradas in grupos.values()}) != 1:
        # Números de pontos diferentes não são a mesma quantidade, e eleger
        # entre elas não significa nada.
        return None
    resultados = state.get("tool_call_results") or {}
    candidatos: dict[str, tuple[list[float], list[int | None]]] = {}
    for pais, entradas in grupos.items():
        valores: list[float] = []
        anos: list[int | None] = []
        # Pela mesma razão: o ano mais antigo primeiro, decidido aqui e não pela
        # ordem em que o modelo escreveu os `inputs`.
        entradas = sorted(entradas, key=lambda e: str(e.get("year") or ""))
        for entrada in entradas:
            _, valor = value_refs.resolve_across(resultados, {**entrada, "field": "value"})
            if valor is None:
                return None
            valores.append(float(valor))
            ano = entrada.get("year")
            anos.append(int(ano) if str(ano).isdigit() else None)
        candidatos[pais] = (valores, anos)
    return candidatos, eleito


def _criterio_declarado(state: ESGQueryState) -> str | None:
    """O critério de uma pergunta "qual deles", de quem o soube ler.

    Preferência ao que o CONTEXTUALIZADOR leu da pergunta (ADR 273), e só
    depois ao que o orquestrador declarou. A razão é medida: pedido ao
    orquestrador, o critério foi declarado zero vezes em quatro corridas — lá é
    uma instrução num prompt de 5400 tokens, a competir com vinte outras, no
    meio da tarefa. O critério é uma propriedade da PERGUNTA, e o
    Contextualizador já a decompõe na chamada que já se paga.

    O do orquestrador continua a valer: se uma versão antiga do prompt do
    Contextualizador não preencher o campo, o comportamento é o de antes."""
    intents = [
        intent
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope and intent.selection_criterion in operations.CRITERIOS
    ]
    declarados = {intent.selection_criterion for intent in intents}
    if len(declarados) == 1:
        # Dois pedidos com critérios DIFERENTES na mesma mensagem não dizem qual
        # governa esta resposta, e escolher um era o servidor a adivinhar.
        return declarados.pop()
    criterio = state.get("selection_criterion")
    return criterio if criterio in operations.CRITERIOS else None


def _indicador_da_citacao(resultados: dict, cited: dict) -> str | None:
    """O indicador de uma citação medida que não o declara, lido dos bundles.

    Só quando UM indicador do turno tem esse país nesse ano: dois indicadores
    possíveis seria o servidor a adivinhar qual série a resposta comparava."""
    pais, ano = cited.get("country_code"), str(cited.get("year") or "")
    achados = {
        b.get("indicator_code")
        for r in resultados.values()
        if isinstance(r, dict)
        for b in (r.get("bundles") or [])
        if isinstance(b, dict)
        and b.get("country_code") == pais
        and (b.get("values") or {}).get(ano) is not None
    }
    achados.discard(None)
    return achados.pop() if len(achados) == 1 else None


def _candidatos_da_pergunta(state: ESGQueryState) -> tuple[dict, str | None] | None:
    """Os candidatos que a PERGUNTA nomeou, completados a partir do fetch.

    A última dependência a cair (ADR 275). Medido ao vivo no D-02: o critério
    chega, os três países estão no resultado do fetch, e a citação declara só os
    dois pontos do VENCEDOR — "South Africa ... from 70157 in 2015 to 62247 in
    2020". Sem os outros dois candidatos não havia comparação a refazer, e o
    servidor calava-se numa pergunta que pedia exactamente uma comparação.

    Então os candidatos não vêm da citação: vêm dos países que o
    Contextualizador leu da pergunta, e os valores vêm das MESMAS moradas que a
    resposta usou, com o país trocado. O indicador e os anos são os que a
    citação declara — não se escolhe a janela nem a série, só se completa o
    conjunto de candidatos que a pergunta pediu.

    O `resolve_across` procura em TODOS os resultados do turno pela morada
    semântica (ADR 103), por isso isto não precisa de saber qual chamada trouxe
    cada país.

    None quando o conjunto não fica completo: um país da pergunta sem dados é um
    candidato em falta, e eleger entre os que sobraram respondia a uma pergunta
    diferente daquela que foi feita."""
    from src.agents import value_refs

    paises = _paises_da_pergunta(state)
    if len(paises) < 2:
        return None
    resultados = state.get("tool_call_results") or {}
    citados = [c for c in (state.get("cited_values") or []) if isinstance(c, dict)]
    calculadas = [c for c in citados if c.get("kind") == "computed"]
    if len(calculadas) == 1:
        cited = calculadas[0]
        entradas = [e for e in (cited.get("inputs") or []) if isinstance(e, dict)]
        indicador = cited.get("indicator_code") or next(
            (e.get("indicator_code") for e in entradas if e.get("indicator_code")), None
        )
        # ORDENADOS, e não na ordem em que o modelo os declarou. A ordem decide o
        # sinal: `difference` é `a - b` e `percent_change` é `(b - a) / a`, pelo que
        # 2020 antes de 2015 inverte o resultado e troca o vencedor. A biblioteca
        # espera o mais antigo primeiro — o `cagr` chega a validá-lo — e essa é uma
        # convenção do servidor, não uma informação a pedir ao modelo.
        anos = sorted({str(e["year"]) for e in entradas if e.get("year")})
    elif not calculadas:
        # Um NÍVEL, sem conta (ADR 369). Medido no HD2-19: "qual tem a fertilidade
        # mais alta" entre quatro países, a resposta citou só o valor MEDIDO do
        # eleito — a Argélia com 2,723, quando o Egito tinha 2,735 — e sem
        # citação calculada o servidor não confrontava a escolha. Os candidatos
        # são os mesmos (os países da pergunta), no ano que a citação declara,
        # e a operação é o `identity`.
        medidas = [
            c
            for c in citados
            if c.get("kind", "measured") == "measured" and c.get("field", "value") == "value"
        ]
        if len(medidas) != 1 or not medidas[0].get("year"):
            return None
        cited = medidas[0]
        indicador = cited.get("indicator_code") or _indicador_da_citacao(resultados, cited)
        anos = [str(cited["year"])]
    else:
        return None
    if not indicador or not anos:
        return None
    candidatos: dict[str, tuple[list[float], list[int | None]]] = {}
    for pais in paises:
        valores: list[float] = []
        for ano in anos:
            _, valor = value_refs.resolve_across(
                resultados,
                {
                    "country_code": pais,
                    "indicator_code": indicador,
                    "year": ano,
                    "field": "value",
                },
            )
            if valor is None:
                return None
            valores.append(float(valor))
        candidatos[pais] = (valores, [int(a) if a.isdigit() else None for a in anos])
    eleito = cited.get("country_code")
    return candidatos, (str(eleito) if eleito and str(eleito) in candidatos else None)


def _comparacao_a_refazer(state: ESGQueryState) -> tuple[dict, str | None, dict | None] | None:
    """A comparação que o servidor pode refazer, nas DUAS formas de citação.

    Devolve (candidatos, rotulo_eleito, marcadores_por_rotulo_ou_None). Os
    marcadores só existem quando cada candidato tem a SUA citação: na forma do
    `run_analysis` há uma citação só para todos, e a recusa não tem um
    `answer_selects` novo para pedir — o que ela pede é a FRASE, que é o que
    está errado."""
    # O CRITÉRIO é o portão, e não o `answer_selects` (ADR 274). Ele vem do
    # Contextualizador, que só o escreve quando a PERGUNTA pede um único
    # vencedor — é esse o sinal de que isto é uma pergunta "qual deles", e é um
    # sinal que não depende de o modelo preencher campo nenhum. O D-11 ("Brasil
    # e Polónia", quer os dois números) não recebe critério e não entra aqui.
    if _criterio_declarado(state) is None:
        return None
    escolhido = state.get("answer_selects")
    irmas = _candidatos_citados(state)
    if irmas is not None:
        candidatos, marcadores = irmas
        # None quando a escolha não aponta para candidato nenhum: o servidor
        # calcula o vencedor de qualquer modo, e sem nada para confrontar não
        # há recusa.
        eleito = next((r for r, m in marcadores.items() if m == escolhido), None)
        return candidatos, eleito, marcadores
    uma = _candidatos_de_uma_citacao(state) or _candidatos_da_pergunta(state)
    if uma is None:
        return None
    candidatos, eleito = uma
    return candidatos, eleito, None


def _operacao_comum(candidatos: dict, state: ESGQueryState) -> str | None:
    """A operação que reproduz TODOS os candidatos a partir dos seus inputs.

    Tem de ser a mesma para todos: comparar um `difference` com um
    `percent_change` é comparar quantidades diferentes, e eleger entre elas não
    significa nada. Quando não há uma única operação comum, o servidor não
    julga."""
    comuns = None
    for valores, anos in candidatos.values():
        possiveis = set()
        for nome in operations.OPERACOES:
            try:
                operations.calcular(nome, valores, anos)
            except operations.OperacaoInvalida:
                continue
            possiveis.add(nome)
        comuns = possiveis if comuns is None else comuns & possiveis
    if not comuns:
        return None
    # A da PERGUNTA primeiro (ADR 276). A operação decide a unidade do número
    # que a resposta cita — "a maior queda" em hectares é um `difference`, "em
    # percentagem" é um `percent_change` — e isso está nas palavras, não na
    # ordem do nosso dicionário. Só vale se se aplicar a TODOS os candidatos:
    # uma operação declarada que não serve um deles não os torna comparáveis.
    pedida = _operacao_da_pergunta(state)
    if pedida in comuns:
        return pedida
    # Sem declaração, `difference` primeiro e depois a ordem da biblioteca: a
    # unidade em que o indicador é publicado é a leitura mais conservadora de
    # "quanto mudou", e não introduz uma escala que os dados não trazem.
    for nome in ("difference", *operations.OPERACOES):
        if nome in comuns:
            return nome
    return None


def _operacao_da_pergunta(state: ESGQueryState) -> str | None:
    """A operação que o Contextualizador leu da pergunta (ADR 276).

    `None` quando não há uma só: dois pedidos a pedir operações diferentes na
    mesma mensagem não dizem qual governa esta comparação, e escolher uma era o
    servidor a adivinhar — a mesma regra do critério (ADR 273)."""
    declaradas = {
        intent.operation
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope and intent.operation in operations.OPERACOES
    } - operations.INTERNAS
    return declaradas.pop() if len(declaradas) == 1 else None


def _veredicto_do_servidor(state: ESGQueryState) -> dict | None:
    """Quem ganhou, dito pelo servidor, para a resposta o poder AFIRMAR.

    O defeito que isto fecha, medido ao vivo no D-08: a pergunta diz "say which
    improved more" e a resposta entregue foi "...Ethiopia's is 48.608 ... and
    Viet Nam's is 60.726." Os dois números certos, a conclusão em lado nenhum.
    O avaliador deu-a por boa porque o `answer_selects` elege a Etiópia na
    estrutura e a palavra "Ethiopia" aparece no texto — ele só consegue ver que
    o nome APARECE, não que algo foi afirmado sobre ele.

    Por que o servidor escreve a frase em vez de recusar a resposta: nenhuma
    regra sobre o TEXTO distingue um veredicto de uma enumeração. "Ethiopia
    improved more." nomeia só o vencedor; "Ethiopia improved more than Viet
    Nam." é igualmente correcta e nomeia os dois, pelo que uma regra do tipo "a
    frase do veredicto nomeia só o vencedor" recusaria a forma mais natural de
    o dizer. E procurar "more"/"mais"/"maior" precisa de listas de palavras em
    quatro línguas. O custo de errar aqui é uma frase redundante; o de recusar
    seria rejeitar uma resposta certa.

    E o sinal NÃO é escolhido pelo modelo. Ele dá a intenção em palavras
    (`selection_criterion`, que acerta — é ler a pergunta) e o servidor resolve
    se isso é o máximo ou o mínimo a partir do `maior_significa` da operação
    (ADR 267): no D-02 a MESMA pergunta dá a África do Sul pelo máximo com
    `difference` e pelo mínimo com `percent_change`.

    Só devolve algo quando os DOIS caminhos independentes concordam — a
    selecção do servidor e o `answer_selects` do modelo. Se divergirem, o
    `_selecao_errada` recusa a resposta e não se afirma nada: sem esta condição
    um critério mal declarado tornava uma resposta errada mais confiante, que é
    o único sítio onde escrever o veredicto piora as coisas."""
    refazivel = _comparacao_a_refazer(state)
    if refazivel is None:
        return None
    candidatos, eleito, _ = refazivel
    criterio = _criterio_declarado(state)
    nome = _operacao_comum(candidatos, state)
    if nome is None:
        return None
    try:
        selecao = operations.selecionar(nome, candidatos, criterio)
    except operations.OperacaoInvalida:
        return None
    if len(selecao.vencedores) != 1:
        # Um empate não dá um veredicto: afirmar um vencedor onde há dois era
        # pior do que não afirmar nenhum.
        return None
    vencedor = selecao.vencedores[0]
    if eleito is not None and eleito != vencedor:
        # Discordam: é o `_selecao_errada` que trata este caso, com uma recusa.
        # Sem eleição do modelo não há discordância possível, e o vencedor sai
        # da mesma — é o servidor a escrever o nome que a canalização não
        # transporta (ADR 274).
        return None
    return {
        "vencedor": vencedor,
        "criterio": criterio,
        "operacao": nome,
        "valor": selecao.resultados.get(vencedor),
    }


def recusa_da_submissao(state: ESGQueryState) -> str | None:
    """As conferências da resposta submetida, e o nó que a devolve ao modelo.

    Quem as chama é o VERIFICADOR, antes de servir os valores (ADR 396): conferir
    a resposta e mandá-la refazer é verificação, e com elas no orquestrador a
    condição "sem verificador" da H1c desligava só metade da peça. Vivem aqui
    porque leem os internos do ciclo; a decisão é do verificador. None = passa."""
    if not _ha_uma_submissao(state):
        # Sem uma chamada `submit_final_answer` não há a que responder: a recusa
        # volta como resultado DESSA chamada (o padrão da ADR 73).
        return None
    if _should_retry_for_coverage(state):
        return "coverage_retry"
    if _should_demand_a_search(state):
        return "search_retry"
    if _should_demand_the_missing_citations(state):
        return "placeholder_retry"
    if _should_demand_the_right_references(state):
        return "reference_retry"
    return None


def _ha_uma_submissao(state: ESGQueryState) -> bool:
    return any(
        (chamada.get("function") or {}).get("name") == "submit_final_answer"
        for m in state.get("messages") or []
        if m.get("role") == "assistant"
        for chamada in m.get("tool_calls") or []
    )


def rota_da_submissao(state: ESGQueryState) -> str:
    """A recusa, ou "verify" quando a resposta passa nas conferências."""
    return recusa_da_submissao(state) or "verify"


# Os nós que devolvem uma resposta ao modelo; o grafo liga-os depois do `verify`.
NOS_DE_RECUSA = (
    "coverage_retry",
    "search_retry",
    "placeholder_retry",
    "reference_retry",
    "unsourced_number_retry",
    "uncovered_retry",
)


def route_after_agent_step(state: ESGQueryState) -> str:
    # submit_final_answer never appears here — agent_step already clears
    # pending_tool_call to None in that case before returning. A resposta
    # submetida vai sempre ao verificador, que confere e decide (ADR 396).
    pending = state["pending_tool_call"]
    if pending is None:
        return "verify"
    if pending["name"] == "ask_user_to_clarify":
        return "ask_user_to_clarify"
    return "execute_tool"


def route_after_execute_tool(state: ESGQueryState) -> str:
    # pending_tool_call is None in the normal case (execute_tool always
    # clears it) — non-None here means execute_tool just forced a
    # clarification (see _forced_clarification_call), which skips
    # agent_step entirely: the model never gets a turn to decide whether
    # to ask, low confidence goes straight to the user.
    if state["pending_tool_call"] is not None:
        return "ask_user_to_clarify"
    return "agent_step"
