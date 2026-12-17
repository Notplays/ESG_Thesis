"""Capture the final graph state of each case, for the H2 defect-injection study.

The Fase 7 runs saved the rendered answer and the citations, not the model's
submission (template with placeholders) nor the tool results, and the eval
threads in the checkpointer were cleaned up. H2a injects defects into real
submissions, so it needs those states. This wrapper runs `evals.run_full`
unchanged and, after each case, dumps the final state to a JSONL file.

Run it from a checkout of the system under test, so that `src` and `evals`
are that commit's (the delivered system is 1a5247d):

    cd <worktree at 1a5247d>
    python /path/to/evals/h2_captura.py --states out.jsonl <run_full args>
"""

import asyncio
import json
import os
import sys
from typing import Any

sys.path.insert(0, os.getcwd())  # the worktree's src/evals, not this file's checkout

from evals import run_full, runner  # noqa: E402

_ultimo: dict[str, Any] = {}


def _json(obj: Any) -> Any:
    """Pydantic models (e.g. `rewritten`, which carries the intents the coverage
    check reads) as dicts the harness can rebuild; anything else as text."""
    if hasattr(obj, "model_dump"):
        return {"__model__": type(obj).__name__, **obj.model_dump(mode="json")}
    return str(obj)


def _capturar_build_graph(original):
    def build(checkpointer):
        grafo = original(checkpointer)
        ainvoke = grafo.ainvoke

        async def ainvoke_capturado(*args, **kwargs):
            final = await ainvoke(*args, **kwargs)
            if isinstance(final, dict) and not final.get("__interrupt__"):
                _ultimo["state"] = final
            return final

        grafo.ainvoke = ainvoke_capturado
        return grafo

    return build


def _capturar_executar(original, destino: str):
    async def executar(caso: dict, *, checkpointer):
        _ultimo.clear()
        obs = await original(caso, checkpointer=checkpointer)
        linha = {"id": caso["id"], "erro": obs.erro, "state": _ultimo.get("state")}
        with open(destino, "a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False, default=_json) + "\n")
        return obs

    return executar


def main() -> None:
    argv = sys.argv[1:]
    if "--states" not in argv:
        sys.exit("--states <file.jsonl> is required")
    i = argv.index("--states")
    destino = argv[i + 1]
    del argv[i : i + 2]
    runner.build_graph = _capturar_build_graph(runner.build_graph)
    run_full.executar_caso = _capturar_executar(run_full.executar_caso, destino)
    sys.argv = ["run_full", *argv]
    asyncio.run(run_full.main())


if __name__ == "__main__":
    main()
