"""Candidates for a tool that does not exist yet (ADR 91).

Two sources, deliberately unioned — neither alone is enough:

1. `unservable_requests`: what the model DECLARED it had no tool for.
   Catches the cases it recognizes, including ones that look perfectly
   servable from the outside ("faz-me um gráfico da poluição do Brasil"
   has an indicator, a country and real data — only the chart is
   impossible).

2. Uncovered requests from turns where `coverage_retry_done` is true:
   what the model did NOT declare, but the system PROVED it could not
   serve. The distinction matters. Raw `uncovered_requests` is dominated
   by agent flakiness — measured at 3 dropped requests in 8 runs of the
   same question — and a triage queue that is mostly flakiness stops
   being read. But the coverage retry hands the request back with an
   explicit "go and serve this": a request still unserved AFTER being
   told is behavioural evidence of missing capability, not a slip.

Since ADR 102 each row also carries whether that turn hit an
INFRASTRUCTURE failure. Without it the queue conflates two things that
demand opposite actions: a request nobody can serve because the tool does
not exist (build it) and one that failed because the World Bank API was
down (fix or wait). A week of a flaky API would otherwise fabricate
demand for tools that already exist.

Read it as a trend, not a list: a phrase that keeps recurring is a tool
worth building. One-offs are noise, and the prompt deliberately errs
towards listing (a wrong entry costs a glance; a missing one is never
seen at all).
"""

import asyncio
import collections
import logging

from sqlalchemy import text

from src.agents.report import TOOL_FAILURE_AXIS
from src.api.db import get_session_factory
from src.api.logging_config import configure_logging

_DECLARED = text("""
    select created_at::date as dia,
           jsonb_array_elements_text(unservable_requests) as pedido,
           coalesce(tool_failures, '[]'::jsonb) as falhas
    from question_trace
    where unservable_requests is not null and unservable_requests <> '[]'::jsonb
""")

# Only from turns where the retry ran: see the module docstring.
_PROVEN = text("""
    select created_at::date as dia,
           jsonb_array_elements(uncovered_requests) ->> 'text' as pedido,
           coalesce(tool_failures, '[]'::jsonb) as falhas
    from question_trace
    where coverage_retry_done
      and uncovered_requests is not null and uncovered_requests <> '[]'::jsonb
""")


def _has_infrastructure_failure(falhas: list[str]) -> bool:
    return any(TOOL_FAILURE_AXIS.get(code) == "infrastructure" for code in falhas or [])


async def collect() -> list[tuple[str, str, str, bool]]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        declared = (await session.execute(_DECLARED)).all()
        proven = (await session.execute(_PROVEN)).all()
    return [
        ("declarado", str(dia), pedido, _has_infrastructure_failure(falhas))
        for dia, pedido, falhas in declared
    ] + [
        ("provado", str(dia), pedido, _has_infrastructure_failure(falhas))
        for dia, pedido, falhas in proven
    ]


_FAILURES = text("""
    select jsonb_array_elements_text(tool_failures) as codigo, count(*) as n
    from question_trace
    where tool_failures is not null and tool_failures <> '[]'::jsonb
    group by 1 order by 2 desc
""")


async def failure_counts() -> list[tuple[str, int]]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        return [(code, n) for code, n in (await session.execute(_FAILURES)).all()]


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    rows = await collect()
    if not rows:
        logger.info("triage_no_candidates")
        return

    # Split, not filtered: a request listed during an outage is still
    # shown, just under a heading that says not to read it as demand.
    genuine = [row for row in rows if not row[3]]
    during_outage = [row for row in rows if row[3]]

    for title, subset in (
        ("PROCURA DE CAPACIDADE (sem falha de infraestrutura no turno)", genuine),
        ("DURANTE FALHA DE INFRAESTRUTURA — não ler como procura", during_outage),
    ):
        print(f"\n{title}")
        if not subset:
            print("  (nenhum)")
            continue
        counts = collections.Counter(pedido for _, _, pedido, _ in subset)
        origins = collections.defaultdict(set)
        for origin, _, pedido, _ in subset:
            origins[pedido].add(origin)
        print(f"  {len(subset)} ocorrências, {len(counts)} pedidos distintos")
        print(f"  {'n':>3}  {'origem':<18}  pedido")
        print("  " + "-" * 70)
        for pedido, n in counts.most_common():
            print(f"  {n:>3}  {'+'.join(sorted(origins[pedido])):<18}  {pedido[:48]}")

    failures = await failure_counts()
    if failures:
        print("\nFALHAS DE FERRAMENTA POR EIXO")
        print(f"  {'n':>3}  {'eixo':<16}  código")
        print("  " + "-" * 50)
        for code, n in failures:
            print(f"  {n:>3}  {TOOL_FAILURE_AXIS.get(code, '?'):<16}  {code}")


if __name__ == "__main__":
    asyncio.run(main())
