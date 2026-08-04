"""Generate a Markdown overview of the indicator catalog for RAG ingestion.

Renders indicator_catalog into two sections: a corpus-wide summary (count,
topic breakdown, code index) and one subsection per indicator (definition,
methodology, limitations, aggregation method). Grounds catalog-level
questions ("how many indicators exist", "what does X measure") in real
World Bank metadata instead of leaving the LLM to guess.

Output is regenerated on each run, not manually curated, written to
data/corpus/generated/indicator_catalog_overview.md.

Run:
    uv run --env-file .env python -m scripts.generate_indicator_corpus_doc
"""

import asyncio
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from src.api.db import get_session_factory
from src.models.db import IndicatorCatalog

OUTPUT_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "corpus"
    / "generated"
    / "indicator_catalog_overview.md"
)


def _topic_names(topics: list | None) -> list[str]:
    if not topics:
        return []
    return [t["value"].strip() for t in topics if t.get("value")]


def _render_overview(rows: list[IndicatorCatalog]) -> str:
    topic_counter: Counter[str] = Counter()
    for row in rows:
        topic_counter.update(_topic_names(row.topics))

    lines = [
        "# ESG-GPT Indicator Catalog Overview",
        "",
        "This document is generated automatically from the `indicator_catalog` "
        f"table ({len(rows)} indicators currently curated). It grounds questions "
        "about the catalog itself — how many indicators exist, in which "
        "categories, and what each one measures — in real World Bank metadata, "
        "never invented or estimated.",
        "",
        f"**Total indicators:** {len(rows)}",
        "",
        "## Indicators by topic",
        "",
    ]
    for topic, count in sorted(topic_counter.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"- {topic}: {count}")
    lines += ["", "## Indicator codes", ""]
    for row in sorted(rows, key=lambda r: r.indicator_code):
        lines.append(f"- `{row.indicator_code}` — {row.name}")
    lines.append("")
    return "\n".join(lines)


def _render_indicator_section(row: IndicatorCatalog) -> str:
    lines = [f"## {row.name} (`{row.indicator_code}`)", ""]

    facts = []
    if row.unit:
        facts.append(f"**Unit:** {row.unit}")
    if row.periodicity:
        facts.append(f"**Periodicity:** {row.periodicity}")
    topics = _topic_names(row.topics)
    if topics:
        facts.append(f"**Topics:** {', '.join(topics)}")
    if facts:
        lines += facts + [""]

    definition = row.long_definition or row.source_note
    if definition:
        lines += ["### Definition", definition, ""]

    # statistical_methodology and other_notes are never merged — not every
    # indicator has both, and when it does, the content differs.
    if row.statistical_methodology:
        lines += ["### Statistical concept and methodology", row.statistical_methodology, ""]
    if row.other_notes:
        lines += ["### Other notes", row.other_notes, ""]
    if row.aggregation_method:
        lines += ["### Aggregation method", row.aggregation_method, ""]
    if row.limitations_and_exceptions:
        lines += ["### Limitations and exceptions", row.limitations_and_exceptions, ""]
    if row.development_relevance:
        lines += ["### Development relevance", row.development_relevance, ""]
    if row.source_organization:
        lines += [f"**Source:** {row.source_organization}", ""]

    return "\n".join(lines)


async def _fetch_all() -> list[IndicatorCatalog]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.scalars(select(IndicatorCatalog))).all()
    return list(rows)


async def main() -> None:
    rows = await _fetch_all()
    if not rows:
        raise RuntimeError("indicator_catalog is empty — run seed_indicator_catalog first")

    parts = [_render_overview(rows), "# Indicator Details", ""]
    for row in sorted(rows, key=lambda r: r.indicator_code):
        parts.append(_render_indicator_section(row))

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text("\n".join(parts))
    print(f"Wrote {len(rows)} indicators to {OUTPUT_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
