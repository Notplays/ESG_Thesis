"""O `compute` a eleger o vencedor de uma pergunta "qual deles" (ADR 267).

O ADR 266 tornou a escolha visível e mediu o que ela escondia: nos dois casos
compostos do dataset, oito corridas elegeram o candidato errado sobre valores
certos e verificados, e a versão do prompt que explica o sinal não corrigiu
nenhuma. Aqui o modelo deixa de o ler: declara os candidatos e o critério, e o
servidor devolve um nome.
"""

import pytest

from src.agents import tools_registry
from src.tools import operations

# Um resultado de `fetch_indicator_data` com os três países do D-02, perda de
# cobertura arbórea em 2015 e 2020. Só a África do Sul desceu.
_FETCH = {
    "tool_call_id": "c1",
    "bundles": [
        {
            "country_code": "AGO",
            "indicator_code": "AG.LND.FRLS.HA",
            "values": {"2015": 161711.0, "2020": 247979.0},
        },
        {
            "country_code": "ETH",
            "indicator_code": "AG.LND.FRLS.HA",
            "values": {"2015": 10276.0, "2020": 17981.0},
        },
        {
            "country_code": "ZAF",
            "indicator_code": "AG.LND.FRLS.HA",
            "values": {"2015": 70157.0, "2020": 62247.0},
        },
    ],
}


def _candidato(pais: str) -> dict:
    return {
        "label": pais,
        "inputs": [
            {
                "source_tool_call_id": "c1",
                "country_code": pais,
                "indicator_code": "AG.LND.FRLS.HA",
                "year": ano,
            }
            for ano in ("2015", "2020")
        ],
    }


def _state() -> dict:
    return {"trace_id": "t-1", "tool_call_results": {"c1": _FETCH}}


def _argumentos(criterio: str = "largest_decrease", operacao: str = "difference") -> dict:
    return {
        "operation": operacao,
        "select": criterio,
        "candidates": [_candidato(p) for p in ("AGO", "ETH", "ZAF")],
        "question": "Which had the largest drop?",
    }


@pytest.mark.asyncio
async def test_o_servidor_nomeia_o_vencedor_e_e_o_certo():
    r = await tools_registry.compute(_argumentos(), _state())

    assert r.content["winner"] == "ZAF"
    assert r.content["values"] == {"AGO": -86268.0, "ETH": -7705.0, "ZAF": 7910.0}


@pytest.mark.asyncio
async def test_o_vencedor_e_o_mesmo_com_a_outra_operacao():
    """Com `percent_change` o vencedor é o MÍNIMO e não o máximo, e continua a
    ser a África do Sul. É a dedução que o modelo errava."""
    r = await tools_registry.compute(_argumentos(operacao="percent_change"), _state())

    assert r.content["winner"] == "ZAF"
    assert "MIN" in r.content["selected_by"]


@pytest.mark.asyncio
async def test_cada_candidato_fica_citavel_pela_sua_morada():
    """O resultado sai na forma `values: {pais -> numero}`, que o resolvedor de
    moradas já lê — pelo que uma citação com `country_code` resolve sem caminho
    novo a jusante. Sem isto o vencedor saía sem lugar de onde ser citado."""
    from src.agents import value_refs

    r = await tools_registry.compute(_argumentos(), _state())
    resultados = {"c2": r.content}

    _, valor = value_refs.resolve_across(
        resultados, {"source_tool_call_id": "c2", "country_code": "ZAF", "field": "value"}
    )

    assert valor == 7910.0


@pytest.mark.asyncio
async def test_uma_morada_que_nao_resolve_nao_elege_ninguem():
    """Faltar um candidato muda QUEM ganha, e em silêncio — por isso nada é
    selecionado (ADR 46a)."""
    argumentos = _argumentos()
    argumentos["candidates"][2]["inputs"][0]["country_code"] = "XXX"

    r = await tools_registry.compute(argumentos, _state())

    assert r.content["error"] == "capability_gap"
    assert "winner" not in r.content


@pytest.mark.asyncio
async def test_dois_candidatos_com_o_mesmo_rotulo_recusam():
    argumentos = _argumentos()
    argumentos["candidates"].append(_candidato("AGO"))

    r = await tools_registry.compute(argumentos, _state())

    assert r.content["error"] == "duplicate_candidates"


@pytest.mark.asyncio
async def test_um_criterio_de_mudanca_sobre_uma_media_recusa_e_diz_o_que_fazer():
    r = await tools_registry.compute(_argumentos(operacao="mean"), _state())

    assert r.content["error"] == "invalid_operation"
    assert "does not measure a change" in r.content["message"]


@pytest.mark.asyncio
async def test_o_caminho_de_um_valor_so_continua_a_funcionar():
    """A selecção é um ramo novo e não uma substituição: sem `candidates`, o
    `compute` faz exactamente o que fazia."""
    r = await tools_registry.compute(
        {
            "operation": "difference",
            "inputs": _candidato("ZAF")["inputs"],
            "question": "how much did it fall?",
        },
        _state(),
    )

    assert r.content["output"] == 7910.0


@pytest.mark.asyncio
async def test_o_criterio_sai_por_extenso_para_a_auditoria():
    """Quem lê a auditoria tem de poder refazer a decisão à mão."""
    r = await tools_registry.compute(_argumentos(), _state())

    assert operations.CRITERIOS["largest_decrease"] in r.content["selected_by"]
    assert "a - b" in r.content["selected_by"]
    assert "fell" in r.content["selected_by"]
