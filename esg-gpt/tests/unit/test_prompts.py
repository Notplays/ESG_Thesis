"""Unit tests for src/tools/prompts.py (Fase 2.3).

Mocks get_session_factory (same pattern as tests/unit/test_worldbank.py) —
no real Postgres needed for this suite.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.db import PromptVersion
from src.tools import prompts
from src.tools.prompts import (
    LoadedPrompt,
    PromptNotFoundError,
    create_prompt_version,
    get_active_prompt,
    set_active_version,
)


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(session):
    return patch.object(
        prompts, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    )


@pytest.mark.asyncio
async def test_get_active_prompt_returns_loaded_prompt():
    row = PromptVersion(name="contextualizer_rewrite", version="1.0.0", template="rewrite: {q}")
    session = MagicMock()
    session.scalar = AsyncMock(return_value=row)

    with _patched_session_factory(session):
        result = await get_active_prompt("contextualizer_rewrite")

    assert result == LoadedPrompt(
        name="contextualizer_rewrite", version="1.0.0", template="rewrite: {q}"
    )


@pytest.mark.asyncio
async def test_get_active_prompt_raises_when_no_active_version():
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)

    with (
        _patched_session_factory(session),
        pytest.raises(PromptNotFoundError, match="unknown_prompt"),
    ):
        await get_active_prompt("unknown_prompt")


@pytest.mark.asyncio
async def test_create_prompt_version_deactivates_previous_when_activating():
    session = MagicMock()
    session.execute = AsyncMock()

    with _patched_session_factory(session):
        await create_prompt_version("supervisor_route", "1.1.0", "route: {q}", activate=True)

    session.execute.assert_awaited_once()  # the deactivate-previous UPDATE
    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.name == "supervisor_route"
    assert added.version == "1.1.0"
    assert added.template == "route: {q}"
    assert added.is_active is True


@pytest.mark.asyncio
async def test_create_prompt_version_without_activate_skips_deactivate_update():
    session = MagicMock()
    session.execute = AsyncMock()

    with _patched_session_factory(session):
        await create_prompt_version("supervisor_route", "1.2.0-draft", "draft", activate=False)

    session.execute.assert_not_awaited()
    added = session.add.call_args[0][0]
    assert added.is_active is False


@pytest.mark.asyncio
async def test_set_active_version_flips_is_active_on_target_row():
    target = PromptVersion(
        name="supervisor_route", version="1.0.0", template="old", is_active=False
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=target)
    session.execute = AsyncMock()

    with _patched_session_factory(session):
        await set_active_version("supervisor_route", "1.0.0")

    session.execute.assert_awaited_once()  # deactivate-all-for-name UPDATE
    assert target.is_active is True


@pytest.mark.asyncio
async def test_set_active_version_raises_for_unknown_version():
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)

    with _patched_session_factory(session), pytest.raises(PromptNotFoundError):
        await set_active_version("supervisor_route", "9.9.9")


# --- prompt template rendering guard ------------------------------------

# Each registered prompt is rendered with str.format(), so every literal
# brace in the text has to be doubled. The only single-brace placeholders
# allowed are the arguments the calling site actually passes.
# Kept in sync with the `.format(...)` call sites by hand — the point of
# the test is exactly that these two can drift apart silently.
_EXPECTED_FORMAT_ARGS: dict[str, set[str]] = {
    "contextualizer_rewrite": {"history", "new_message", "interface_language"},
    # pandas_version: a partir da 1.4.0 (ADR 404), a versão da imagem do sandbox.
    "analysis_generate_code": {"question", "data_shape", "data_json", "pandas_version"},
    # catalog: a partir da 1.1.0 (ADR 439), os indicadores por tema.
    "system_answer": {"question", "catalog", "answer_language"},
    "general_answer": {
        "question",
        "catalog",
        "close_indicators",
        "answer_language",
        "not_covered",
    },
    "explain_previous_answer": {"question", "facts"},
    "orchestrator_system": {"question"},
    "translate_indicator_options": {"locale", "candidates"},
}


def test_no_prompt_template_has_a_stray_format_placeholder():
    """Caught live: orchestrator_system v1.4.0 documented the {vN} answer
    placeholders without doubling the braces, so rendering the template
    raised KeyError('v1') before the model was ever called. Any literal
    brace in prompt text must be escaped."""
    import re
    from pathlib import Path

    prompts_dir = Path(__file__).resolve().parents[2] / "src" / "agents" / "prompts"

    # Only the newest version of each family is checked: superseded ones
    # stay in the repo as immutable history (a shipped prompt is never
    # edited, only replaced), and two of them are the very versions this
    # bug produced — they must keep failing to render, exactly as they did.
    latest: dict[str, Path] = {}
    for path in sorted(prompts_dir.glob("*_v*.md")):  # skips README.md
        name, version = path.stem.rsplit("_v", 1)
        key = tuple(int(part) for part in version.split("."))
        if name not in latest or key > latest[name][0]:
            latest[name] = (key, path)

    offenders: list[str] = []
    for name, (_version, path) in sorted(latest.items()):
        allowed = _EXPECTED_FORMAT_ARGS.get(name)
        if allowed is None:  # a prompt family with no registered call site yet
            continue
        text = path.read_text()
        found = {m.group(1) for m in re.finditer(r"(?<!\{)\{([^{}]+)\}(?!\})", text)}
        unexpected = found - allowed
        if unexpected:
            offenders.append(f"{path.name}: {sorted(unexpected)}")

    assert not offenders, "unescaped braces in prompt templates: " + "; ".join(offenders)


@pytest.mark.asyncio
async def test_the_active_orchestrator_prompt_lists_every_dispatchable_tool():
    """Três defeitos num só dia tiveram a MESMA causa: o prompt não mencionava
    uma ferramenta que existe. O `fetch_denominator` (ADR 178), o
    `search_esg_documents` (ADR 182) e o `compare_indicator_coverage` (ADR 182)
    foram criados e o prompt nunca foi atualizado — o modelo só os conhecia pelo
    esquema JSON e usava-os de forma inconsistente ou nunca.

    Lê o ficheiro ATIVO do repositório, não a base de dados: é o ficheiro que se
    revê num PR, e é aí que a omissão tem de doer."""
    import pathlib
    import re

    from src.agents import orchestrator, tools_registry

    ativo = max(
        pathlib.Path("src/agents/prompts").glob("orchestrator_system_v*.md"),
        key=lambda p: [int(n) for n in re.findall(r"\d+", p.stem.split("_v")[-1])],
    )
    listadas = set(re.findall(r"^- ([a-z_]+):", ativo.read_text(), re.M))

    # As de resolução são chamadas EM CONSEQUÊNCIA e descritas em prosa, não
    # como entradas da lista.
    implicitas = {"resolve_indicators_in_question", "resolve_countries_in_question"}
    # E as que estão implementadas mas NÃO são oferecidas: o `compute` ficou
    # despachável de propósito depois de sair da lista (ADR 268), como o
    # `run_analysis` sob SANDBOX_ENABLED=false. A excepção é lida da declaração
    # em código, não escrita outra vez aqui — assim uma ferramenta tirada da
    # lista sem a declarar continua a fazer este teste falhar.
    faltam = (
        set(tools_registry.TOOL_DISPATCH)
        - listadas
        - implicitas
        - orchestrator._FORA_DA_LISTA
        - orchestrator.SO_EM_BRACOS_DE_AVALIACAO
    )
    assert not faltam, (ativo.name, sorted(faltam))

    # E o INVERSO, que é o confundimento que o ADR 260 documentou e que esteve
    # vivo entre a remoção do `compute` da lista e a 1.37.0 do prompt: descrever
    # ao modelo uma ferramenta que ele não pode chamar.
    descritas_e_nao_oferecidas = listadas & orchestrator._FORA_DA_LISTA
    assert not descritas_e_nao_oferecidas, (ativo.name, sorted(descritas_e_nao_oferecidas))
