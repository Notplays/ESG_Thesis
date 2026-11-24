"""A biblioteca de operações derivadas (ADR 264).

Pura por desenho — nenhum estado, nenhuma rede, nenhum contentor — e é isso que
permite testá-la exaustivamente. O valor de cada caso é o que o GERADOR do
dataset calculou contra a API, pelo que estes testes confrontam a biblioteca com
a mesma verdade que as asserções usam."""

import math

import pytest

from src.tools import operations


def _v(nome, valores, anos=None):
    return operations.calcular(nome, valores, anos or [None] * len(valores))[0]


@pytest.mark.parametrize(
    "nome,valores,anos,esperado,caso",
    [
        # Os valores vêm do `inputs` do dataset e o esperado do
        # `expected_value`/`expected_results` do mesmo caso.
        ("percent_change", [1110.0271, 1278.5422], [2010, 2022], 15.18117, "D-01"),
        ("ratio", [5.785434, 6.12825], None, 0.94406, "D-04"),
        ("cagr", [21.2, 21.8], [2010, 2022], 0.232844, "D-05"),
        ("difference", [85.0182408461075, 55.3668285155729], None, 29.651412, "D-06"),
        ("percent_change", [414.1734, 384.9357], [2010, 2022], -7.05929, "D-11 (POL)"),
        ("percent_change", [62.82348, 59.325972], [2010, 2022], -5.567198, "D-12 (floresta)"),
    ],
)
def test_the_library_reproduces_the_datasets_own_numbers(nome, valores, anos, esperado, caso):
    """Se a biblioteca e o gerador discordassem, uma das duas estaria errada —
    e o caso passaria ou falharia por causa da discordância, não da resposta."""
    obtido = _v(nome, valores, anos)
    assert math.isclose(obtido, esperado, rel_tol=1e-6, abs_tol=5e-7), (caso, obtido)


def test_the_mean_of_a_decade():
    """D-03: a média do desemprego polaco em 2015-2024."""
    janela = [7.475, 6.141, 4.867, 3.835, 3.267, 3.155, 3.268, 2.811, 2.743, 2.807]
    assert math.isclose(_v("mean", janela), 4.0369, rel_tol=1e-9)


def test_index_to_base():
    """D-08: a mortalidade de 2024 como índice de 2000."""
    assert math.isclose(_v("index_to_base", [140.1, 44.5]), 31.763026, rel_tol=1e-6)


# --------------------------------------------------------------------------
# O que a biblioteca RECUSA, e porque recusar é melhor do que devolver
# --------------------------------------------------------------------------


def test_an_unknown_operation_names_the_alternative():
    """A biblioteca cobre o que cobre; o resto vai ao `run_analysis`, e a
    mensagem di-lo em vez de deixar o modelo adivinhar."""
    with pytest.raises(operations.OperacaoInvalida, match="run_analysis"):
        _v("regressao_linear", [1.0, 2.0])


@pytest.mark.parametrize("nome", ["difference", "ratio", "percent_change", "cagr"])
def test_the_binary_operations_refuse_the_wrong_arity(nome):
    """Três inputs numa diferença não é uma diferença. Calcular sobre os dois
    primeiros e ignorar o terceiro seria responder a outra pergunta."""
    with pytest.raises(operations.OperacaoInvalida, match="exactly 2"):
        _v(nome, [1.0, 2.0, 3.0], [2010, 2020, 2030])


def test_a_change_relative_to_zero_is_refused_not_infinite():
    """Devolver `inf` ou um número enorme punha um absurdo na resposta com toda
    a autoridade de um valor verificado."""
    with pytest.raises(operations.OperacaoInvalida, match="non-zero"):
        _v("percent_change", [0.0, 5.0], [2010, 2020])


def test_a_zero_denominator_is_refused():
    with pytest.raises(operations.OperacaoInvalida, match="non-zero"):
        _v("ratio", [5.0, 0.0])


def test_cagr_without_years_says_what_is_missing():
    """O CAGR depende de quantos anos separam os dois pontos: sem eles não há
    taxa anual nenhuma a calcular."""
    with pytest.raises(operations.OperacaoInvalida, match="needs the year"):
        _v("cagr", [21.2, 21.8])


def test_cagr_refuses_the_wrong_chronological_order():
    with pytest.raises(operations.OperacaoInvalida, match="chronological"):
        _v("cagr", [21.8, 21.2], [2022, 2010])


def test_cagr_refuses_a_sign_change():
    """Uma taxa composta sobre uma troca de sinal não existe. O modelo tem de
    reportar os dois valores lado a lado, e a mensagem di-lo."""
    with pytest.raises(operations.OperacaoInvalida, match="positive"):
        _v("cagr", [-1.0, 5.0], [2010, 2020])


def test_the_formula_with_values_is_exact_and_rebuildable():
    """A diferença face ao código gerado: ali o `formula_with_values` é o que o
    modelo DIZ que fez, aqui é o que o servidor fez. Um leitor refaz a conta à
    mão a partir desta linha."""
    _, formula = operations.calcular("percent_change", [1110.0271, 1278.5422], [2010, 2022])
    assert formula == "(1278.5422 - 1110.0271) / 1110.0271 * 100"
    assert math.isclose(eval(formula), 15.18117, rel_tol=1e-6)  # noqa: S307 — é o ponto do teste


def test_every_operation_is_described_for_the_tool_schema():
    """A descrição da ferramenta é DERIVADA desta lista. Uma operação sem
    descrição chegaria ao modelo como um nome sem sentido."""
    for nome, op in operations.OPERACOES.items():
        assert op.nome == nome
        assert op.descricao and op.formula
        # Duas entradas no mínimo, porque uma operação de UM input não é uma
        # conta que se peça. A excepção é nomeada e não solta: o `identity`
        # existe para o selector comparar candidatos de um ponto só — "em que
        # ANO foi menor" dá um candidato por ano com um valor cada (ADR 273) —
        # e é descontado do schema do `compute` por `operations.INTERNAS`.
        # Assim uma operação NOVA de um input continua a falhar aqui.
        assert op.minimo >= (1 if nome in operations.INTERNAS else 2)


def test_as_operacoes_internas_nao_chegam_ao_modelo():
    """ "Calcula o valor como está" não é um pedido com sentido para quem chama
    uma ferramenta de cálculo."""
    from src.agents import tools_registry

    assert "identity" in operations.INTERNAS
    assert "identity" not in tools_registry._OPERACOES_DESCRITAS


# --------------------------------------------------------------------------
# O manípulo da ferramenta: os números vêm do SERVIDOR, não do modelo
# --------------------------------------------------------------------------

import asyncio  # noqa: E402
from unittest.mock import AsyncMock, patch  # noqa: E402

from src.agents.tools_registry import compute  # noqa: E402

_ESTADO = {
    "trace_id": "t",
    "tool_call_results": {
        "call_f": {
            "bundles": [
                {"country_code": "ZAF", "values": {"2024": 85.0182408461075}},
                {"country_code": "POL", "values": {"2024": 55.3668285155729}},
            ]
        }
    },
}


def _correr(args, estado=None):
    with patch("src.agents.tools_registry._record_audit_event", AsyncMock()):
        return asyncio.run(compute(args, estado or _ESTADO)).content


def _morada(pais, ano="2024"):
    return {"source_tool_call_id": "call_f", "country_code": pais, "year": ano}


def test_the_values_are_read_from_the_tool_result_never_from_the_model():
    """O invariante #1 intacto: o modelo declara MORADAS e o servidor lê os
    valores, pelo mesmo caminho de uma citação. Um número inventado não tem
    canal por onde entrar."""
    r = _correr({"operation": "difference", "inputs": [_morada("ZAF"), _morada("POL")]})
    assert math.isclose(r["output"], 29.651412, rel_tol=1e-6)
    assert [e["value"] for e in r["inputs_used"]] == [85.0182408461075, 55.3668285155729]


def test_the_result_looks_like_an_analysis_to_everything_downstream():
    """`output` + `code` é como `value_refs._is_analysis` reconhece um cálculo.
    Sem as duas chaves, uma citação `computed` contra este resultado não
    resolveria e chegaria ao leitor como travessão."""
    r = _correr({"operation": "difference", "inputs": [_morada("ZAF"), _morada("POL")]})
    assert "output" in r and "code" in r
    assert r["formula_with_values"] in r["code"]


def test_an_address_that_matches_nothing_is_a_capability_gap_not_a_calculation_error():
    """A distinção do ADR 46a: a ausência estabelece-se ANTES de qualquer conta.
    Um erro de cálculo diria que a conta falhou; isto diz que os dados não
    existem, que é outra coisa e tem outra resposta."""
    r = _correr({"operation": "difference", "inputs": [_morada("ZAF"), _morada("WAK")]})
    assert r["error"] == "capability_gap"
    assert "output" not in r
    assert r["missing_inputs"] == [_morada("WAK")]


def test_an_operation_that_does_not_apply_points_at_run_analysis():
    """A biblioteca recusa e diz para onde ir. Nunca devolve um número errado
    para não ter de recusar."""
    r = _correr({"operation": "cagr", "inputs": [_morada("ZAF"), _morada("POL")]})
    assert r["error"] == "invalid_operation"
    assert "run_analysis" in r["message"]


def test_no_inputs_is_refused_with_an_explanation():
    r = _correr({"operation": "difference", "inputs": []})
    assert r["error"] == "no_inputs"


# --------------------------------------------------------------------------
# A verificação de RECOMPUTAÇÃO: o servidor passa a verificar a conta
# --------------------------------------------------------------------------

from src.agents import verifier  # noqa: E402

_FONTE = {
    "call_f": {
        "bundles": [
            {"country_code": "BRA", "values": {"2010": 1110.0271, "2022": 1278.5422}},
        ]
    }
}


def _citada(valor, **extra):
    base = {
        "placeholder": "v1",
        "value": valor,
        "kind": "computed",
        "inputs": [
            {"source_tool_call_id": "call_f", "country_code": "BRA", "year": "2010"},
            {"source_tool_call_id": "call_f", "country_code": "BRA", "year": "2022"},
        ],
    }
    return {**base, **extra}


def test_the_server_can_now_verify_the_arithmetic_itself():
    """A capacidade nova. Até aqui o servidor confirmava que os inputs existem e
    que o numero citado coincidia com o output de um calculo — nunca que a CONTA
    estava certa, porque o codigo era do modelo e o `output` e opaco."""
    assert (
        verifier._recomputavel_dos_inputs(_citada(15.181169901167285), _FONTE) == "percent_change"
    )
    assert verifier._recomputavel_dos_inputs(_citada(-168.5151), _FONTE) == "difference"


def test_a_number_no_operation_explains_returns_none():
    """`None` NAO significa errado: o modelo pode ter feito uma operacao
    legitima fora das seis. Significa nao explicado pelos inputs declarados."""
    assert verifier._recomputavel_dos_inputs(_citada(999.0), _FONTE) is None


def test_rounding_still_counts_as_reproduced():
    """O modelo escreve 15.181 e a conta da 15.181169...; exigir igualdade
    exacta chamaria "nao explicado" a um arredondamento."""
    assert verifier._recomputavel_dos_inputs(_citada(15.18117), _FONTE) == "percent_change"


def test_without_declared_inputs_nothing_is_recomputed():
    assert verifier._recomputavel_dos_inputs(_citada(15.18117, inputs=[]), _FONTE) is None


def test_an_input_that_does_not_resolve_blocks_the_verdict():
    """Recomputar sobre dados incompletos daria um veredicto sobre uma conta que
    nao e a dele. A morada em falta ja e reportada por outro contador."""
    citada = _citada(15.18117)
    citada["inputs"] = [citada["inputs"][0], {"country_code": "WAK", "year": "2022"}]
    assert verifier._recomputavel_dos_inputs(citada, _FONTE) is None


def test_only_the_models_own_arithmetic_is_flagged_as_unexplained():
    """Restrito as citacoes `declared_unverified` — as unicas em que o numero e
    a palavra do modelo. Fora do braco da H1b o valor vem do servidor, e
    recomputa-lo so confirmaria o que o servidor ja fez."""
    do_modelo = _citada(999.0, declared_unverified=True)
    do_servidor = _citada(999.0, verified=True)
    assert len(verifier._calculos_nao_explicados([do_modelo], _FONTE)) == 1
    assert verifier._calculos_nao_explicados([do_servidor], _FONTE) == []
    # E um numero do modelo que a conta reproduz nao e sinalizado.
    certo = _citada(15.18117, declared_unverified=True)
    assert verifier._calculos_nao_explicados([certo], _FONTE) == []


# Os dados reais do D-02: perda de cobertura arbórea, 2015 e 2020. Só a África
# do Sul desceu (70157 -> 62247), logo é a resposta — e as oito corridas do ADR
# 266 elegeram outro país.
_D02 = {
    "AGO": ([161711.0, 247979.0], [2015, 2020]),
    "ETH": ([10276.0, 17981.0], [2015, 2020]),
    "ZAF": ([70157.0, 62247.0], [2015, 2020]),
}


def test_a_queda_maior_e_a_mesma_com_difference_e_com_percent_change():
    """O ponto todo desta estrutura.

    O vencedor é o MÁXIMO dos `difference` (+7910 contra -86268 e -7705) e o
    MÍNIMO dos `percent_change` (-11.27 contra +53.35 e +74.98). Os dois dão
    ZAF. Era isto que o modelo tinha de deduzir e errava — e é uma tabela de
    quatro entradas que o servidor consulta sem se enganar."""
    por_diferenca = operations.selecionar("difference", _D02, "largest_decrease")
    por_percentagem = operations.selecionar("percent_change", _D02, "largest_decrease")

    assert por_diferenca.vencedores == ["ZAF"]
    assert por_percentagem.vencedores == ["ZAF"]
    # E por extremos OPOSTOS, que é a razão de nenhuma regra fixa servir.
    assert por_diferenca.extremo == "max"
    assert por_percentagem.extremo == "min"


def test_o_aumento_maior_e_o_oposto_do_mesmo_criterio():
    assert operations.selecionar("difference", _D02, "largest_increase").vencedores == ["AGO"]
    assert operations.selecionar("percent_change", _D02, "largest_increase").vencedores == ["ETH"]


def test_o_d08_elege_a_etiopia_que_as_quatro_corridas_erraram():
    """Normalizar ao nível de 2000 e dizer quem melhorou mais: a Etiópia cai
    para 48.6 e o Vietname para 60.7, logo a Etiópia melhorou mais. As quatro
    corridas disseram Vietname, uma delas a justificar que o índice dele "fell
    further from 100 to 60.726"."""
    candidatos = {
        "ETH": ([100.0, 48.60813704496788], [2000, 2022]),
        "VNM": ([100.0, 60.72607260726072], [2000, 2022]),
    }

    assert operations.selecionar("index_to_base", candidatos, "largest_decrease").vencedores == [
        "ETH"
    ]


def test_um_empate_nao_e_desempatado_em_silencio():
    """Escolher um dos dois seria inventar uma ordem que os dados não têm."""
    candidatos = {
        "AAA": ([100.0, 90.0], [2015, 2020]),
        "BBB": ([200.0, 190.0], [2015, 2020]),
    }

    selecao = operations.selecionar("difference", candidatos, "largest_decrease")

    assert selecao.vencedores == ["AAA", "BBB"]


def test_uma_operacao_que_nao_mede_mudanca_recusa_um_criterio_de_mudanca():
    """Um rácio e uma média não sobem nem descem, e aplicar-lhes "quem caiu
    mais" daria um vencedor com cara de resposta e sem significado."""
    candidatos = {"A": ([10.0, 2.0], [None, None]), "B": ([20.0, 5.0], [None, None])}

    for nome in ("ratio", "mean"):
        with pytest.raises(operations.OperacaoInvalida, match="does not measure a change"):
            operations.selecionar(nome, candidatos, "largest_decrease")
        # `highest`/`lowest` continuam a aplicar-se: são sobre o resultado.
        assert operations.selecionar(nome, candidatos, "highest").vencedores


def test_uma_selecao_precisa_de_dois_candidatos():
    with pytest.raises(operations.OperacaoInvalida, match="at least two candidates"):
        operations.selecionar("difference", {"ZAF": ([1.0, 2.0], [2015, 2020])}, "highest")


def test_um_criterio_desconhecido_recusa_em_vez_de_adivinhar():
    with pytest.raises(operations.OperacaoInvalida, match="unknown criterion"):
        operations.selecionar("difference", _D02, "biggest")


def test_todas_as_operacoes_de_mudanca_declaram_o_seu_sentido():
    """O campo que o servidor consulta em vez de o modelo o deduzir. Uma
    operação nova que o esqueça não pode entrar nos critérios de mudança, e
    descobri-lo numa corrida custaria o que o ADR 266 já custou."""
    for nome, operacao in operations.OPERACOES.items():
        assert operacao.maior_significa in (None, "aumento", "diminuicao"), nome
        if operacao.maior_significa:
            for criterio in ("largest_increase", "largest_decrease"):
                assert (criterio, operacao.maior_significa) in operations._EXTREMO


def test_uma_operacao_aberta_tem_de_LER_todos_os_inputs():
    """A classe de defeito que o D-08 destapou (ADR 286): o `index_to_base`
    declarava `maximo=None` — aceita quantos lhe derem — e a sua função lê
    `v[0]` e `v[1]` e mais nada. Os restantes eram ignorados EM SILÊNCIO.

    Medido: a janela "de 2000 até ao último ano" deu-lhe os 24 anos da série,
    ele calculou 2001 sobre 2000 (95.503), e a resposta saiu `verified` a dizer
    que aquele era o índice de 2022.

    O teste: numa operação sem tecto, mudar o ÚLTIMO input tem de mudar o
    resultado. Se não muda, a operação não o lê — e então o tecto está mal
    declarado."""
    for nome, op in operations.OPERACOES.items():
        if op.maximo is not None:
            continue
        n = max(op.minimo, 2)
        valores = [10.0 * (i + 1) for i in range(n)]
        anos = [2000 + i for i in range(n)]
        base, _ = operations.calcular(nome, valores, anos)
        mexido, _ = operations.calcular(nome, [*valores[:-1], valores[-1] + 1000.0], anos)
        assert base != mexido, (
            f"{nome} aceita inputs sem tecto e ignora o último: ou lê todos, ou declara `maximo`"
        )


def test_o_index_to_base_le_exactamente_dois():
    """E o caso concreto, fixado: dar-lhe três anos é um erro declarado e não
    uma conta sobre os dois primeiros."""
    assert operations.OPERACOES["index_to_base"].maximo == 2
    with pytest.raises(operations.OperacaoInvalida):
        operations.calcular("index_to_base", [100.0, 95.0, 48.0], [2000, 2001, 2022])


# --- a unidade de um resultado (ADR 330) --------------------------------------


def test_a_unidade_vem_do_nome_do_indicador():
    assert (
        operations.unidade_do_nome("Total greenhouse gas emissions excluding LULUCF (Mt CO2e)")
        == "Mt CO2e"
    )
    assert (
        operations.unidade_do_nome("Access to electricity (% of population)") == "% of population"
    )
    assert operations.unidade_do_nome("Gini index") is None


def test_a_unidade_de_cada_operacao():
    pct = "% of population"
    assert operations.unidade_do_resultado("percent_change", [pct, pct]) == "%"
    assert operations.unidade_do_resultado("cagr", ["hectares", "hectares"]) == "% per year"
    assert operations.unidade_do_resultado("change", [pct, pct]) == "percentage points"
    assert operations.unidade_do_resultado("difference", ["Mt CO2e", "Mt CO2e"]) == "Mt CO2e"
    assert operations.unidade_do_resultado("mean", ["years", "years"]) == "years"
    assert operations.unidade_do_resultado("index_to_base", [None, None]) == "index (base = 100)"
    assert operations.unidade_do_resultado("ratio", ["t", "t"]) == "times"


def test_sem_saber_a_unidade_nao_se_adivinha():
    """Unidades diferentes numa diferença, ou um input sem unidade: None."""
    assert operations.unidade_do_resultado("difference", ["Mt CO2e", "US$"]) is None
    assert operations.unidade_do_resultado("mean", ["years", None]) is None
    assert operations.unidade_do_resultado("ratio", ["Mt CO2e", "US$"]) is None


def test_gap_is_the_distance_whatever_the_order():
    """ADR 366: "quantos pontos separam o Egito de Marrocos" com o Egito menor
    dava −16.55 pela `difference`. A `gap` dá o mesmo número nas duas ordens."""
    egito, marrocos = 74.64839935, 91.2
    assert math.isclose(_v("gap", [egito, marrocos]), 16.551601, abs_tol=5e-7)
    assert _v("gap", [egito, marrocos]) == _v("gap", [marrocos, egito])
    assert operations.unidade_do_resultado("gap", ["%", "%"]) == "percentage points"
    assert operations.calcular("gap", [1.0, 3.0], [None, None])[1] == "abs(1.0 - 3.0)"
