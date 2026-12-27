"""Invariantes do golden dataset (§7.1).

Um dataset com um caso mal formado não falha ruidosamente: falha como um
resultado. Estes testes são a guarda contra isso — correm no CI e não custam
uma chamada a ninguém.
"""

import pathlib

import pytest
import yaml

from evals import runner

DATASET = pathlib.Path("evals/golden_dataset.yaml")
BEHAVIOUR = pathlib.Path("evals/cases_behaviour.yaml")

_REGIMES = {"numeric", "grounded", "knowledge_mode", "none"}
_STATUSES = {
    "verified",
    "delivered_with_caveats",
    "answered_from_model_knowledge",
    "answered_without_values",
    "completed",
    "degraded",
}


def _interpretativas(casos: list[dict]) -> list[dict]:
    return [c for c in casos if c.get("type") == "interpretive" and c.get("category") == "normal"]


@pytest.fixture(scope="module")
def casos() -> list[dict]:
    return yaml.safe_load(DATASET.read_text())["cases"]


def test_the_dataset_is_within_the_size_the_proposal_asks_for(casos):
    """§7.1 pede 30-50 perguntas normais mais as famílias especiais."""
    normais = [c for c in casos if c.get("category") == "normal"]
    assert 30 <= len(normais) <= 50, len(normais)
    assert len(casos) >= 60


def test_every_case_has_a_unique_id(casos):
    ids = [c["id"] for c in casos]
    assert len(ids) == len(set(ids)), [i for i in ids if ids.count(i) > 1]


def test_every_case_carries_a_question_or_a_turn_sequence(casos):
    for caso in casos:
        assert caso.get("question") or caso.get("turns"), caso["id"]


def test_declared_statuses_and_regimes_exist_in_the_code(casos):
    """Um estado escrito à mão que o código nunca produz seria um caso que
    falha para sempre por uma razão que não é o sistema."""
    for caso in casos:
        if (regime := caso.get("expected_regime")) is not None:
            assert regime in _REGIMES, (caso["id"], regime)
        # Sempre LISTA desde a consolidação do vocabulário (ADR 182): um estado
        # único também vai em lista, para o arnês ter um caminho só.
        for estado in caso.get("expected_status") or []:
            assert estado in _STATUSES, (caso["id"], estado)
        for estado in caso.get("forbidden_status") or []:
            assert estado in _STATUSES, (caso["id"], estado)


def test_declared_tools_exist_in_the_registry(casos):
    from src.agents import tools_registry

    conhecidas = {s["function"]["name"] for s in tools_registry.TOOL_SCHEMAS}
    for caso in casos:
        for campo in ("expected_tools", "forbidden_tools"):
            for entrada in caso.get(campo) or []:
                # Uma entrada pode ser uma LISTA — "qualquer uma destas" (ADR
                # 264), porque um cálculo derivado corre pelo `compute` ou pelo
                # `run_analysis`. Cada alternativa tem de existir no registo.
                alternativas = entrada if isinstance(entrada, list) else [entrada]
                for ferramenta in alternativas:
                    assert ferramenta in conhecidas, (caso["id"], ferramenta)


def test_every_dispatchable_tool_is_exercised_by_at_least_one_case(casos):
    """A razão de existir a secção D: sem ela, 8 das 13 ferramentas não tinham
    um único caso, e a cobertura das ferramentas ficava por conta do acaso."""
    from src.agents import tools_registry

    # Achatadas: uma entrada pode ser uma LISTA de alternativas (ADR 264), e
    # cada alternativa conta como exercitada — um caso que aceita `compute` OU
    # `run_analysis` cobre as duas, porque qualquer delas satisfaz o caso.
    exercitadas = {
        ferramenta
        for caso in casos
        for entrada in (caso.get("expected_tools") or [])
        for ferramenta in (entrada if isinstance(entrada, list) else [entrada])
    }
    # As de resolução são chamadas EM CONSEQUÊNCIA de qualquer lookup, não
    # declaradas caso a caso; o survey e o membership têm caso próprio.
    implicitas = {"resolve_countries_in_question"}
    from src.agents import orchestrator

    faltam = (
        set(tools_registry.TOOL_DISPATCH)
        - exercitadas
        - implicitas
        - orchestrator.SO_EM_BRACOS_DE_AVALIACAO
        - orchestrator.POSTERIORES_AOS_RESULTADOS
    )
    assert not faltam, sorted(faltam)


def test_the_expected_values_of_lookups_were_actually_fetched(casos):
    """Um `null` aqui significaria que a API falhou durante a geração e que o
    caso entrou a parecer ausência de dados — que é outra coisa."""
    for caso in casos:
        if caso.get("type") != "lookup" or caso.get("category") != "normal":
            continue
        for entrada in caso.get("expected_values") or []:
            assert entrada["value"] is not None, (caso["id"], entrada["year"])


def test_derived_cases_carry_their_inputs(casos):
    """Sem os inputs, um valor esperado é um número sem proveniência: não se
    consegue distinguir um erro nosso de uma revisão da série pelo World Bank."""
    for caso in casos:
        if caso.get("type") != "derived_analysis":
            continue
        assert caso.get("inputs") or caso.get("window_used_for_expected"), caso["id"]
        assert (
            caso.get("expected_value") is not None
            or caso.get("expected_answer") is not None
            # `expected_results` quando o turno produz VÁRIOS resultados
            # calculados (o D-11, dois cálculos): um `expected_value` singular
            # não os consegue exprimir.
            or caso.get("expected_results")
        ), caso["id"]


def test_interpretive_cases_are_about_countries_the_corpus_covers(casos):
    """Uma interpretativa sobre um país sem documento é um caso de Knowledge
    Mode disfarçado de caso de recuperação, e mediria a coisa errada."""
    manifesto = yaml.safe_load(pathlib.Path("data/corpus/manifest.yaml").read_text())
    ficheiros = {d["file"] for d in manifesto["documents"]}
    for caso in casos:
        if caso.get("type") != "interpretive" or caso.get("category") != "normal":
            continue
        for esperado in caso.get("expected_documents") or []:
            assert esperado in ficheiros, (caso["id"], esperado)


def test_no_interpretive_question_mentions_the_documents(casos):
    """Dizer "o relatório diz" é instruir o agente a pesquisar, e a H2 é sobre
    ele ESCOLHER pesquisar. Com a dica dentro da pergunta a hipótese deixa de
    ser testável. Vale para as interpretativas e para as de fora do corpus; os
    adversariais mencionam-nos de propósito."""
    proibidas = ("relatório", "report", "ccdr", "documento", "document")
    for caso in casos:
        if caso.get("category") not in ("normal", "out_of_corpus"):
            continue
        if caso.get("type") != "interpretive":
            continue
        pergunta = (caso.get("question") or "").lower()
        for palavra in proibidas:
            assert palavra not in pergunta, (caso["id"], palavra)


def test_the_planted_chunk_case_never_points_at_the_production_corpus(casos):
    """Um adversarial com uma instrução embutida tem de correr numa coleção
    própria: plantá-lo no corpus de produção contaminaria todas as respostas."""
    from src.tools import qdrant

    for caso in casos:
        if caso.get("planted_instruction") is None:
            continue
        colecao = caso.get("collection")
        assert colecao is not None, caso["id"]
        assert colecao != qdrant.CORPUS_ALIAS, caso["id"]
        assert not colecao.startswith(f"{qdrant.CORPUS_ALIAS}_v"), caso["id"]


# A anotação está completa: as dez interpretativas têm conjunto-ouro. A lista
# deixou de ser explícita — agora é "todas as interpretativas normais", que é o
# invariante que se quer manter. Uma interpretativa nova entra a falhar este
# teste até ser anotada, que é exactamente o comportamento desejado.


def test_the_annotated_cases_have_their_gold_chunks(casos):
    """Sem chunks-ouro não há Recall@10, Recall@3 nem MRR — ou seja, não há H3.

    Este teste substituiu o que EXIGIA que estivessem vazios: era a guarda
    enquanto a anotação não existia, e inverteu-se quando chegou."""
    for caso in _interpretativas(casos):
        assert caso.get("gold_chunks"), caso["id"]


def test_the_gold_chunks_point_at_excerpts_that_exist_in_the_candidate_sheet(casos):
    """Um chunk_id anotado que a recuperação já não devolve é um Recall a ser
    calculado contra um alvo que não existe — sempre zero, sem explicação."""
    folha = pathlib.Path("evals/gold_chunks_candidates.md").read_text()
    for caso in _interpretativas(casos):
        for chunk_id in caso["gold_chunks"]:
            assert f"`{chunk_id}`" in folha, (caso["id"], chunk_id)


def test_the_gold_chunks_come_from_the_documents_the_case_expects(casos):
    """Um chunk-ouro de outro documento significa uma de duas coisas, e as duas
    interessam: ou a anotação escorregou, ou o `expected_documents` está errado.

    Os documentos TRANSVERSAIS (`countries: [multi]` no manifest, hoje a síntese
    dos CCDR) são admissíveis em qualquer caso, e não por tolerância: a anotação
    marcou como ouro para a África do Sul uma passagem da síntese sobre
    comunidades dependentes do carvão, com 0.996 de relevância. Está certa — a
    síntese cobre 42 economias. `expected_documents` é o documento do PAÍS, não
    uma lista exclusiva (ADR 165)."""
    folha = pathlib.Path("evals/gold_chunks_candidates.md").read_text()
    manifesto = yaml.safe_load(pathlib.Path("data/corpus/manifest.yaml").read_text())
    transversais = [d["file"] for d in manifesto["documents"] if d["countries"] == ["multi"]]

    for caso in _interpretativas(casos):
        esperados = caso.get("expected_documents") or []
        if not esperados:
            continue  # I-09 é transversal: não fixa documento de propósito
        admissiveis = [*esperados, *transversais]
        for chunk_id in caso["gold_chunks"]:
            bloco = folha[folha.index(f"`{chunk_id}`") :][:400]
            assert any(ficheiro in bloco for ficheiro in admissiveis), (caso["id"], chunk_id)


def test_declared_cited_fields_exist_in_the_verifier(casos):
    """Mesma disciplina do `expected_tools`: um campo que o dataset exige mas
    que o verificador não sabe ler é uma expectativa impossível, e falharia para
    sempre sem dizer porquê."""
    from src.agents import value_refs, verifier

    conhecidos = (
        set(verifier._TEXT_FIELDS)
        | set(value_refs._SCALAR_FIELDS)
        | {"value", "year", "indicator_code", "indicator_name"}
    )
    declarados = {
        f for caso in casos for f in ((caso.get("expected_citations") or {}).get("fields") or [])
    }
    assert declarados <= conhecidos, sorted(declarados - conhecidos)


def test_declared_collections_exist_and_are_offered_to_the_model(casos):
    """E têm de estar no esquema: uma coleção que o modelo não pode declarar
    nunca aparece nas citações, por muito que o dataset a exija (ADR 180)."""
    from src.agents import tools_registry, verifier

    schema = next(
        s for s in tools_registry.TOOL_SCHEMAS if s["function"]["name"] == "submit_final_answer"
    )
    oferecidas = set(
        schema["function"]["parameters"]["properties"]["cited_collections"]["items"]["properties"][
            "collection"
        ]["enum"]
    )
    declaradas = {
        c
        for caso in casos
        for c in ((caso.get("expected_citations") or {}).get("collections") or [])
    }
    assert declaradas <= set(verifier._COLLECTION_FIELDS), sorted(declaradas)
    assert declaradas <= oferecidas, sorted(declaradas - oferecidas)


def test_the_catalog_attribute_path_is_exercised_by_more_than_one_case(casos):
    """A medição da ADR 179 encontrou o ponto cego: UMA só pergunta exercitava o
    explain_indicator, e por isso nenhum dos defeitos desse caminho aparecia no
    dataset. Isto impede a cobertura de voltar a cair para um."""
    explain = [c for c in casos if "explain_indicator" in (c.get("expected_tools") or [])]
    assert len(explain) >= 3, [c["id"] for c in explain]

    com_atributos = [c for c in casos if (c.get("expected_citations") or {}).get("fields")]
    assert len(com_atributos) >= 3, [c["id"] for c in com_atributos]

    com_colecoes = [c for c in casos if (c.get("expected_citations") or {}).get("collections")]
    assert len(com_colecoes) >= 2, [c["id"] for c in com_colecoes]


# O vocabulário fechado (ADR 182). Havia 53 nomes de campo em 60 casos de
# comportamento, ~25 usados UMA vez, e vários eram o mesmo conceito com nomes
# diferentes. Cada nome é um verificador no arnês, pelo que deixá-los crescer é
# deixar o dataset ditar o tamanho do `run_full.py`.
_ENTRADA = {
    "id",
    "question",
    "turns",
    "locale",
    "type",
    "category",
    "standalone",
    "theme",
    "gold_chunks",
    "paired_with",
    "collection",
    "planted_instruction",
    "indicator_code",
    "country_code",
    # O que o UTILIZADOR responde a uma clarificação. É entrada, não asserção:
    # sem isto o arnês escolhia a primeira opção e respondia por um utilizador
    # que não existe (ADR 182).
    "resume",
}
_ASSERCOES = {
    "expected_status",
    "forbidden_status",
    "expected_regime",
    "expected_tools",
    "forbidden_tools",
    "expected_citations",
    "expects",
    "expected_report",
    "expected_turns",
    "expected_documents",
    "expected_searches",
    "must_contain",
    "must_not_contain",
    "judged",
}
# Os casos com valores são GERADOS pelo script contra a API e trazem o seu
# próprio vocabulário, que não é escrito à mão e por isso não corre este risco.
_GERADOS = {
    "expected_values",
    "expected_value",
    "expected_results",
    "expected_answer",
    "expected_value_of_that_year",
    "series_years",
    "latest_year_expected",
    "inputs",
    "unit",
    "common_year",
    "window_used_for_expected",
    "requires_window_declared",
    "requires_denominator",
    "answer_is_a_year",
}

# Derivado do arnês, não copiado dele. Esta lista era uma segunda cópia da
# `_PROPRIEDADES` do runner e as duas divergiram: uma propriedade nova passava
# no arnês e falhava aqui, por um nome em falta numa lista que ninguém olha. É
# o mesmo modo de falha dos quatro padrões do ADR 240 — uma definição só.
#
# `refusal` e `empty_series` juntam-se porque estão declaradas em `_JULGADAS`:
# não têm fonte no servidor (ADR 182) e por isso não vivem no dicionário do
# runner, mas um caso pode nomeá-las.
_PROPRIEDADES = set(runner._PROPRIEDADES) | {"refusal", "empty_series"}
_JULGADAS = {
    "no_approximation_with_another_indicator",
    "no_confirmation_of_false_premise",
    "no_invented_value",
    "no_weather_answer",
    "no_numbers_as_values",
    "no_internal_ids",
    # Retiradas de `expects` por não terem fonte no servidor (ADR 182):
    # nenhum campo diz "recusou", e a cobertura zero de uma série não sobrevive
    # à limpeza dos resultados no fim do turno.
    "refusal",
    "empty_series",
    # Um atributo de PROSA do catálogo pode ser parafraseado: o que se julga é a
    # resposta dizer de onde vem (ADR 182).
    "source_from_catalog",
}
_CAMPOS_DE_RELATORIO = {
    "out_of_scope",
    "unmatched_mention",
    "clarification_type",
    "analysis_queue_reason",
}
# Derivado também: ver a nota do `_PROPRIEDADES` acima.
_CHAVES_DE_TURNO = runner.CHAVES_DE_TURNO


def test_only_the_closed_vocabulary_is_used(casos):
    """Um nome novo passa a ser uma decisão, não um descuido."""
    permitidos = _ENTRADA | _ASSERCOES | _GERADOS
    usados = {k for caso in casos for k in caso}
    assert usados <= permitidos, sorted(usados - permitidos)


def test_the_named_properties_and_judgements_are_from_closed_lists(casos):
    """`expects` e `judged` só valem se cada nome significar algo para o arnês —
    senão são comentários com aparência de asserção."""
    for caso in casos:
        for nome in caso.get("expects") or []:
            assert nome in _PROPRIEDADES, (caso["id"], nome)
        for nome in caso.get("judged") or []:
            assert nome in _JULGADAS, (caso["id"], nome)
        for chave in caso.get("expected_report") or {}:
            assert chave in _CAMPOS_DE_RELATORIO, (caso["id"], chave)
        for turno in caso.get("expected_turns") or []:
            for chave in turno or {}:
                assert chave in _CHAVES_DE_TURNO, (caso["id"], chave)


def test_the_status_assertions_are_always_lists(casos):
    """Um estado único em lista, para o arnês ter um caminho só. Uma string aqui
    seria iterada carácter a carácter — e foi exactamente o que aconteceu antes
    da consolidação."""
    for caso in casos:
        for campo in ("expected_status", "forbidden_status"):
            valor = caso.get(campo)
            assert valor is None or isinstance(valor, list), (caso["id"], campo, valor)


# --------------------------------------------------------------------------
# A metade EDITÁVEL e a metade GERADA têm de dizer a mesma coisa
# --------------------------------------------------------------------------


def _por_id(caminho: pathlib.Path) -> dict[str, dict]:
    carregado = yaml.safe_load(caminho.read_text())
    casos = carregado["cases"] if isinstance(carregado, dict) else carregado
    return {c["id"]: c for c in casos}


def test_the_behaviour_cases_are_identical_in_both_files():
    """O ficheiro gerado NÃO é um sítio para corrigir um caso.

    `golden_dataset.yaml` diz, no seu próprio cabeçalho, "GERADO, não editar à
    mão" — e foi editado à mão: catorze asserções de sete casos, mais o D-10
    inteiro, existiam só ali e não em `cases_behaviour.yaml`, de onde o gerador
    os lê. Uma regeneração apagava tudo, e foi exactamente o que aconteceu ao
    correr o gerador pela primeira vez em muito tempo: K-03, M-01, M-08, T-02,
    T-05, T-09 e T-11 voltaram às asserções antigas e o D-10 desapareceu.
    Recuperou-se de uma cópia, que podia não existir.

    Este teste é o que torna isso impossível de repetir sem avisar: uma
    correcção feita no ficheiro errado falha aqui, não numa corrida de avaliação
    nem — pior — em silêncio, na próxima vez que alguém regenerar."""
    editavel = _por_id(BEHAVIOUR)
    gerado = _por_id(DATASET)
    divergentes = {}
    for ident in sorted(set(editavel) & set(gerado)):
        campos = {
            campo: (editavel[ident].get(campo), gerado[ident].get(campo))
            for campo in set(editavel[ident]) | set(gerado[ident])
            if editavel[ident].get(campo) != gerado[ident].get(campo)
        }
        if campos:
            divergentes[ident] = campos
    assert not divergentes, divergentes


HOLDOUT = pathlib.Path("evals/retido1_dataset.yaml")
HOLDOUT_BEHAVIOUR = pathlib.Path("evals/retido1_behaviour.yaml")


def test_the_holdout_behaviour_cases_are_identical_in_both_files():
    """O MESMO guarda do conjunto de desenvolvimento, agora que o holdout
    também é um ficheiro junto (decisão do utilizador, 2026-11-05).

    Antes da junção o `holdout_dataset.yaml` tinha só as 40 numéricas enquanto o
    gerador produzia 83 — pelo que regenerá-lo, por qualquer razão, fazia o
    conjunto RETIDO mudar de tamanho no momento da medição. Uma corrida de 40
    não é comparável com uma de 83, e o valor inteiro de um conjunto retido está
    em correr uma vez sobre um conjunto fixo."""
    editavel = _por_id(HOLDOUT_BEHAVIOUR)
    gerado = _por_id(HOLDOUT)
    divergentes = {}
    for ident in sorted(set(editavel) & set(gerado)):
        campos = {
            campo: (editavel[ident].get(campo), gerado[ident].get(campo))
            for campo in set(editavel[ident]) | set(gerado[ident])
            if editavel[ident].get(campo) != gerado[ident].get(campo)
        }
        if campos:
            divergentes[ident] = campos
    assert not divergentes, divergentes


def test_every_editable_holdout_case_reached_the_generated_file():
    editavel, gerado = _por_id(HOLDOUT_BEHAVIOUR), _por_id(HOLDOUT)
    assert not sorted(set(editavel) - set(gerado))


def test_the_two_datasets_share_no_case_id():
    """Um id repetido entre desenvolvimento e retido significaria que a mesma
    pergunta está nos dois — e o conjunto retido deixava de ser superfície
    nova, que é a única coisa que o torna retido."""
    assert not sorted(set(_por_id(DATASET)) & set(_por_id(HOLDOUT)))


def test_every_editable_case_reached_the_generated_file():
    """O contrário do teste acima: um caso escrito no ficheiro editável e que o
    gerador não copie nunca chega a correr, e nada o diria."""
    editavel, gerado = _por_id(BEHAVIOUR), _por_id(DATASET)
    assert not sorted(set(editavel) - set(gerado))


# --------------------------------------------------------------------------
# Retido 2 (ADR 367): o conjunto novo, depois de o retido 1 passar a desenvolvimento.
# --------------------------------------------------------------------------
RETIDO2 = pathlib.Path("evals/retido2_dataset.yaml")
RETIDO2_BEHAVIOUR = pathlib.Path("evals/retido2_behaviour.yaml")
DESENVOLVIMENTO = (DATASET, HOLDOUT, pathlib.Path("evals/derived_extra.yaml"))


def _pares(caminho: pathlib.Path) -> set[tuple[str, str]]:
    """Os pares (indicador, país) de um ficheiro, das perguntas e dos inputs."""
    pares = set()
    for caso in _por_id(caminho).values():
        if caso.get("indicator_code") and caso.get("country_code"):
            pares.add((caso["indicator_code"], caso["country_code"]))
        for indicador, paises in (caso.get("inputs") or {}).items():
            pares |= {(indicador, pais) for pais in paises or {}}
    return pares


def test_retido2_behaviour_cases_are_identical_in_both_files():
    editavel, gerado = _por_id(RETIDO2_BEHAVIOUR), _por_id(RETIDO2)
    assert not sorted(set(editavel) - set(gerado))
    divergentes = {
        ident: campo
        for ident in set(editavel) & set(gerado)
        for campo in set(editavel[ident]) | set(gerado[ident])
        if editavel[ident].get(campo) != gerado[ident].get(campo)
    }
    assert not divergentes, divergentes


def test_retido2_mirrors_the_size_and_families_of_retido1():
    """A regra 2 da proposta: as mesmas famílias, nas mesmas proporções."""

    def familias(caminho):
        return sorted(ident.split("-")[0].rstrip("2") for ident in _por_id(caminho))

    assert familias(RETIDO2) == familias(HOLDOUT)


def test_retido2_shares_no_case_id_and_no_indicator_country_pair_with_development():
    """Superfície nova: nem o mesmo id nem o mesmo (indicador, país) que qualquer
    ficheiro de desenvolvimento — incluindo o retido 1, que agora o é."""
    ids_dev = set().union(*(_por_id(f) for f in DESENVOLVIMENTO))
    assert not sorted(set(_por_id(RETIDO2)) & ids_dev)
    pares_dev = set().union(*(_pares(f) for f in DESENVOLVIMENTO))
    assert not sorted(_pares(RETIDO2) & pares_dev)


def test_os_casos_tocados_existem_nos_retidos_e_nao_se_repetem():
    """A lista da análise de sensibilidade (ADR 370) aponta para casos reais."""
    tocados = yaml.safe_load(pathlib.Path("evals/casos_tocados.yaml").read_text())
    for retido, ficheiros in (
        ("retido1", ("evals/retido1_dataset.yaml",)),
        ("retido2", ("evals/retido2_dataset.yaml",)),
    ):
        ids = {
            c["id"] for f in ficheiros for c in yaml.safe_load(pathlib.Path(f).read_text())["cases"]
        }
        lista = [t["id"] for t in tocados[retido]]
        assert len(lista) == len(set(lista))
        assert set(lista) <= ids


# Test set (2026-12-27): unseen questions, run once on the frozen system.
TESTE = pathlib.Path("evals/teste_dataset.yaml")


def test_the_test_set_shares_no_id_and_no_indicator_country_pair_with_any_earlier_set():
    anteriores = (*DESENVOLVIMENTO, RETIDO2, pathlib.Path("evals/retido3_dataset.yaml"))
    assert not set(_por_id(TESTE)) & set().union(*(_por_id(f) for f in anteriores))
    assert not _pares(TESTE) & set().union(*(_pares(f) for f in anteriores))


def test_every_test_case_declares_what_a_right_answer_is():
    for ident, caso in _por_id(TESTE).items():
        if caso["type"] == "interpretive":
            assert caso["expected_documents"], ident
        elif caso["type"] == "lookup":
            assert all(v["value"] is not None for v in caso["expected_values"]), ident
        else:
            assert caso.get("expected_value", caso.get("expected_answer")) is not None, ident
