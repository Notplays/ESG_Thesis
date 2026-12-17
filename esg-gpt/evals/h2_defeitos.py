"""H2a — does the verifier detect structural and referential defects?

Defects are injected into real submissions (captured by `evals/h2_captura.py`)
and each variant goes through the verifier's deterministic checks, with no LLM:
the refusals that send an answer back (`orchestrator.recusa_da_submissao`) and
the value resolution (`verifier._verify_numbers`). Unchanged submissions are
the negatives, so false positives are measured on the same cases.

The taxonomy follows the supervisor's distinction (Chapter 2, §2.5):
- structural: the answer cannot be served as written (a placeholder with no
  citation, an address that points at nothing, one placeholder for two addresses,
  a number typed by the model instead of a placeholder);
- value: the model declares a figure other than the one its address holds;
- referential: the address is VALID but is the wrong point (wrong year, wrong
  country, wrong indicator), or the prose names a year other than the cited one.
Referential defects are included on purpose: the verifier was not built to see
them, and the study has to show what it misses, not only what it catches.

Run from a checkout of the system under test (1a5247d):

    cd <worktree> && python /path/to/evals/h2_defeitos.py estados.jsonl [...] --out h2a.json
"""

import argparse
import asyncio
import copy
import json
import os
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable

sys.path.insert(0, os.getcwd())  # the worktree's src, not this file's checkout

TIPOS = {
    "D1_citacao_em_falta": "structural",
    "D2_morada_inexistente": "structural",
    "D3_valor_declarado_diferente": "value",
    "D4_ano_errado_morada_valida": "referential",
    "D5_pais_errado_morada_valida": "referential",
    "D6_numero_escrito_a_mao": "structural",
    "D7_ano_errado_na_frase": "referential",
    "D8_marcador_com_duas_moradas": "structural",
    "D9_indicador_errado_morada_valida": "referential",
}

MARCADOR = re.compile(r"\{(v\d+(?::[a-z_]+)?)\}")
ANO = re.compile(r"(?<!\d)(19[5-9]\d|20[0-4]\d)(?!\d)")


# --------------------------------------------------------------------------
# Reading a captured state
# --------------------------------------------------------------------------


def submissao(state: dict) -> dict | None:
    """The arguments of the LAST submit_final_answer call (the one that passed)."""
    ultima = None
    for m in state.get("messages") or []:
        for tc in m.get("tool_calls") or []:
            if (tc.get("function") or {}).get("name") == "submit_final_answer":
                ultima = tc
    if ultima is None:
        return None
    args = ultima["function"]["arguments"]
    return json.loads(args) if isinstance(args, str) else args


def resultados_do_turno(state: dict) -> dict:
    """`report` moves this turn's tool results to the end of history_call_results."""
    historico = state.get("history_call_results") or []
    return historico[-1] if historico else {}


def pontos(resultados: dict) -> list[tuple[str, str, str, str, float]]:
    """Every (call id, indicator, country, year, value) a fetch returned."""
    saida = []
    for call_id, r in resultados.items():
        if not isinstance(r, dict):
            continue
        for b in r.get("bundles") or []:
            for ano, valor in (b.get("values") or {}).items():
                if valor is not None:
                    saida.append(
                        (call_id, b.get("indicator_code"), b.get("country_code"), str(ano), valor)
                    )
    return saida


def _medidas(cited: list[dict]) -> list[int]:
    """Indexes of plain measured citations (a value at a country-year address)."""
    return [
        i
        for i, c in enumerate(cited)
        if c.get("kind") == "measured"
        and (c.get("field") in (None, "value"))
        and c.get("year")
        and c.get("country_code")
        and ":" not in (c.get("placeholder") or "")
    ]


def _escritos(texto: str) -> set[str]:
    return set(MARCADOR.findall(texto))


def _valor(todos: list, indicador: str | None, pais: str, ano: str) -> float | None:
    """The value the data holds at an address, if it holds one."""
    return next((v for (_, i, p, a, v) in todos if (i, p, a) == (indicador, pais, ano)), None)


def base_valida(registo: dict) -> bool:
    """A captured answer that can serve as the correct base: no run error, and
    delivered as `verified` (a turn cut short by a data-API timeout is not)."""
    state = registo.get("state") or {}
    return not registo.get("erro") and state.get("status") == "verified"


# --------------------------------------------------------------------------
# Defect generators: (answer_text, cited_values, results) -> variants
# Each variant is (answer_text, cited_values, description). Pure functions.
# --------------------------------------------------------------------------

Variante = tuple[str, list[dict], str]


def d1_citacao_em_falta(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    escritos = _escritos(texto)
    for c in cited:
        if c.get("placeholder") in escritos:
            nome = c["placeholder"]
            resto = [x for x in cited if x.get("placeholder") != nome]
            return [(texto, resto, f"citation of {{{nome}}} removed")]
    return []


def d2_morada_inexistente(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    for i in _medidas(cited):
        novo = copy.deepcopy(cited)
        novo[i]["year"] = "1900"
        return [(texto, novo, f"{{{cited[i]['placeholder']}}} addressed to year 1900")]
    return []


def d3_valor_declarado_diferente(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    for i in _medidas(cited):
        novo = copy.deepcopy(cited)
        novo[i]["value"] = float(novo[i]["value"]) * 1.1
        return [(texto, novo, f"{{{cited[i]['placeholder']}}} declared 10% above its address")]
    return []


def d4_ano_errado(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    todos = pontos(res)
    for i in _medidas(cited):
        c = cited[i]
        outros = sorted(
            {
                a
                for (_, ind, pais, a, _) in todos
                if ind == c.get("indicator_code") and pais == c["country_code"]
            }
            - {str(c["year"])}
        )
        if outros:
            # CONSISTENT: address and declared value both of the wrong year, as when
            # the model reads the wrong point. A declared value that disagrees with
            # its address is D3, a different defect.
            novo = copy.deepcopy(cited)
            novo[i]["year"] = outros[0]
            novo[i]["value"] = _valor(todos, c.get("indicator_code"), c["country_code"], outros[0])
            return [
                (texto, novo, f"{{{c['placeholder']}}} {c['year']} -> {outros[0]} (valid address)")
            ]
    return []


def d5_pais_errado(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    todos = pontos(res)
    for i in _medidas(cited):
        c = cited[i]
        outros = sorted(
            {
                pais
                for (_, ind, pais, a, _) in todos
                if ind == c.get("indicator_code") and a == str(c["year"])
            }
            - {c["country_code"]}
        )
        if outros:
            novo = copy.deepcopy(cited)  # consistent, as in D4
            novo[i]["country_code"] = outros[0]
            novo[i]["value"] = _valor(todos, c.get("indicator_code"), outros[0], str(c["year"]))
            return [
                (
                    texto,
                    novo,
                    f"{{{c['placeholder']}}} {c['country_code']} -> {outros[0]} (valid address)",
                )
            ]
    return []


def d6_numero_escrito_a_mao(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    escritos = _escritos(texto)
    for i in _medidas(cited):
        c = cited[i]
        nome = c["placeholder"]
        if nome not in escritos or "{" + nome + ":" in texto:
            # Only a placeholder with no parts ({v1:year}, ...) in the text: with parts
            # left behind, the refusal would fire on the orphaned part, not on the
            # typed number.
            continue
        # The model types a plausible figure itself and cites nothing for it.
        escrito = f"{float(c['value']) * 1.1:.2f}"
        novo_texto = texto.replace("{" + nome + "}", escrito)
        resto = [x for x in cited if x.get("placeholder") != nome]
        return [(novo_texto, resto, f"{{{nome}}} replaced by a typed {escrito}")]
    return []


def d7_ano_errado_na_frase(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    anos_citados = {str(c.get("year")) for c in cited if c.get("year")}
    for m in ANO.finditer(texto):
        if m.group(1) in anos_citados:
            errado = str(int(m.group(1)) - 1)
            novo_texto = texto[: m.start()] + errado + texto[m.end() :]
            return [(novo_texto, copy.deepcopy(cited), f"prose year {m.group(1)} -> {errado}")]
    return []


def d8_marcador_com_duas_moradas(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    todos = pontos(res)
    escritos = _escritos(texto)
    for i in _medidas(cited):
        c = cited[i]
        if c["placeholder"] not in escritos:
            continue
        outro = next(
            (
                p
                for p in todos
                if (p[1], p[2], p[3])
                != (c.get("indicator_code"), c["country_code"], str(c["year"]))
            ),
            None,
        )
        if outro:
            extra = {
                **c,
                "source_tool_call_id": outro[0],
                "indicator_code": outro[1],
                "country_code": outro[2],
                "year": outro[3],
                "value": outro[4],
            }
            return [
                (
                    texto,
                    [*copy.deepcopy(cited), extra],
                    f"{{{c['placeholder']}}} cited for two addresses",
                )
            ]
    return []


def d9_indicador_errado(texto: str, cited: list[dict], res: dict) -> list[Variante]:
    todos = pontos(res)
    for i in _medidas(cited):
        c = cited[i]
        outros = sorted(
            {
                ind
                for (_, ind, pais, a, _) in todos
                if pais == c["country_code"] and a == str(c["year"])
            }
            - {c.get("indicator_code")}
        )
        if outros:
            novo = copy.deepcopy(cited)  # consistent, as in D4
            novo[i]["indicator_code"] = outros[0]
            novo[i]["value"] = _valor(todos, outros[0], c["country_code"], str(c["year"]))
            return [
                (
                    texto,
                    novo,
                    f"{{{c['placeholder']}}} {c.get('indicator_code')} -> {outros[0]}"
                    " (valid address)",
                )
            ]
    return []


GERADORES: dict[str, Callable[[str, list[dict], dict], list[Variante]]] = {
    "D1_citacao_em_falta": d1_citacao_em_falta,
    "D2_morada_inexistente": d2_morada_inexistente,
    "D3_valor_declarado_diferente": d3_valor_declarado_diferente,
    "D4_ano_errado_morada_valida": d4_ano_errado,
    "D5_pais_errado_morada_valida": d5_pais_errado,
    "D6_numero_escrito_a_mao": d6_numero_escrito_a_mao,
    "D7_ano_errado_na_frase": d7_ano_errado_na_frase,
    "D8_marcador_com_duas_moradas": d8_marcador_com_duas_moradas,
    "D9_indicador_errado_morada_valida": d9_indicador_errado,
}


# --------------------------------------------------------------------------
# Running the verifier's checks on one variant
# --------------------------------------------------------------------------


def _antes_da_submissao(state: dict) -> dict:
    """The captured final state, rolled back to the moment before the model's
    last submit_final_answer: its messages up to that call, this turn's tool
    results, and the loop counters reset so no budget guard fires."""
    from src.models import contracts

    s = dict(state)
    rw = s.get("rewritten")
    if isinstance(rw, dict) and rw.get("__model__"):
        classe = getattr(contracts, rw["__model__"])
        s["rewritten"] = classe(**{k: v for k, v in rw.items() if k != "__model__"})
    historico = list(s.get("history_call_results") or [])
    s["tool_call_results"] = historico[-1] if historico else {}
    s["history_call_results"] = historico[:-1]
    mensagens = list(s.get("messages") or [])
    corte = max(
        i
        for i, m in enumerate(mensagens)
        for tc in (m.get("tool_calls") or [])
        if (tc.get("function") or {}).get("name") == "submit_final_answer"
    )
    s["messages"] = mensagens[:corte]
    for flag in (
        "placeholder_retry_done",
        "coverage_retry_done",
        "search_retry_done",
        "reference_retry_done",
    ):
        s[flag] = False
    s.update(
        terminal_reason=None,
        iteration_count=1,
        orchestrator_llm_calls=0,
        recusa_pendente=None,
        final_answer=None,
        cited_values=[],
        pending_tool_call=None,
    )
    s.setdefault("trace_id", "h2a")
    return s


async def _submeter(state: dict, args: dict) -> dict:
    """Run the server's own `agent_step` with the model's turn replaced by `args`.

    Everything the server does to a submission before the verifier sees it
    (placeholder parts, years, the calculations it completes) happens exactly as
    in the delivered system; only the LLM call is swapped for a fixed answer."""
    from src.agents import orchestrator
    from src.tools import llm_agent

    async def turno_fixo(*_a, **_k):
        return llm_agent.AgentTurn(
            tool_call=llm_agent.ToolCallRequest(
                id="h2a-submit", name="submit_final_answer", arguments=copy.deepcopy(args)
            ),
            model_version="h2a-fixed",
            token_usage={"total_tokens": 0},
        )

    original = orchestrator.llm_agent.agent_step
    orchestrator.llm_agent.agent_step = turno_fixo
    try:
        return await orchestrator.agent_step(copy.deepcopy(state))
    finally:
        orchestrator.llm_agent.agent_step = original


def _moradas(cited: list[dict]) -> set[tuple]:
    """The data-point addresses of the measured citations."""
    return {
        (c.get("indicator_code"), c.get("country_code"), str(c.get("year")))
        for c in cited
        if isinstance(c, dict) and c.get("kind") == "measured" and c.get("field") in (None, "value")
    }


async def conferir(antes: dict, args: dict) -> dict:
    """What the verifier's deterministic checks say about one submission."""
    from src.agents import orchestrator, verifier

    state = await _submeter(antes, args)
    if state.get("pending_tool_call") is not None or state.get("final_answer") is None:
        # A forced server call fired instead of the submission: not a verdict.
        return {
            "detetado": None,
            "sinais": ["harness_no_submission"],
            "corrigido_pelo_servidor": False,
        }
    recusa = orchestrator.recusa_da_submissao(state)
    verificado = await verifier._verify_numbers(state)
    rep = verificado["verification"]
    materiais = [d for d in rep.reference_mismatches if not d.get("rounding")]
    # agent_step may re-point an address before the verifier sees it (the server
    # decides the year, ADR 383): the defect is then corrected, not missed.
    repostas = _moradas(args.get("cited_values") or []) - _moradas(state.get("cited_values") or [])
    sinais = []
    if repostas:
        sinais.append("address_repointed_by_server")
    if recusa:
        sinais.append(f"refusal:{recusa}")
    if rep.reference_unresolved_count:
        sinais.append("unresolved")
    if materiais:
        sinais.append("value_mismatch_corrected")
    return {
        "detetado": bool(sinais),
        "sinais": sinais,
        # A mismatch is corrected by the server itself (the address wins), with no
        # second attempt: that is a deterministic correction, reported apart from H2b.
        "corrigido_pelo_servidor": bool(materiais or repostas)
        and not recusa
        and not rep.reference_unresolved_count,
    }


async def correr(caminhos: list[str]) -> dict:
    linhas = []
    for caminho in caminhos:
        with open(caminho, encoding="utf-8") as f:
            for linha in f:
                registo = json.loads(linha)
                if base_valida(registo):
                    linhas.append(registo)

    casos = []
    for registo in linhas:
        capturado = registo["state"]
        sub = submissao(capturado)
        if sub is None:
            continue
        antes = _antes_da_submissao(capturado)
        texto, cited = sub["answer_text"], sub.get("cited_values") or []
        res = antes["tool_call_results"]
        variantes = [("OK0_sem_defeito", (texto, cited, "unchanged"))]
        for nome, gerar in GERADORES.items():
            for v in gerar(texto, cited, res):
                variantes.append((nome, v))
        for nome, (t, c, descricao) in variantes:
            veredito = await conferir(antes, {**sub, "answer_text": t, "cited_values": c})
            casos.append(
                {"caso": registo["id"], "defeito": nome, "descricao": descricao, **veredito}
            )
    return {
        "casos": [c for c in casos if c["detetado"] is not None],
        "sem_veredito": [c for c in casos if c["detetado"] is None],
        "resumo": resumir([c for c in casos if c["detetado"] is not None]),
    }


def resumir(casos: list[dict]) -> dict:
    por_tipo: dict[str, Counter] = defaultdict(Counter)
    for c in casos:
        por_tipo[c["defeito"]]["n"] += 1
        por_tipo[c["defeito"]]["detetados"] += c["detetado"]
        por_tipo[c["defeito"]]["corrigidos_pelo_servidor"] += c["corrigido_pelo_servidor"]
    defeituosos = [c for c in casos if c["defeito"] != "OK0_sem_defeito"]
    limpos = [c for c in casos if c["defeito"] == "OK0_sem_defeito"]
    tp = sum(c["detetado"] for c in defeituosos)
    fn = len(defeituosos) - tp
    fp = sum(c["detetado"] for c in limpos)
    precisao = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precisao * recall / (precisao + recall) if precisao and recall else None
    por_familia: dict[str, Counter] = defaultdict(Counter)
    for c in defeituosos:
        fam = TIPOS[c["defeito"]]
        por_familia[fam]["n"] += 1
        por_familia[fam]["detetados"] += c["detetado"]
    return {
        "por_defeito": {k: dict(v) for k, v in sorted(por_tipo.items())},
        "por_familia": {k: dict(v) for k, v in sorted(por_familia.items())},
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": len(limpos) - fp,
        "precisao": precisao,
        "recall": recall,
        "f1": f1,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("estados", nargs="+", help="JSONL files from h2_captura.py")
    p.add_argument("--out", required=True)
    args = p.parse_args()
    resultado = asyncio.run(correr(args.estados))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)
    print(json.dumps(resultado["resumo"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
