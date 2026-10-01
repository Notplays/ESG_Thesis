import pytest

pytest_plugins = [
    "tests.fixtures.llm_mock",
    "tests.fixtures.llm_agent_mock",
    "tests.fixtures.llm_cassette",
]


@pytest.fixture(autouse=True)
def _rephrase_is_opt_in(request, monkeypatch):
    """A reescrita da ADR 191 não corre num teste unitário por omissão.

    Ela vive DENTRO de `verifier.run`, logo qualquer teste do verificador que
    produza um desvio material passa por ela — e como o mock do LLM é opt-in,
    esses testes foram à rede a sério e falharam (medido: a suite subiu de 35s
    para 90s e cinco testes passaram a depender do que o modelo respondesse).

    Um teste que queira exercitá-la marca-se com `@pytest.mark.rephrase` e
    simula o prompt e o LLM ele mesmo.
    """
    if request.node.get_closest_marker("rephrase"):
        return

    async def _nao_corre(**_):
        return None

    monkeypatch.setattr("src.agents.rephrase.rephrase_once", _nao_corre)
