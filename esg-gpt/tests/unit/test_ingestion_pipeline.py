"""Estágios do pipeline de ingestão (Fase 4).

Sem PDFs no corpus, o que se pode testar honestamente é a composição: ids
determinísticos, a janela das folhas, a ordem do contexto e a validação de
metadados. O carregamento de PDF fica por verificar até existirem os
ficheiros reais — declarado, não fingido com um PDF sintético, que não
representaria a hierarquia de secções do corpus verdadeiro.
"""

import pytest

from src.ingestion import pipeline, vocab

_PARAGRAFO = (
    "A exposição média anual da população a partículas finas manteve-se acima "
    "do limiar recomendado pela Organização Mundial de Saúde na maioria dos "
    "países analisados, com variações regionais assinaláveis ao longo do "
    "período considerado neste relatório. "
) * 3

_MANIFEST = {
    "file": "a.pdf",
    "title": "Relatório",
    "source_url": "https://exemplo/a.pdf",
    "publication_date": "2023-05-01",
}


def _folha(chunk_id: str, texto: str, *, parent: str = "s1", pos: int = 0) -> pipeline.Chunk:
    return pipeline.Chunk(
        chunk_id=chunk_id,
        text=texto,
        metadata={"parent_id": parent, "section_position": pos},
    )


def test_chunk_ids_are_deterministic():
    """É isto que torna a reingestão um upsert e não uma duplicação."""
    assert pipeline.chunk_id_for("a.pdf", 3) == pipeline.chunk_id_for("a.pdf", 3)
    assert pipeline.chunk_id_for("a.pdf", 3) != pipeline.chunk_id_for("a.pdf", 4)
    assert pipeline.chunk_id_for("a.pdf", 3) != pipeline.chunk_id_for("b.pdf", 3)


def test_extraction_debris_is_reported_not_indexed():
    """Uma página que a extração reduziu a números soltos não é conteúdo. O
    que a distingue de uma frase curta real é a prosa, não o comprimento
    (ADR 125)."""
    chunks, rejeitados, _ = pipeline.chunk_document("Tabela 3\n\n12.4\n\n8.1\n\n2022", "a.pdf")

    assert chunks == []
    assert len(rejeitados) == 1
    assert rejeitados[0]["reason"] == "sem prosa suficiente"
    assert rejeitados[0]["source_file"] == "a.pdf"


def test_a_real_paragraph_produces_leaves_within_the_window():
    chunks, _, _ = pipeline.chunk_document(_PARAGRAFO * 4, "a.pdf")

    assert chunks
    for c in chunks:
        assert pipeline.estimate_tokens(c.text) <= pipeline.MAX_LEAF_TOKENS


def test_a_short_real_sentence_alone_in_its_section_is_kept():
    """Medido no PDF real: quatro frases completas de 26 a 46 tokens eram a
    única folha da sua secção. Fundi-las atravessaria a fronteira de secção;
    descartá-las perdia conteúdo. Ficam curtas e indexadas (ADR 125)."""
    frase = (
        "O quadro de planeamento urbano existe, mas o processo continua "
        "centralizado e não responde aos riscos climáticos das cidades."
    )
    chunks, rejeitados, _ = pipeline.chunk_document(frase, "a.pdf")

    assert rejeitados == []
    assert len(chunks) == 1
    assert pipeline.estimate_tokens(chunks[0].text) < pipeline.MIN_LEAF_TOKENS


def test_a_short_tail_is_merged_into_its_section_neighbour():
    documento = _PARAGRAFO * 4 + "\n\nNota final breve sobre o tema tratado acima."
    chunks, rejeitados, fundidos = pipeline.chunk_document(documento, "a.pdf")

    assert rejeitados == []
    assert all(pipeline.estimate_tokens(c.text) <= pipeline.MAX_LEAF_TOKENS for c in chunks)
    texto_todo = " ".join(c.text for c in chunks)
    assert "Nota final breve" in texto_todo, "o fragmento entrou no índice, fundido ou não"
    for f in fundidos:
        assert f["para"] in {"anterior", "seguinte"}


def test_leaves_end_on_a_sentence_boundary():
    """A folha é a unidade embebida E a unidade citada: uma frase cortada a
    meio degrada o vetor e produz uma citação mutilada. Um divisor por
    tokens falhava isto em 4 de 5 folhas (ADR 121)."""
    chunks, _, _ = pipeline.chunk_document(_PARAGRAFO * 40, "a.pdf")

    assert len(chunks) > 1, "o documento tem de ser grande para forçar cortes"
    for c in chunks:
        assert c.text.rstrip().endswith((".", "!", "?")), c.text[-80:]


@pytest.mark.asyncio
async def test_the_context_is_prefixed_before_the_excerpt():
    """O contexto vem primeiro porque é ele que diz de onde o excerto veio —
    um parágrafo solto não o diz, e com fontes que se sobrepõem no tema é
    isso que separa o excerto certo do parecido (ADR 52)."""

    async def descrever(cabecalho, seccao, excerto):
        return "Relatório X, secção sobre qualidade do ar."

    [chunk] = await pipeline.contextualize([_folha("c1", "O valor subiu.")], _MANIFEST, descrever)

    assert chunk.embedding_text.startswith("Relatório X")
    assert chunk.embedding_text.endswith("O valor subiu.")


@pytest.mark.asyncio
async def test_a_failed_context_leaves_the_chunk_indexable():
    """Um excerto sem contexto é pior indexado, não perdido."""

    async def descrever(cabecalho, seccao, excerto):
        raise RuntimeError("modelo indisponível")

    [chunk] = await pipeline.contextualize([_folha("c1", "O valor subiu.")], _MANIFEST, descrever)

    assert chunk.context == ""
    assert chunk.embedding_text == "O valor subiu."


@pytest.mark.asyncio
async def test_the_document_identity_is_asserted_from_the_manifest():
    """Medido (ADR 129): dada só a secção, o modelo inventou um título de
    relatório num excerto em cinco. O que é curado afirma-se."""
    visto = {}

    async def descrever(cabecalho, seccao, excerto):
        visto["cabecalho"] = cabecalho
        return "ok"

    await pipeline.contextualize([_folha("c1", "texto")], _MANIFEST, descrever)

    assert "Relatório" in visto["cabecalho"]
    assert "2023-05-01" in visto["cabecalho"]


@pytest.mark.asyncio
async def test_the_excerpt_is_situated_against_its_own_section():
    """A secção substitui o documento inteiro: com a quota do deployment, o
    documento por excerto tornava os relatórios grandes impossíveis de
    ingerir (ADR 129). As irmãs da MESMA secção entram; as de outra, não."""
    vistas = []

    async def descrever(cabecalho, seccao, excerto):
        vistas.append(seccao)
        return "ok"

    folhas = [
        _folha("c1", "Primeira folha.", parent="s1", pos=0),
        _folha("c2", "Segunda folha.", parent="s1", pos=1),
        _folha("c3", "Outra secção.", parent="s2", pos=0),
    ]
    await pipeline.contextualize(folhas, _MANIFEST, descrever)

    assert "Primeira folha." in vistas[0] and "Segunda folha." in vistas[0]
    assert "Outra secção." not in vistas[0]
    assert vistas[2] == "Outra secção."


def test_metadata_outside_the_vocabulary_is_rejected(monkeypatch):
    """País e tema nunca são texto livre: um valor inventado tornaria a
    filtragem por metadados silenciosamente incompleta."""
    monkeypatch.setattr(vocab, "COUNTRIES", ["PRT", "BRA"])
    monkeypatch.setattr(vocab, "THEMES", ["Emissions"])

    chunks, problemas = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {**_MANIFEST, "countries": ["Atlantida"], "themes": ["Emissions"]},
    )

    assert chunks == []
    assert problemas[0]["problemas"] == [{"campo": "countries", "valor": "Atlantida"}]


def test_manifest_metadata_reaches_every_chunk(monkeypatch):
    monkeypatch.setattr(vocab, "COUNTRIES", ["PRT"])
    monkeypatch.setattr(vocab, "THEMES", ["Emissions"])

    chunks, problemas = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x", metadata={"position": 0})],
        {**_MANIFEST, "countries": ["PRT"], "themes": ["Emissions"]},
    )

    assert problemas == []
    assert chunks[0].metadata["countries"] == ["PRT"]
    assert chunks[0].metadata["title"] == "Relatório"
    assert chunks[0].metadata["position"] == 0


def test_the_report_records_what_was_rejected_and_with_which_models():
    relatorio = pipeline.build_report(
        documentos=2,
        chunks=[pipeline.Chunk(chunk_id="c1", text="x")],
        rejeitados=[{"source_file": "a.pdf", "reason": "abaixo do mínimo"}],
        modelo_denso="text-embedding-3-small",
        modelo_esparso=pipeline.SPARSE_MODEL,
        colecao="esg_corpus_v1",
    )

    assert relatorio["documents"] == 2
    assert relatorio["chunks"] == 1
    assert relatorio["rejected_count"] == 1
    assert relatorio["dense_model"] == "text-embedding-3-small"


def test_every_leaf_carries_its_section():
    """Sem isto, a árvore era construída e deitada fora, e a folha chegava ao
    índice sem saber a que secção pertence (ADR 122)."""
    documento = "\n\n".join(_PARAGRAFO * 4 for _ in range(4))
    chunks, _, _ = pipeline.chunk_document(documento, "a.pdf")

    assert len({c.metadata["parent_id"] for c in chunks}) > 1, "documento com várias secções"
    for c in chunks:
        assert c.metadata["parent_id"]
        assert c.metadata["section_position"] >= 0


def test_section_ids_survive_reingestion():
    """O `node_id` do llama-index é um uuid aleatório por corrida; se fosse
    ele a ir para o payload, reingerir o mesmo corpus dava secções novas."""
    documento = "\n\n".join(_PARAGRAFO * 4 for _ in range(4))

    primeira, _, _ = pipeline.chunk_document(documento, "a.pdf")
    segunda, _, _ = pipeline.chunk_document(documento, "a.pdf")

    assert [c.metadata for c in primeira] == [c.metadata for c in segunda]


def test_the_same_section_ordinal_differs_between_documents():
    """A `section_position` só é única DENTRO de uma secção — é por isso que a
    expansão de vizinhos tem de filtrar por source_file E parent_id."""
    documento = "\n\n".join(_PARAGRAFO * 4 for _ in range(4))

    a, _, _ = pipeline.chunk_document(documento, "a.pdf")
    b, _, _ = pipeline.chunk_document(documento, "b.pdf")

    assert {c.metadata["parent_id"] for c in a}.isdisjoint({c.metadata["parent_id"] for c in b})


def test_section_ids_do_not_shift_when_the_window_changes(monkeypatch):
    """Mesma garantia que a `posicao`: apertar a janela de aceitação não pode
    renomear as secções das folhas que continuam a passar."""
    documento = "\n\n".join(_PARAGRAFO * 4 for _ in range(4))
    antes, _, _ = pipeline.chunk_document(documento, "a.pdf")

    monkeypatch.setattr(pipeline, "MIN_LEAF_TOKENS", 120)
    depois, _, _ = pipeline.chunk_document(documento, "a.pdf")

    por_id = {c.chunk_id: c.metadata for c in antes}
    for c in depois:
        assert c.metadata == por_id[c.chunk_id]


def test_the_vocabulary_is_no_longer_a_no_op():
    """Listas vazias faziam o `enrich` aceitar qualquer metadado — validar
    contra nada é pior do que não validar, porque parece que valida."""
    assert vocab.THEMES and vocab.COUNTRIES
    assert len(vocab.THEMES) == len(set(vocab.THEMES)), "tema repetido entre pilares"
    assert vocab.MULTI not in vocab.THEMES


def test_every_theme_belongs_to_exactly_one_pillar():
    for tema in vocab.THEMES:
        assert vocab.pillar_of(tema) in {"environment", "social", "governance"}
    assert vocab.pillar_of("nao_existe") is None


def test_an_invented_country_code_is_rejected():
    chunks, problemas = pipeline.enrich(
        [pipeline.Chunk(chunk_id="x", text="t")],
        {**_MANIFEST, "countries": ["XXX"], "themes": [vocab.THEMES[0]]},
    )

    assert chunks == []
    assert problemas[0]["problemas"] == [{"campo": "countries", "valor": "XXX"}]


def test_a_document_can_speak_of_several_countries_and_themes(monkeypatch):
    """A anotação é por documento, não por excerto: um CCDR fala de vários
    temas e o curador não etiqueta parágrafo a parágrafo (ADR 124)."""
    monkeypatch.setattr(vocab, "COUNTRIES", ["BRA", "ARG"])
    monkeypatch.setattr(vocab, "THEMES", ["emissions", "energy"])

    chunks, problemas = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {**_MANIFEST, "countries": ["BRA", "ARG"], "themes": ["emissions", "energy"]},
    )

    assert problemas == []
    assert chunks[0].metadata["countries"] == ["BRA", "ARG"]
    assert chunks[0].metadata["themes"] == ["emissions", "energy"]


def test_a_single_value_is_accepted_as_a_list_of_one(monkeypatch):
    monkeypatch.setattr(vocab, "COUNTRIES", ["BRA"])
    monkeypatch.setattr(vocab, "THEMES", ["emissions"])

    chunks, _ = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {**_MANIFEST, "countries": "BRA", "themes": "emissions"},
    )

    assert chunks[0].metadata["countries"] == ["BRA"]


def test_multi_is_accepted_for_the_theme_as_well_as_the_country():
    """O documento transversal (capítulo do WDR) não tem um tema só — e antes
    da ADR 124 essa saída existia para o país mas não para o tema."""
    chunks, problemas = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {**_MANIFEST, "countries": [vocab.MULTI], "themes": [vocab.MULTI]},
    )

    assert problemas == []
    assert chunks[0].metadata["themes"] == [vocab.MULTI]


def test_a_missing_required_field_is_reported_not_dropped():
    """Antes, um documento sem data perdia o campo em silêncio: o filtro
    `if v is not None` deixava-o cair sem uma palavra no relatório."""
    chunks, problemas = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {"file": "a.pdf", "countries": ["PRT"], "themes": [vocab.THEMES[0]]},
    )

    assert chunks == []
    em_falta = {p["campo"] for p in problemas[0]["problemas"]}
    assert {"title", "source_url", "publication_date"} <= em_falta


def test_the_pillar_is_derived_not_declared(monkeypatch):
    chunks, _ = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {**_MANIFEST, "countries": ["PRT"], "themes": ["emissions", "education"]},
    )

    assert chunks[0].metadata["pillars"] == ["environment", "social"]


def test_the_publication_date_reaches_the_payload_as_a_string():
    """O yaml devolve `2023-05-01` como datetime.date, que não é JSON."""
    import datetime

    chunks, _ = pipeline.enrich(
        [pipeline.Chunk(chunk_id="c1", text="x")],
        {
            **_MANIFEST,
            "publication_date": datetime.date(2023, 5, 1),
            "countries": ["PRT"],
            "themes": [vocab.THEMES[0]],
        },
    )

    assert chunks[0].metadata["publication_date"] == "2023-05-01"


def test_a_running_header_is_stripped_from_every_page():
    """Medido no CCDR de Cabo Verde: a maqueta foi reutilizada e cada página
    trazia "West Bank and Gaza...". 42% das folhas seriam embebidas a
    afirmar que falam da Palestina (ADR 126)."""
    paginas = [f"Cabeçalho Errado\nConteúdo distinto da página {i}." for i in range(10)]

    limpas, removidas = pipeline._strip_running_lines(paginas)

    assert removidas == ["Cabeçalho Errado"]
    assert all("Cabeçalho Errado" not in p for p in limpas)
    assert all(f"página {i}" in limpas[i] for i in range(10))


def test_body_text_that_repeats_a_little_is_not_stripped():
    """O limiar existe para não confundir uma frase recorrente com maqueta."""
    paginas = [f"Texto único {i}." for i in range(10)]
    paginas[0] += "\nFrase que aparece duas vezes."
    paginas[1] += "\nFrase que aparece duas vezes."

    _, removidas = pipeline._strip_running_lines(paginas)

    assert removidas == []


def test_a_short_document_keeps_everything():
    """Com poucas páginas não há como distinguir maqueta de conteúdo, e na
    dúvida não se remove."""
    paginas = ["Mesma linha.", "Mesma linha."]

    limpas, removidas = pipeline._strip_running_lines(paginas)

    assert removidas == []
    assert limpas == paginas


def test_a_reference_line_is_stripped_and_the_prose_kept():
    """Medido no corpus (ADR 147): o excerto mais instrutivo é MISTO — dois
    parágrafos sobre gestão de catástrofes seguidos de notas de rodapé
    bibliográficas. Descartá-lo perdia a prosa; mantê-lo inteiro punha
    bibliografia em 1.º lugar numa pesquisa."""
    misto = (
        "Currently, the National Disaster Management Centre is responsible.\n"
        "However, recent floods have shown its limited capacity.\n"
        "60 For details see Ballon, P., Cuesta, J., and Bridgman, G. 2022. "
        '"Multidimensional Exclusion."'
    )

    limpo, removidas = pipeline.strip_reference_lines(misto)

    assert removidas == 1
    assert "Ballon" not in limpo
    assert "National Disaster Management Centre" in limpo
    assert "recent floods" in limpo


def test_prose_citing_a_source_inline_is_untouched():
    """ "(Kaliszewski e Jabłoński 2022)" não tem o formato "Apelido, I." — é
    por isso que o texto corrido sobrevive à regra."""
    prosa = (
        "Due to the ban on deforestation, re/afforestation is irreversible "
        "(Kaliszewski and Jablonski 2022). The one-off rate is PLN 16,059/ha."
    )

    limpo, removidas = pipeline.strip_reference_lines(prosa)

    assert removidas == 0
    assert limpo == prosa


def test_a_pure_bibliography_chunk_is_left_empty():
    """Vazio, cai depois no filtro de prosa e é rejeitado com motivo — não
    desaparece em silêncio."""
    bibliografia = (
        'Slowik, P., C. Araujo, and C. Facanha. 2019. "International Evaluation." ICCT.\n'
        "Hallegatte, S., J. Rentschler. 2019. Lifelines: The Resilient Infrastructure Opportunity."
    )

    limpo, removidas = pipeline.strip_reference_lines(bibliografia)

    assert removidas == 2
    assert limpo == ""


def test_a_line_with_a_year_but_no_citation_format_survives():
    """Um ano sozinho não faz de uma frase uma referência."""
    frase = "Emissions fell sharply between 2019 and 2022 across the region."

    assert pipeline.strip_reference_lines(frase)[1] == 0


def test_a_doi_split_across_lines_is_still_stripped():
    """A extração de PDF parte as referências: "Global Change Biology 27"
    numa linha e "(23): 6025-58. doi:10.1111/gcb.15873." na seguinte, sem
    ano em nenhuma. Um DOI basta por si — não aparece em prosa."""
    partida = "Global Change Biology 27\n(23): 6025-58. doi:10.1111/gcb.15873.\nPower"

    limpo, removidas = pipeline.strip_reference_lines(partida)

    assert removidas == 1
    assert "doi:" not in limpo


def test_prose_with_a_url_and_a_year_survives():
    """A primeira versão desta regra apagava isto: URL mais ano bastavam. É
    prosa, e apagá-la seria perder conteúdo para limpar ruído."""
    prosa = "O relatório está em https://exemplo.org e descreve a evolução desde 2010."

    assert pipeline.strip_reference_lines(prosa)[1] == 0


# ADR 345 — o título da secção de cada folha, lido da numeração no corpo.
def test_numbered_headings_are_found_and_footnotes_are_not():
    from src.ingestion import pipeline

    texto = "\n".join(
        [
            "Executive summary text.",
            "4.1. Curbing illegal deforestation and boosting agricultural productivity",
            "Body sentence about deforestation.",
            "7 See https://example.org for the definition.",
            "4. Soil erosion adaptation. Historical erosion risk maps show more.",
            "CHAPTER 6: MAKING IT ALL HAPPEN 41",
            "1. Angola’s Climate and",
            "Development Challenge",
        ]
    )
    titulos = [t for _, t in pipeline.section_headings(texto)]
    assert titulos == [
        "4.1. Curbing illegal deforestation and boosting agricultural productivity",
        "CHAPTER 6: MAKING IT ALL HAPPEN",
        "1. Angola’s Climate and Development Challenge",
    ]


def test_a_leaf_takes_the_last_heading_before_it():
    from src.ingestion import pipeline

    titulos = [(10, "1. A"), (50, "1.1. B")]
    assert pipeline._titulo_da_posicao(5, titulos) == ""
    assert pipeline._titulo_da_posicao(10, titulos) == "1. A"
    assert pipeline._titulo_da_posicao(70, titulos) == "1.1. B"
    assert pipeline._titulo_da_posicao(None, titulos) == ""


def test_the_context_cache_key_changes_when_the_text_changes():
    """ADR 346: o mesmo chunk_id com outro texto não pode reaproveitar o contexto."""
    from src.ingestion import pipeline, run

    a = pipeline.Chunk(chunk_id="c1", text="tantalum and lithium deposits")
    b = pipeline.Chunk(chunk_id="c1", text="education systems can also help")
    assert run.cache_key(a) != run.cache_key(b)
    assert run.cache_key(a) == run.cache_key(pipeline.Chunk(chunk_id="c1", text=a.text))
