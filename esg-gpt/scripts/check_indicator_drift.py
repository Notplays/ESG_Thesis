"""Detect AND apply drift between scripts/esg_indicators.json and the World
Bank's live source=75 ("Environment, Social and Governance (ESG) Data").

Upstream changes are applied automatically, no per-indicator manual
review — the monthly workflow (.github/workflows/indicator-drift.yml)
commits the updated file directly to main and opens an issue as a paper
trail, not a call to action.

Run: uv run --env-file .env python -m scripts.check_indicator_drift
Exit code is always 0 — presence of indicator_drift_report.md is the
signal a caller (CI) checks for.
"""

import asyncio
import json
import logging
from pathlib import Path

import httpx

from scripts.seed_indicator_catalog import INDICATORS_PATH
from src.api.logging_config import configure_logging

SOURCE_URL = "https://api.worldbank.org/v2/source/75/indicator"
REPORT_PATH = Path(__file__).resolve().parent.parent / "indicator_drift_report.md"


async def fetch_live_codes() -> dict[str, str]:
    """Returns {code: name} for every indicator currently under source=75."""
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(SOURCE_URL, params={"format": "json", "per_page": "200"})
        resp.raise_for_status()
    _metadata, entries = resp.json()
    return {ind["id"]: ind["name"] for ind in entries}


def load_committed() -> dict[str, str]:
    return json.loads(INDICATORS_PATH.read_text())


def write_committed(data: dict[str, str]) -> None:
    INDICATORS_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    live = await fetch_live_codes()
    committed = load_committed()

    added = sorted(set(live) - set(committed))
    removed = sorted(set(committed) - set(live))

    if not added and not removed:
        logger.info("indicator_drift_none", extra={"checked": len(committed)})
        REPORT_PATH.unlink(missing_ok=True)
        return

    logger.warning("indicator_drift_applied", extra={"added": len(added), "removed": len(removed)})

    updated = dict(committed)
    for code in added:
        updated[code] = live[code]
    for code in removed:
        del updated[code]
    write_committed(updated)

    lines = [
        "# Indicator list updated — source=75 vs. committed list",
        "",
        "Applied automatically, no manual review per indicator (see "
        "`.github/workflows/indicator-drift.yml`). This issue is a paper "
        "trail, not a call to action.",
        "",
    ]
    if added:
        lines.append(f"## Added ({len(added)})")
        lines.append("")
        for code in added:
            lines.append(f"- `{code}` — {live[code]}")
        lines.append("")
    if removed:
        lines.append(f"## Removed ({len(removed)}) — no longer under source=75")
        lines.append("")
        for code in removed:
            lines.append(f"- `{code}` — {committed[code]}")
        lines.append("")

    REPORT_PATH.write_text("\n".join(lines))
    print(f"Applied drift — report written to {REPORT_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
