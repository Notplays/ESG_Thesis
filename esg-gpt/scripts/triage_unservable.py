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

Read it as a trend, not a list: a phrase that keeps recurring is a tool
worth building. One-offs are noise, and the prompt deliberately errs
towards listing (a wrong entry costs a glance; a missing one is never
seen at all).
"""

import asyncio
import collections
import logging

from sqlalchemy import text

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging

_DECLARED = text("""
    select created_at::date as dia, jsonb_array_elements_text(unservable_requests) as pedido
    from question_trace
    where unservable_requests is not null and unservable_requests <> '[]'::jsonb
""")

# Only from turns where the retry ran: see the module docstring.
_PROVEN = text("""
    select created_at::date as dia,
           jsonb_array_elements(uncovered_requests) ->> 'text' as pedido
    from question_trace
    where coverage_retry_done
      and uncovered_requests is not null and uncovered_requests <> '[]'::jsonb
""")


async def collect() -> list[tuple[str, str, str]]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        declared = (await session.execute(_DECLARED)).all()
        proven = (await session.execute(_PROVEN)).all()
    return [("declarado", str(d), p) for d, p in declared] + [
        ("provado", str(d), p) for d, p in proven
    ]


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    rows = await collect()
    if not rows:
        logger.info("triage_no_candidates")
        return

    counts = collections.Counter(pedido for _, _, pedido in rows)
    origins = collections.defaultdict(set)
    for origin, _, pedido in rows:
        origins[pedido].add(origin)

    print(f"{len(rows)} ocorrências, {len(counts)} pedidos distintos\n")
    print(f"{'n':>3}  {'origem':<18}  pedido")
    print("-" * 72)
    for pedido, n in counts.most_common():
        print(f"{n:>3}  {'+'.join(sorted(origins[pedido])):<18}  {pedido[:48]}")


if __name__ == "__main__":
    asyncio.run(main())
