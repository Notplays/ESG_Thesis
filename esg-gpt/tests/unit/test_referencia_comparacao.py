"""The group or neighbour values fetched by the server when a question compares
without saying with what: "is that a lot?" (production, 2026-12-22), and "how does
it compare with its neighbours?" (ADR 454). The Contextualizer's `compare_with`
decides, not the wording."""

import json

from src.agents import orchestrator
from src.models.contracts import QuestionIntent, RewrittenQuestion

INDICADOR = "EN.GHG.ALL.PC.CE.AR5"


def _estado(
    texto_en: str,
    *,
    paises=("PRT",),
    intent_paises=("Portugal",),
    extra_fetch=None,
    compare_with="unnamed",
):
    chamadas = [
        {
            "id": "f1",
            "type": "function",
            "function": {
                "name": "fetch_indicator_data",
                "arguments": json.dumps(
                    {"indicator_code": INDICADOR, "country_codes": list(paises), "year": 2022}
                ),
            },
        }
    ]
    if extra_fetch:
        chamadas.append(extra_fetch)
    return {
        "trace_id": "t-1",
        "messages": [{"role": "assistant", "content": None, "tool_calls": chamadas}],
        "tool_call_results": {
            "f1": {
                "bundles": [
                    {"indicator_code": INDICADOR, "country_code": p, "values": {"2022": 5.32}}
                    for p in paises
                ]
            }
        },
        "rewritten": RewrittenQuestion(
            standalone_question=texto_en,
            used_history=True,
            confidence=1.0,
            language="en",
            intents=[
                QuestionIntent(
                    text=texto_en,
                    text_en=texto_en,
                    in_scope=True,
                    indicator="GHG per capita",
                    indicator_en="GHG per capita",
                    countries=list(intent_paises),
                    year_from="2022",
                    year_to="2022",
                    compare_with=compare_with,
                )
            ],
        ),
    }


def test_um_juizo_sem_termo_busca_o_mundo_a_ue_e_o_rendimento() -> None:
    chamada = orchestrator._referencia_de_comparacao(_estado("isso é muito?"))
    assert chamada["name"] == "fetch_indicator_data"
    assert chamada["id"].endswith("pre-ref")
    assert chamada["arguments"] == {
        "indicator_code": INDICADOR,
        "country_codes": ["WLD", "EUU", "HIC"],
        "year": 2022,
    }


def test_fora_da_ue_o_mundo_a_regiao_e_o_rendimento() -> None:
    chamada = orchestrator._referencia_de_comparacao(
        _estado("Is that a lot?", paises=("NGA",), intent_paises=("Nigeria",))
    )
    assert chamada["arguments"]["country_codes"] == ["WLD", "SSF", "LMC"]


def test_um_codigo_sem_classificacao_fica_so_com_o_mundo() -> None:
    assert orchestrator._referencias_de("WLD") == ["WLD"]


def test_uma_referencia_regional_ja_buscada_nao_se_repete() -> None:
    ja = {
        "id": "f2",
        "type": "function",
        "function": {
            "name": "fetch_indicator_data",
            "arguments": json.dumps({"indicator_code": INDICADOR, "country_codes": ["SSF"]}),
        },
    }
    estado = _estado("Is that a lot?", paises=("NGA",), intent_paises=("Nigeria",), extra_fetch=ja)
    assert orchestrator._referencia_de_comparacao(estado) is None


def test_sem_o_campo_nao_se_aplica_mesmo_com_as_palavras() -> None:
    estado = _estado("Is that a lot?", compare_with=None)
    assert orchestrator._referencia_de_comparacao(estado) is None


def test_os_vizinhos_vem_da_tabela_de_fronteiras() -> None:
    estado = _estado(
        "How does it compare with its neighbours?",
        paises=("ESP",),
        intent_paises=("Spain",),
        compare_with="neighbours",
    )
    chamada = orchestrator._referencia_de_comparacao(estado)
    assert chamada["id"].endswith("pre-viz")
    assert chamada["arguments"]["country_codes"] == orchestrator._vizinhos()["ESP"]
    assert "PRT" in chamada["arguments"]["country_codes"]


def test_uma_ilha_sem_vizinhos_compara_com_os_grupos() -> None:
    estado = _estado(
        "And its neighbours?", paises=("JPN",), intent_paises=("Japan",), compare_with="neighbours"
    )
    chamada = orchestrator._referencia_de_comparacao(estado)
    assert chamada["id"].endswith("pre-ilha")
    assert chamada["arguments"]["country_codes"] == ["WLD", "EAS", "HIC"]


def test_os_vizinhos_ja_buscados_nao_se_repetem() -> None:
    ja = {
        "id": "f2",
        "type": "function",
        "function": {
            "name": "fetch_indicator_data",
            "arguments": json.dumps({"indicator_code": INDICADOR, "country_codes": ["PRT"]}),
        },
    }
    estado = _estado(
        "neighbours?",
        paises=("ESP",),
        intent_paises=("Spain",),
        extra_fetch=ja,
        compare_with="neighbours",
    )
    assert orchestrator._referencia_de_comparacao(estado) is None


def test_com_o_termo_de_comparacao_nomeado_nao_se_aplica() -> None:
    estado = _estado(
        "Is Portugal's value higher than Spain's average?", intent_paises=("Portugal", "Spain")
    )
    assert orchestrator._referencia_de_comparacao(estado) is None


def test_a_referencia_ja_buscada_nao_se_repete() -> None:
    ja = {
        "id": "f2",
        "type": "function",
        "function": {
            "name": "fetch_indicator_data",
            "arguments": json.dumps({"indicator_code": INDICADOR, "country_codes": ["WLD"]}),
        },
    }
    assert orchestrator._referencia_de_comparacao(_estado("Is that a lot?", extra_fetch=ja)) is None


def test_o_interruptor_desliga(monkeypatch) -> None:
    monkeypatch.setenv("PRERESOLVE_ENABLED", "false")
    assert orchestrator._referencia_de_comparacao(_estado("Is that a lot?")) is None


# --- the indicator the user already chose is not offered again -----------------

_MENCAO = {
    "phrase": "greenhouse gas emissions per capita",
    "confident": False,
    "low_confidence": True,
    "candidates": [
        {"code": "EN.GHG.ALL.MT.CE.AR5"},
        {"code": INDICADOR},
        {"code": "EN.GHG.CO2.PC.CE.AR5"},
    ],
}


def _historico(*codigos: str) -> dict:
    return {
        "history_call_results": [
            {
                f"h{i}": {"indicator_code": c, "bundles": [{"values": {"2022": 1.0}}]}
                for i, c in enumerate(codigos)
            }
        ]
    }


def test_o_indicador_ja_usado_na_conversa_resolve_a_mencao() -> None:
    saida = orchestrator._resolvido_pela_conversa(_historico(INDICADOR), {"mentions": [_MENCAO]})
    (mencao,) = saida["mentions"]
    assert mencao["confident"] is True
    assert mencao["candidates"][0]["code"] == INDICADOR
    assert orchestrator._first_unconfident_mention(saida) is None


def test_dois_candidatos_ja_usados_mantem_o_menu() -> None:
    estado = _historico(INDICADOR, "EN.GHG.ALL.MT.CE.AR5")
    saida = orchestrator._resolvido_pela_conversa(estado, {"mentions": [_MENCAO]})
    assert saida["mentions"][0]["confident"] is False


def test_sem_historico_nada_muda() -> None:
    conteudo = {"mentions": [_MENCAO]}
    assert orchestrator._resolvido_pela_conversa({}, conteudo) is conteudo


def test_um_divisor_nao_conta_como_escolha() -> None:
    estado = {
        "history_call_results": [
            {"h": {"indicator_code": INDICADOR, "role": "denominator", "bundles": [{}]}}
        ]
    }
    saida = orchestrator._resolvido_pela_conversa(estado, {"mentions": [_MENCAO]})
    assert saida["mentions"][0]["confident"] is False


def test_a_nota_diz_ao_modelo_para_que_serve_a_referencia() -> None:
    resultado = {
        "bundles": [
            {"country_code": "WLD", "values": {"2024": 91.9}},
            {"country_code": "SSF", "values": {"2024": 55.1}},
            {"country_code": "LMC", "values": {"2024": None}},
        ]
    }
    nota = orchestrator._com_a_nota_da_referencia({"id": "abc-pre-ref"}, resultado)["server_note"]
    assert "WLD = World; SSF = Sub-Saharan Africa." in nota
    assert "LMC" not in nota  # no value, not named
    outro = {"bundles": []}
    assert orchestrator._com_a_nota_da_referencia({"id": "abc-pre-f"}, outro) is outro


def test_a_premissa_repetida_noutra_intencao_nao_impede() -> None:
    estado = _estado("Takes as given that Portugal's GHG per capita was 5.32 in 2022.")
    intent = estado["rewritten"].intents[0]
    intent = intent.model_copy(update={"compare_with": None})
    pergunta = intent.model_copy(
        update={"text": "Is that normal?", "text_en": "Is that normal?", "compare_with": "unnamed"}
    )
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent, pergunta]})
    assert orchestrator._referencia_de_comparacao(estado) is not None


def test_dois_pedidos_diferentes_nao_se_aplica() -> None:
    estado = _estado("Is that a lot?")
    intent = estado["rewritten"].intents[0]
    outro = intent.model_copy(update={"indicator_en": "forest area", "indicator": "forest area"})
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent, outro]})
    assert orchestrator._referencia_de_comparacao(estado) is None


def test_a_nota_dos_vizinhos_nomeia_cada_pais() -> None:
    resultado = {
        "bundles": [
            {"country_code": "PRT", "values": {"2021": 58.0}},
            {"country_code": "AND", "values": {"2021": None}},
        ]
    }
    nota = orchestrator._com_a_nota_da_referencia({"id": "x-pre-viz"}, resultado)["server_note"]
    assert "PRT = Portugal" in nota
    assert "AND" not in nota


def test_a_ilha_diz_que_nao_tem_vizinhos() -> None:
    resultado = {"bundles": [{"country_code": "WLD", "values": {"2021": 30.0}}]}
    nota = orchestrator._com_a_nota_da_referencia({"id": "x-pre-ilha"}, resultado)["server_note"]
    assert "no land neighbours" in nota and "WLD = World" in nota


# --- "my country": the server asks which one ------------------------------------


def _pergunta(user_country: bool, countries: list[str], locale: str = "pt") -> dict:
    return {
        "locale": locale,
        "rewritten": RewrittenQuestion(
            standalone_question="Como está o meu país no clima?",
            used_history=False,
            confidence=1.0,
            language=locale,
            intents=[
                QuestionIntent(
                    text="Como está o meu país no clima?",
                    in_scope=True,
                    countries=countries,
                    user_country=user_country,
                )
            ],
        ),
    }


def test_o_meu_pais_sem_nome_pergunta_qual() -> None:
    texto = orchestrator._pergunta_pelo_pais(_pergunta(True, []))
    assert texto.startswith("De que país")


def test_o_meu_pais_com_nome_nao_pergunta() -> None:
    assert orchestrator._pergunta_pelo_pais(_pergunta(True, ["Kenya"])) is None
    assert orchestrator._pergunta_pelo_pais(_pergunta(False, [])) is None


def test_a_pergunta_pelo_pais_nao_conta_como_parte_por_servir() -> None:
    from src.agents import report

    estado = _pergunta(True, [])
    intent = estado["rewritten"].intents[0].model_copy(update={"indicator": "desemprego"})
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent]})
    estado["tool_call_results"] = {}
    estado["messages"] = []
    assert report.uncovered_intent_entries(estado) == []
