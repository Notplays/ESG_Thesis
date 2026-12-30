"""Fraquezas da simulação de conversas habituais (ADR 456)."""

import json
import typing

from src.agents import contextualizer, orchestrator, report
from src.i18n import catalog
from src.models.contracts import QuestionIntent, RewrittenQuestion

INDICADOR = "EN.GHG.ALL.PC.CE.AR5"


def _rw(*intents: QuestionIntent) -> RewrittenQuestion:
    return RewrittenQuestion(
        standalone_question=intents[0].text,
        used_history=False,
        confidence=1.0,
        language="en",
        intents=list(intents),
    )


def _intent(texto: str, **campos) -> QuestionIntent:
    return QuestionIntent(text=texto, text_en=texto, **{"in_scope": True, **campos})


# --- 1. a língua da interface chega ao prompt ---------------------------------


def test_a_interface_declarada_vai_ao_prompt_com_nome_e_codigo() -> None:
    assert contextualizer._nome_da_interface("en-US") == "English (United States) (en)"
    assert contextualizer._nome_da_interface("pt") == "Portuguese (pt)"


def test_sem_interface_ou_com_lixo_o_prompt_diz_que_nao_foi_declarada() -> None:
    assert contextualizer._nome_da_interface(None) == "not declared"
    assert contextualizer._nome_da_interface("zz-!!") == "not declared"


def test_uma_lingua_que_o_sistema_nao_escreve_conta_como_nao_declarada() -> None:
    """Tagalo não está nas línguas do catálogo: o modelo cai para o inglês."""
    assert contextualizer._nome_da_interface("tl-PH") == "not declared"


# --- 5. recusa com motivo --------------------------------------------------------


def _estado_fora(intent: QuestionIntent, locale: str = "en") -> dict:
    return {"rewritten": _rw(intent), "locale": locale, "out_of_scope": [intent.text]}


def test_uma_cidade_recusa_com_o_motivo_e_oferece_o_pais() -> None:
    estado = _estado_fora(
        _intent(
            "What are Lisbon's CO2 emissions?",
            in_scope=False,
            out_of_scope_reason="city_or_region",
            nearest_country="Portugal",
        )
    )
    texto = report._recusa_com_motivo(estado)
    assert "cities or regions" in texto
    assert texto.endswith("for Portugal, if that helps.")


def test_o_pais_oferecido_vem_na_lingua_do_leitor() -> None:
    estado = _estado_fora(
        _intent(
            "Qual era a população da União Soviética?",
            in_scope=False,
            out_of_scope_reason="former_state",
            nearest_country="Russia",
        ),
        locale="pt",
    )
    assert "Rússia" in report._recusa_com_motivo(estado)


def test_um_lugar_inventado_nao_oferece_pais() -> None:
    estado = _estado_fora(
        _intent("Life expectancy in Wakanda", in_scope=False, out_of_scope_reason="fictional_place")
    )
    assert report._recusa_com_motivo(estado) == catalog.get("note_out_of_scope_fictional", "en")


def test_sem_motivo_fica_a_recusa_de_sempre() -> None:
    estado = _estado_fora(_intent("Tell me a joke", in_scope=False))
    assert report._recusa_com_motivo(estado) is None
    assert report._out_of_scope_note(estado) == catalog.get("note_out_of_scope_all", "en")


# --- 4. o país descrito sai dos dados -------------------------------------------


def _estado_fetch(intent: QuestionIntent, outras_chamadas=()) -> dict:
    return {
        "messages": [{"role": "assistant", "content": None, "tool_calls": list(outras_chamadas)}],
        "tool_call_results": {},
        "rewritten": _rw(intent),
    }


def _pedido(paises) -> dict:
    return {
        "name": "fetch_indicator_data",
        "id": "f1",
        "arguments": {"indicator_code": INDICADOR, "country_codes": list(paises)},
    }


RICO = "What is the CO2 per capita of the richest country in the world?"


def test_um_pais_escolhido_de_memoria_e_recusado() -> None:
    estado = _estado_fetch(_intent(RICO, indicator="CO2 per capita"))
    assert orchestrator._pais_escolhido_de_memoria(estado, _pedido(["QAT"])) == ["QAT"]


def test_depois_de_ir_aos_dados_de_todos_o_pais_passa() -> None:
    todos = {
        "id": "a1",
        "type": "function",
        "function": {
            "name": "fetch_indicator_data",
            "arguments": json.dumps({"indicator_code": "SP.POP.TOTL"}),
        },
    }
    estado = _estado_fetch(_intent(RICO, indicator="CO2 per capita"), [todos])
    assert orchestrator._pais_escolhido_de_memoria(estado, _pedido(["CHN"])) == []


def test_um_pais_nomeado_passa() -> None:
    estado = _estado_fetch(
        _intent("Qatar's CO2 per capita", indicator="CO2 per capita", countries=["Qatar"])
    )
    assert orchestrator._pais_escolhido_de_memoria(estado, _pedido(["QAT"])) == []


def test_o_mundo_nao_e_um_pais_escolhido() -> None:
    estado = _estado_fetch(_intent("Global CO2 per capita", indicator="CO2 per capita"))
    assert orchestrator._pais_escolhido_de_memoria(estado, _pedido(["WLD"])) == []


# --- 4b. a descrição não é resolvida como nome de país --------------------------


async def test_uma_descricao_nao_vira_menu_de_paises() -> None:
    from src.agents import tools_registry

    estado = {"rewritten": _rw(_intent(RICO, indicator="CO2 per capita"))}
    resultado = await tools_registry.resolve_countries_in_question(
        {"mentions": ["the richest country in the world"]}, estado
    )
    mencao = resultado.content["mentions"][0]
    assert mencao["candidates"] == []
    assert "name it" in mencao["described_country_note"]


async def test_um_pais_mal_escrito_continua_a_ser_resolvido() -> None:
    from src.agents import tools_registry

    estado = {"rewritten": _rw(_intent("co2 portgual", indicator="co2", countries=["Portugal"]))}
    resultado = await tools_registry.resolve_countries_in_question(
        {"mentions": ["Portgual"]}, estado
    )
    assert "described_country_note" not in resultado.content["mentions"][0]


def test_uma_pergunta_numa_lingua_nao_suportada_responde_em_ingles() -> None:
    assert contextualizer._lingua_da_resposta("tl", "id") == "en"
    assert contextualizer._lingua_da_resposta("pt-BR", "en") == "pt"
    assert contextualizer._lingua_da_resposta(None, "fr") == "fr"


def test_a_nota_de_lingua_pede_ingles_para_uma_lingua_nao_suportada() -> None:
    from src.agents import tools_registry

    estado = {"rewritten": _rw(_intent("x")).model_copy(update={"language": "tl"})}
    assert tools_registry._nome_da_lingua(estado) == "English"
    conteudo = orchestrator._com_a_lingua_da_resposta(
        estado, {"name": "fetch_indicator_data"}, {"bundles": []}
    )
    assert conteudo["answer_language"] == "English"


# --- 4c. país descrito: o servidor pergunta qual é, sem chamar o modelo ---------


def test_pais_descrito_faz_o_servidor_perguntar() -> None:
    from src.models.contracts import QuestionIntent

    intent = QuestionIntent(
        text="CO2 of the richest country", in_scope=True, described_country=True, indicator="CO2"
    )
    estado = {"rewritten": _rw(intent), "locale": "pt"}
    pergunta = orchestrator._pergunta_pelo_pais(estado)
    assert pergunta is not None and "nome" in pergunta


def test_um_tipo_de_pais_sem_indicador_vai_aos_relatorios() -> None:
    """ "Developing countries" marked as a described country by mistake (HI-10, ADR 466)."""
    from src.models.contracts import QuestionIntent

    intent = QuestionIntent(
        text="adaptation measures common to developing countries",
        in_scope=True,
        described_country=True,
    )
    assert orchestrator._pergunta_pelo_pais({"rewritten": _rw(intent), "locale": "pt"}) is None


def test_pais_nomeado_nao_pergunta_mesmo_marcado() -> None:
    from src.models.contracts import QuestionIntent

    intent = QuestionIntent(
        text="CO2 of Qatar", in_scope=True, described_country=True, countries=["Qatar"]
    )
    assert orchestrator._pergunta_pelo_pais({"rewritten": _rw(intent)}) is None


# --- 6. a conversa vai tal e qual, sem segunda ida ao modelo ---------------------


def _com_conversa(intents, chamadas=("answer_system_question",)) -> dict:
    mensagens = [
        {
            "role": "assistant",
            "tool_calls": [{"id": f"c{i}", "function": {"name": n}}],
        }
        for i, n in enumerate(chamadas)
    ]
    resultados = {f"c{i}": {"answer": "I'm Ártemis."} for i in range(len(chamadas))}
    from types import SimpleNamespace

    reescrita = _rw(*intents) if intents else SimpleNamespace(intents=[])
    return {"rewritten": reescrita, "messages": mensagens, "tool_call_results": resultados}


def test_a_resposta_da_conversa_vai_direta() -> None:
    assert orchestrator._conversa_respondida_pela_ferramenta(_com_conversa([])) == "I'm Ártemis."


def test_turno_misto_continua_no_modelo() -> None:
    from src.models.contracts import QuestionIntent

    dados = QuestionIntent(text="GDP of Chad", in_scope=True, indicator="GDP")
    assert orchestrator._conversa_respondida_pela_ferramenta(_com_conversa([dados])) is None
    outras = _com_conversa([], chamadas=("answer_system_question", "fetch_indicator_data"))
    assert orchestrator._conversa_respondida_pela_ferramenta(outras) is None


# --- U05. a série de apoio pedida por inteiro ganha a uma correspondência confiante


async def test_total_population_vai_a_serie_de_apoio_e_nao_aos_65_mais(monkeypatch) -> None:
    from src.agents import tools_registry
    from src.tools.resolution import ScoredMatch

    errado = ScoredMatch(
        code="SP.POP.65UP.TO.ZS",
        name="Population ages 65 and above (% of total population)",
        score=1.0,
        method="fuzzy",
    )

    async def falso(phrase, trace_id, locale):
        return [errado]

    async def sem_descricoes(codes):
        return {}

    monkeypatch.setattr(tools_registry, "_indicator_mentions", falso)
    monkeypatch.setattr(tools_registry.resolution, "short_descriptions_for", sem_descricoes)
    estado = {"trace_id": "t", "locale": "pt", "resolved_indicator_codes": [], "rewritten": None}
    resultado = await tools_registry.resolve_indicators_in_question(
        {"mentions": ["total population"]}, estado
    )
    mencao = resultado.content["mentions"][0]
    assert mencao["support_series_code"] == "SP.POP.TOTL"
    assert mencao["candidates"] == [] and mencao["confident"] is False
    assert "SP.POP.65UP.TO.ZS" not in resultado.state_updates["resolved_indicator_codes"]


# --- discovery: answer_general_question -------------------------------------------


def test_discovery_vai_direto_com_as_perguntas() -> None:
    from types import SimpleNamespace

    estado = {
        "rewritten": SimpleNamespace(intents=[]),
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "g1", "function": {"name": "answer_general_question"}}],
            }
        ],
        "tool_call_results": {
            "g1": {"answer": "No city data.", "suggested_questions": ["PM2.5 in Portugal?"]}
        },
    }
    assert orchestrator._conversa_respondida_pela_ferramenta(estado) == "No city data."
    assert orchestrator._ultima_resposta_sozinha(estado)["suggested_questions"] == [
        "PM2.5 in Portugal?"
    ]


async def test_discovery_usa_so_indicadores_que_o_servidor_encontrou(monkeypatch) -> None:
    from src.agents import tools_registry
    from src.models.contracts import GeneralAnswer
    from src.tools import prompts
    from src.tools.resolution import ScoredMatch

    pm = ScoredMatch(
        code="EN.ATM.PM25.MC.M3", name="PM2.5 mean exposure", score=0.7, method="semantic"
    )
    visto = {}

    async def proximos(topic, trace_id, locale):
        visto["topic"] = topic
        return [pm]

    async def descricoes(codes):
        return {}

    async def prompt_ativo(name):
        return prompts.LoadedPrompt(
            name=name,
            version="1.0.0",
            template="{close_indicators}|{answer_language}|{question}|{catalog}|{not_covered}",
        )

    async def completar(prompt, **kwargs):
        visto["prompt"] = prompt
        return SimpleNamespace(
            parsed=GeneralAnswer(answer="ok", suggested_questions=["q"]),
            token_usage={"total_tokens": 1},
        )

    from types import SimpleNamespace

    monkeypatch.setattr(tools_registry, "_indicator_mentions", proximos)
    monkeypatch.setattr(tools_registry.resolution, "short_descriptions_for", descricoes)
    monkeypatch.setattr(tools_registry.prompts, "get_active_prompt", prompt_ativo)
    monkeypatch.setattr(tools_registry.llm, "complete", completar)

    async def recuperar(pergunta, paises, alternativa):
        return [], True

    monkeypatch.setattr(tools_registry, "_recuperar", recuperar)
    estado = {"trace_id": "t", "locale": "pt", "prompt_versions": {}, "token_usage": {}}
    r = await tools_registry.answer_general_question(
        {"question": "O ar de Lisboa é poluído?", "topic": "air pollution"}, estado
    )
    assert visto["topic"] == "air pollution"
    assert "PM2.5 mean exposure" in visto["prompt"]
    assert r.content == {"answer": "ok", "suggested_questions": ["q"], "no_document_covers": True}


# --- as duas portas do discovery (ADR 456) ----------------------------------------


def test_porta_1_fora_mas_perto_chama_o_discovery() -> None:
    tesla = _intent("Tesla's carbon emissions", in_scope=False)
    tesla.out_of_scope_reason = "company"
    estado = {"rewritten": _rw(tesla), "trace_id": "t"}
    chamada = orchestrator._discovery_fora_de_ambito(estado)
    assert chamada["name"] == "answer_general_question"
    assert chamada["arguments"]["not_covered"] == "company"


def test_uma_previsao_nao_e_motivo_do_discovery() -> None:
    # A previsão fica em âmbito (ADR 386/389): a série e os relatórios respondem-lhe.
    assert "forecast" not in orchestrator._FORA_MAS_PERTO
    assert "forecast" not in typing.get_args(
        typing.get_args(QuestionIntent.model_fields["out_of_scope_reason"].annotation)[0]
    )


def test_porta_1_fora_do_tema_fica_com_a_recusa() -> None:
    poema = _intent("Write me a poem", in_scope=False)
    assert (
        orchestrator._discovery_fora_de_ambito({"rewritten": _rw(poema), "trace_id": "t"}) is None
    )


def test_porta_2_so_conceitos_nao_forca_resolucao() -> None:
    from src.models.contracts import QuestionIntent

    scope3 = QuestionIntent(
        text="What is Scope 3?", in_scope=True, indicator="Scope 3", concept_question=True
    )
    valor = QuestionIntent(
        text="CO2 of Portugal", in_scope=True, indicator="CO2", countries=["Portugal"]
    )
    assert orchestrator._so_conceitos({"rewritten": _rw(scope3)})
    assert not orchestrator._so_conceitos({"rewritten": _rw(scope3, valor)})


def test_um_conceito_que_e_um_indicador_do_catalogo_vai_pelo_servidor() -> None:
    """ADR 460: "qual a diferença entre o CC e o GE?" vinha marcado como conceito e
    o modelo fazia quatro idas; com indicador e `asks_about`, o servidor resolve e
    lê o catálogo."""
    from src.models.contracts import QuestionIntent

    cc = QuestionIntent(
        text="diferença entre CC e GE",
        in_scope=True,
        indicator="Control of Corruption",
        concept_question=True,
        asks_about=["definition"],
    )
    assert not orchestrator._so_conceitos({"rewritten": _rw(cc)})
