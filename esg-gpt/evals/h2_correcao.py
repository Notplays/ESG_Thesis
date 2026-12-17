"""H2b — when the verifier sends a defective answer back, does the model fix it?

For every variant that `h2_defeitos` injects and the verifier REFUSES (the
refusal is what triggers a second attempt), the delivered graph continues from
that submission with the real model: the refusal goes back as the result of the
model's own submit_final_answer call, the model answers again, and the verifier
checks the new answer. Unchanged submissions are run the same way, so a
correction that damages a valid answer would show up (none is expected: the
verifier does not refuse them, and H2a measures that).

Corrected = the turn ends without a pending refusal or terminal failure and the
figures served to the reader are the ones the original, correct answer served.

Run from a checkout of the system under test (1a5247d), with the stack's .env:

    cd <worktree> && python /path/to/evals/h2_correcao.py estados.jsonl [...] --out h2b.json
"""

import argparse
import asyncio
import json
import math
import os
import sys
import time
import uuid

sys.path.insert(0, os.getcwd())  # the worktree's src, not this file's checkout
# h2_defeitos lives beside this file; `evals` itself resolves to the worktree's.
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))

import h2_defeitos as h2  # noqa: E402


def valores_servidos(state: dict) -> list[float]:
    """The verified numbers the reader sees, sorted, in a comparable form.

    Citations of the year field are left out: citing "2024" as a value or only
    as part of the address is the same answer to the reader."""
    saida = []
    for c in state.get("cited_values") or []:
        if c.get("field") == "year":
            continue
        v = c.get("value")
        if c.get("verified") and isinstance(v, int | float) and not isinstance(v, bool):
            saida.append(float(f"{float(v):.6g}"))
    return sorted(saida)


def mesmos_valores(a: list[float], b: list[float]) -> bool:
    return len(a) == len(b) and all(
        math.isclose(x, y, rel_tol=1e-6) for x, y in zip(a, b, strict=True)
    )


async def continuar(antes: dict, args: dict, checkpointer) -> dict:
    """The delivered graph, picked up right after the (defective) submission."""
    from src.agents.graph import build_graph

    submetido = await h2._submeter(antes, args)
    grafo = build_graph(checkpointer)
    config = {"configurable": {"thread_id": f"eval-h2b-{uuid.uuid4()}"}, "recursion_limit": 60}
    await grafo.aupdate_state(config, submetido, as_node="agent_step")
    inicio = time.perf_counter()
    final = await grafo.ainvoke(None, config=config)
    return {
        "final": final,
        "latencia_s": round(time.perf_counter() - inicio, 2),
        "idas_extra": (final.get("orchestrator_llm_calls") or 0)
        - (submetido.get("orchestrator_llm_calls") or 0),
        "clarificacao": bool(final.get("__interrupt__")),
    }


async def correr(caminhos: list[str], so: set[str] | None) -> dict:
    from src.tools.checkpointer import get_checkpointer

    checkpointer = await get_checkpointer()
    registos = [
        json.loads(linha)
        for caminho in caminhos
        for linha in open(caminho, encoding="utf-8")  # noqa: SIM115
    ]
    resultados = []
    for registo in registos:
        if not h2.base_valida(registo):
            continue
        capturado = registo["state"]
        sub = h2.submissao(capturado)
        if sub is None:
            continue
        esperado = valores_servidos(capturado)
        antes = h2._antes_da_submissao(capturado)
        texto, cited = sub["answer_text"], sub.get("cited_values") or []
        variantes = [("OK0_sem_defeito", (texto, cited, "unchanged"))]
        for nome, gerar in h2.GERADORES.items():
            if so and nome not in so:
                continue
            variantes += [(nome, v) for v in gerar(texto, cited, antes["tool_call_results"])]
        for nome, (t, c, descricao) in variantes:
            args = {**sub, "answer_text": t, "cited_values": c}
            veredito = await h2.conferir(antes, args)
            recusado = any(s.startswith("refusal:") for s in veredito["sinais"])
            if not recusado and nome != "OK0_sem_defeito":
                continue  # no second attempt happens: H2b does not apply
            linha = {
                "caso": registo["id"],
                "defeito": nome,
                "descricao": descricao,
                "sinais": veredito["sinais"],
            }
            try:
                r = await continuar(antes, args, checkpointer)
            except Exception as exc:  # noqa: BLE001 — a failure is a result
                resultados.append({**linha, "erro": f"{type(exc).__name__}: {exc}"})
                continue
            final = r["final"]
            servidos = valores_servidos(final)
            terminou_bem = (
                not r["clarificacao"]
                and final.get("terminal_reason") is None
                and not final.get("recusa_pendente")
            )
            resultados.append(
                {
                    **linha,
                    "corrigido": terminou_bem and mesmos_valores(servidos, esperado),
                    "terminou_bem": terminou_bem,
                    "status": final.get("status"),
                    "terminal_reason": final.get("terminal_reason"),
                    "servidos": servidos,
                    "esperados": esperado,
                    "resposta": final.get("final_answer"),
                    "latencia_s": r["latencia_s"],
                    "idas_extra": r["idas_extra"],
                }
            )
            print(
                f"{registo['id']:8} {nome:34} corrigido={resultados[-1]['corrigido']}", flush=True
            )
    return {"casos": resultados, "resumo": resumir(resultados)}


def resumir(casos: list[dict]) -> dict:
    resumo: dict[str, dict] = {}
    for c in casos:
        r = resumo.setdefault(c["defeito"], {"n": 0, "corrigidos": 0, "erros": 0})
        r["n"] += 1
        r["corrigidos"] += bool(c.get("corrigido"))
        r["erros"] += "erro" in c
    defeituosos = [c for c in casos if c["defeito"] != "OK0_sem_defeito" and "erro" not in c]
    limpos = [c for c in casos if c["defeito"] == "OK0_sem_defeito" and "erro" not in c]
    return {
        "por_defeito": resumo,
        "taxa_de_correcao": (
            sum(c["corrigido"] for c in defeituosos) / len(defeituosos) if defeituosos else None
        ),
        # A valid answer that comes out different: the "false correction" of §2.5.
        "respostas_validas_alteradas": sum(not c["corrigido"] for c in limpos),
        "respostas_validas": len(limpos),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("estados", nargs="+", help="JSONL files from h2_captura.py")
    p.add_argument("--out", required=True)
    p.add_argument("--so", help="comma-separated defect names to run (default: all)")
    args = p.parse_args()
    so = set(args.so.split(",")) if args.so else None
    resultado = asyncio.run(correr(args.estados, so))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2, default=str)
    print(json.dumps(resultado["resumo"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
