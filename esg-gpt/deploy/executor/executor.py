"""Sandbox executor: the ONLY component that holds the Docker socket (ADR 401).

The API asks it to run generated code; it decides everything else. It accepts
one request shape, {"code": str, "data": object, "timeout": number}, and turns
it into a fixed `docker run` of the sandbox image. Nothing in the request
reaches the docker command line: no image, no flag, no mount, no name.

Kept deliberately small, standard library only. Whoever controls this process
controls the Docker daemon, which is root on the host; the less code and the
fewer dependencies it has, the less there is to exploit.

    POST /run      Authorization: Bearer <SANDBOX_EXECUTOR_TOKEN>
                   -> 200 {"returncode": int, "stdout": str, "stderr": str}
                   -> 200 {"timeout": true}
    GET  /health   -> 200 {"status": "ok"}
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SANDBOX_IMAGE = "esg-gpt-sandbox:latest"
MAX_BODY_BYTES = 4 * 1024 * 1024  # worst realistic input measured at 224 KB
MAX_TIMEOUT_S = 60.0
# Four because the VPS has four cores and each container gets `--cpus 1`; the
# API holds the same cap, this one protects the daemon if it ever does not.
MAX_CONCURRENT = 4

# Moved verbatim from src/tools/sandbox.py, where each flag's reason is recorded
# (ADRs 110, 111): no network, read-only fs except /tmp, unprivileged user, no
# capabilities, 128 MB (2.8x the measured peak), 64 PIDs (fork bombs).
DOCKER_RUN_ARGS = (
    "--rm",
    "-i",
    "--network",
    "none",
    "--memory",
    "128m",
    "--cpus",
    "1",
    "--read-only",
    "--tmpfs",
    "/tmp",  # noqa: S108 — docker CLI arg (tmpfs mount point)
    "--user",
    "nobody",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges",
    "--pids-limit",
    "64",
    "-e",
    "PYTHONDONTWRITEBYTECODE=1",
)

log = logging.getLogger("executor")
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)


class BadRequest(ValueError):
    pass


def parse_request(body: bytes) -> tuple[str, object, float]:
    """Validate the one accepted shape. Unknown keys are refused, not ignored:
    a field the executor does not read is a field someone expects it to read."""
    try:
        req = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BadRequest("body is not JSON") from exc
    if not isinstance(req, dict) or set(req) != {"code", "data", "timeout"}:
        raise BadRequest("expected exactly the keys code, data, timeout")
    code, data, timeout = req["code"], req["data"], req["timeout"]
    if not isinstance(code, str) or not code:
        raise BadRequest("code must be a non-empty string")
    if isinstance(timeout, bool) or not isinstance(timeout, int | float):
        raise BadRequest("timeout must be a number")
    if not 0 < timeout <= MAX_TIMEOUT_S:
        raise BadRequest(f"timeout must be in (0, {MAX_TIMEOUT_S}]")
    return code, data, float(timeout)


def run_sandbox(code: str, data: object, timeout: float) -> dict:
    """One ephemeral container. The name is chosen before it exists so a timeout
    can remove it by name: killing the `docker run` client does not stop the
    container, the daemon keeps it running (ADR 111)."""
    name = f"esg-gpt-sandbox-{uuid.uuid4().hex}"
    cmd = ["docker", "run", "--name", name, *DOCKER_RUN_ARGS, SANDBOX_IMAGE,
           "python", "/sandbox/run.py"]  # fmt: skip
    payload = json.dumps({"code": code, "data": data}).encode()
    try:
        proc = subprocess.run(cmd, input=payload, capture_output=True, timeout=timeout)  # noqa: S603 — fixed argv
    except subprocess.TimeoutExpired:
        # `rm -f`, not `kill`: synchronous until the container is gone.
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)  # noqa: S603, S607
        log.warning("sandbox_timeout name=%s timeout=%s", name, timeout)
        return {"timeout": True}
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout.decode(errors="replace"),
        "stderr": proc.stderr.decode(errors="replace"),
    }


class Handler(BaseHTTPRequestHandler):
    token: bytes = b""
    server_version = "esg-gpt-executor"
    sys_version = ""

    def _send(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 — http.server API
        if self.path == "/health":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 — http.server API
        if self.path != "/run":
            return self._send(404, {"error": "not found"})
        given = self.headers.get("Authorization", "").removeprefix("Bearer ").encode()
        if not hmac.compare_digest(given, self.token):
            return self._send(401, {"error": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._send(411, {"error": "Content-Length required"})
        if not 0 < length <= MAX_BODY_BYTES:
            return self._send(413, {"error": "body too large"})
        try:
            code, data, timeout = parse_request(self.rfile.read(length))
        except BadRequest as exc:
            return self._send(400, {"error": str(exc)})
        if not _slots.acquire(blocking=False):
            return self._send(429, {"error": "too many concurrent executions"})
        try:
            self._send(200, run_sandbox(code, data, timeout))
        finally:
            _slots.release()

    def log_message(self, fmt: str, *args: object) -> None:
        log.info("%s %s", self.address_string(), fmt % args)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("SANDBOX_EXECUTOR_TOKEN", "")
    if len(token) < 32:
        sys.exit("SANDBOX_EXECUTOR_TOKEN must be set and at least 32 characters")
    Handler.token = token.encode()
    port = int(os.environ.get("EXECUTOR_PORT", "8100"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104 — container-internal
    log.info("executor listening on :%d", port)
    server.serve_forever()


if __name__ == "__main__":
    main()
