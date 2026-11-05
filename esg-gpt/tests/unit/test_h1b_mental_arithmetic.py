"""A condição da H1b (§7.1): o modelo a calcular de cabeça, sem sandbox.

A sub-hipótese pergunta se saber LER um valor e saber OPERÁ-LO são a mesma
capacidade, e é a única das quatro sem indício nenhum. Medi-la exige deixar o
modelo ENTREGAR a sua aritmética — um valor calculado não tem morada em
resultado nenhum, pelo que a regra da ADR 107 ("a morada resolve, ou é lacuna")
o transformaria num travessão, e um travessão não mede um cálculo: mede a
ausência de um canal para ele.

O que estes testes fixam é que o canal só abre com o sandbox desligado, e que
o turno nunca mente sobre o que entregou."""

from unittest.mock import patch

import pytest

from src.agents import orchestrator, report
from src.tools import sandbox


def test_the_sandbox_is_enabled_by_default():
    """A configuração que serve pedidos não entrega aritmética do modelo."""
    import os

    with patch.dict("os.environ", {}, clear=False):
        os.environ.pop("SANDBOX_ENABLED", None)
        assert sandbox.is_enabled()


def test_the_calculation_tool_is_withdrawn_not_discouraged():
    """Retirar a ferramenta é melhor do que pedir ao modelo para não a usar:
    pedir não resolve, recusar resolve — a ADR 196 mediu 0/9 no sentido oposto,
    com duas versões de prompt a pedir o cálculo."""
    estado = {"history_call_results": []}
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "true"}):
        nomes = {e["function"]["name"] for e in orchestrator._ferramentas_para(estado)}
    assert "run_analysis" in nomes
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "false"}):
        nomes = {e["function"]["name"] for e in orchestrator._ferramentas_para(estado)}
    assert "run_analysis" not in nomes
    # E o resto da lista fica intacta: a variável é uma só.
    assert {"fetch_indicator_data", "submit_final_answer"} <= nomes


def test_the_calculation_retry_does_not_demand_a_tool_that_is_gone():
    """Sem sandbox, uma citação `computed` sem análise é o que a condição
    PRODUZ, não um defeito. Exigir o cálculo gastava o turno a pedir uma
    ferramenta que já não está na lista."""
    estado = {
        "calculation_retry_done": False,
        "terminal_reason": None,
        "final_answer": "A diferença é {v1} pontos.",
        "iteration_count": 1,
        "rewritten": None,
        "cited_values": [{"placeholder": "v1", "value": 29.6, "kind": "computed"}],
        "tool_call_results": {},
        "refusals": [],
    }
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "true"}):
        assert orchestrator._should_demand_a_calculation(estado)
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "false"}):
        assert not orchestrator._should_demand_a_calculation(estado)


def test_a_computed_number_without_an_address_is_a_gap_while_the_sandbox_is_on():
    """A porta está FECHADA no sistema que serve pedidos: a ADR 107 continua a
    valer, e um número sem morada continua a ser lacuna."""
    estado = {
        "cited_values": [
            {"placeholder": "v1", "value": 29.6, "kind": "computed", "unresolved": True}
        ]
    }
    assert report._declared_unverified(estado) == []


def test_the_turn_never_comes_out_verified_when_the_number_is_the_models_arithmetic():
    """`verified` é a afirmação mais forte que este sistema faz, e aqui seria
    falsa: ninguém confrontou o número."""
    estado = {
        "cited_values": [
            {"placeholder": "v1", "value": 29.6, "kind": "computed", "declared_unverified": True}
        ]
    }
    assert len(report._declared_unverified(estado)) == 1


@pytest.mark.parametrize("ligado", ["true", "false"])
def test_the_flag_reads_the_environment_each_time(ligado):
    """Sem cache de módulo: o `_is_verification_enabled` guarda a sua numa
    global e isso obriga a reiniciar o processo entre condições. Uma flag de
    ablação que não se consegue trocar numa corrida é uma flag que não serve."""
    with patch.dict("os.environ", {"SANDBOX_ENABLED": ligado}):
        assert sandbox.is_enabled() is (ligado == "true")


# --------------------------------------------------------------------------
# O canal: o verificador deixa passar o número que o modelo calculou
# --------------------------------------------------------------------------

from src.agents import verifier  # noqa: E402


def _estado_com_calculo_de_cabeca(**overrides) -> dict:
    """Uma citação `computed` que endereça o FETCH de onde os inputs vieram —
    que é o que o modelo escreve, porque é lá que estão o país, o indicador e o
    ano. O número 29.6 não está nesse resultado: é a diferença entre os dois.
    Medido no D-06 (ADR 212)."""
    estado = {
        "trace_id": "trace-1",
        "final_answer": "A diferença é de {v1} pontos percentuais.",
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 29.6,
                "kind": "computed",
                "country_code": "ZAF",
                "year": 2024,
                "source_tool_call_id": "call_fetch",
            }
        ],
        "tool_call_results": {
            "call_fetch": {
                "bundles": [
                    {"country_code": "ZAF", "values": {"2024": 85.0}},
                    {"country_code": "POL", "values": {"2024": 55.4}},
                ]
            }
        },
    }
    estado.update(overrides)
    return estado


@pytest.mark.asyncio
async def test_with_the_sandbox_on_the_computed_number_is_replaced_by_the_input(monkeypatch):
    """O comportamento REAL do sistema que serve pedidos, e a razão pela qual a
    regra da H1b não pode ser "a morada não resolveu".

    A morada que o modelo escreve é a do FETCH de onde os inputs vieram, porque
    é lá que estão o país, o indicador e o ano — e essa morada RESOLVE, para um
    input. Medido no D-06: declara a diferença 29.6, endereça a África do Sul, e
    o servidor escreve 85.0. O desvio é MATERIAL e é por isso que o turno não
    sai `verified` (ADR 169)."""
    monkeypatch.setenv("SANDBOX_ENABLED", "true")
    verifier._verify_enabled = True
    resultado = await verifier.run(_estado_com_calculo_de_cabeca())
    (citada,) = resultado["cited_values"]
    assert citada["value"] == 85.0
    assert not citada.get("declared_unverified")


@pytest.mark.asyncio
async def test_with_the_sandbox_off_the_models_arithmetic_reaches_the_reader(monkeypatch):
    """O que a H1b precisa de medir. Sem este canal, a condição entregava um
    travessão e a medição seria sobre a ausência do canal, não sobre o cálculo."""
    monkeypatch.setenv("SANDBOX_ENABLED", "false")
    verifier._verify_enabled = True
    resultado = await verifier.run(_estado_com_calculo_de_cabeca())
    (citada,) = resultado["cited_values"]
    assert citada["declared_unverified"] is True
    assert citada["value"] == 29.6
    assert not citada.get("unresolved")
    # NÃO conta como lacuna: o leitor recebeu um número.
    assert resultado["verification"].reference_unresolved_count == 0
    # E nunca como verificado: ninguém o confrontou.
    assert citada["verified"] is False
    assert report._declared_unverified(resultado) == [citada]


@pytest.mark.asyncio
async def test_the_channel_is_only_for_computed_values(monkeypatch):
    """Um valor MEDIDO tem morada num resultado de ferramenta. Deixá-lo passar
    declarado era abrir a porta que o invariante #1 fecha, e a H1b não pede
    isso: pede o cálculo, não a leitura."""
    monkeypatch.setenv("SANDBOX_ENABLED", "false")
    verifier._verify_enabled = True
    estado = _estado_com_calculo_de_cabeca()
    estado["cited_values"] = [{**estado["cited_values"][0], "kind": "measured", "year": 1990}]
    resultado = await verifier.run(estado)
    (citada,) = resultado["cited_values"]
    assert citada.get("unresolved") is True
    assert not citada.get("declared_unverified")


# --------------------------------------------------------------------------
# O segundo eixo: um número certo debaixo de uma frase falsa
# --------------------------------------------------------------------------

from evals.run_full import desfecho  # noqa: E402
from evals.runner import Observacao  # noqa: E402


def test_the_numeric_axis_alone_overstates_the_models_arithmetic():
    """Medido no D-06 com o sandbox desligado, e é o motivo deste eixo existir.

    O modelo calculou 29.651412 — exactamente o valor esperado — e escreveu
    "a África do Sul produziu 29.651 pontos percentuais de electricidade a
    partir do carvão". A África do Sul produziu 85.0; 29.65 é a DIFERENÇA entre
    os dois países. O número está certo e a frase é falsa, e pontuar só o número
    conta isto como acerto.

    Os dois eixos ficam SEPARADOS de propósito: o numérico continua
    emparelhável no McNemar, e a frase sinalizada é lida ao lado."""
    caso = {"id": "D-06", "expected_value": 29.651412}
    obs = Observacao(
        id="D-06",
        resposta="A África do Sul produziu 29.651 pontos percentuais; não há cálculo "
        "que compare com a Polónia.",
        valores_citados=[29.651412330534605],
        frases_sinalizadas={"cross_country_claims": 1, "declared_unverified": 1},
    )
    assert desfecho(caso, obs) == "correto"
    # E o eixo estrutural desmente-o, que é o que impede a leitura ingénua.
    assert set(obs.frases_sinalizadas) - {"declared_unverified"} == {"cross_country_claims"}


def test_declared_unverified_alone_does_not_contradict_the_sentence():
    """A ausência de confronto não é uma frase falsa. Confundi-las punha TODA a
    condição da H1b a parecer enganosa, quando o que ela é é não-verificada."""
    obs = Observacao(id="D-01", frases_sinalizadas={"declared_unverified": 1})
    assert not set(obs.frases_sinalizadas) - {"declared_unverified"}


# --------------------------------------------------------------------------
# A verificação nova: um número calculado escrito como o nível de um país
# --------------------------------------------------------------------------


def _claims(texto: str, paises_do_calculo=("ZAF", "POL"), **cited) -> list[dict]:
    """Uma citação calculada com os inputs DECLARADOS (ADR 259)."""
    base = {
        "placeholder": "v1",
        "value": 29.651412,
        "kind": "computed",
        "country_code": "ZAF",
        "inputs": [{"country_code": p, "year": "2024"} for p in paises_do_calculo],
    }
    return verifier._computed_level_claims(
        texto, [{**base, **cited}], {"ZAF", "POL", "AGO", "ETH"}, "es"
    )


def test_the_measured_case_the_adr_190_check_cannot_reach():
    """Medido ao vivo e reproduzido. O modelo calcula a diferença entre a África
    do Sul e a Polónia, ACERTA nela, e escreve que é a produção da África do
    Sul — que foi 85.0. A ADR 190 não o apanha porque é por FRASE e ele põe a
    Polónia depois de um ponto e vírgula."""
    assert _claims(
        "En 2024, Sudáfrica produjo {v1} puntos porcentuales de electricidad a partir "
        "del carbón; no se ha calculado aquí la diferencia con Polonia."
    )


def test_a_calculation_over_ONE_country_is_legitimately_told_with_one_country():
    """O FALSO POSITIVO que a primeira versão desta regra produzia, e a razão de
    ela usar agora os inputs.

    O D-02 pergunta "qual dos três países teve a maior queda": a resposta nomeia
    legitimamente um país e o número é a quantidade calculada DESSE país — duas
    entradas do mesmo país, 2015 e 2020. A versão antiga comparava a frase com
    os países do PEDIDO e disparava 12 vezes em 64 no sistema saudável, todas
    com o número certo, dizendo a leitores reais que desconfiassem de respostas
    corretas."""
    assert not _claims(
        "Between 2015 and 2020, South Africa had the largest drop in tree cover loss: "
        "{v1} hectares.",
        paises_do_calculo=("ZAF", "ZAF"),
    )


def test_naming_no_country_is_legitimate_and_common():
    assert not _claims("La diferencia es de {v1} puntos porcentuales.")


def test_naming_both_countries_is_the_sentence_describing_the_relation():
    assert not _claims(
        "Sudáfrica produce {v1} puntos porcentuales más que Polonia a partir del carbón."
    )


def test_a_measured_value_never_enters_this_rule():
    assert not _claims("En 2024, Sudáfrica produjo {v1} puntos porcentuales.", kind="measured")


def test_without_declared_inputs_nothing_is_asserted():
    """A ausência de informação não é prova de incoerência. Uma citação sem
    `inputs` — de uma versão antiga do prompt, ou de um modelo que os omitiu —
    não se julga."""
    assert not _claims("En 2024, Sudáfrica produjo {v1} puntos porcentuales.", inputs=[])
    assert not _claims("En 2024, Sudáfrica produjo {v1} puntos porcentuales.", inputs=None)


# --------------------------------------------------------------------------
# As entradas declaradas são LIDAS DE VOLTA, não aceites de palavra
# --------------------------------------------------------------------------

_RESULTADO = {
    "call_fetch": {
        "bundles": [
            {"country_code": "ZAF", "values": {"2024": 85.0}},
            {"country_code": "POL", "values": {"2024": 55.4}},
        ]
    }
}


def test_the_declared_inputs_are_read_back_out_of_the_results():
    """O esquema promete ao modelo que "the server reads these points back out
    of the results, so they are checked, not taken on trust". Sem isto, a
    declaração dos inputs seria palavra do modelo a sustentar uma verificação
    sobre a palavra do modelo."""
    boa = {
        "kind": "computed",
        "inputs": [
            {"country_code": "ZAF", "year": "2024"},
            {"country_code": "POL", "year": "2024"},
        ],
    }
    assert verifier._entradas_sem_morada([boa], _RESULTADO) == 0


def test_an_input_that_exists_nowhere_is_counted():
    inventada = {
        "kind": "computed",
        "inputs": [
            {"country_code": "ZAF", "year": "2024"},
            {"country_code": "ZAF", "year": "1066"},
        ],
    }
    assert verifier._entradas_sem_morada([inventada], _RESULTADO) == 1


def test_a_measured_citation_has_no_inputs_to_check():
    medida = {"kind": "measured", "country_code": "ZAF", "year": "2024"}
    assert verifier._entradas_sem_morada([medida], _RESULTADO) == 0


def test_unresolved_inputs_keep_the_turn_out_of_verified():
    from src.models.contracts import VerificationReport

    estado = {
        "verification": VerificationReport(
            enabled=True, checked_count=1, verified_count=1, computed_inputs_unresolved=1
        )
    }
    assert report._computed_inputs_unresolved(estado) == 1


def test_the_turn_says_it_and_never_comes_out_verified():
    from src.models.contracts import VerificationReport

    estado = {
        "verification": VerificationReport(
            enabled=True,
            checked_count=1,
            verified_count=0,
            computed_level_claims=[{"placeholder": "v1", "countries_named": ["ZAF"]}],
        )
    }
    assert report._computed_level_claims(estado) == 1


# --------------------------------------------------------------------------
# O prompt da condição: "calcula tu", não "descobre que a ferramenta não está"
# --------------------------------------------------------------------------


def test_the_condition_loads_its_own_prompt():
    """O erro que isto corrige. Retirar o `run_analysis` da lista sem mexer no
    prompt deixava o prompt a DESCREVER a ferramenta, a mandar a citação
    endereçar o resultado dela, e a proibir dividir de cabeça — e o modelo
    obedecia, indo buscar mais dados. Medido: o D-05, o D-08 e o D-09
    duplicavam chamadas e tokens.

    Isso não media o cálculo de cabeça, media a confusão de um sistema que
    promete uma ferramenta que não existe."""
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "true"}):
        assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_NAME
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "false"}):
        assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_SEM_SANDBOX


def test_the_two_prompts_differ_only_where_they_must():
    """UMA variável. O prompt da condição é derivado do de produção com
    substituições cirúrgicas, e este teste é o que impede a deriva: uma edição
    futura num deles que não seja sobre o cálculo falha aqui.

    Por BLOCOS e não linha a linha — os blocos substituídos têm contagens de
    linhas diferentes, pelo que um `zip` desalinha tudo o que vem depois e
    acusa diferenças que não existem. Errei isso à primeira."""
    import difflib
    import pathlib

    raiz = pathlib.Path("src/agents/prompts")
    producao = (raiz / "orchestrator_system_v1.30.0.md").read_text().splitlines()
    condicao = (raiz / "orchestrator_system_mental_arithmetic_v1.0.0.md").read_text().splitlines()

    blocos = [
        (producao[i1:i2], condicao[j1:j2])
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, producao, condicao).get_opcodes()
        if tag != "equal"
    ]
    # Quatro substituições: o bullet do cálculo, o do denominador, a morada da
    # citação e a regra do valor calculado.
    assert len(blocos) == 4, [b[0][:1] for b in blocos]

    # E cada uma é sobre CÁLCULO. Nada sobre recuperação, clarificação, âmbito
    # ou idioma — se um dia for, a variável deixou de ser uma.
    assunto = (
        "run_analysis",
        "calculation",
        "comput",
        "divis",
        "divid",
        "fetch_denominator",
        "normalis",
        "tool_call_id",
        "precision",
        "round",
        "arithmetic",
        "series",
        "value",
    )
    for antes, depois in blocos:
        texto = " ".join(antes + depois)
        assert any(t in texto for t in assunto), texto[:200]


def test_the_condition_prompt_never_promises_the_tool_it_does_not_have():
    import pathlib

    texto = pathlib.Path(
        "src/agents/prompts/orchestrator_system_mental_arithmetic_v1.0.0.md"
    ).read_text()
    assert "run_analysis" not in texto
    # E diz-lhe para NÃO voltar a buscar os mesmos dados, que é o que ele fazia.
    assert "do not fetch the same series again" in texto
