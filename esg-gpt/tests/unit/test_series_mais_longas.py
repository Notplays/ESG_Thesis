"""A série mais longa é decidida pelo servidor, com empates (ADR 385, HM2-07)."""

from src.agents.tools_registry import _coverage_of, _series_mais_longas


def _cobertura(anos):
    return _coverage_of({str(a): 1.0 for a in anos})


NOMES = {"A": "Alpha", "B": "Beta", "C": "Gamma"}


def test_a_tie_keeps_every_indicator():
    """HM2-07: dois indicadores de pobreza do Brasil com 1981–2024, 40 anos cada."""
    com_dados = {"A": _cobertura(range(1981, 2025)), "B": _cobertura(range(1981, 2025))}
    r = _series_mais_longas(com_dados, NOMES)
    assert [x["indicator_code"] for x in r["longest_series"]] == ["A", "B"]
    assert r["longest_series"][0] == {
        "indicator_code": "A",
        "indicator_name": "Alpha",
        "first_year": 1981,
        "last_year": 2024,
        "years_with_data": 44,
    }


def test_most_years_and_earliest_start_are_different_questions():
    """Uma série que começa mais cedo mas tem buracos não é a mais longa."""
    com_dados = {
        "A": _cobertura([1970, 1990, 2020]),  # mais antiga, 3 anos
        "B": _cobertura(range(2000, 2021)),  # 21 anos
    }
    r = _series_mais_longas(com_dados, NOMES)
    assert [x["indicator_code"] for x in r["longest_series"]] == ["B"]
    assert [x["indicator_code"] for x in r["earliest_start"]] == ["A"]


def test_without_data_there_is_nothing_to_say():
    assert _series_mais_longas({}, NOMES) == {}


def test_the_server_writes_the_longest_series_with_its_ties():
    from src.agents.verifier import _COLLECTION_FIELDS

    _, render = _COLLECTION_FIELDS["longest_series"]
    com_dados = {"A": _cobertura(range(1981, 2025)), "B": _cobertura(range(1981, 2025))}
    r = _series_mais_longas(com_dados, NOMES)
    assert render(r["longest_series"], "pt") == "Alpha (1981–2024); Beta (1981–2024)"
    assert render([], "pt") is None


def test_three_questions_three_lists_with_ties():
    com_dados = {
        "A": _cobertura(range(1995, 2022)),  # 27 anos, acaba em 2021
        "B": _cobertura([1980, 2000, 2021]),  # mais antigo, acaba em 2021
        "C": _cobertura(range(1990, 2020)),  # 30 anos, acaba em 2019
    }
    r = _series_mais_longas(com_dados, NOMES)
    assert [x["indicator_code"] for x in r["most_recent"]] == ["A", "B"]
    assert [x["indicator_code"] for x in r["longest_series"]] == ["C"]
    assert [x["indicator_code"] for x in r["earliest_start"]] == ["B"]


def test_the_indicator_list_names_only_indicators_with_data():
    """ADR 385, HM-05: "que indicadores tens para Angola?" listava os 80 do
    catálogo, com os que não têm um único valor para Angola."""
    from src.agents.verifier import _collection_text

    survey = {
        "indicator_names": {"A.X": "Alpha", "B.X": "Beta"},
        "indicators_with_data": {"A.X": "Alpha"},
        "values": {"A.X": 1.0, "B.X": None},
    }
    _, texto = _collection_text(
        {"c1": survey}, {"source_tool_call_id": "c1"}, "indicator_names", "pt"
    )
    assert texto == "Alpha (A.X)"
    # Um resultado sem a lista filtrada continua a usar os nomes.
    antigo = {"indicator_names": {"A.X": "Alpha"}}
    _, texto = _collection_text(
        {"c1": antigo}, {"source_tool_call_id": "c1"}, "indicator_names", "pt"
    )
    assert texto == "Alpha (A.X)"


def test_gaps_are_counted_between_the_first_and_last_year_with_data():
    """ADR 385, HM-08: contínua de 1997 a 2024, com nulos só antes de 1997."""
    from src.agents.tools_registry import _com_as_lacunas

    valores = {str(a): None for a in range(1960, 1997)} | {str(a): 1.0 for a in range(1997, 2025)}
    assert _com_as_lacunas({"values": valores})["missing_years_between_first_and_last"] == []
    assert _com_as_lacunas({"values": valores})["count"] == 28
    valores["2010"] = None
    assert _com_as_lacunas({"values": valores})["missing_years_between_first_and_last"] == [2010]
    assert "missing_years_between_first_and_last" not in _com_as_lacunas({"values": {}})


def test_the_series_note_states_gaps_in_words():
    from src.agents.tools_registry import _com_as_lacunas, _nota_das_series

    contínua = {str(a): 1.0 for a in range(1997, 2025)} | {"1990": None}
    com_buraco = dict(contínua) | {"2010": None}
    nota = _nota_das_series(
        [
            _com_as_lacunas({"country_code": "VNM", "values": contínua}),
            _com_as_lacunas({"country_code": "MOZ", "values": com_buraco}),
        ]
    )
    assert "VNM: values from 1997 to 2024; no year is missing in between" in nota
    assert "MOZ: values from 1997 to 2024; 1 year(s) missing in between: 2010." in nota
