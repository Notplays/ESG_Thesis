"""A resposta de uma pergunta "qual deles" passa a AFIRMAR o vencedor.

O defeito, medido ao vivo no D-08: a pergunta diz "say which improved more" e a
resposta entregue foi "Normalized to 2000 = 100, Ethiopia's under-5 mortality
in 2022 is 48.608 ... and Viet Nam's is 60.726." Os dois números certos, a
conclusão em lado nenhum — e o avaliador deu-a por boa, porque o
`answer_selects` elege a Etiópia na estrutura e a palavra "Ethiopia" aparece no
texto. Ele só vê que o nome APARECE, não que algo foi afirmado sobre ele.

Por que o servidor escreve a linha em vez de recusar a resposta: nenhuma regra
sobre o texto distingue um veredicto de uma enumeração. "Ethiopia improved
more." nomeia só o vencedor; "Ethiopia improved more than Viet Nam." é
igualmente correcta e nomeia os dois. O custo de errar escrevendo é uma
redundância; o de errar recusando seria rejeitar uma resposta certa.
"""

import pytest

from src.agents import report
from src.i18n import catalog
from src.tools import operations


def _estado(**overrides) -> dict:
    estado = {"locale": "en", "selection_verdict": None}
    estado.update(overrides)
    return estado


# --- a linha ---------------------------------------------------------------


def test_sem_veredicto_nao_ha_linha():
    """A metade mais importante: uma pergunta que não pede uma escolha não
    ganha linha nenhuma. O D-11 quer os dois números e elege ninguém."""
    assert report._verdict_note(_estado()) is None


def test_o_vencedor_e_afirmado_pelo_nome_na_lingua_da_resposta():
    """O rótulo é um código ISO3; a resposta tem de dizer o NOME, e na língua
    em que é escrita — a mesma regra dos menus de clarificação."""
    estado = _estado(locale="pt", selection_verdict={"vencedor": "ETH"})
    linha = report._verdict_note(estado)
    assert "Etiópia" in linha
    assert "ETH" not in linha


def test_em_ingles_diz_ethiopia():
    estado = _estado(selection_verdict={"vencedor": "ETH"})
    assert report._verdict_note(estado).strip() == "Answer: Ethiopia."


def test_um_rotulo_que_nao_e_pais_sai_como_esta():
    """Uma pergunta "em que ano" elege um ANO, não um país, e o resolvedor de
    nomes não tem o que lhe fazer."""
    estado = _estado(selection_verdict={"vencedor": "2016"})
    assert "2016" in report._verdict_note(estado)


def test_a_linha_entra_na_resposta_entregue():
    """Sem isto o veredicto existia no estado e não chegava a ninguém."""
    assert report._verdict_note(_estado(selection_verdict={"vencedor": "ZAF"}))


# --- o catálogo ------------------------------------------------------------


def test_a_chave_existe_em_todas_as_linguas_suportadas():
    """O `test_report` já exige isto de todas as chaves; aqui fica dito porquê
    esta é uma PALAVRA e não uma frase — 47 traduções de "Resposta" são
    defensáveis, de uma frase comparativa não seriam."""
    faltam = catalog.SUPPORTED_LOCALES - set(catalog._REPORT_MESSAGES["note_verdict"])
    assert not faltam, sorted(faltam)


def test_uma_lingua_nao_suportada_cai_no_ingles():
    assert catalog.get("note_verdict", "xx", winner="Ethiopia") == catalog.get(
        "note_verdict", "en", winner="Ethiopia"
    )


# --- e o sinal, que NÃO é do modelo ----------------------------------------


def test_o_sinal_vem_da_operacao_e_nao_da_pergunta():
    """A razão por que o veredicto pode ser afirmado pelo servidor: "qual teve
    a maior queda" é o MÁXIMO com `difference` e o MÍNIMO com
    `percent_change`. Medido no D-02, e é por isso que nenhuma constante serve
    e o modelo não pode decidir o sinal (ADR 267)."""
    assert operations.OPERACOES["difference"].maior_significa == "diminuicao"
    assert operations.OPERACOES["percent_change"].maior_significa == "aumento"
    assert operations._EXTREMO[("largest_decrease", "diminuicao")] == "max"
    assert operations._EXTREMO[("largest_decrease", "aumento")] == "min"


def test_o_caso_do_d08_resolve_para_o_minimo():
    """`index_to_base`: um índice MAIOR significa que a mortalidade subiu, logo
    "melhorou mais" é o mínimo. Etiópia 48.608 contra Viet Nam 60.726."""
    assert operations.OPERACOES["index_to_base"].maior_significa == "aumento"
    assert operations._EXTREMO[("largest_decrease", "aumento")] == "min"


@pytest.mark.parametrize("criterio", sorted(operations.CRITERIOS))
def test_todo_o_criterio_resolve_para_um_extremo(criterio):
    """Um critério sem extremo definido devolveria um KeyError no meio do
    turno. `highest`/`lowest` não dependem do sinal da operação; os outros
    dois dependem, e têm de ter entrada para os dois sentidos."""
    if criterio in ("highest", "lowest"):
        return
    for sentido in ("aumento", "diminuicao"):
        assert operations._EXTREMO[(criterio, sentido)] in ("max", "min")


# --- o lado do servidor: só se os dois concordarem -------------------------


from src.agents import orchestrator  # noqa: E402
from tests.unit.test_selection_retry import _state  # noqa: E402


def test_a_escolha_certa_produz_veredicto():
    """`difference` sobre o caso do D-02: o vencedor de "maior queda" é o
    MÁXIMO (+7910 da África do Sul contra −86268 e −7705)."""
    veredicto = orchestrator._veredicto_do_servidor(_state("v3"))
    assert veredicto is not None
    assert veredicto["vencedor"] == "ZAF"
    assert veredicto["criterio"] == "largest_decrease"
    assert veredicto["operacao"] == "difference"


def test_a_escolha_errada_nao_produz_veredicto_nenhum():
    """A condição que torna isto mais seguro do que hoje. Se o modelo elegeu
    outro, o servidor NÃO afirma o seu — recusa a resposta (`_selecao_errada`).
    Sem isto, um critério mal declarado tornava uma resposta errada mais
    confiante: era o único sítio onde escrever o veredicto piorava as coisas."""
    assert orchestrator._veredicto_do_servidor(_state("v1")) is None
    # E a recusa que trata esse caso continua a disparar.
    assert orchestrator._selecao_errada(_state("v1")) is not None


def test_sem_criterio_nao_ha_veredicto():
    """O servidor não inventa a intenção: sem o critério não sabe o que conta
    como ganhar, e a resposta nem é entregue (`_criterio_em_falta`)."""
    assert orchestrator._veredicto_do_servidor(_state("v3", selection_criterion=None)) is None


def test_uma_resposta_que_nao_elege_ninguem_nao_ganha_veredicto():
    """O D-11 pede a variação de DOIS países e quer os dois números. As suas
    chamadas são indistinguíveis das de um superlativo; a eleição é o que os
    separa."""
    assert orchestrator._veredicto_do_servidor(_state(None)) is None


def test_um_empate_nao_e_afirmado():
    """Afirmar um vencedor onde há dois era pior do que não afirmar nenhum.

    O empate constrói-se no FETCH e não nos valores declarados: o servidor
    recalcula a partir dos `inputs` da citação (ADR 259), pelo que mexer no
    `value` que o modelo escreveu não muda a comparação — e um teste que o
    fizesse passava pelo caminho da discordância, não pelo do empate."""
    empatados = _state("v2")
    fetch = empatados["tool_call_results"]["c1"]
    # ETH e ZAF com a MESMA queda, e a MAIOR: são os dois vencedores. O AGO
    # cai menos. (`difference` lê 2015 menos 2020, logo queda maior = número
    # maior, e `maior_significa="diminuicao"` resolve "largest_decrease" para
    # o máximo.)
    empatados["tool_call_results"] = {
        "c1": {
            **fetch,
            "bundles": [
                {**b, "values": {"2015": 1000.0, "2020": 400.0}}
                if b["country_code"] in ("ETH", "ZAF")
                else {**b, "values": {"2015": 1000.0, "2020": 900.0}}
                for b in fetch["bundles"]
            ],
        }
    }
    assert orchestrator._veredicto_do_servidor(empatados) is None
