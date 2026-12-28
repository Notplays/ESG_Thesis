"""Seed src/agents/prompts/*.md into the Postgres prompt_versions table.

The .md files are the git-reviewable source of truth
(src/agents/prompts/README.md); this script only pushes their content into
the immutable, loader-facing store (src/tools/prompts.py). Safe to re-run:
skips any (name, version) already present — a real content change must
still ship as a new version (new filename entry here), never by editing an
existing .md file in place.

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

# (name in prompt_versions.name, version, file in src/agents/prompts/)
# Só as versões ATIVAS. As anteriores — e o motivo de cada uma — estão no
# histórico do git e nas ADRs de docs/decisions.md; os resultados da tese
# correram com as do commit 1a5247d.
PROMPT_REGISTRY = [
    ("analysis_generate_code", "1.4.0", "analysis_generate_code_v1.4.0.md"),
    ("baseline_closed_book", "1.2.0", "baseline_closed_book_v1.2.0.md"),
    ("calculator_llm", "1.0.0", "calculator_llm_v1.0.0.md"),
    ("contextualizer_rewrite", "2.27.0", "contextualizer_rewrite_v2.27.0.md"),
    ("contextualizer_rewrite", "2.28.0", "contextualizer_rewrite_v2.28.0.md"),
    ("contextualizer_rewrite", "2.29.0", "contextualizer_rewrite_v2.29.0.md"),
    # Same text as 2.29.0: the shared database held an older draft under that number (ADR 468).
    ("contextualizer_rewrite", "2.30.0", "contextualizer_rewrite_v2.30.0.md"),
    ("explain_previous_answer", "1.2.0", "explain_previous_answer_v1.2.0.md"),
    ("grounding_judge", "1.6.0", "grounding_judge_v1.6.0.md"),
    ("ingestion_context", "1.1.0", "ingestion_context_v1.1.0.md"),
    ("orchestrator_system", "1.49.0", "orchestrator_system_v1.49.0.md"),
    (
        "orchestrator_system_mental_arithmetic",
        "1.1.0",
        "orchestrator_system_mental_arithmetic_v1.1.0.md",
    ),
    (
        "orchestrator_system_llm_calculator",
        "1.0.0",
        "orchestrator_system_llm_calculator_v1.0.0.md",
    ),
    ("orchestrator_system_prose_numbers", "1.5.0", "orchestrator_system_prose_numbers_v1.5.0.md"),
    ("rephrase_claim", "1.0.0", "rephrase_claim_v1.0.0.md"),
    ("supported_rewrite", "1.0.1", "supported_rewrite_v1.0.1.md"),
    ("system_answer", "1.2.0", "system_answer_v1.2.0.md"),
    ("general_answer", "1.0.0", "general_answer_v1.0.0.md"),
    ("translate_indicator_options", "1.0.0", "translate_indicator_options_v1.0.0.md"),
]


# Versões que existem para serem MEDIDAS, não para servir. Sem isto o seed
# ativava-as ao criá-las, e uma versão seguinte passava a servir pedidos reais
# só por ter sido semeada — o oposto da disciplina de A/B. Observado: a 1.19.0
# ficou ativa no seed sem ninguém o decidir, e teve de ser revertida à mão
# antes de ser activada de propósito (ADR 178).
NOT_ACTIVATED: set[tuple[str, str]] = set()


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
        activate = (name, version) not in NOT_ACTIVATED
        await create_prompt_version(name, version, template, activate=activate)
        logger.info("prompt_seed_created", extra={"prompt_name": name, "version": version})


if __name__ == "__main__":
    asyncio.run(main())
