"""Wrapper baked into the esg-gpt-sandbox image (Dockerfile in this dir).

Contract with src/tools/sandbox.py, do not change one side without the
other and rebuilding the image (`make sandbox-image`): stdin carries one
JSON object {"code": ..., "data": ...}; the code runs with `pd` (pandas)
and `data` already bound in its namespace and must assign its answer to a
variable named `result` (any JSON-serializable value); stdout carries
exactly one JSON object back, either {"ok": true, "result": ...} or
{"ok": false, "error": "..."}.

Isolation is enforced at the container level (--network none, --read-only,
--cap-drop ALL, unprivileged user — see deploy/executor/executor.py), not here —
adding Python-level sandboxing (restricted builtins, AST checks) on top
would be redundant with that argument (proposal §5.13, §6.6) and easy to
get subtly wrong; this script trusts the container boundary instead.
"""

import json
import sys

import numpy as np
import pandas as pd

# Compatibility for the generator's habits (ADR 402). Told the pandas version and
# that numpy is bound as `np`, it still wrote `pd.np` and `DataFrame.applymap`, both
# gone in pandas 3; each one failed a whole analysis. Aliases cost nothing and
# change no result: `map` IS what `applymap` was renamed to.
pd.np = np
if not hasattr(pd.DataFrame, "applymap"):
    pd.DataFrame.applymap = pd.DataFrame.map


def main() -> None:
    payload = json.load(sys.stdin)
    # `np` too (ADR 402): the generator is told not to import, and wrote
    # `pd.np` — gone since pandas 2.0 — when it needed a logarithm.
    namespace = {"pd": pd, "np": np, "data": payload["data"]}
    try:
        exec(payload["code"], namespace)  # noqa: S102 — isolation is the container, see module docstring
        if "result" not in namespace:
            # Missing on purpose is NOT the same as an intentional `result = None`
            # (a legitimately absent value) — surface it as an error instead of
            # silently returning null, which would be indistinguishable from it.
            raise NameError("generated code did not assign a 'result' variable")
        json.dump({"ok": True, "result": namespace["result"]}, sys.stdout)
    except Exception as exc:
        json.dump({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, sys.stdout)


if __name__ == "__main__":
    main()
