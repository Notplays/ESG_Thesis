"""Seed src/agents/prompts/*.md into the Postgres prompt_versions table.

Fase 2.4 (IMPLEMENTATION_PLAN.md) needs the Contextualizador's prompt
active before it can run — this is the first consumer. The .md files are
the git-reviewable source of truth (src/agents/prompts/README.md); this
script only pushes their content into the immutable, loader-facing store
(src/tools/prompts.py). Safe to re-run: skips any (name, version) already
present instead of failing on the table's unique constraint — a real
content change must still ship as a new version (new filename entry here),
never by editing an existing .md file in place.

Run: uv run --env-file .env python -m scripts.seed_prompts
"""

import asyncio
import logging
from pathlib import Path

from sqlalchemy import select

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.db import PromptVersion
from src.tools.prompts import create_prompt_version

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "src" / "agents" / "prompts"

# (name em prompt_versions.name, version, ficheiro em src/agents/prompts/)
PROMPT_REGISTRY = [
    ("contextualizer_rewrite", "1.0.0", "contextualizer_rewrite_v1.0.0.md"),
    ("supervisor_classify", "1.0.0", "supervisor_classify_v1.0.0.md"),
    ("supervisor_classify", "1.1.0", "supervisor_classify_v1.1.0.md"),
    ("supervisor_classify", "1.2.0", "supervisor_classify_v1.2.0.md"),
    ("supervisor_classify", "1.3.0", "supervisor_classify_v1.3.0.md"),
    ("supervisor_classify", "1.3.1", "supervisor_classify_v1.3.1.md"),
    ("supervisor_classify", "1.4.0", "supervisor_classify_v1.4.0.md"),
    ("supervisor_classify", "1.5.0", "supervisor_classify_v1.5.0.md"),
    ("supervisor_classify", "1.5.1", "supervisor_classify_v1.5.1.md"),
    ("analysis_generate_code", "1.0.0", "analysis_generate_code_v1.0.0.md"),
    ("analysis_generate_code", "1.1.0", "analysis_generate_code_v1.1.0.md"),
    ("analysis_generate_code", "1.2.0", "analysis_generate_code_v1.2.0.md"),
    ("supervisor_classify", "1.6.0", "supervisor_classify_v1.6.0.md"),
    ("supervisor_classify", "1.6.1", "supervisor_classify_v1.6.1.md"),
    ("supervisor_classify", "1.7.0", "supervisor_classify_v1.7.0.md"),
    ("supervisor_classify", "1.8.0", "supervisor_classify_v1.8.0.md"),
    ("system_answer", "1.0.0", "system_answer_v1.0.0.md"),
    ("explain_previous_answer", "1.0.0", "explain_previous_answer_v1.0.0.md"),
]


async def _exists(name: str, version: str) -> bool:
    session_factory = get_session_factory()
    async with session_factory() as session:
        row = await session.scalar(
            select(PromptVersion).where(
                PromptVersion.name == name, PromptVersion.version == version
            )
        )
    return row is not None


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    for name, version, filename in PROMPT_REGISTRY:
        if await _exists(name, version):
            logger.info(
                "prompt_seed_skip_existing", extra={"prompt_name": name, "version": version}
            )
            continue
        template = (PROMPTS_DIR / filename).read_text()
        await create_prompt_version(name, version, template, activate=True)
        logger.info("prompt_seed_created", extra={"prompt_name": name, "version": version})


if __name__ == "__main__":
    asyncio.run(main())
