"""Wrapper baked into the esg-gpt-sandbox image (Dockerfile in this dir).

Contract with src/tools/sandbox.py, do not change one side without the
other and rebuilding the image (`make sandbox-image`): stdin carries one
JSON object {"code": ..., "data": ...}; the code runs with `pd` (pandas)
and `data` already bound in its namespace and must assign its answer to a
variable named `result` (any JSON-serializable value); stdout carries
exactly one JSON object back, either {"ok": true, "result": ...} or
{"ok": false, "error": "..."}.

Isolation is enforced at the container level (--network none, --read-only,
--cap-drop ALL, unprivileged user — see src/tools/sandbox.py), not here —
adding Python-level sandboxing (restricted builtins, AST checks) on top
would be redundant with that argument (proposal §5.13, §6.6) and easy to
get subtly wrong; this script trusts the container boundary instead.
"""

import json
import sys

import pandas as pd


def main() -> None:
    payload = json.load(sys.stdin)
    namespace = {"pd": pd, "data": payload["data"]}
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
