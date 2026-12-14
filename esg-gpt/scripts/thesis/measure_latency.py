"""First rough latency measurement per graph node.

Local, order-of-magnitude only — not final numbers (those need a
production-like environment and load testing). Uses `.astream_events()` to
time each node individually, not just total question time.

`agent_step`/`execute_tool` can run several times per question (once per
loop iteration) — their times below are SUMMED when a name repeats, not
overwritten, so a question needing several tool calls isn't undercounted.

Run: uv run --env-file .env python -m scripts.thesis.measure_latency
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
            # Sums, doesn't overwrite — agent_step/execute_tool can run
            # multiple times for the same question (once per loop iteration).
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
        f"{'step':<45} {'runs':>5}  {'p50 (s)':>8}  {'p95 (s)':>8}  {'min (s)':>8}  {'max (s)':>8}"
    )
    print("-" * 90)

    for label, question, history in CASES:
        # 3 repeats per case — order of magnitude, not real statistics
        # (that needs many more runs, isolated from local network/dev noise).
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
