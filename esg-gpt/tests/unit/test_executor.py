"""The sandbox executor (deploy/executor/executor.py, ADR 401).

It holds the Docker socket, so the tests are about what it REFUSES: anything
but the one request shape, any request without the token, a fifth concurrent
run; and that nothing from the request reaches the docker command line.
"""

import importlib.util
import json
import pathlib
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock, patch

import pytest

_PATH = pathlib.Path(__file__).resolve().parents[2] / "deploy" / "executor" / "executor.py"
_spec = importlib.util.spec_from_file_location("executor", _PATH)
executor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(executor)

TOKEN = "k" * 40


@pytest.mark.parametrize(
    "body",
    [
        {"code": "result = 1", "data": {}},
        {"code": "result = 1", "data": {}, "timeout": 5, "image": "alpine"},
        {"code": "result = 1", "data": {}, "timeout": 5, "flags": ["--privileged"]},
        {"code": "", "data": {}, "timeout": 5},
        {"code": 1, "data": {}, "timeout": 5},
        {"code": "result = 1", "data": {}, "timeout": 0},
        {"code": "result = 1", "data": {}, "timeout": 61},
        {"code": "result = 1", "data": {}, "timeout": True},
        ["code", "data", "timeout"],
    ],
)
def test_anything_but_the_one_shape_is_refused(body):
    with pytest.raises(executor.BadRequest):
        executor.parse_request(json.dumps(body).encode())


def test_request_content_never_reaches_the_docker_argv():
    hostile = "--privileged -v /:/host"
    done = MagicMock(returncode=0, stdout=b"{}", stderr=b"")
    with patch.object(executor.subprocess, "run", return_value=done) as run:
        executor.run_sandbox(hostile, {"x": hostile}, 5)
    argv = run.call_args.args[0]
    assert hostile not in " ".join(argv)
    assert "--privileged" not in argv
    assert argv[argv.index("--network") + 1] == "none"
    assert executor.SANDBOX_IMAGE in argv
    assert hostile in run.call_args.kwargs["input"].decode()  # stdin only


def test_timeout_removes_the_container_by_name():
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1] == "run":
            raise subprocess.TimeoutExpired(cmd, 1)
        return MagicMock(returncode=0)

    with patch.object(executor.subprocess, "run", fake_run):
        assert executor.run_sandbox("x", {}, 1) == {"timeout": True}
    name = calls[0][calls[0].index("--name") + 1]
    assert calls[1] == ["docker", "rm", "-f", name]


@pytest.fixture
def server():
    executor.Handler.token = TOKEN.encode()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), executor.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post(url, body, token=TOKEN):
    req = urllib.request.Request(  # noqa: S310 — http URL built by the fixture
        url, data=json.dumps(body).encode(), headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


GOOD = {"code": "result = 1", "data": {}, "timeout": 5}


def test_without_the_token_nothing_runs(server):
    with patch.object(executor, "run_sandbox") as run:
        assert _post(server + "/run", GOOD, token="wrong")[0] == 401
        assert _post(server + "/run", GOOD, token="")[0] == 401
    run.assert_not_called()


def test_valid_request_runs(server):
    answer = {"returncode": 0, "stdout": "{}", "stderr": ""}
    with patch.object(executor, "run_sandbox", return_value=answer) as run:
        assert _post(server + "/run", GOOD) == (200, answer)
    run.assert_called_once_with("result = 1", {}, 5.0)


def test_unknown_paths_are_404(server):
    assert _post(server + "/containers/create", GOOD)[0] == 404


def test_bad_shape_is_400(server):
    assert _post(server + "/run", {**GOOD, "image": "x"})[0] == 400


def test_fifth_concurrent_run_is_refused(server):
    for _ in range(executor.MAX_CONCURRENT):
        executor._slots.acquire()
    try:
        with patch.object(executor, "run_sandbox") as run:
            assert _post(server + "/run", GOOD)[0] == 429
        run.assert_not_called()
    finally:
        for _ in range(executor.MAX_CONCURRENT):
            executor._slots.release()
