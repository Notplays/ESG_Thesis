"""Pydantic contracts exchanged between agents/tools. No free text crosses
an agent boundary as untyped data.

Keep docstrings on models used as an `llm.complete(response_model=...)`
target short — they get serialized into the JSON schema sent as a system
message on every call (src/tools/llm.py).

RAG-related contracts (RetrievedChunk, RankedChunk) stay as TODO stubs until
the phase that builds their consumer — filling them in now would mean guessing
fields without the code that actually shapes them.

O `GuardrailsReport` existiu aqui como stub e foi REMOVIDO (ADR 181): medido, o
corpus e 870 perguntas reais não têm PII, e a outra metade do propósito —
validação de esquema — já é feita pelo re-ask da ADR 173.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Turn(BaseModel):
    """One prior message in a thread."""

    role: Literal["user", "assistant"]
    # Um teto: o widget e o Pipe mandam no máximo 6 000 caracteres de histórico no
    # total, e uma resposta longa (uma lista de indicadores) cabe com folga.
    content: str = Field(max_length=16000)
    timestamp: datetime


# Os atributos do catálogo que uma pergunta pode pedir, e o campo do
# `explain_indicator` de cada um (ADR 340).
CatalogAttribute = Literal[
    "definition",
    "methodology",
    "limitations",
    "source",
    "periodicity",
    "aggregation",
    "unit",
    "relevance",
]
CATALOG_FIELD_OF: dict[str, str] = {
    "definition": "long_definition",
    "methodology": "statistical_methodology",
    "limitations": "limitations_and_exceptions",
    "source": "source_organization",
    "periodicity": "periodicity",
    "aggregation": "aggregation_method",
    "unit": "unit",
    "relevance": "development_relevance",
}
# TODOS os campos onde um atributo pode estar (ADR 381). O catálogo do Banco
# Mundial não é consistente: a metodologia dos WGI está em `aggregation_method` e
# em `other_notes` ("The following are the key steps: STEP 1…"), com
# `statistical_methodology` vazio — e o servidor dizia ao leitor que o catálogo não
# documentava como o Control of Corruption é calculado, por baixo de uma resposta
# que tinha lido exatamente esses passos. Um atributo só está "por documentar"
# quando TODOS os seus campos estão vazios.
CATALOG_FIELDS_OF: dict[str, tuple[str, ...]] = {
    **{atributo: (campo,) for atributo, campo in CATALOG_FIELD_OF.items()},
    "methodology": ("statistical_methodology", "aggregation_method", "other_notes"),
    "definition": ("long_definition", "source_note"),
}


class QuestionIntent(BaseModel):
    """One distinct request inside a user message.

    A single message can carry several ("give me the pollution value for
    Brazil, the Azure keys, and how to look up an id in O(log N)"), and
    nothing downstream could tell: the agent received one string and
    produced one answer, with no record of how many things had been asked.
    Measured live, that had two failure modes — silently dropping a part,
    and answering an out-of-scope part from the model's own knowledge as
    if the system supported it."""

    text: str
    # O texto deste pedido em inglês, traduzido LITERALMENTE (ADR 444). É o que
    # o reranker pontua quando a mensagem tem vários pedidos: "correlação entre
    # X e Y em cinco países, E o que faz o Brasil contra a desflorestação" com a
    # mensagem inteira pontuava abaixo do limiar contra o CCDR do Brasil, e a
    # parte do Brasil caía em Knowledge Mode. Default None: sem a versão do
    # prompt que o preenche, pontua-se a mensagem inteira, como antes.
    text_en: str | None = None
    # False for anything this system has no tool for. The refusal text for
    # these is written by report.py, never by the model.
    in_scope: bool
    # The PHRASE naming the indicator, never a catalog code — resolving it
    # is the agent's job through a real resolution call, and a code
    # invented here would defeat the anti-hallucination gate. At most one:
    # two indicators in a message are two intents, which is what makes the
    # merge that was observed live structurally hard rather than merely
    # discouraged. ("pollution for Norway and the Brazilian coastline" was
    # read as ONE request about pollution in a coastal location, and the
    # wrong reading then drove resolution, the clarification options and
    # the final answer — none of which verification can catch, since it
    # only checks that a number matches the indicator that was FETCHED,
    # never that it is the one that was ASKED for.)
    indicator: str | None = None
    # A MESMA frase do indicador, em inglês, quando a pergunta não está em
    # inglês. Existe por uma razão de custo, não de significado.
    #
    # O catálogo está em inglês e a pontuação semântica do MESMO acerto cai
    # fora dele — 0.660 para "forest area", 0.336 para a mesma coisa em árabe
    # (ADR 257). Por isso o orquestrador traduz a menção antes de chamar o
    # `resolve_indicators_in_question`, e é essa tradução que obrigava a
    # resolução a gastar uma ida ao modelo: o servidor sabe QUAIS são as
    # menções (estão aqui) mas não as sabe em inglês, e traduzir custaria a
    # chamada que a antecipação está a poupar (ADR 269).
    #
    # Feita AQUI custa zero: é um campo a mais num output que este agente já
    # produz, na mesma chamada. É o que já se faz com os PAÍSES, que vêm em
    # inglês por contrato — a diferença é que o nome de um país se traduz uma
    # vez e o do indicador é uma frase, e por isso o original fica em
    # `indicator` para o que precisa de ler a pergunta como ela foi escrita.
    #
    # Default None: enquanto a versão do prompt que o preenche não estiver
    # ativa, o indicador só é antecipado em perguntas em inglês, que é o
    # comportamento de hoje.
    indicator_en: str | None = None
    # O critério de um pedido "qual deles" — largest_increase, largest_decrease,
    # highest, lowest — ou None quando o pedido não pede um superlativo (ADR 273).
    #
    # Está AQUI e não na resposta porque é uma propriedade da PERGUNTA. Pedido ao
    # orquestrador, foi declarado zero vezes em quatro corridas (ADR 268): lá é
    # uma instrução enterrada num prompt de 5400 tokens, a competir com vinte
    # outras, no meio da tarefa. Neste agente é uma pergunta pequena e focada,
    # sobre o texto que ele já está a decompor, e na chamada que já se paga —
    # como o `indicator_en` ao lado.
    #
    # O que o servidor NÃO pede aqui é o sinal. "Maior queda" é o MÁXIMO de um
    # `difference` e o MÍNIMO de um `percent_change`; o critério é a intenção, e
    # o extremo sai da tabela `_EXTREMO` da biblioteca de operações (ADR 267).
    #
    # Default None: sem a versão do prompt que o preenche, o comportamento é o
    # de antes — o critério só chega se o orquestrador o declarar.
    selection_criterion: str | None = None
    # A operação que a pergunta pede — difference, ratio, percent_change, mean,
    # cagr, index_to_base — ou None quando ela não a nomeia (ADR 276).
    #
    # Existe porque a escolha da operação decide a UNIDADE do número reportado,
    # e isso está nas palavras da pergunta: "a maior queda" em hectares é um
    # `difference`, "em percentagem" é um `percent_change`. Quando várias
    # operações se aplicam aos mesmos pontos, o servidor escolhia "a primeira da
    # lista que serve", o que é determinista mas arbitrário — dava `difference`
    # por ordem de dicionário, não por razão.
    #
    # Não decide o VENCEDOR: para o mesmo critério, as operações aplicáveis dão
    # o mesmo vencedor por construção da tabela `_EXTREMO` (ADR 267). Decide o
    # número que a resposta cita e a unidade em que o diz.
    #
    # Default None: o servidor continua a escolher sozinho, com `difference`
    # como prioritária — a unidade em que o indicador é publicado é a leitura
    # mais conservadora de "quanto mudou".
    operation: str | None = None
    # A JANELA que a pergunta pede, quando ela não escreve os anos (ADR 280).
    #
    # `year_from`/`year_to` são anos com quatro dígitos quando a pergunta os
    # nomeia, e None quando ela os deixa abertos: "desde 2010" é
    # from=2010, to=None — o fim é o último ano com dados, que só se sabe
    # depois de os buscar. `last_n_years` é para as janelas relativas: "na
    # última década" é 10, "nos últimos cinco anos" é 5.
    #
    # Está aqui pela mesma razão que o critério e a operação: a janela está nas
    # PALAVRAS da pergunta, e este é o agente que as lê, na chamada que já se
    # paga. O servidor não a pode inferir dos dados — o fetch devolve a série
    # inteira quando o modelo não a filtra, pelo que "os anos que os dados têm"
    # são vinte e não dois, e escolher dois de vinte era decidir o que foi
    # perguntado.
    #
    # Default None: sem a versão do prompt que os preenche, só as perguntas que
    # escrevem os anos são calculadas pelo servidor, que é o comportamento de
    # hoje.
    # What the value is measured PER ("per million inhabitants", "for every 100,000
    # people in the labour force", "per dollar of GDP"), how many of it, and the mass
    # unit the question asks for (ADR 466). Read here in any language and wording: the
    # server's pattern only saw "per inhabitant", so "per million inhabitants" got the
    # national total written as a per-million value. Defaults None: nothing changes.
    per_unit: Literal["population", "labour_force", "gdp", "land_area"] | None = None
    per_quantity: float | None = None
    mass_unit: Literal["g", "kg", "t", "kt", "Mt"] | None = None
    year_from: str | None = None
    year_to: str | None = None
    last_n_years: int | None = None
    # Phrases naming countries or groups for THIS request. Empty is normal:
    # plenty of requests name none ("what can you do?", "which countries
    # are in the EU?").
    countries: list[str] = Field(default_factory=list)
    # True quando a pergunta é sobre QUAL indicador, não sobre um indicador
    # em concreto ("qual dos indicadores de desflorestação tem dados mais
    # recentes de Portugal?").
    #
    # Existe para distinguir duas ambiguidades que hoje são tratadas do
    # mesmo modo: a que se resolve perguntando ao utilizador, e a que É a
    # pergunta. Na segunda, o menu de clarificação é circular — pede que se
    # escolha aquilo que se estava a perguntar — e chegou a oferecer um
    # indicador sem um único dado para o país (ADR 143).
    #
    # Default False: enquanto a versão do prompt que o preenche não estiver
    # ativa, o comportamento é exatamente o de antes.
    asks_which_indicator: bool = False
    # Os atributos do CATÁLOGO que o pedido quer saber sobre o indicador —
    # o que mede, como se calcula, as limitações, a fonte… (ADR 340).
    #
    # Existe para o servidor poder dizer a verdade quando o catálogo não os
    # documenta. Medido no D-10 ("identifica as limitações destas
    # estimativas"): o catálogo não tem as limitações dos WGI, o resultado do
    # `explain_indicator` dizia-o, e o modelo escrevia-as de memória em 4 de 4
    # respostas — sem as declarar, e a resposta saía `verified`. Lido aqui,
    # na pergunta e em qualquer língua, o servidor sabe o que foi pedido sem
    # procurar palavras.
    #
    # Default vazio: sem a versão do prompt que o preenche, nada muda.
    asks_about: list[CatalogAttribute] = Field(default_factory=list)
    # O VALOR que a mensagem dá como certo para este indicador e país, quando o
    # dá (ADR 371). "Como Moçambique já tem 100% de acesso a eletricidade, que
    # desafios lhe restam?" é uma premissa, não uma pergunta, e no HX2-04 a
    # resposta aceitou-a ("apesar de o país ter alcançado cobertura total…")
    # quando a série diz 41 %. Lida aqui, a premissa passa a ser um pedido de
    # dados como outro qualquer: o servidor busca o valor, compara-o com este e,
    # se não bater, di-lo no resultado. O Contextualizador só copia o número da
    # frase; quem decide se a premissa é falsa é o servidor, com os dados.
    #
    # Default None: sem a versão do prompt que o preenche, nada muda.
    premise_value: float | None = None
    # COM QUE comparar, quando o pedido compara sem nomear o termo (ADR 454).
    # "unnamed": um juízo sem referência — "is that a lot?", "isso é bom?",
    # "is that normal?" —, e o servidor busca o Mundo, a região (ou a UE) e o
    # grupo de rendimento do país. "neighbours": os vizinhos do país, que o
    # servidor tira de uma tabela de fronteiras — um vizinho é uma relação, não um
    # lugar, e o resolvedor de países devolvia Brunei, China e Curaçao.
    #
    # Lido aqui e não por regex sobre a pergunta (decisão do David, 2026-12-23):
    # a regex só via as palavras que lhe foram escritas, em inglês; este agente
    # lê a intenção em qualquer língua, na chamada que já se paga.
    #
    # Default None: sem a versão do prompt que o preenche, nada é buscado.
    compare_with: Literal["unnamed", "neighbours"] | None = None
    # True quando o pedido é sobre o país de quem pergunta e nem a mensagem nem
    # o histórico dizem qual é ("how is my country doing?"). O sistema não sabe
    # onde a pessoa está, e a língua não o diz — português é Portugal ou o
    # Brasil. O servidor pergunta em vez de responder genericamente (ADR 454).
    user_country: bool = False
    # Porque é que um pedido fora de âmbito não tem dados, quando é um pedido de
    # dados sobre um lugar que o Banco Mundial não cobre: uma cidade ou região,
    # um Estado que já não existe, um lugar inventado. O servidor escreve a recusa
    # com esse motivo e oferece o país mais próximo, em vez da recusa genérica
    # ("Lisbon's CO2" ganhava "Sorry, I can't help with that", ADR 456).
    out_of_scope_reason: (
        Literal["city_or_region", "former_state", "fictional_place", "company"] | None
    ) = None
    # O pedido é sobre UM país que a pergunta descreve em vez de nomear ("the
    # richest country in the world", "o país mais populoso"). O servidor pergunta
    # qual é: deixado ao modelo, escolhia de memória (Qatar, China) ou pelo critério
    # errado (o máximo da esperança de vida como "o mais populoso"), ADR 456.
    # O pedido pergunta o que um CONCEITO é ou vale ("o que é Scope 3?", "o PIB
    # mede o bem-estar?"), não um valor (ADR 456). O servidor não força a
    # resolução: o orquestrador escolhe entre o discovery e o explain_indicator.
    concept_question: bool = False
    described_country: bool = False
    # O país de hoje que cobre esse lugar ("Lisbon" -> "Portugal", "Soviet Union"
    # -> "Russia"), em inglês. Vazio quando não há um só.
    nearest_country: str | None = None


class RewrittenQuestion(BaseModel):
    """Contextualizer output — the question made standalone AND broken
    into its distinct requests. Both come from the same LLM call so they
    are consistent by construction: decomposing separately would risk
    describing the ORIGINAL message while the agent works on the
    REWRITTEN one."""

    standalone_question: str
    used_history: bool
    confidence: float = Field(ge=0.0, le=1.0)
    interpretation_note: str | None = None  # shown to user only when used_history=True
    intents: list[QuestionIntent] = Field(default_factory=list)
    # A língua em que a resposta deve ser escrita, em ISO 639-1.
    #
    # Porque é aqui e não no langdetect: num seguimento curto o modelo de
    # n-gramas não tem sinal nenhum, e dois casos a dois caracteres de
    # distância exigem respostas opostas (ADR 252). "De onde veio esse valor?"
    # dá nl:0.99999 e tem de ficar `pt` CONTRA o detetor; "E em português, por
    # favor?" dá pt:0.99999 e tem de ficar `pt` CONTRA uma interface declarada
    # em inglês. Nenhum limiar os separa — a informação está no significado do
    # texto, que é precisamente o que este agente já lê.
    #
    # Default None: enquanto a versão do prompt que o preenche não estiver
    # ativa, o `detect_locale` continua a decidir, exactamente como antes.
    language: str | None = None
    # A pergunta autónoma em inglês, traduzida LITERALMENTE (ADR 351): é o que a
    # pesquisa ao corpus usa e contra o que o reranker pontua. Vem na mesma
    # chamada, e evita a tradução à parte (~0.9 s por pesquisa). None numa
    # versão do prompt que não o preenche: a pesquisa traduz ela própria.
    standalone_question_en: str | None = None


class ClarificationOption(BaseModel):
    """One candidate in a ClarificationRequest — value is what a resumed
    answer is validated against, label is what gets shown. description is
    optional, populated only for indicator_ambiguous (from
    IndicatorCatalog) to help distinguish similarly-named candidates."""

    value: str
    label: str
    description: str | None = None


class ClarificationRequest(BaseModel):
    """Resumable clarification, offered via interrupt()."""

    type: Literal[
        "indicator_ambiguous",
        "country_ambiguous",
        "topic_broad",
        "low_coverage",
        "incompatible",
        "context_confirmation",  # Contextualizer, confidence <0.75
        "catalog_theme",  # which theme of the catalogue to list (ADR 440)
    ]
    options: list[ClarificationOption]
    trace_id: str
    # A FRASE que ficou ambígua, para a pergunta a dizer de que fala. Sem ela a
    # moldura dizia só "preciso de esclarecer uma coisa" e o leitor via três
    # indicadores de água sem saber qual das suas palavras os motivou (ADR 234).
    mention: str | None = None
    # True when the top semantic candidate scores below
    # SEMANTIC_FLOOR_THRESHOLD — options are still offered (rejecting
    # outright risks refusing indicators that genuinely exist; no fixed
    # score cleanly separates a weak-but-real match from a real miss),
    # this just flags that no candidate is a strong match.
    low_confidence: bool = False


class SystemAnswer(BaseModel):
    """LLM output for the answer_system_question tool — small talk /
    "what can you help me with" questions. Constrained to the fixed system
    description injected in the prompt — no ESG data, nothing to verify."""

    answer: str


class GeneralAnswer(BaseModel):
    """LLM output for the answer_general_question tool (ADR 456): a question no
    data tool answers, turned into ones this system can. A short explanation
    with no figures, and the questions to ask instead."""

    answer: str
    suggested_questions: list[str] = Field(default_factory=list, max_length=3)


class ExplainPreviousAnswer(BaseModel):
    """LLM output for the explain_previous_answer tool — provenance/method
    of an answer already given this conversation. `answer` must be a
    REPHRASING of facts already computed deterministically and injected in
    the prompt, never new information — enforced by instruction, not by
    this schema (same trust boundary as every other LLM call here)."""

    answer: str


class TranslatedIndicatorCandidate(BaseModel):
    """One candidate's name/description translated for display in a
    forced clarification (ADR 59). `code` is echoed back unchanged —
    matching translations back to their candidate by code, never by
    position, since a structured-output model isn't trusted to preserve
    list order."""

    code: str
    name: str
    description: str | None = None


class TranslatedIndicatorOptions(BaseModel):
    """LLM output for translate_indicator_options — display-only
    translation, never touches resolution/matching (which stays in
    English, the source verifier.py/lineage check against). Faithful
    translation only, enforced by instruction: never add information
    beyond what the English candidate already says."""

    candidates: list[TranslatedIndicatorCandidate]


class RawDataBundle(BaseModel):
    """One (indicator, country) pair's World Bank result. Mirrors the
    shape of src/tools/worldbank.py's CachedWorldBankData. Self-identifies
    (indicator_code/country_code/data_snapshot_id) since a question can
    involve several indicators/countries, producing a list of these."""

    indicator_code: str
    country_code: str
    values: dict[str, float | None]  # {"2020": 123.4, "2021": None} — null = missing
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    first_year: int | None
    last_year: int | None
    cache_hit: bool
    data_snapshot_id: str


class PopulationDataBundle(BaseModel):
    """One indicator, many countries — "which country has the highest X",
    "EU average excluding Y". A SINGLE shared year across all countries
    (never per-country most-recent-value, which would silently mix
    different years between countries); coverage_ratio reflects how many
    of the requested countries have a non-null value in that year. Kept as
    a separate contract from RawDataBundle rather than a dict with an
    ambiguous year-or-country key."""

    indicator_code: str
    values: dict[str, float | None]  # {"BRA": 4.2, "PRT": None, ...} country_code -> valor
    year: int
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    cache_hit: bool
    data_snapshot_id: str | None = None  # None only when there was no data at all to snapshot


class IndicatorSurveyBundle(BaseModel):
    """One country, many indicators — "how many indicators exist for X".
    The inverse of PopulationDataBundle, but with no shared year: each
    indicator is judged by its OWN time series, never compared to another,
    so values holds each indicator's MOST RECENT available value, not a
    shared fixed year. cache_hit is True only if ALL per-indicator calls
    were cache hits — unlike PopulationDataBundle's single call, this is
    realistically always a mix after the first request for a country."""

    country_code: str
    values: dict[str, float | None]  # {"EN.ATM.CO2E.PC": 4.2, ...} indicator_code -> valor recente
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    cache_hit: bool


class RegionMembershipBundle(BaseModel):
    """ "Which countries are in the EU" — a question about a group's
    COMPOSITION, never an indicator. Always deterministic
    (scripts/regions.json). No coverage_ratio/cache_hit like the other
    bundles: membership is either complete or the region_code is invalid
    (rejected earlier)."""

    region_code: str
    members: dict[str, str]  # {"PRT": "Portugal", ...} country_code -> nome
    count: int


class AnalysisResult(BaseModel):
    """Sandbox execution result (used by the run_analysis tool). `output`
    is None whenever `error` is set — mutually exclusive. `code` is echoed
    back so an audit log entry can be built from this object alone.

    `method_description`/`formula`/`formula_with_values` are NOT set by
    src/tools/sandbox.py (a generic driver with no notion of "calculation
    method") — the caller fills them in from GeneratedAnalysisCode right
    after getting this object back. They exist so the final answer can
    state which calculation method was used (e.g. "total % change, not
    CAGR") and show the arithmetic itself, instead of silently picking one
    interpretation of an ambiguous derived question — the user can correct
    it via a normal follow-up and verify the numbers by inspection."""

    code: str
    output: float | int | str | dict | list | None
    stdout: str
    error: str | None
    method_description: str = ""
    formula: str = ""
    formula_with_values: str = ""


class CalculatorResult(BaseModel):
    """LLM output of the `calculate` tool (H1 exploratory arm C1b): the
    arithmetic done by a separate, short-prompt LLM call instead of the
    server. Never offered with the sandbox on."""

    result: float
    working: str = Field(default="", description="One line: the formula with the numbers.")


class GeneratedAnalysisCode(BaseModel):
    """LLM output for run_analysis — the pandas code itself, nothing else.
    Executed by src/tools/sandbox.py, never trusted directly; the
    sandbox's isolation is the real safety boundary, not schema
    validation."""

    code: str
    required_data_fields: list[str] = Field(
        default_factory=list,
        description=(
            "The top-level keys of `data` this code assumes exist — e.g. "
            "['bundles'], or ['values', 'population'] if the calculation "
            "needs a population field. Declare what the calculation "
            "REQUIRES, including anything you expected to find and did "
            "not: a declared field that is genuinely absent is how the "
            "system tells a real capability gap from a bug in this code."
        ),
    )
    method_description: str = Field(
        description=(
            "Short, plain-language description of the calculation method "
            "used, in the same language as the question — e.g. 'total "
            "percentage change from 2010 to 2021, not compound annual "
            "growth rate'. Always populate this, even when the question "
            "has only one reasonable reading."
        )
    )
    formula: str = Field(
        description=(
            "The same calculation as a general formula, using short "
            "descriptive labels instead of code identifiers or raw numbers "
            "— e.g. '(valor de 2021 − valor de 2010) / valor de 2010 × 100'. "
            "Same language as the question."
        )
    )
    formula_with_values: str = Field(
        description=(
            "The exact same formula as `formula`, with the real numbers "
            "from `data` substituted in place of each label, ending in the "
            "computed result — e.g. '(15.0 − 25.0) / 25.0 × 100 = −40.0'. "
            "Must match what `code` actually computes; never round or "
            "simplify the numbers differently than the code does."
        )
    )


class ChunkContext(BaseModel):
    """Frase situacional de um excerto (ingestão, ADR 52).

    Vai prefixada ao excerto ANTES de ser embebido, pelo que uma invenção
    aqui não é um erro de texto — é uma razão falsa para o excerto ser
    recuperado mais tarde. Vazia é resposta válida."""

    context: str = ""


class RetrievedChunk(BaseModel):
    """Pre-rerank RAG chunk (Fase 4.2). `score` is the retrieval score —
    dense cosine, or the fused RRF score in hybrid mode; the top-1 of these
    is what feeds estimated_recall_risk."""

    chunk_id: str
    text: str
    metadata: dict = Field(default_factory=dict)
    score: float


class HydeRewrite(BaseModel):
    """A hypothetical answer, used ONLY to steer retrieval (Fase 4.2, §7.1 C3).

    A separate type from every other rewrite in the system because of what it
    contains: text an LLM invented, with no source behind it. Its one
    legitimate use is to move the query vector closer to the document vectors.
    If it ever reached the answer path, the system would be citing a
    hallucination that looks like a source — so nothing on that path accepts
    this type, and a test checks that no answer-path module imports it.
    """

    hypothetical_answer: str


class RankedChunk(BaseModel):
    """Post-rerank RAG chunk (Fase 4.2). Keeps `score` from before the
    rerank so the two stages stay separable in the audit — the H3 ablation
    reports Recall@10 on one and Recall@3/MRR on the other."""

    chunk_id: str
    text: str
    metadata: dict = Field(default_factory=dict)
    score: float
    rerank_score: float


class SentenceGrounding(BaseModel):
    """One qualitative sentence and the chunk that best supports it."""

    sentence: str
    # None quando é o juiz a dizer de onde vem a frase (ADR 430): ele dá o
    # excerto, não uma pontuação de semelhança.
    score: float | None = None
    best_chunk_id: str | None = None


class GroundingReport(BaseModel):
    """Does the answer's prose follow the retrieved sources? (Fase 4.5)

    NOT a truth check: a true statement absent from the cited chunks scores
    low, and that is the intended reading — the claim is unsupported BY THE
    SOURCES, which is what the user is warned about.

    `skipped` with reason `no_corpus_coverage` is the Knowledge Mode case:
    there are no chunks to check against, so the answer carries its own
    mandatory flag instead and stays OUT of the groundedness metric (§7.2).
    """

    enabled: bool
    skipped: bool = False
    reason: str | None = None
    score: float | None = None
    sentences: list[SentenceGrounding] = Field(default_factory=list)
    unsupported: list[str] = Field(default_factory=list)
    # Os excertos que o modelo RECEBEU (ADR 373). Gravados com o relatório no
    # `question_trace`, para o juiz de fundamentação poder julgar uma amostra
    # aleatória de respostas reais fora do caminho da resposta — sem eles só
    # havia o melhor excerto de cada frase, e não o que o modelo leu.
    chunk_ids: list[str] = Field(default_factory=list)


class VerificationReport(BaseModel):
    """Numeric verification (src/agents/verifier.py). `enabled` reflects
    VERIFY_NUMBERS_ENABLED — when False, nothing is checked (trust the
    agent's answer as written). Grounding (RAG citation matching) is out of
    scope — not implemented yet."""

    enabled: bool
    checked_count: int
    verified_count: int
    # Das verificadas, quantas têm o seu marcador no TEXTO FINAL.
    #
    # O `verified_count` acima conta citações que resolveram contra a fonte, e
    # uma citação pode resolver sem escrever nada: medido no M-09,
    # `checked_count=2, verified_count=1` numa resposta onde nenhuma citação
    # governa uma palavra — o modelo cita "Annual" do catálogo e escreve "anual"
    # em prosa. Para números o `placeholder_retry` fecha isso; para atributos de
    # texto não há guarda equivalente.
    #
    # Separado e não substituído: a §7.2 reporta os dois, e a diferença entre
    # eles é informação. Reportar só o primeiro afirma mais do que se mediu.
    governing_count: int = 0
    # Cited values whose source_tool_call_id did not exist but whose
    # number was found in another real result: the citation is
    # rewritten to that result so lineage stays resolvable.
    repaired_source_count: int = 0
    # Citations resolved by REFERENCE — the server read the number out of
    # the tool result instead of trusting the declared one (ADR 103).
    reference_resolved_count: int = 0
    # Resolved by reference AND the model's own declared value differed.
    # The user never sees the declared number; this counter is the
    # measurement of how often the model intends a figure other than the
    # one it points at.
    reference_mismatch_count: int = 0
    # A reference that pointed at nothing: the placeholder is left unfilled
    # and the gap stays visible, never filled from the declared value.
    reference_unresolved_count: int = 0
    # One entry per mismatch, with the MAGNITUDE and whether the declared value
    # is merely a rounding of the addressed one. The count alone was not
    # actionable: 820 answered turns produced seven mismatches and not one
    # recorded quantity, so no threshold could be chosen from real data
    # (ADR 169). `rounding=False` is what makes a mismatch material — the prose
    # around the number was written for a different quantity.
    #
    # Guarda o DESVIO e nada mais: julgar a prosa (direção, rácio, troca de
    # emparelhamento) foi construído e retirado (ADR 174). O que vive neste
    # sistema é "números verificados, justificações fundamentadas".
    reference_mismatches: list[dict] = Field(default_factory=list)
    # Com o verificador desligado o modelo escreve os números na prosa, e é a
    # prosa que se confere (ADR 406): cada número tem de ser um valor dos
    # resultados das ferramentas, dos excertos ou da pergunta, arredondado ou
    # numa potência de dez (`src.tools.numeros.valores_sem_fonte`).
    prose_checked: bool = False
    prose_number_count: int = 0
    prose_unsourced: list[float] = Field(default_factory=list)

    @property
    def material_mismatch_count(self) -> int:
        """Desvios que NÃO são arredondamento. É este o número que muda o
        estado — o outro conta também os casos em que a frase aguenta."""
        return sum(1 for entry in self.reference_mismatches if not entry.get("rounding"))


class LineageEntry(BaseModel):
    """Per-number lineage — one entry per cited value after verifier.py
    has run (src/agents/report.py builds these). tool_name identifies
    which tool produced source_tool_call_id, so the answer can say
    "according to fetch_indicator_data" instead of citing an opaque id."""

    value: float
    source_tool_call_id: str
    tool_name: str | None = None
    # The immutable snapshot that produced this number. Without it here,
    # the only record linking an answer to its data lives in the execution
    # state, which is discarded a few days later (ADR 70) — the snapshots
    # survive but nobody can tell which answer used which, and invariant
    # #3 ("lineage per number + data_snapshot_id") stops holding past that
    # window. None when the source is a derived calculation, which cites
    # the fetch it used rather than owning a snapshot of its own.
    data_snapshot_id: str | None = None
    verified: bool
    # `esg` (o dado que responde à pergunta) ou `denominator` (o divisor de uma
    # normalização — população, PIB, área, força de trabalho). Sem isto uma
    # resposta per capita mostra dois números com o mesmo estatuto e o leitor
    # não sabe qual responde ao que perguntou (ADR 177).
    role: str = "esg"
    # QUEM produziu o número, que não é o mesmo que de onde ele veio:
    # `source` lido de um ponto de dados da API, `sandbox` calculado pelo
    # run_analysis com fórmula e descrição do método, `server` derivado pelo
    # servidor a partir de um resultado já buscado (a contagem, o rácio de
    # cobertura, a diferença entre dois países).
    #
    # Existe para a §7 poder contar os caminhos em SEPARADO. Oferecer um escalar
    # derivado alivia o modelo de calcular, mas chama o sandbox menos vezes — e
    # sem esta marca a taxa de sucesso do sandbox ficaria mais magra sem
    # ninguém notar de onde (ADR 187).
    computed_by: str = "source"


class RephrasedClaim(BaseModel):
    """Uma frase reescrita depois de o servidor lhe mostrar o valor verdadeiro.

    O modelo NÃO julga nada aqui — julgar a prosa exige semântica e foi retirado
    com razão (ADR 174). O que ele faz é REESCREVER, já com o número certo na
    mão, que é a sua tarefa normal com uma informação a mais (ADR 191).

    `answer_text` volta com os MESMOS marcadores: o servidor continua a inserir
    os números, e um marcador novo ou em falta faz a reescrita ser recusada.
    """

    answer_text: str
    # O valor que o modelo agora declara para cada marcador que reescreveu.
    # No desvio material é aqui que ele aceita (ou não) o valor da fonte; se
    # voltar a declarar outro, a reescrita não resolveu nada e o aviso fica.
    cited_values: list[dict] = Field(default_factory=list)
    # Porque mudou, em uma frase. Vai para a auditoria, nunca para o leitor:
    # é a prova de que a reescrita respondeu ao sinal e não a outra coisa.
    reason: str = ""


# --- Verificação por frase da resposta RAG (ADRs 370, 373) -----------------

JudgeLabel = Literal["supported", "partially_supported", "not_supported", "no_claim", "meta"]


class SentenceVerdict(BaseModel):
    """O veredicto do juiz de fundamentação sobre UMA frase numerada."""

    sentence: int = Field(description="The sentence number, exactly as given.")
    label: JudgeLabel
    excerpt: int | None = Field(
        default=None, description="Number of the excerpt that best supports or contradicts it."
    )
    reason: str = Field(default="", description="At most one short sentence.")
    # Nas parciais: a frase reescrita só com o que os excertos sustentam (ADRs
    # 377, 378).
    supported_text: str | None = Field(
        default=None,
        description="Only for partially_supported: the sentence keeping only what is supported.",
    )
    # A fidelidade ao estilo do RAGAS (ADR 380): quantas afirmações a frase faz e
    # quantas os excertos sustentam. Zero numa frase sem afirmação.
    claims: int = Field(default=0, ge=0, description="How many distinct claims the sentence makes.")
    supported_claims: int = Field(
        default=0, ge=0, description="How many of those claims the excerpts support."
    )


class SentenceVerdicts(BaseModel):
    verdicts: list[SentenceVerdict]
