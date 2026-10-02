"""O subconjunto de CI (§7.1, §5.6): doze casos que correm em `make evals`.

TOCA NO MODELO A SÉRIO. Não corre com os unitários (`make test` só vê
`tests/unit`) e precisa do stack de pé: Postgres para o checkpointer, Qdrant
para a recuperação, e a chave do Foundry no `.env`.

PORQUE REUTILIZA O `evals/runner.py` em vez de ter asserções próprias: o runner
conduz o turno pelos construtores de estado da PRÓPRIA API e a avaliação é pura
(`avaliar`). Uma segunda implementação das asserções aqui divergiria da que
produz os números da tese — e então o CI protegeria outra coisa.

Um caso por teste, parametrizado, para a falha NOMEAR o caso em vez de dizer
"o subconjunto falhou".
"""

import pathlib

import pytest
import yaml

from evals.ci.subset import CASOS
from evals.runner import avaliar, executar_caso
from src.tools.checkpointer import get_checkpointer

DATASET = "evals/golden_dataset.yaml"


@pytest.fixture(scope="module")
def casos_por_id() -> dict:
    with pathlib.Path(DATASET).open() as f:
        return {c["id"]: c for c in yaml.safe_load(f)["cases"]}


@pytest.fixture(scope="module")
async def checkpointer():
    return await get_checkpointer()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("ident", "mecanismo"),
    [(ident, mecanismo) for ident, mecanismo, _ in CASOS],
    ids=[ident for ident, _, _ in CASOS],
)
async def test_caso_do_ci(ident: str, mecanismo: str, casos_por_id, checkpointer):
    caso = casos_por_id[ident]
    observacao = await executar_caso(caso, checkpointer=checkpointer)
    resultado = avaliar(caso, observacao)

    if resultado.nao_avaliado == "provider_rate_limit":
        # O 429 do provider não é um defeito do sistema (ADR 182). Falhar o
        # build por quota esgotada ensinaria a equipa a ignorar o CI.
        pytest.skip(f"{ident}: quota do provider esgotada, caso não avaliado")

    assert resultado.erro is None, f"{ident} morreu: {resultado.erro}\n{resultado.traceback}"
    assert resultado.passou, (
        f"{ident} falhou — mecanismo em risco: {mecanismo}\n"
        f"falhas: {resultado.falhas}\n"
        f"resposta: {observacao.resposta[:400]}"
    )
