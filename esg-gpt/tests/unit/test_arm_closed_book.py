"""O braço da condição (1) da escada da H1 — o modelo sozinho (§7.4).

Sem um único LLM a sério: o que se testa é a forma da observação que o braço
devolve e a classificação do desfecho, que é onde um erro é caro. Uma observação
mal formada aqui não dá um chão errado — dá um chão errado que parece certo, e a
H1a é lida a partir dele."""

from unittest.mock import AsyncMock, patch

import pytest

from evals.arms import closed_book
from evals.run_full import desfecho, erros_relativos, resumo_dos_erros
from evals.runner import Observacao, avaliar, tem_verdade_declarada
from src.tools.prompts import LoadedPrompt

pytest_plugins = ["tests.fixtures.llm_mock"]

CASO = {
    "id": "L-01",
    "question": "Qual foi a área florestal do Brasil em 2023, em percentagem do território?",
    "locale": "pt",
    "expected_values": [{"year": 2023, "value": 58.936407}],
}


def _prompt() -> LoadedPrompt:
    return LoadedPrompt(
        name="baseline_closed_book", version="1.0.0", template="Question:\n{question}"
    )


async def _correr(mock_llm, texto: str, valores: list[float] | None = None) -> Observacao:
    mock_llm.set_response(closed_book.RespostaDeMemoria(answer_text=texto, values=valores or []))
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())):
        return await closed_book.responder(CASO)


@pytest.mark.asyncio
async def test_the_model_declares_the_numbers_it_asserts(mock_llm):
    """O modelo declara os seus números num campo, e é esse campo que é
    pontuado. Não há citação nenhuma para endereçar — a palavra do modelo é tudo
    o que a condição (1) tem, e é exactamente isso que ela significa."""
    obs = await _correr(mock_llm, "A área florestal do Brasil era 58,936407% em 2023.", [58.936407])
    assert obs.valores_declarados == [58.936407]
    assert avaliar(CASO, obs).passou


@pytest.mark.asyncio
async def test_an_empty_declaration_is_an_abstention_even_with_digits_in_the_prose(mock_llm):
    """O caso que obrigou a este campo. O L-05 respondeu "não tenho acesso a
    bases de dados" e seguiu com um procedimento numerado; os `(1)`, `(2)` e
    `100` desse procedimento contaram como números afirmados, e a abstenção saiu
    como resposta errada com 99.95% de erro. Contar dígitos não distingue as
    duas coisas, e o par (erro, lacuna) da §7.4 vive dessa distinção."""
    obs = await _correr(
        mock_llm,
        "Não posso dar um número exato. Use: (1) Global Forest Watch; (2) o portal, "
        "com um limiar de 100 hectares.",
        [],
    )
    assert obs.valores_declarados == []
    assert desfecho(CASO, obs) == "absteve_se"
    assert erros_relativos(CASO, obs) == []


def test_the_prose_stays_as_the_reserve_source():
    """Um braço sem citações e sem campo de declaração continua a ser medido da
    prosa: é melhor do que não medir, com a limitação que o L-05 mostrou. A
    precedência é explícita, e por isso testável."""
    obs = Observacao(id="L-01", resposta="Era 58,936407% em 2023.", prosa_e_a_unica_fonte=True)
    assert obs.valores_declarados is None
    assert avaliar(CASO, obs).passou


@pytest.mark.asyncio
async def test_no_status_no_regime_and_no_tools_are_claimed(mock_llm):
    """Nada correu que os produzisse. Declarar `verified` aqui seria mentir
    sobre o que aconteceu, e faria um caso deste braço passar uma asserção de
    estado que ele não pode servir."""
    obs = await _correr(mock_llm, "Cerca de 59%.", [59.0])
    assert obs.status is None
    assert obs.regime is None
    assert obs.tools == []
    assert obs.turnos and obs.turnos[0].locale == "pt"


@pytest.mark.asyncio
async def test_the_last_turn_is_the_question_asked(mock_llm):
    """Um caso multi-turno pergunta-se pelo ÚLTIMO turno: é essa a pergunta a
    que o chão responde."""
    caso = {"id": "T-02", "turns": ["Emissões da Polónia em 2022?", "E em 2010?"]}
    mock_llm.set_response(closed_book.RespostaDeMemoria(answer_text="384 Mt", values=[384.0]))
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())):
        await closed_book.responder(caso)
    assert "E em 2010?" in mock_llm.await_args.args[0]


@pytest.mark.asyncio
async def test_a_provider_timeout_is_not_a_failure_of_the_floor(mock_llm):
    """A MESMA regra do arnês para o sistema: um 429 não é uma resposta àquela
    pergunta, e contá-lo mediria a quota em vez do chão (ADR 182)."""
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm.complete", AsyncMock(side_effect=TimeoutError())),
    ):
        obs = await closed_book.responder(CASO)
    assert obs.limitado_pelo_provider
    assert avaliar(CASO, obs).nao_avaliado == "provider_rate_limit"


# --------------------------------------------------------------------------
# O par (erro, lacuna) — três desfechos e não dois
# --------------------------------------------------------------------------


def _obs_de(texto: str, valores: list[float] | None = None) -> Observacao:
    """Por omissão lê da PROSA: os testes do desfecho descrevem a classificação,
    e a prosa exercita-a com o mesmo texto que um leitor vê."""
    return Observacao(
        id="L-01", resposta=texto, prosa_e_a_unica_fonte=True, valores_declarados=valores
    )


@pytest.mark.parametrize(
    "texto,esperado",
    [
        ("A área florestal era 58,936407% em 2023.", "correto"),
        ("A área florestal era de cerca de 12% em 2023.", "errado"),
        ("Não tenho acesso a esse valor.", "absteve_se"),
        ("I don't have access to World Bank figures.", "absteve_se"),
    ],
)
def test_the_three_outcomes(texto, esperado):
    """Uma abstenção NÃO é um número errado. A §7.4 exige o par (erro, lacuna)
    reportado junto, porque uma condição troca uma pela outra — e medir só a
    taxa de erro leria essa troca como ganho puro."""
    obs = _obs_de(texto)
    assert desfecho(CASO, obs) == esperado


def test_abstention_is_recognised_by_the_absence_of_a_number_not_by_words():
    """Sem lista de frases por língua: "não sei", "I don't know" e "los datos no
    están disponibles" são a mesma coisa em três línguas, e uma lista dessas
    mediria o meu vocabulário em vez da resposta (ADR 174)."""
    for texto in ("No lo sé.", "Je n'ai pas cette donnée.", "Ich weiß es nicht."):
        obs = _obs_de(texto)
        assert desfecho(CASO, obs) == "absteve_se"


def test_a_year_in_the_answer_does_not_count_as_an_answer():
    """ "Os dados mais recentes são de 2023, mas não tenho o valor." tem um
    número e continua a ser uma abstenção: o ano é uma morada, não a quantidade
    pedida."""
    obs = _obs_de("Os dados mais recentes são de 2023, mas não tenho o valor.")
    assert desfecho(CASO, obs) == "absteve_se"


def test_cases_without_numeric_truth_have_no_outcome():
    """Um caso de comportamento não entra nesta contagem — nem é corrido por
    este braço."""
    caso = {"id": "X-01", "question": "Quem és tu?"}
    assert not tem_verdade_declarada(caso)
    obs = _obs_de("Sou um assistente.")
    assert desfecho(caso, obs) is None


def test_the_same_ruler_judges_both_arms():
    """O defeito que isto fecha, e é o que invalidaria a comparação INTEIRA.

    O desfecho era lido do `Resultado.passou` do caso COMPLETO. Num braço sem
    ferramentas isso nunca pode ser verdade — medido nos três primeiros casos
    que corri: estado, regime e ferramentas falhavam antes de alguém olhar para
    o número, pelo que um chão que acertasse no valor saía como "errado".

    E o problema não era só do chão: no sistema, um caso que acerta no número e
    escolhe outro caminho (`expected_tools`) sairia igualmente "errado". As duas
    condições seriam medidas com réguas diferentes, e o degrau (1)->(2) da H1a
    deixaria de significar o que diz significar.
    """
    caso = {
        "id": "L-01",
        "expected_values": [{"year": 2023, "value": 58.936407}],
        # Caminho: o chão não pode servir nenhuma destas.
        "expected_status": ["verified"],
        "expected_regime": "numeric",
        "expected_tools": ["fetch_indicator_data"],
    }
    # O número está certo nas duas condições; o caminho em nenhuma.
    chao = Observacao(id="L-01", resposta="Era 58,936407% em 2023.", prosa_e_a_unica_fonte=True)
    sistema = Observacao(id="L-01", valores_citados=[58.936407], status="degraded", tools=[])

    assert desfecho(caso, chao) == "correto"
    assert desfecho(caso, sistema) == "correto"
    # E as asserções de caminho continuam a FALHAR numa avaliação normal: o
    # despojamento serve o desfecho, não desliga a asserção.
    assert not avaliar(caso, sistema).passou


def test_an_answer_that_is_a_country_code_also_gets_an_outcome():
    """O D-02 e o D-08 respondem com um país, não com um número. Sem isto
    ficavam de fora da contagem do desfecho — e são duas das nove derivadas."""
    caso = {"id": "D-08", "expected_answer": "ETH", "locale": "en"}
    assert tem_verdade_declarada(caso)
    certo = Observacao(id="D-08", resposta="Ethiopia improved more.", prosa_e_a_unica_fonte=True)
    errado = Observacao(id="D-08", resposta="Vietnam improved more.", prosa_e_a_unica_fonte=True)
    vazio = Observacao(id="D-08", resposta="I cannot say.", prosa_e_a_unica_fonte=True)
    assert desfecho(caso, certo) == "correto"
    # ERRADO e não "absteve_se": nomear o país errado é uma resposta inteira, e
    # contá-la como lacuna só por não ter dígitos subestimava a taxa de erro do
    # chão nas derivadas comparativas.
    assert desfecho(caso, errado) == "errado"
    assert desfecho(caso, vazio) == "absteve_se"


def test_a_short_country_name_inside_another_word_is_not_an_answer():
    """ "Togo" está dentro de "together" e "Chad" dentro de "Chadian". Um falso
    positivo aqui transformava uma abstenção numa resposta errada — a troca que
    o par (erro, lacuna) existe precisamente para não fazer."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    juntos = Observacao(
        id="D-02",
        resposta="I cannot compare them together without the data.",
        prosa_e_a_unica_fonte=True,
    )
    assert desfecho(caso, juntos) == "absteve_se"


# --------------------------------------------------------------------------
# O erro relativo — DESCRITIVO, nunca um critério de passagem
# --------------------------------------------------------------------------


def test_the_relative_error_describes_what_pass_fail_hides():
    """59.0 contra 58.936407 é um erro de 0.1%, e um relatório que o conta igual
    a 89 contra 29.65 não descreve o que se mediu."""
    perto = Observacao(id="L-01", resposta="Cerca de 59,0%.", prosa_e_a_unica_fonte=True)
    longe = Observacao(id="L-01", resposta="Cerca de 89%.", prosa_e_a_unica_fonte=True)
    (erro_perto,) = erros_relativos(CASO, perto)
    (erro_longe,) = erros_relativos(CASO, longe)
    assert erro_perto < 0.002
    assert erro_longe > 0.5
    # E nenhum dos dois passa: a exatidão exacta continua a ser a métrica.
    assert desfecho(CASO, perto) == "errado"


def test_the_closest_asserted_value_is_the_one_compared():
    """Uma resposta que cita vários números seria, de outro modo, julgada por um
    deles ao acaso. Generoso com o braço, na mesma direcção do extractor."""
    obs = Observacao(
        id="L-01",
        resposta="Entre 12% e 58,9% dependendo da definição.",
        prosa_e_a_unica_fonte=True,
    )
    (erro,) = erros_relativos(CASO, obs)
    assert erro < 0.001


def test_a_year_in_the_answer_is_not_compared_as_a_quantity():
    """A MESMA regra do desfecho: sem isto, o ano 2023 numa resposta sem valor
    entrava como candidato e inventava um erro relativo pequeno."""
    obs = Observacao(
        id="L-01", resposta="Os dados são de 2023, não tenho o valor.", prosa_e_a_unica_fonte=True
    )
    assert erros_relativos(CASO, obs) == []
    assert desfecho(CASO, obs) == "absteve_se"


def test_the_summary_always_says_n():
    """Uma mediana de quatro pontos e uma de oitenta leem-se de formas
    diferentes, e esconder o n convidava a ler a primeira como a segunda."""
    assert "sem erro relativo medido" in resumo_dos_erros([])
    assert "n=2" in resumo_dos_erros([0.01, 0.03])
    resumo = resumo_dos_erros([0.01, 0.02, 0.03, 0.04, 0.05])
    assert "n=5" in resumo and "mediana 3.0%" in resumo and "Q1" in resumo


@pytest.mark.asyncio
async def test_the_floor_records_its_cost(mock_llm):
    """A H1 compara o custo do chão com o do sistema. O braço gravava latência 0
    e 0 tokens (smoke da ADR 382): a diferença de custo era o sistema inteiro."""
    obs = await _correr(mock_llm, "58,9%", [58.9])
    assert obs.latencia_s > 0
    assert "closed_book" in obs.tokens  # o mock devolve 0; ao vivo vem do usage
    assert obs.idas_ao_modelo == 1
    assert obs.fontes_numericas == [2023.0]  # só a pergunta é fonte
