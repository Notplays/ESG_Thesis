"""Condition C1 of H1 with a prompt that matches its configuration (ADR 465).

With the sandbox off, the orchestrator loads `orchestrator_system_mental_arithmetic` 1.1.0,
which asks for placeholders; with the verifier off, nothing fills them. This wrapper runs
`evals.run_full` unchanged with version 1.2.0: the C2 prompt (prose_numbers 1.5.0) where only
the calculation instructions differ. The prompt is read from a file, because the
`prompt_versions` table is shared with production.

The second test (ADR 467) also reads the Contextualizer from a file, in every condition:
CONTEXTUALIZADOR=2.29.0 takes it from the worktree, because activating it is part of a deploy.

Run from the frozen worktree, with the run_full arguments:
    python /path/to/evals/c1_prosa.py --dataset ... --out ...
"""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())  # the worktree's src and evals, not this file's checkout

from evals import run_full  # noqa: E402
from src.tools import prompts  # noqa: E402

NOME, VERSAO = "orchestrator_system_mental_arithmetic", "1.2.0"
_TEXTO = (Path(__file__).resolve().parent / "prompts" / f"{NOME}_v{VERSAO}.md").read_text()
_da_base = prompts.get_active_prompt


CTX, CTX_VERSAO = "contextualizer_rewrite", os.environ.get("CONTEXTUALIZADOR")


async def _com_o_c1(name: str) -> prompts.LoadedPrompt:
    if name == CTX and CTX_VERSAO:
        texto = Path(f"src/agents/prompts/{CTX}_v{CTX_VERSAO}.md").read_text()
        return prompts.LoadedPrompt(name=CTX, version=CTX_VERSAO, template=texto)
    if name == NOME:
        return prompts.LoadedPrompt(name=NOME, version=VERSAO, template=_TEXTO)
    return await _da_base(name)


if __name__ == "__main__":
    prompts.get_active_prompt = _com_o_c1
    asyncio.run(run_full.main())
