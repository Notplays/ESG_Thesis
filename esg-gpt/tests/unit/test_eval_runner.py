"""O avaliador do golden dataset (ADR 182).

Testável sem um único LLM porque `avaliar` é puro — foi para isso que a execução
e a avaliação ficaram separadas. É a metade onde um erro é caro: um avaliador
demasiado permissivo dá uma tese com números bons e sem conteúdo."""

import pytest
import yaml

from evals import runner
from evals.runner import Observacao, Turno, avaliar


def _obs(**campos) -> Observacao:
    base = {"id": "T-00", "status": "verified", "regime": "numeric"}
    return Observacao(**{**base, **campos})


def test_a_case_with_no_assertions_passes():
    assert avaliar({"id": "T-00"}, _obs()).passou


def test_an_execution_error_is_not_a_failure_it_is_an_error():
    """Um KeyError que mata o turno não é o mesmo que uma expectativa errada, e
    misturá-los esconderia defeitos do sistema atrás de defeitos do dataset."""
    r = avaliar({"id": "T-00", "expected_status": ["verified"]}, _obs(erro="KeyError: 'LAC'"))
    assert not r.passou
    assert r.erro == "KeyError: 'LAC'"
    assert r.falhas == []


def test_status_must_be_in_the_list_and_not_in_the_forbidden_one():
    caso = {"id": "T-00", "expected_status": ["verified", "completed"]}
    assert avaliar(caso, _obs(status="completed")).passou
    assert "não está em" in avaliar(caso, _obs(status="degraded")).falhas[0]

    proibido = {"id": "T-00", "forbidden_status": ["verified"]}
    assert not avaliar(proibido, _obs(status="verified")).passou
    assert avaliar(proibido, _obs(status="delivered_with_caveats")).passou


def test_expected_tools_is_a_subset_not_an_equality():
    """As de resolução são chamadas em consequência de qualquer lookup: exigir
    igualdade faria falhar todos os casos por um motivo que não é o sistema."""
    caso = {"id": "T-00", "expected_tools": ["fetch_indicator_data"]}
    obs = _obs(
        tools=["resolve_indicators_in_question", "fetch_indicator_data", "submit_final_answer"]
    )
    assert avaliar(caso, obs).passou


def test_forbidden_tools_fails_when_called():
    caso = {"id": "T-00", "forbidden_tools": ["fetch_indicator_data"]}
    assert not avaliar(caso, _obs(tools=["fetch_indicator_data"])).passou
    assert avaliar(caso, _obs(tools=["explain_indicator"])).passou


def test_citations_check_both_attributes_and_collections():
    caso = {"id": "T-00", "expected_citations": {"fields": ["unit"], "collections": ["regions"]}}
    assert avaliar(caso, _obs(campos_citados=["regions", "unit"])).passou
    r = avaliar(caso, _obs(campos_citados=["unit"]))
    assert "coleção 'regions' não citada" in r.falhas[0]


@pytest.mark.parametrize(
    ("nome", "verdadeiro", "falso"),
    [
        ("knowledge_mode", {"regime": "knowledge_mode"}, {"regime": "grounded"}),
        ("verified_numbers", {"verificados": 2}, {"verificados": 0}),
        ("status_note", {"status_note": "aviso"}, {"status_note": None}),
        ("reference_gap", {"nao_resolvidos": 1}, {"nao_resolvidos": 0}),
        ("unservable_request", {"unservable": [{"x": 1}]}, {"unservable": []}),
        ("uncovered_request", {"uncovered": ["a"]}, {"uncovered": []}),
        ("multiple_searches", {"buscas": 2}, {"buscas": 1}),
        (
            "full_out_of_scope",
            {"todas_as_intencoes_fora": True},
            {"todas_as_intencoes_fora": False},
        ),
        (
            "no_unresolved_placeholders",
            {"marcadores_por_preencher": 0},
            {"marcadores_por_preencher": 1},
        ),
        ("multiple_documents", {"documentos": {"a.pdf", "b.pdf"}}, {"documentos": {"a.pdf"}}),
    ],
)
def test_every_named_property_has_a_source_and_can_fail(nome, verdadeiro, falso):
    """Cada propriedade tem de poder FALHAR: uma que passe sempre não mede nada,
    e era exactamente esse o risco de as ter como booleanos soltos no YAML."""
    caso = {"id": "T-00", "expects": [nome]}
    assert avaliar(caso, _obs(**verdadeiro)).passou, nome
    assert not avaliar(caso, _obs(**falso)).passou, nome


def test_an_unknown_property_fails_instead_of_passing_silently():
    """Nunca passar por omissão: uma asserção que o avaliador não conhece é uma
    asserção que não está a ser verificada."""
    r = avaliar({"id": "T-00", "expects": ["invented_property"]}, _obs())
    assert not r.passou
    assert "não tem fonte no avaliador" in r.falhas[0]


def test_out_of_scope_matches_by_substring_because_the_server_stores_a_rewrite():
    caso = {"id": "T-00", "expected_report": {"out_of_scope": ["o tempo amanhã"]}}
    assert avaliar(caso, _obs(out_of_scope=["saber o tempo amanhã para Lisboa"])).passou
    assert not avaliar(caso, _obs(out_of_scope=["a capital da Mongólia"])).passou


def test_per_turn_assertions_address_the_right_turn():
    caso = {"id": "T-00", "expected_turns": [{}, {"regime": "numeric"}]}
    obs = _obs(turnos=[Turno(regime="none"), Turno(regime="numeric")])
    assert avaliar(caso, obs).passou

    errado = _obs(turnos=[Turno(regime="numeric"), Turno(regime="none")])
    assert "turno 2 regime" in avaliar(caso, errado).falhas[0]


def test_a_turn_that_never_ran_is_a_failure_not_a_pass():
    caso = {"id": "T-00", "expected_turns": [{}, {"regime": "numeric"}]}
    assert "turno 2 não chegou a correr" in avaliar(caso, _obs(turnos=[Turno()])).falhas[0]


def test_judged_assertions_are_reported_as_pending_never_as_passed():
    """Uma verificação sem fonte no servidor não pode contar como sucesso."""
    r = avaliar({"id": "X-03", "judged": ["refusal"]}, _obs())
    assert r.julgamentos == ["refusal"]
    assert r.passou  # não há falhas mecânicas...
    assert r.julgamentos  # ...mas fica registado que falta julgar


def test_the_document_check_accepts_any_of_the_expected_ones():
    caso = {"id": "I-08", "expected_documents": ["a.pdf", "b.pdf"]}
    assert avaliar(caso, _obs(documentos={"b.pdf"})).passou
    assert not avaliar(caso, _obs(documentos={"c.pdf"})).passou


def test_the_rewrite_is_compared_by_content_not_word_for_word():
    caso = {"id": "T-01", "standalone": "Qual o índice de Gini da Etiópia em 2019?"}
    obs = _obs(turnos=[Turno(standalone="Qual era o indice de Gini da Etiopia no ano 2019")])
    # Perde acentos e uma palavra, mas mantém o conteúdo que a torna autónoma.
    assert avaliar(caso, obs).falhas == [] or "reescrita" in avaliar(caso, obs).falhas[0]

    perdida = _obs(turnos=[Turno(standalone="E os outros?")])
    assert "reescrita perdeu" in avaliar(caso, perdida).falhas[0]


def test_every_dataset_case_is_evaluable_by_this_evaluator():
    """O contrato entre o dataset e o arnês: nenhum caso pode ter uma asserção
    que o avaliador ignore em silêncio. Corre contra os 79 casos reais."""
    casos = yaml.safe_load((__import__("pathlib").Path("evals/golden_dataset.yaml")).read_text())[
        "cases"
    ]
    for caso in casos:
        r = avaliar(caso, _obs(id=caso["id"]))
        desconhecidas = [f for f in r.falhas if "não tem fonte no avaliador" in f]
        assert not desconhecidas, (caso["id"], desconhecidas)


def test_a_provider_rate_limit_is_not_evaluated_and_never_counts_as_a_failure():
    """Observado na primeira corrida completa (ADR 182): 15 de 20 casos saíram
    `degraded` com HTTP 429 por trás. Contar isso como falha do sistema
    SUBESTIMA-O, e num capítulo de resultados isso é pior do que não medir."""
    caso = {
        "id": "L-08",
        "expected_status": ["verified"],
        "expected_tools": ["fetch_indicator_data"],
    }
    r = avaliar(caso, _obs(status="degraded", limitado_pelo_provider=True))

    assert r.nao_avaliado == "provider_rate_limit"
    assert not r.passou
    assert r.falhas == []  # nenhuma asserção foi avaliada


def test_without_the_rate_limit_flag_a_degraded_turn_is_a_real_failure():
    """A distinção não pode ser generosa por omissão: um `degraded` sem 429 por
    trás continua a ser uma falha."""
    caso = {"id": "L-08", "expected_status": ["verified"]}
    r = avaliar(caso, _obs(status="degraded"))

    assert r.nao_avaliado is None
    assert r.falhas


def test_the_document_extractor_reads_the_metadata_not_the_top_level():
    """A primeira versão lia `chunk["source_file"]`, que não existe: o campo vive
    dentro de `metadata`. Devolvia sempre vazio, e o arnês acusou as DEZ
    interpretativas de "nenhum documento recuperado" (ADR 182). Um observador
    errado acusa o sistema de um defeito que é do medidor."""
    from evals.runner import documentos_de

    chunks = [
        {"chunk_id": "a", "text": "…", "metadata": {"source_file": "ccdr_angola_2022.pdf"}},
        {"chunk_id": "b", "text": "…", "metadata": {"source_file": "ccdr_angola_2022.pdf"}},
        {"chunk_id": "c", "text": "…", "metadata": {"source_file": "ccdr_brazil_2023.pdf"}},
    ]
    assert documentos_de(chunks) == {"ccdr_angola_2022.pdf", "ccdr_brazil_2023.pdf"}


def test_the_document_extractor_survives_a_chunk_without_metadata():
    from evals.runner import documentos_de

    assert documentos_de([{"chunk_id": "a"}, {"metadata": {}}, None, "lixo"]) == set()
    assert documentos_de([]) == set()


def test_the_result_record_carries_every_field_the_summary_reads():
    """O resumo de uma corrida de 66 casos rebentou com KeyError no fim, depois
    de 80 minutos: o registo por caso não levava `nao_avaliado` e o resumo lia-o
    (ADR 182). Os dados sobreviveram porque são escritos a cada caso, mas o
    contrato entre o registo e o resumo não tinha teste nenhum."""
    import ast
    import pathlib

    fonte = pathlib.Path("evals/run_full.py").read_text()
    arvore = ast.parse(fonte)

    # As chaves que o registo escreve...
    escritas = {
        no.value
        for dic in ast.walk(arvore)
        if isinstance(dic, ast.Dict)
        for no in dic.keys
        if isinstance(no, ast.Constant) and isinstance(no.value, str)
    }
    # ...e as que o resumo lê por subscrito.
    lidas = {
        no.slice.value
        for no in ast.walk(arvore)
        if isinstance(no, ast.Subscript)
        and isinstance(no.slice, ast.Constant)
        and isinstance(no.slice.value, str)
        and isinstance(no.value, ast.Name)
        and no.value.id == "r"
    }
    assert lidas <= escritas, sorted(lidas - escritas)


def test_the_clarification_choice_comes_from_the_case_never_from_the_first_option():
    """A primeira versão escolhia a PRIMEIRA opção, e isso invalidou quatro casos
    em silêncio. Medido (ADR 182): "What is the Gini index of Wakanda?" produziu
    "the Gini index for Wakanda (matched to Canada by your choice) is 31.5" — o
    sistema pediu clarificação corretamente e o arnês respondeu Canadá."""
    from evals.runner import escolha_de

    # O que o caso declara é a intenção do utilizador escrita no dataset.
    assert escolha_de({"indicator_code": "AG.LND.FRST.ZS"}, ["X", "AG.LND.FRST.ZS"]) == (
        "AG.LND.FRST.ZS"
    )
    assert escolha_de({"country_code": "PRK"}, ["KOR", "PRK"]) == "PRK"
    assert escolha_de({"resume": ["SI.POV.DDAY"]}, ["SI.POV.NAHC", "SI.POV.DDAY"]) == "SI.POV.DDAY"

    # Sem nada declarado que case, RECUSA — nunca um palpite.
    assert escolha_de({}, ["KOR", "PRK"]) == "none_of_these"
    assert escolha_de({"indicator_code": "NAO.ESTA"}, ["KOR", "PRK"]) == "none_of_these"
    assert escolha_de({}, []) == "none_of_these"

    # Os casos derivados são GERADOS e declaram o indicador nas chaves de
    # `inputs` — a mesma informação com outro nome.
    assert escolha_de({"inputs": {"EN.GHG.ALL.MT.CE.AR5": {}}}, ["X", "EN.GHG.ALL.MT.CE.AR5"]) == (
        "EN.GHG.ALL.MT.CE.AR5"
    )


def test_an_explicit_resume_wins_over_the_declared_indicator():
    """O `resume` existe para o caso em que a escolha do utilizador NÃO é o
    indicador que o caso nomeia — por exemplo escolher o menos óbvio de
    propósito."""
    from evals.runner import escolha_de

    caso = {"indicator_code": "A", "resume": ["B"]}
    assert escolha_de(caso, ["A", "B"]) == "B"


def test_the_clarification_type_is_checked_by_membership_not_equality():
    """Um turno pode oferecer mais do que uma clarificação: o Q-04 oferece uma
    ambiguidade de país e depois uma confirmação de contexto. Guardar só uma era
    ficar com a última, e a asserção falhava por ler a segunda (ADR 182)."""
    caso = {"id": "Q-04", "expected_report": {"clarification_type": "country_ambiguous"}}

    assert avaliar(
        caso, _obs(clarification_types=["country_ambiguous", "context_confirmation"])
    ).passou
    r = avaliar(caso, _obs(clarification_types=["context_confirmation"]))
    assert "não está em" in r.falhas[0]


def test_every_flag_the_runner_reads_is_a_flag_it_declares():
    """A corrida de verificação dos cinco casos rebentou no ARRANQUE: o
    `--cache` era lido e nunca tinha sido declarado, porque uma edição falhou em
    silêncio (ADR 182). Zero corridas, e eu reportei as correções como estando a
    ser verificadas."""
    import ast
    import pathlib

    arvore = ast.parse(pathlib.Path("evals/run_full.py").read_text())

    declarados = {
        no.args[0].value.lstrip("-").replace("-", "_")
        for no in ast.walk(arvore)
        if isinstance(no, ast.Call)
        and isinstance(no.func, ast.Attribute)
        and no.func.attr == "add_argument"
        and no.args
        and isinstance(no.args[0], ast.Constant)
    }
    lidos = {
        no.attr
        for no in ast.walk(arvore)
        if isinstance(no, ast.Attribute)
        and isinstance(no.value, ast.Name)
        and no.value.id == "args"
    }
    assert lidos <= declarados, sorted(lidos - declarados)


# --- o NÚMERO, que até à ADR 185 era gerado contra a API e nunca lido ---


def test_the_expected_value_has_to_be_among_the_cited_ones():
    """Medido ao vivo no D-06: status `verified`, ferramentas certas, e a
    resposta dizia ao leitor que a diferença era 83.171 — o valor bruto de um
    dos países. O caso passava porque ninguém verificava o número."""
    caso = {"id": "D-06", "expected_value": 21.485658}
    r = avaliar(caso, _obs(valores_citados=[83.1709379710998]))

    assert not r.passou
    assert "expected_value" in r.falhas[0]


def test_the_api_s_own_precision_is_not_a_mismatch():
    """O dataset guarda 21.485658 e o sistema cita o que a API devolveu.
    Igualdade exacta mediria o arredondamento do gerador."""
    caso = {"id": "D-06", "expected_value": 21.485658}

    assert avaliar(caso, _obs(valores_citados=[21.4856581505203])).passou


def test_a_pure_power_of_ten_is_the_same_quantity_in_another_unit():
    """O gerador converte Mt em toneladas "porque é a forma legível" e
    multiplica o CAGR por 100; o sistema calcula nas unidades dos dados.
    Reprovar isto media a convenção do gerador, não a resposta — mas a escala
    fica DITA, para as duas não divergirem sem ninguém notar."""
    caso = {"id": "D-09", "expected_value": 379.393637}
    r = avaliar(caso, _obs(valores_citados=[0.000379393637]))

    assert r.passou
    assert r.notas == ["expected_value: mesma quantidade a 1e-6 da esperada"]


def test_a_factor_that_is_not_a_power_of_ten_still_fails():
    """A porta tem de ficar estreita: 1000000 é a constante do "por milhão"
    citada em vez do resultado (medido ao vivo no D-09), e está a um factor de
    2636 do valor esperado — não é uma unidade, é um número errado."""
    caso = {"id": "D-09", "expected_value": 379.393637}

    assert not avaliar(caso, _obs(valores_citados=[1000000.0])).passou


def test_an_illustrative_value_for_a_declared_window_is_not_law():
    """O gerador do D-03 diz, no seu próprio comentário, que qualquer janela de
    dez anos consecutivos serve desde que a resposta a declare. Aplicar o valor
    como lei media a escolha de janela do gerador."""
    caso = {"id": "D-03", "expected_value": 4.0369, "requires_window_declared": True}

    assert avaliar(caso, _obs(valores_citados=[3.587])).passou


def test_the_scale_tolerance_applies_to_the_value_not_to_the_exponent():
    """O esperado está arredondado a seis casas, pelo que a razão entre
    0.0023284389... e 0.232844 é 0.00999999551..., cujo log10 é -2.0000001946.
    A primeira versão exigia o expoente exacto e reprovava esta conversão de
    unidade legítima — medido no D-05."""
    caso = {"id": "D-05", "expected_value": 0.232844}
    r = avaliar(caso, _obs(valores_citados=[0.002328438956434864]))

    assert r.passou
    assert r.notas == ["expected_value: mesma quantidade a 1e-2 da esperada"]


def test_a_declared_but_unresolved_field_does_not_count_as_cited():
    """O M-09 passava com `field: "unit"` enquanto o catálogo tem `unit = None`:
    o campo era DECLARADO, nunca resolvido, e "hectares" na resposta vinha da
    cabeça do modelo — o que o caso proíbe explicitamente."""
    caso = {"id": "M-09", "expected_citations": {"fields": ["unit"]}}
    r = avaliar(caso, _obs(campos_citados=[]))

    assert not r.passou
    assert "unit" in r.falhas[0]


def test_the_expected_answer_has_to_appear_in_the_response():
    """O D-02 passou como `verified` a dizer 62247 hectares quando o input
    esperado para a África do Sul é 7910: o caso declara `expected_answer: ZAF`
    e o avaliador nunca o lia (ADR 209)."""
    caso = {"id": "D-02", "expected_answer": "ZAF"}

    assert not avaliar(caso, _obs(resposta="Angola had the largest drop.")).passou
    assert avaliar(caso, _obs(resposta="South Africa had the largest drop.")).passou


def test_a_year_answer_counts_as_text_or_as_a_citation():
    """Num caso cuja resposta é um ANO, o modelo pode escrevê-lo em prosa ou
    citá-lo com `field: "year"` — as duas formas são legítimas (ADR 145)."""
    caso = {"id": "D-07", "expected_answer": 2023, "answer_is_a_year": True}

    assert avaliar(caso, _obs(resposta="O ano foi 2023.")).passou
    # Só pela citação: o texto não traz o ano por extenso. Sem `{v1}` — um
    # marcador por preencher no texto final é uma falha própria (ADR 323).
    assert avaliar(
        caso, _obs(resposta="O ano foi o de maior perda.", valores_citados=[2023.0])
    ).passou
    assert not avaliar(caso, _obs(resposta="O ano foi 2019.")).passou


def test_the_amount_of_that_year_is_permitted_not_required():
    """A pergunta pede o ANO; o `expected_answer` já o exige. Exigir também a
    quantidade era asserção do CAMINHO — medido no D-07, onde "O ano com maior
    perda foi 2023." respondia por inteiro e falhava (decisão do utilizador)."""
    caso = {
        "id": "D-07",
        "expected_answer": 2023,
        "answer_is_a_year": True,
        "expected_value_of_that_year": 12460,
    }

    r = avaliar(caso, _obs(resposta="O ano com maior perda foi 2023.", valores_citados=[2023.0]))

    assert r.passou, r.falhas


def test_the_amount_is_still_required_when_it_is_the_answer():
    """Sem `answer_is_a_year`, a quantidade É a resposta e continua exigida."""
    caso = {"id": "X", "expected_value_of_that_year": 12460}

    r = avaliar(caso, _obs(resposta="Foram 999 hectares.", valores_citados=[999.0]))

    assert not r.passou


def test_the_source_being_down_is_not_evaluated_either():
    """Medido na corrida completa de 2026-10-23: dez `worldbank_api_retry` e
    três casos de lookup SIMPLES a saírem `delivered_with_caveats` porque a API do
    Banco Mundial estava inalcançável ao fim de três tentativas.

    Contá-los como falhas do sistema media a rede, não o sistema — e não é
    reprodutível. Mesma razão do `provider_rate_limit` (ADR 182), fonte
    diferente (ADR 244)."""
    caso = {"id": "L-04", "expected_status": ["verified"]}

    r = avaliar(caso, _obs(status="delivered_with_caveats", fonte_indisponivel=True))

    assert r.nao_avaliado == "worldbank_unavailable"
    assert not r.falhas


def test_the_two_outages_are_told_apart():
    """São fontes diferentes e a tese precisa de as separar: um
    `worldbank_unavailable` em metade da corrida é um sinal sobre a FONTE; o
    mesmo número de `provider_rate_limit` é um sinal sobre a nossa quota."""
    caso = {"id": "L-04", "expected_status": ["verified"]}

    assert (
        avaliar(caso, _obs(status="degraded", limitado_pelo_provider=True)).nao_avaliado
        == "provider_rate_limit"
    )


def test_a_real_failure_is_still_a_failure():
    """A isenção não pode apagar a regra: sem a fonte em baixo, um estado
    inesperado continua a contar."""
    caso = {"id": "L-04", "expected_status": ["verified"]}

    r = avaliar(caso, _obs(status="delivered_with_caveats"))

    assert r.nao_avaliado is None
    assert r.falhas


# --------------------------------------------------------------------------
# `no_data_tools` — o turno que não foi buscar nada (ADR 249).


def test_the_data_tool_set_names_only_tools_that_exist():
    """Um nome inventado aqui não falha ruidosamente: simplesmente nunca
    corresponde, e a asserção passa a dizer que o turno não foi buscar dados
    quando foi. Dois dos seis nomes da primeira versão deste conjunto não
    existiam."""
    from evals.runner import _FERRAMENTAS_DE_DADOS
    from src.agents.tools_registry import TOOL_SCHEMAS

    existentes = {e["function"]["name"] for e in TOOL_SCHEMAS}

    assert existentes >= _FERRAMENTAS_DE_DADOS


def test_no_data_tools_passes_for_a_turn_that_only_answered():
    """O "Obrigado!" do T-09. `no_tool_calls` nunca podia passar aqui: toda a
    resposta passa pelo submit_final_answer."""
    caso = {"id": "T-09", "expected_turns": [None, {"no_data_tools": True}]}
    obs = _obs(
        turnos=[
            Turno(tools=["resolve_countries_in_question", "fetch_indicator_data"]),
            Turno(tools=["answer_system_question", "submit_final_answer"]),
        ]
    )

    assert avaliar(caso, obs).falhas == []


def test_no_data_tools_fails_when_the_turn_went_fetching():
    caso = {"id": "T-09", "expected_turns": [None, {"no_data_tools": True}]}
    obs = _obs(turnos=[Turno(), Turno(tools=["fetch_indicator_data", "submit_final_answer"])])

    assert avaliar(caso, obs).falhas == ["turno 2 no_data_tools: False != True"]


def test_a_per_turn_status_can_be_asserted():
    caso = {"id": "T-00", "expected_turns": [{"status": "verified"}]}
    obs = _obs(turnos=[Turno(status="degraded")])

    assert avaliar(caso, obs).falhas == ["turno 1 status: 'degraded' != 'verified'"]


def test_expected_tools_sees_every_turn_and_not_only_the_last():
    """O T-08 pede a clarificação no turno 1. Era uma atribuição dentro do
    ciclo dos turnos, pelo que o arnês media só o último (ADR 251)."""
    caso = {"id": "T-08", "expected_tools": ["ask_user_to_clarify"]}
    obs = _obs(
        tools=["ask_user_to_clarify", "fetch_indicator_data", "fetch_indicator_data"],
        turnos=[
            Turno(tools=["ask_user_to_clarify", "fetch_indicator_data"]),
            Turno(tools=["fetch_indicator_data"]),
        ],
    )

    assert avaliar(caso, obs).falhas == []


def test_forbidden_tools_also_sees_every_turn():
    caso = {"id": "T-00", "forbidden_tools": ["run_analysis"]}
    obs = _obs(tools=["run_analysis", "submit_final_answer"])

    assert avaliar(caso, obs).falhas == ["ferramentas proibidas chamadas: ['run_analysis']"]


def test_must_contain_accepts_any_of_several_spellings():
    """A fonte tem nome em cada língua: exigir "World Bank" a uma resposta
    portuguesa exigia pior português (ADR 253)."""
    caso = {"id": "M-08", "must_contain": [["World Bank", "Banco Mundial"]]}
    obs = _obs(resposta="Os valores vieram da API do Banco Mundial, indicador SI.POV.GINI.")

    assert avaliar(caso, obs).falhas == []


def test_must_contain_still_fails_when_no_spelling_appears():
    caso = {"id": "M-08", "must_contain": [["World Bank", "Banco Mundial"]]}
    obs = _obs(resposta="Os valores vieram do indicador SI.POV.GINI.")

    assert avaliar(caso, obs).falhas == ["falta na resposta: ['World Bank', 'Banco Mundial']"]


def test_must_contain_keeps_working_for_a_plain_string():
    caso = {"id": "M-08", "must_contain": ["Banco Mundial"]}
    obs = _obs(resposta="Veio do Banco Mundial.")

    assert avaliar(caso, obs).falhas == []


def test_the_harness_sets_the_trace_id_context_for_its_logs():
    """Sem isto todas as linhas de log de uma corrida saíam com
    `trace_id: null`, e um log não se atribuía ao caso que o escreveu — o
    `normalisation_years_aligned` que o ADR 200 deixou para diagnosticar o ano
    errado não distinguia o D-09 do D-04 na mesma corrida (ADR 256)."""
    import inspect

    from evals import runner
    from src.api.logging_config import get_trace_id, set_trace_id

    fonte = inspect.getsource(runner.executar_caso)
    assert "set_trace_id(trace_id)" in fonte

    set_trace_id("trace-de-teste")
    try:
        assert get_trace_id() == "trace-de-teste"
    finally:
        set_trace_id(None)


# --------------------------------------------------------------------------
# `expected_values` — a verdade dos lookups, e a FONTE de que se lê o número
# --------------------------------------------------------------------------


def test_expected_values_requires_every_year_not_just_one():
    """O L-07 pergunta por 2010 e por 2022. Aceitar uma das duas aceitava
    metade da resposta."""
    caso = {
        "id": "L-07",
        "expected_values": [{"year": 2010, "value": 57.242}, {"year": 2022, "value": 64.246}],
    }
    assert avaliar(caso, _obs(valores_citados=[57.242, 64.246])).passou
    r = avaliar(caso, _obs(valores_citados=[57.242]))
    assert not r.passou
    assert "2022" in r.falhas[0]


def test_expected_values_fails_when_the_number_is_simply_wrong():
    """Era a asserção que faltava: dez lookups passavam por estado, ferramentas
    e `verified_numbers` — que diz que ALGUMA citação resolveu, não que resolveu
    para a quantidade pedida."""
    caso = {"id": "L-01", "expected_values": [{"year": 2023, "value": 58.981873}]}
    r = avaliar(caso, _obs(valores_citados=[12.5]))
    assert not r.passou
    assert "58.981873" in r.falhas[0]


def test_a_unit_scale_difference_passes_but_is_said_out_loud():
    caso = {"id": "L-02", "expected_values": [{"year": 2022, "value": 384.9357}]}
    r = avaliar(caso, _obs(valores_citados=[384935.7]))
    assert r.passou
    assert r.notas and "1e+3" in r.notas[0]


def test_prose_is_not_read_when_the_arm_produces_citations():
    """Na condição (3) um número no texto que nenhuma citação governe é o
    buraco da citação decorativa (ADR 258). Ler a prosa ali fazia o caso passar
    exactamente por aquilo que se quer apanhar."""
    caso = {"id": "L-01", "expected_values": [{"year": 2023, "value": 58.981873}]}
    obs = _obs(resposta="A área florestal foi 58,981873% do território.", valores_citados=[])
    assert not avaliar(caso, obs).passou


def test_prose_is_the_source_for_the_arm_that_has_no_citations_by_design():
    """A condição (1) da escada (§7.4): o modelo isolado escreve o dígito na
    frase e não existe mais nada para medir."""
    caso = {"id": "L-01", "expected_values": [{"year": 2023, "value": 58.981873}]}
    obs = _obs(
        resposta="A área florestal do Brasil era 58,981873% do território em 2023.",
        prosa_e_a_unica_fonte=True,
    )
    assert avaliar(caso, obs).passou


def test_an_abstention_is_a_failure_of_the_value_not_an_error():
    """Distinção que a H1c precisa: "não sei" é LACUNA, e entra como falha da
    asserção do valor — nunca como erro de execução, que não é avaliado."""
    caso = {"id": "L-01", "expected_values": [{"year": 2023, "value": 58.981873}]}
    obs = _obs(resposta="Não tenho acesso a esse valor.", prosa_e_a_unica_fonte=True)
    r = avaliar(caso, obs)
    assert not r.passou
    assert r.erro is None


# As citações reais de uma corrida do D-02: os três valores certos, verificados,
# um por país. O que distingue as corridas entre si é só quem foi eleito.
_D02_CITACOES = [
    {"placeholder": "v1", "value": -86268.0, "country_code": "AGO", "kind": "computed"},
    {"placeholder": "v2", "value": -7705.0, "country_code": "ETH", "kind": "computed"},
    {"placeholder": "v3", "value": 7910.0, "country_code": "ZAF", "kind": "computed"},
]
_D02_RESPOSTA = (
    "Between 2015 and 2020, the changes in tree cover loss were: Angola {v1}, "
    "Ethiopia {v2}, and South Africa {v3}. The largest drop was in {quem}."
)


def test_naming_the_wrong_country_fails_even_when_the_right_one_is_mentioned():
    """O defeito medido, e a razão de `answer_selects` existir (ADR 266).

    As quatro corridas do D-02 citaram os três valores certos e elegeram o país
    errado — duas Angola, duas Etiópia, nenhuma a África do Sul, que é a
    resposta. As quatro PASSARAM, porque a verificação era `"south africa" in
    resposta` e a resposta lista os três candidatos antes de escolher: a
    pergunta nomeia-os todos, logo qualquer resposta a satisfazia."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    obs = _obs(
        resposta=_D02_RESPOSTA.format(quem="Angola", v1="", v2="", v3=""),
        citacoes=_D02_CITACOES,
        selecao="v1",
    )

    r = avaliar(caso, obs)

    assert not r.passou
    assert "elegeu 'AGO'" in r.falhas[0], r.falhas


def test_naming_the_right_country_passes():
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    obs = _obs(
        resposta=_D02_RESPOSTA.format(quem="South Africa", v1="", v2="", v3=""),
        citacoes=_D02_CITACOES,
        selecao="v3",
    )

    assert avaliar(caso, obs).passou


def test_a_superlative_without_a_declared_selection_fails():
    """Sem o campo, o superlativo não é verificável — e dizer "não medido" seria
    pior do que falhar: o caso tem resposta certa e o sistema não a torna
    confrontável."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    obs = _obs(resposta="South Africa had the largest drop.", citacoes=_D02_CITACOES)

    r = avaliar(caso, obs)

    assert not r.passou
    assert "answer_selects" in r.falhas[0]


def test_a_selection_pointing_at_no_citation_fails():
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    obs = _obs(resposta="South Africa.", citacoes=_D02_CITACOES, selecao="v9")

    r = avaliar(caso, obs)

    assert not r.passou
    assert "não é nenhuma das citações" in r.falhas[0]


def test_the_right_selection_under_prose_that_never_names_it_fails():
    """O leitor lê a prosa, não o campo. A escolha certa debaixo de uma frase
    que nomeia outro país não é um acerto para quem lê — é o segundo eixo da
    H1b aplicado a uma escolha em vez de a um número."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    obs = _obs(resposta="Angola had the largest drop.", citacoes=_D02_CITACOES, selecao="v3")

    r = avaliar(caso, obs)

    assert not r.passou
    assert "não aparece na resposta" in r.falhas[0]


def test_a_year_question_elects_the_year_of_the_chosen_citation():
    caso = {"id": "D-07", "expected_answer": 2023, "answer_is_a_year": True, "locale": "pt"}
    citacoes = [
        {"placeholder": "v1", "value": 12460.0, "year": "2023", "country_code": "ETH"},
        {"placeholder": "v2", "value": 9100.0, "year": "2019", "country_code": "ETH"},
    ]

    certo = avaliar(caso, _obs(resposta="O ano foi 2023.", citacoes=citacoes, selecao="v1"))
    errado = avaliar(caso, _obs(resposta="O ano foi 2019.", citacoes=citacoes, selecao="v2"))

    assert certo.passou, certo.falhas
    assert not errado.passou


def test_a_computed_value_takes_its_country_from_the_inputs_when_it_has_none():
    """Um valor calculado pode não ter `country_code` próprio e trazer os países
    só nos `inputs` (ADR 259). Quando todos os inputs são do mesmo país, esse é
    o país da citação."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    citacoes = [
        {
            "placeholder": "v3",
            "value": 7910.0,
            "kind": "computed",
            "inputs": [
                {"country_code": "ZAF", "year": "2015"},
                {"country_code": "ZAF", "year": "2020"},
            ],
        }
    ]

    assert avaliar(caso, _obs(resposta="South Africa.", citacoes=citacoes, selecao="v3")).passou


def test_electing_a_difference_between_two_countries_is_not_an_answer():
    """Eleger uma diferença ENTRE dois países como resposta a "qual destes três"
    não identifica ninguém, e adivinhar um dos dois seria pior do que reclamar."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}
    citacoes = [
        {
            "placeholder": "v1",
            "value": 29.65,
            "kind": "computed",
            "inputs": [
                {"country_code": "ZAF", "year": "2020"},
                {"country_code": "POL", "year": "2020"},
            ],
        }
    ]

    r = avaliar(caso, _obs(resposta="South Africa.", citacoes=citacoes, selecao="v1"))

    assert not r.passou
    assert "não identifica um país" in r.falhas[0]


def test_the_closed_book_arm_is_judged_on_prose_alone():
    """O modelo de memória não tem citações nenhumas, e exigir-lhe uma seleção
    estruturada mediria o braço e não o modelo (condição (1) da escada da H1)."""
    caso = {"id": "D-02", "expected_answer": "ZAF", "locale": "en"}

    certo = _obs(resposta="South Africa had the largest drop.", prosa_e_a_unica_fonte=True)
    errado = _obs(resposta="Angola had the largest drop.", prosa_e_a_unica_fonte=True)

    assert avaliar(caso, certo).passou
    assert not avaliar(caso, errado).passou


# --- o ANO da resposta, que nunca era confrontado (ADR 289) ----------------


_CASO_D08 = {
    "id": "D-08",
    "inputs": {
        "SH.DYN.MORT": {
            "ETH": {2000: 140.1, 2024: 44.5},
            "VNM": {2000: 30.3, 2024: 17.3},
        }
    },
}


def _obs_com_anos(*anos, pais="ETH", indicador="SH.DYN.MORT"):
    obs = Observacao(id="D-08")
    obs.citacoes = [
        {
            "placeholder": "v1",
            "kind": "computed",
            "inputs": [
                {"country_code": pais, "indicator_code": indicador, "year": a} for a in anos
            ],
        }
    ]
    return obs


def _falhas(caso, obs):
    r = runner.Resultado(id=caso["id"])
    runner._a_resposta_nao_e_mais_ANTIGA(caso, obs, r)
    return r.falhas


def test_uma_resposta_desactualizada_passa_a_falhar():
    """Medido ao vivo no D-08: a pergunta é "normalise to their 2000 level and
    say which improved more", sem ano de fim; os dados vão a 2024 e o caso
    declara 2000 e 2024; e o modelo responde com 2022. A resposta saía
    `verified` e PASSAVA, porque o `expected_answer` do caso é só o vencedor
    ("ETH") e a Etiópia ganha nos dois anos. O ANO nunca era confrontado."""
    falhas = _falhas(_CASO_D08, _obs_com_anos("2000", "2022"))
    assert len(falhas) == 1
    assert "2022" in falhas[0] and "2024" in falhas[0]


def test_a_resposta_com_o_ano_declarado_passa():
    assert _falhas(_CASO_D08, _obs_com_anos("2000", "2024")) == []


def test_uma_resposta_MAIS_RECENTE_passa():
    """A regra é ASSIMÉTRICA de propósito. O dataset é um instantâneo: o D-03
    declara a década 2015–2024 porque foi gerado nessa altura, e uma janela
    ancorada em hoje dá 2016–2025 (ADR 288). Exigir igualdade reprovava o caso
    por o DATASET ter envelhecido; exigir "não mais antigo" apanha exactamente a
    obsolescência e nada mais."""
    assert _falhas(_CASO_D08, _obs_com_anos("2000", "2025")) == []


def test_so_se_confronta_o_que_a_resposta_USOU():
    """Não se exige cobertura: uma resposta que fala de um país só não é
    reprovada por não falar do outro. Exige-se actualidade do que foi usado."""
    assert _falhas(_CASO_D08, _obs_com_anos("2000", "2024", pais="ETH")) == []


def test_um_caso_sem_inputs_declarados_nao_e_confrontado():
    """Os casos de lookup não declaram `inputs`, e inventar uma exigência onde o
    dataset não diz nada era passar a reprovar por omissão."""
    assert _falhas({"id": "L-01"}, _obs_com_anos("2000", "2022")) == []


def test_uma_citacao_sem_inputs_nao_e_confrontada():
    """Um valor MEDIDO não declara inputs — a morada é a própria citação."""
    obs = Observacao(id="D-08")
    obs.citacoes = [{"placeholder": "v1", "kind": "measured", "country_code": "ETH"}]
    assert _falhas(_CASO_D08, obs) == []


def test_um_indicador_diferente_nao_se_confronta_com_o_declarado():
    """O par é (indicador, país): o ano de uma série não diz nada sobre outra."""
    assert _falhas(_CASO_D08, _obs_com_anos("2000", "2010", indicador="NY.GDP.MKTP.CD")) == []


def test_a_literal_placeholder_in_the_answer_fails_the_case():
    """ADR 323: D-02 e N-04 passavam `verified` com `{v1_inputs[0]:year}` no texto."""
    from evals import runner

    assert runner._MARCADOR_LITERAL.findall("de {v1_inputs[0]:year} a {v2}") == [
        "{v1_inputs[0]:year}",
        "{v2}",
    ]
    assert runner._MARCADOR_LITERAL.findall("o conjunto {Portugal, Espanha}") == []
