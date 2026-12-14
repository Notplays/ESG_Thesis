"""Quantas moradas de citação ficam sem resolver, por tipo de caso (ADR 179).

Porquê. A ADR 179 mediu a correção dos atributos do catálogo num par de
perguntas e deixou 5 endereços por resolver em 29, com uma hipótese não testada:
que são citações para indicadores de que o modelo nunca pediu a explicação. Com
n=10 não se distingue raro de sistemático, e é isso que isto mede — sobre os
casos do dataset dourado, que são as perguntas aprovadas.

O que NÃO é. Não é o `evals/run_full.py` da Fase 7: não compara valores contra o
esperado nem pontua nada. Mede um eixo só, o da resolução de moradas, e por isso
corre em minutos em vez de horas.

Corre: uv run --env-file .env python -m scripts.thesis.measure_citation_addresses
       [--tipos metadata,interpretive] [--limite N]
"""

import argparse
import asyncio
import json
import pathlib
import re
import uuid

import yaml
from langgraph.types import Command

from src.agents.graph import RECURSION_LIMIT, build_graph
from src.api.logging_config import configure_logging
from src.tools.checkpointer import get_checkpointer

RAIZ = pathlib.Path(__file__).resolve().parents[2]
DATASET = RAIZ / "evals" / "golden_dataset.yaml"
SAIDA = RAIZ / "evals" / "citation_addresses.json"
MARCADOR = re.compile(r"\{v\d+\}")
PAUSA_SEGUNDOS = 18


def _estado(thread_id: str, pergunta: str, locale: str | None) -> dict:
    return {
        "raw_message": pergunta,
        "thread_id": thread_id,
        "trace_id": f"cit-{uuid.uuid4()}",
        "user_sub": "measure",
        "locale": locale,
        "history_window": None,
        "rewritten": None,
        "clarification": None,
        "awaiting_clarification": False,
        "messages": [],
        "iteration_count": 0,
        "pending_tool_call": None,
        "tool_call_results": {},
        "history_call_results": [],
        "tool_call_signatures": {},
        "resolved_indicator_codes": [],
        "final_answer": None,
        "cited_values": None,
        "verification": None,
        "grounding": None,
        "retrieved_chunks": [],
        "answer_lineage": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
        "coverage_retry_done": False,
        "out_of_scope": [],
        "suggested_follow_ups": [],
        "terminal_reason": None,
        "unmatched_mentions": [],
        "unservable_requests": [],
        "unsupported_parts": [],
    }


def _explicados(estado: dict) -> set[str]:
    """Indicadores de que o turno pediu a explicação — a hipótese a testar é que
    as moradas por resolver apontam para indicadores FORA deste conjunto."""
    codigos = set()
    for mensagem in estado.get("messages") or []:
        if mensagem.get("role") != "assistant":
            continue
        for chamada in mensagem.get("tool_calls") or []:
            funcao = chamada.get("function") or {}
            if funcao.get("name") != "explain_indicator":
                continue
            try:
                argumentos = json.loads(funcao.get("arguments") or "{}")
            except json.JSONDecodeError:
                continue
            if codigo := argumentos.get("indicator_code"):
                codigos.add(codigo)
    return codigos


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tipos", default="metadata,interpretive")
    parser.add_argument("--limite", type=int, default=0)
    args = parser.parse_args()
    tipos = set(args.tipos.split(","))

    configure_logging()
    casos = [
        c
        for c in yaml.safe_load(DATASET.read_text())["cases"]
        if c.get("type") in tipos and "question" in c
    ]
    if args.limite:
        casos = casos[: args.limite]

    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    linhas = []

    for caso in casos:
        thread_id = f"cit-{uuid.uuid4()}"
        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
        try:
            final = await graph.ainvoke(
                _estado(thread_id, caso["question"], caso.get("locale")), config=config
            )
            while final.get("__interrupt__"):
                pedido = final["__interrupt__"][0].value
                opcoes = [o.get("value") for o in (pedido.get("options") or [])]
                final = await graph.ainvoke(
                    Command(resume=opcoes[0] if opcoes else "decline"), config=config
                )
        except Exception as exc:  # noqa: BLE001 — uma falha é um dado, não para a corrida
            print(f"{caso['id']:6s} ERRO {type(exc).__name__}: {exc}", flush=True)
            linhas.append({"id": caso["id"], "tipo": caso["type"], "erro": type(exc).__name__})
            continue

        citados = final.get("cited_values") or []
        verificacao = final.get("verification")
        explicados = _explicados(final)
        nao_resolvidos = [c for c in citados if c.get("unresolved")]
        # A hipótese: um endereço por resolver aponta para um indicador de que o
        # turno nunca pediu a explicação.
        fora = [
            c.get("indicator_code")
            for c in nao_resolvidos
            if c.get("field") and c.get("indicator_code") not in explicados
        ]
        linha = {
            "id": caso["id"],
            "tipo": caso["type"],
            "status": final.get("status"),
            "regime": final.get("answer_regime"),
            "lacunas_no_texto": len(set(MARCADOR.findall(final.get("final_answer") or ""))),
            "citados": len(citados),
            "nao_resolvidos": len(nao_resolvidos),
            "campos": sorted({c.get("field") for c in citados if c.get("field")}),
            "explicados": sorted(explicados),
            "nao_resolvidos_fora_do_explicado": [c for c in fora if c],
            "verificados": getattr(verificacao, "verified_count", None),
            "checked": getattr(verificacao, "checked_count", None),
        }
        linhas.append(linha)
        print(
            f"{linha['id']:6s} {linha['tipo']:12s} lacunas={linha['lacunas_no_texto']} "
            f"cit={linha['citados']} naoresolv={linha['nao_resolvidos']} "
            f"fora={len(linha['nao_resolvidos_fora_do_explicado'])} "
            f"verif={linha['verificados']}/{linha['checked']} campos={linha['campos']} "
            f"{linha['status']}",
            flush=True,
        )
        SAIDA.write_text(json.dumps(linhas, indent=2, ensure_ascii=False))
        await checkpointer.adelete_thread(thread_id)
        await asyncio.sleep(PAUSA_SEGUNDOS)

    print(f"\nescrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())
