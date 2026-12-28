"""H2b, prose arm — when the model writes the numbers and one has no source, does a
refusal make the model fix it?

The C3 arm (`h2_correcao.py`) resumes the delivered graph after a refusal of the
verifier. In C2 (VERIFY_NUMBERS_ENABLED=false) the evaluated system has no refusal
for prose numbers: the prose rule (ADR 397) only existed in the evaluation. This
script therefore SIMULATES the refusal, with the same shape as the server's own
("Your answer was NOT delivered. <what failed>. Then call submit_final_answer
again."), and lets the real model answer once more in the C2 configuration.

The variants are the ones H2a detected in prose (`h2_prosa.py --regua inferida`):
value defects flagged by the prose rule (R1) and wrong-year defects flagged by the
inferred address (R2/R3, ADR 450). Each refusal carries the message of the rule
that flagged it.
The conversation is rolled back to before the submission, its system prompt is
swapped for the C2 prompt (`orchestrator_system_prose_numbers`), the defective
submission and the refusal are appended, and the graph continues from the
refusal node.

Corrected (scored afterwards with --pontuar, from the current checkout) = the turn
ends normally, the new answer passes both rules, and every value the base answer
served appears in it at the decimals written.

Run from a checkout of the system under test (1a5247d), with the stack's .env and
VERIFY_NUMBERS_ENABLED=false:

    cd <worktree> && VERIFY_NUMBERS_ENABLED=false python /path/to/evals/h2_correcao_prosa.py \
        --variantes h2a_inferida_variantes.json estados.jsonl [...] --out h2b_prosa.json
    cd <main> && python evals/h2_correcao_prosa.py --pontuar h2b_prosa.json estados.jsonl [...] \
        --out h2b_prosa_pontuado.json
"""

import argparse
import asyncio
import importlib.util
import json
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, os.getcwd())  # the worktree's src and evals, not this file's checkout

_aqui = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("h2_prosa", _aqui / "h2_prosa.py")
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)
h2 = hp.h2
_spec = importlib.util.spec_from_file_location("h2_correcao", _aqui / "h2_correcao.py")
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

PROMPT_PROSA = "orchestrator_system_prose_numbers"
# The version C2 ran with in H1c (sem_verificador_final, ADR 397), not whatever is
# active in the shared database now. The test set runs with --versao-prompt 1.5.0.
VERSAO_H1C = "1.1.0"


async def _prompt_da_h1c(versao: str):
    """The H1c version of the C2 prompt, read without activating it."""
    from sqlalchemy import select

    from src.api.db import get_session_factory
    from src.models.db import PromptVersion
    from src.tools import prompts

    async with get_session_factory()() as session:
        row = await session.scalar(
            select(PromptVersion).where(
                PromptVersion.name == PROMPT_PROSA, PromptVersion.version == versao
            )
        )
    if row is None:
        raise SystemExit(f"{PROMPT_PROSA} {versao} not in the database")
    return prompts.LoadedPrompt(name=row.name, version=row.version, template=row.template)


def recusa(sem_fonte: list[float], morada: list[str]) -> dict:
    """The refusal, shaped like the server's (placeholder_retry, reference_retry)."""
    partes = []
    if sem_fonte:
        numeros = ", ".join(f"{v:g}" for v in sem_fonte)
        partes.append(
            f"It writes {numeros}, and no tool result of this conversation has "
            + ("those numbers" if len(sem_fonte) > 1 else "that number")
            + ". Every number in the answer must be a value from the tool results, rounded "
            "as written, or computed from them with the compute tool."
        )
    if morada:
        partes.append(
            " ".join(morada)
            + ". Each number must be the value of the year and country its sentence names."
        )
    return {
        "error": "number_without_a_source" if sem_fonte else "number_at_the_wrong_address",
        "message": "Your answer was NOT delivered. "
        + " ".join(partes)
        + " Check the figures against the data and call submit_final_answer again.",
    }


def valores_no_texto(esperados: list[float], texto: str) -> bool:
    """Every served value of the base answer is written in the new text."""
    from src.tools import numeros as nm

    escritos = nm.numeros_com_casas(texto or "")
    return all(nm.bate_arredondado(v, escritos) for v in esperados)


async def _prompt_c2(antes: dict, versao: str) -> tuple[str, str]:
    from src.agents import orchestrator

    question = orchestrator._servable_question(antes["rewritten"])
    loaded = await _prompt_da_h1c(versao)
    conteudo = (
        loaded.template.format(question=question)
        + orchestrator._intent_briefing(antes["rewritten"].intents)
        + orchestrator._briefing_de_continuidade(antes)
    )
    return conteudo, f"{loaded.name}:{loaded.version}"


async def continuar(
    antes: dict, sub: dict, texto: str, conteudo: dict, checkpointer, versao_prompt: str
):
    from src.agents.graph import build_graph

    sistema, versao = await _prompt_c2(antes, versao_prompt)
    mensagens = [dict(m) for m in antes["messages"]]
    mensagens[0] = {**mensagens[0], "content": sistema}
    call_id = f"h2b-prosa-{uuid.uuid4().hex[:8]}"
    args = {**sub, "answer_text": texto, "cited_values": []}
    mensagens += [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": "submit_final_answer", "arguments": json.dumps(args)},
                }
            ],
        },
        {"role": "tool", "tool_call_id": call_id, "content": json.dumps(conteudo)},
    ]
    estado = {
        **antes,
        "messages": mensagens,
        "pending_tool_call": None,
        "prompt_versions": {**(antes.get("prompt_versions") or {}), "orchestrator_system": versao},
    }
    grafo = build_graph(checkpointer)
    config = {
        "configurable": {"thread_id": f"eval-h2b-prosa-{uuid.uuid4()}"},
        "recursion_limit": 60,
    }
    # From the refusal node: its only edge goes back to agent_step, as after a real refusal.
    await grafo.aupdate_state(config, estado, as_node="placeholder_retry")
    inicio = time.perf_counter()
    final = await grafo.ainvoke(None, config=config)
    return {
        "final": final,
        "latencia_s": round(time.perf_counter() - inicio, 2),
        "idas_extra": final.get("orchestrator_llm_calls") or 0,
        "clarificacao": bool(final.get("__interrupt__")),
        "prompt": versao,
    }


async def correr(variantes: str, caminhos: list[str], versao_prompt: str) -> dict:
    from src.agents import verifier
    from src.tools.checkpointer import get_checkpointer

    if verifier._is_verification_enabled():
        raise SystemExit("run with VERIFY_NUMBERS_ENABLED=false (C2)")
    checkpointer = await get_checkpointer()
    estados = {}
    for caminho in caminhos:
        for linha in open(caminho, encoding="utf-8"):  # noqa: SIM115
            registo = json.loads(linha)
            if h2.base_valida(registo):
                estados[registo["id"]] = registo["state"]
    detetadas = [
        c
        for c in json.load(open(variantes, encoding="utf-8"))["casos"]  # noqa: SIM115
        if c["detetado"] and c["defeito"] != "OK0_sem_defeito"
    ]
    resultados = []
    for c in detetadas:
        capturado = estados[c["caso"]]
        sub = h2.submissao(capturado)
        antes = h2._antes_da_submissao(capturado)
        conteudo = recusa(c.get("sem_fonte") or [], c.get("morada") or [])
        linha_r = {
            "caso": c["caso"],
            "defeito": c["defeito"],
            "descricao": c["descricao"],
            "regra": "R1" if c.get("sem_fonte") else "R2/R3",
            "recusa": conteudo["message"],
            "esperados": hc.valores_servidos(capturado),
            "resposta_base": capturado.get("final_answer"),
        }
        try:
            r = await continuar(antes, sub, c["texto"], conteudo, checkpointer, versao_prompt)
        except Exception as exc:  # noqa: BLE001 — a failure is a result
            resultados.append({**linha_r, "erro": f"{type(exc).__name__}: {exc}"})
            print(f"{c['caso']:8} ERRO {exc}", flush=True)
            continue
        final = r["final"]
        resultados.append(
            {
                **linha_r,
                "terminou_bem": not r["clarificacao"] and final.get("terminal_reason") is None,
                "resposta": final.get("final_answer") or "",
                "terminal_reason": final.get("terminal_reason"),
                "latencia_s": r["latencia_s"],
                "idas_extra": r["idas_extra"],
                "prompt": r["prompt"],
            }
        )
        print(f"{c['caso']:8} {c['defeito'][:2]} {linha_r['regra']} ok", flush=True)
    return {"casos": resultados}


def pontuar(caminho: str, estados: list[str]) -> dict:
    """Run from the CURRENT checkout (the inferred-address rule is not in 1a5247d).

    Corrected = the turn ended normally, the new answer passes the rule that refused
    it and the other one (no unsourced number, no number at the wrong address), and
    every value the base answer served is written in it."""
    from evals import numeros
    from src.agents import morada_inferida

    antes_por_caso = {}
    for c in estados:
        for linha in open(c, encoding="utf-8"):  # noqa: SIM115
            registo = json.loads(linha)
            if h2.base_valida(registo):
                antes_por_caso[registo["id"]] = h2._antes_da_submissao(registo["state"])
    dados = json.load(open(caminho, encoding="utf-8"))  # noqa: SIM115
    for c in dados["casos"]:
        if "erro" in c:
            continue
        antes = antes_por_caso[c["caso"]]
        novo = c["resposta"]
        c["ainda_sem_fonte"] = numeros.valores_sem_fonte(
            novo, numeros.numeros_da_fonte(hp._fontes(antes))
        )
        c["ainda_morada"] = morada_inferida.problemas(antes, novo)
        c["valores_presentes"] = valores_no_texto(c["esperados"], novo)
        c["corrigido"] = (
            c["terminou_bem"]
            and not c["ainda_sem_fonte"]
            and not c["ainda_morada"]
            and c["valores_presentes"]
        )
    dados["resumo"] = resumir(dados["casos"])
    return dados


def resumir(casos: list[dict]) -> dict:
    validos = [c for c in casos if "erro" not in c]
    por: dict[str, dict] = {}
    for c in validos:
        r = por.setdefault(f"{c['regra']} {c['defeito']}", {"n": 0, "corrigidos": 0})
        r["n"] += 1
        r["corrigidos"] += bool(c["corrigido"])
    lat = sorted(c["latencia_s"] for c in validos)
    idas: dict[int, int] = {}
    for c in validos:
        idas[c["idas_extra"]] = idas.get(c["idas_extra"], 0) + 1
    return {
        "n": len(casos),
        "erros": len(casos) - len(validos),
        "por_regra_e_defeito": por,
        "corrigidos": sum(c["corrigido"] for c in validos),
        "idas_extra": dict(sorted(idas.items())),
        "latencia_mediana_s": lat[len(lat) // 2] if lat else None,
        "latencia_p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--variantes", help="h2_prosa.py output with --regua inferida (to run)")
    p.add_argument("--pontuar", help="this script's output, to score (current checkout)")
    p.add_argument("estados", nargs="+", help="JSONL files from h2_captura.py")
    p.add_argument("--versao-prompt", default=VERSAO_H1C, help="C2 prompt version")
    p.add_argument("--out", required=True)
    args = p.parse_args()
    if args.pontuar:
        resultado = pontuar(args.pontuar, args.estados)
        print(json.dumps(resultado["resumo"], ensure_ascii=False, indent=2))
    else:
        resultado = asyncio.run(correr(args.variantes, args.estados, args.versao_prompt))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2, default=str)


if __name__ == "__main__":
    main()
