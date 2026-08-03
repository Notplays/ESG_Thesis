"""1ª medição de latência por passo. Fase 2.10 (IMPLEMENTATION_PLAN.md).

Local, ordem de grandeza só — NÃO são os números finais. A calibração
séria acontece em três momentos (proposta §5.14): Fase 2 (aqui, local,
ordem de grandeza) → Fase 6 (VPS, componentes do sistema) → Fase 7 (VPS +
Azure Foundry, números finais isolados do fornecedor, load test Locust/
k6). Este script é só para debugging/orientação nesta fase — os
thresholds de SLO (§5.14: lookup p50<1.5s/p95<2.5s, etc.) não são
avaliados aqui, só reportados os tempos observados.

Usa .astream_events() (mesmo mecanismo do streaming SSE de progresso por
passo, §5.14) para cronometrar cada nó do grafo individualmente, não só
o tempo total da pergunta.

Reescrito depois do ADR 53 (docs/decisions.md) — o Supervisor/grafo fixo
que este script cronometrava (contextualize/supervise/plan_query/
clarify_query) foi substituído pelo ciclo de tool-calling (agent_step/
execute_tool/ask_user_to_clarify/verify/report); `agent_step`/
`execute_tool` podem correr várias vezes por pergunta (uma por iteração
do ciclo), ao contrário dos nós antigos que corriam no máximo uma vez
cada — os tempos por nó abaixo são por isso SOMADOS quando um nome se
repete, não substituídos, para não perder as iterações a mais de uma
pergunta que precisou de várias chamadas de ferramenta.

Run: uv run --env-file .env python -m scripts.measure_latency
"""

import asyncio
import statistics
import time
import uuid
from datetime import UTC, datetime

from src.agents.graph import RECURSION_LIMIT, build_graph
from src.api.logging_config import configure_logging
from src.models.contracts import Turn
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer

NODE_NAMES = {
    "contextualize",
    "confirm_context",
    "agent_step",
    "execute_tool",
    "ask_user_to_clarify",
    "verify",
    "report",
}

CASES = [
    (
        "lookup EN, sem histórico (fast path do Contextualizador)",
        "What was Portugal's CO2 emissions per capita in 2021?",
        None,
    ),
    (
        "lookup PT, com histórico (Contextualizador chama LLM a sério)",
        "e a Espanha?",
        [
            Turn(
                role="user",
                content="Qual foi a emissão de CO2 per capita de Portugal em 2021?",
                timestamp=datetime.now(UTC),
            ),
            Turn(role="assistant", content="3.9 toneladas.", timestamp=datetime.now(UTC)),
        ],
    ),
    (
        "lookup PT, cascata cai para semântico (fuzzy não confiante)",
        "Qual a perda de floresta primária no Brasil?",
        None,
    ),
    (
        "off_topic (deve ser rápido — sem ferramenta chamada, direto a submit_final_answer)",
        "Dá-me uma receita de lasanha.",
        None,
    ),
]


def _base_state(thread_id: str, question: str, history: list[Turn] | None) -> ESGQueryState:
    return {
        "raw_message": question,
        "thread_id": thread_id,
        "trace_id": "latency-measurement",
        "user_sub": "latency-measurement",
        "history_window": history,
        "rewritten": None,
        "clarification": None,
        "awaiting_clarification": False,
        "messages": [],
        "iteration_count": 0,
        "pending_tool_call": None,
        "tool_call_results": {},
        "resolved_indicator_codes": [],
        "final_answer": None,
        "cited_values": None,
        "verification": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }


async def _measure_once(
    graph, question: str, history: list[Turn] | None
) -> tuple[dict[str, float], float]:
    thread_id = f"latency-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
    state = _base_state(thread_id, question, history)

    node_start: dict[str, float] = {}
    node_elapsed: dict[str, float] = {}
    overall_start = time.perf_counter()

    async for event in graph.astream_events(state, config=config, version="v2"):
        name = event.get("name")
        if name not in NODE_NAMES:
            continue
        if event["event"] == "on_chain_start":
            node_start[name] = time.perf_counter()
        elif event["event"] == "on_chain_end" and name in node_start:
            # Soma, não substitui — agent_step/execute_tool podem correr
            # várias vezes na mesma pergunta (uma por iteração do ciclo).
            node_elapsed[name] = node_elapsed.get(name, 0.0) + (
                time.perf_counter() - node_start[name]
            )

    overall = time.perf_counter() - overall_start

    checkpointer = await get_checkpointer()
    await checkpointer.adelete_thread(thread_id)

    return node_elapsed, overall


async def main() -> None:
    configure_logging()
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)

    print(
        f"{'passo':<45} {'runs':>5}  {'p50 (s)':>8}  {'p95 (s)':>8}  {'min (s)':>8}  {'max (s)':>8}"
    )
    print("-" * 90)

    for label, question, history in CASES:
        # 3 repetições por caso — ordem de grandeza, não estatística séria
        # (essa fica para a Fase 6/7, com muito mais runs e isolada do
        # ruído de rede/desenvolvimento na mesma máquina).
        runs = [await _measure_once(graph, question, history) for _ in range(3)]

        per_node: dict[str, list[float]] = {}
        overalls = []
        for node_elapsed, overall in runs:
            overalls.append(overall)
            for node, elapsed in node_elapsed.items():
                per_node.setdefault(node, []).append(elapsed)

        print(f"\n### {label}")
        print(f"    {question!r}")
        for node, times in per_node.items():
            p50 = statistics.median(times)
            p95 = max(times)  # com só 3 runs, p95 ~ máximo observado
            print(
                f"    {node:<41} {len(times):>5}  {p50:>8.2f}  {p95:>8.2f}  "
                f"{min(times):>8.2f}  {max(times):>8.2f}"
            )
        print(
            f"    {'TOTAL':<41} {len(overalls):>5}  {statistics.median(overalls):>8.2f}  "
            f"{max(overalls):>8.2f}  {min(overalls):>8.2f}  {max(overalls):>8.2f}"
        )


if __name__ == "__main__":
    asyncio.run(main())
