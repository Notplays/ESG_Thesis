"""Integration test for src/tools/sandbox.py (Fase 3.1, IMPLEMENTATION_PLAN.md),
proposta §5.13.

Needs a real Docker daemon and the esg-gpt-sandbox image built beforehand
(`make sandbox-image`) — run_in_sandbox shells out to `docker run` for
real, nothing here is mockable without proving nothing: the whole point
is verifying the isolation guarantees (no network, read-only fs, no
orphaned containers on timeout) actually hold against a real container,
not against a stand-in for one.
"""

import asyncio
import time

import pytest

from src.tools.sandbox import run_in_sandbox


@pytest.mark.integration
@pytest.mark.asyncio
async def test_runs_pandas_code_against_injected_data():
    code = 'df = pd.DataFrame(data)\nresult = float(df["value"].mean())'
    data = {"country": ["PRT", "ESP"], "value": [1.5, 2.5]}

    result = await run_in_sandbox(code, data)

    assert result.error is None
    assert result.output == 2.0


@pytest.mark.integration
@pytest.mark.asyncio
async def test_exception_in_generated_code_is_reported_not_raised():
    result = await run_in_sandbox("result = 1 / 0", {})

    assert result.output is None
    assert "ZeroDivisionError" in result.error


@pytest.mark.integration
@pytest.mark.asyncio
async def test_no_network_access():
    code = (
        "import urllib.request\n"
        "try:\n"
        '    urllib.request.urlopen("http://example.com", timeout=2)\n'
        '    result = "reachable"\n'
        "except Exception as e:\n"
        '    result = f"blocked:{type(e).__name__}"\n'
    )

    result = await run_in_sandbox(code, {})

    assert result.error is None
    assert result.output.startswith("blocked:")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_filesystem_is_read_only_outside_tmp():
    code = (
        "try:\n"
        '    open("/write-test", "w").write("x")\n'
        '    result = "writable"\n'
        "except Exception as e:\n"
        '    result = f"blocked:{type(e).__name__}"\n'
    )

    result = await run_in_sandbox(code, {})

    assert result.error is None
    assert result.output.startswith("blocked:")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_tmp_is_writable():
    code = 'open("/tmp/scratch", "w").write("x")\nresult = open("/tmp/scratch").read()\n'

    result = await run_in_sandbox(code, {})

    assert result.error is None
    assert result.output == "x"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_timeout_kills_container_without_leaving_it_orphaned():
    start = time.monotonic()
    result = await run_in_sandbox("import time; time.sleep(10)", {}, timeout=1.5)
    elapsed = time.monotonic() - start

    assert result.error.startswith("sandbox_timeout")
    assert elapsed < 5  # well under the 10s the code tried to sleep for

    proc = await asyncio.create_subprocess_exec(
        "docker",
        "ps",
        "-a",
        "--filter",
        "name=esg-gpt-sandbox-",
        "--format",
        "{{.Names}}",
        stdout=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    assert stdout.decode().strip() == ""
