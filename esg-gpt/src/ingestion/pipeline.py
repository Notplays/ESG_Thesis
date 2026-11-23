"""Estágios do pipeline de ingestão, como funções compostas.

Contrato em src/ingestion/CLAUDE.md. Nada em src/agents/ importa daqui: o
único artefacto partilhado é a coleção Qdrant. O `run.py` é só a linha de
comandos que encadeia estes estágios.

As três decisões que não são óbvias, e porquê:

1. **Árvore, não corte fixo** (ADR 52). Indexa-se pelas folhas — pequenas e
   precisas — mas cada folha leva no payload o `parent_id` da sua secção e a
   `section_position` dentro dela, para a recuperação poder devolver contexto
   em vez de um parágrafo solto. Um corte de tamanho fixo serve mal um livro
   e um artigo de duas páginas ao mesmo tempo, e o corpus é deliberadamente
   heterogéneo.

   O `parent_id` é derivado da ordem do pai no documento, NÃO do `node_id`
   do llama-index, que é um uuid aleatório por corrida: usá-lo faria a
   reingestão do mesmo corpus produzir secções novas (ADR 122).
2. **Uma frase de contexto por excerto, gerada por LLM** (ADR 52). Um
   parágrafo isolado não diz de que relatório veio; com fontes que se
   sobrepõem no tema, é isso que separa o excerto certo do parecido. É o
   único estágio que custa dinheiro, e por isso é injetável e desligável.
3. **Dois vetores por excerto.** O esparso não é um extra: é o que permite
   a fusão híbrida com RRF, que É a condição C2 da ablação de H3.
"""

import bisect
import hashlib
import json
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

from llama_index.core import Document
from llama_index.core.node_parser import (
    HierarchicalNodeParser,
    SentenceSplitter,
    get_leaf_nodes,
)
from llama_index.core.schema import NodeRelationship

logger = logging.getLogger(__name__)

# Três regras, medidas contra um relatório real do Banco Mundial (ADR 125),
# e nenhuma delas descarta conteúdo em silêncio:
#
# - MAX_LEAF_TOKENS: guarda de regressão. Inalcançável enquanto o nível mais
#   profundo de HIERARCHY_CHUNK_SIZES for menor — um parágrafo longo é
#   PARTIDO, nunca rejeitado. Se disparar, alguém mexeu nos tamanhos.
# - MIN_LEAF_TOKENS: gatilho de FUSÃO com um vizinho da mesma secção.
# - MIN_LEAF_WORDS: único gatilho de REJEIÇÃO.
#
# Gatilho de FUSÃO, não de rejeição: abaixo disto a folha é absorvida por um
# vizinho da mesma secção, se houver um (ADR 125).
MIN_LEAF_TOKENS = 50
MAX_LEAF_TOKENS = 512

# Gatilho de REJEIÇÃO. O comprimento não distingue uma frase real curta de
# lixo de extração — medido: quatro frases completas de 26 a 46 tokens,
# sozinhas na sua secção, contra uma página reduzida a "Tabela 3 / 12.4 /
# 8.1 / 2022". O que as distingue é haver prosa, e prosa conta-se em
# palavras. Uma frase real curta é indexada; o resíduo de tabela não.
MIN_LEAF_WORDS = 10

# documento -> secção -> parágrafo. Os tamanhos são em caracteres, e o
# último nível cai dentro da janela das folhas acima.
HIERARCHY_CHUNK_SIZES = [2048, 1024, 384]


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    context: str = ""

    @property
    def embedding_text(self) -> str:
        """O que é embebido: o contexto PRIMEIRO, depois o excerto.

        A ordem não é estética — é a que permite à cache de prompt do
        fornecedor reaproveitar o prefixo estável entre excertos do mesmo
        documento (ADR 52)."""
        return f"{self.context}\n\n{self.text}" if self.context else self.text


@lru_cache(maxsize=1)
def _tokenizer() -> Callable[[str], list]:
    """O MESMO tokenizador que o divisor usa para decidir onde cortar.

    Contá-los de outra maneira cria uma janela que não corresponde aos
    cortes: uma heurística de caracteres/4 sobrestima texto de PDF em ~20%
    (medido num relatório do Banco Mundial — quebras de linha e hifenização),
    e descartava excertos de conteúdo real por excederem um limite que na
    verdade não excediam (ADR 125)."""
    from llama_index.core.utils import get_tokenizer

    return get_tokenizer()


def estimate_tokens(texto: str) -> int:
    return max(1, len(_tokenizer()(texto)))


def count_words(texto: str) -> int:
    """Palavras com letras. Números soltos e símbolos não contam — é
    exatamente o que sobra de uma tabela mal extraída."""
    return sum(1 for palavra in texto.split() if any(c.isalpha() for c in palavra))


def chunk_id_for(source_file: str, posicao: int) -> str:
    """Determinístico: mesma fonte e mesma posição dão sempre o mesmo id.

    É o que torna a reingestão um upsert idempotente em vez de uma
    duplicação silenciosa."""
    return hashlib.sha256(f"{source_file}#{posicao}".encode()).hexdigest()[:32]


def section_id_for(source_file: str, ordinal: int) -> str:
    """Id estável da secção (o nó-pai da folha).

    NÃO se usa o `node_id` do llama-index: é um uuid aleatório por corrida,
    o que faria a reingestão do mesmo corpus produzir secções diferentes e
    partiria a idempotência que o `chunk_id` garante. O ordinal é a ordem de
    aparecimento do pai no documento, que só muda se o documento mudar."""
    return hashlib.sha256(f"{source_file}#sec{ordinal}".encode()).hexdigest()[:32]


# Uma linha curta que se repete em muitas páginas é cabeçalho ou rodapé,
# não conteúdo. O limiar é conservador de propósito: uma frase de corpo de
# texto não se repete em 30% das páginas de um relatório (ADR 126).
_BOILERPLATE_PAGE_RATIO = 0.30
_BOILERPLATE_MAX_CHARS = 120
_BOILERPLATE_MIN_PAGES = 5


def _strip_running_lines(paginas: list[str]) -> tuple[list[str], list[str]]:
    """Remove cabeçalhos e rodapés corridos, devolvendo também quais foram.

    Não é limpeza cosmética. Medido no CCDR de Cabo Verde: a maqueta foi
    reutilizada e cada página traz "West Bank and Gaza Country Climate and
    Development Report" — 42% das folhas seriam embebidas a afirmar que
    falam da Palestina, e uma pergunta sobre Gaza recuperaria Cabo Verde.
    Um cabeçalho errado é pior do que ruído: é uma afirmação falsa dentro
    do excerto, no eixo onde não há verificação determinística."""
    if len(paginas) < _BOILERPLATE_MIN_PAGES:
        return paginas, []

    contagem: dict[str, int] = {}
    for pagina in paginas:
        for linha in {x.strip() for x in pagina.splitlines() if x.strip()}:
            if len(linha) <= _BOILERPLATE_MAX_CHARS:
                contagem[linha] = contagem.get(linha, 0) + 1

    minimo = max(_BOILERPLATE_MIN_PAGES, int(len(paginas) * _BOILERPLATE_PAGE_RATIO))
    repetidas = {linha for linha, n in contagem.items() if n >= minimo}
    if not repetidas:
        return paginas, []

    limpas = [
        "\n".join(x for x in pagina.splitlines() if x.strip() not in repetidas)
        for pagina in paginas
    ]
    return limpas, sorted(repetidas)


def load_pdf(caminho: Path) -> tuple[str, list[str]]:
    """Texto do PDF sem cabeçalhos corridos, mais a lista do que foi removido.

    A lista volta para o relatório: remover texto sem dizer qual seria o
    mesmo desaparecimento silencioso que a janela das folhas evita.

    As tabelas continuam a não ser separadas da prosa — declarado como
    limitação até haver um critério calibrado contra o corpus real."""
    from pypdf import PdfReader

    leitor = PdfReader(str(caminho))
    paginas = [(pagina.extract_text() or "") for pagina in leitor.pages]
    paginas, removidas = _strip_running_lines(paginas)
    return "\n\n".join(paginas), removidas


def _merge_short_leaves(folhas: list[Chunk], source_file: str) -> tuple[list[Chunk], list[dict]]:
    """Absorve cada folha curta num vizinho da MESMA secção.

    Uma cauda curta de secção é conteúdo real — medido num relatório do Banco
    Mundial: frases completas sobre planeamento urbano, mercados de carbono,
    prioridades de um CCDR. Descartá-la era perder informação em silêncio.

    Tenta a folha anterior e depois a seguinte, porque um fragmento curto
    tanto pode fechar uma secção como abri-la — dos cinco casos medidos,
    quatro eram o PRIMEIRO excerto da sua secção e só a fusão para a frente
    os salva. Nunca atravessa a fronteira de secção e nunca ultrapassa o
    máximo; se nenhum vizinho servir, a folha segue curta e é o chamador que
    decide (ADR 125)."""
    saida: list[Chunk] = []
    fundidos: list[dict] = []
    for i, folha in enumerate(folhas):
        tokens = estimate_tokens(folha.text)
        if tokens >= MIN_LEAF_TOKENS:
            saida.append(folha)
            continue

        anterior = saida[-1] if saida else None
        if (
            anterior is not None
            and anterior.metadata["parent_id"] == folha.metadata["parent_id"]
            and estimate_tokens(anterior.text) + tokens <= MAX_LEAF_TOKENS
        ):
            saida[-1] = replace(anterior, text=f"{anterior.text}\n\n{folha.text}")
            fundidos.append(
                {
                    "source_file": source_file,
                    "position": folha.metadata["position"],
                    "para": "anterior",
                }
            )
            continue

        seguinte = folhas[i + 1] if i + 1 < len(folhas) else None
        if (
            seguinte is not None
            and seguinte.metadata["parent_id"] == folha.metadata["parent_id"]
            and estimate_tokens(seguinte.text) + tokens <= MAX_LEAF_TOKENS
        ):
            # O id e a posição ficam os da folha CURTA, que vem primeiro no
            # documento — a ordem de leitura manda, não qual das duas é maior.
            folhas[i + 1] = replace(folha, text=f"{folha.text}\n\n{seguinte.text}")
            fundidos.append(
                {
                    "source_file": source_file,
                    "position": folha.metadata["position"],
                    "para": "seguinte",
                }
            )
            continue

        saida.append(folha)
    return saida, fundidos


# Uma linha que nomeia autores no formato de citação E traz um ano é uma
# referência, não conteúdo. Medido no corpus (ADR 147): 30 excertos em 1 800
# são dominados por listas de referências, e um deles — o mais instrutivo —
# é MISTO: dois parágrafos reais sobre gestão de catástrofes seguidos de
# quatro notas de rodapé. Descartar o excerto perdia a prosa; deixá-lo
# inteiro punha bibliografia em 1.º lugar numa pesquisa sobre a Amazónia.
#
# Remove-se por LINHA, depois da divisão em folhas: assim as posições — e
# portanto os chunk_id — não mudam, e a cache de contextos já paga continua
# a servir.
_AUTOR_CITADO = re.compile(r"[A-Z][a-zA-Z'’-]+,\s+[A-Z]\.")
_ANO = re.compile(r"\b(?:19|20)\d{2}[a-z]?\b")
_DOI = re.compile(r"doi:\s*10\.|doi\.org", re.I)


def _is_reference_line(linha: str) -> bool:
    """Uma linha de bibliografia ou de nota de rodapé bibliográfica.

    Um DOI basta por si: não aparece em prosa. Isto importa porque a
    extração de PDF parte as referências a meio — "Global Change Biology 27"
    numa linha e "(23): 6025-58. doi:10.1111/gcb.15873." na seguinte, sem
    ano em nenhuma das duas (ADR 147).

    Fora do DOI, exige-se o formato "Apelido, I." mais um ano: uma citação
    em prosa como "(Kaliszewski e Jabłoński 2022)" não o tem, e por isso o
    texto corrido sobrevive."""
    if _DOI.search(linha):
        return True
    # O URL sozinho NÃO chega: "o relatório está em https://... desde 2010"
    # é prosa, e a primeira versão desta regra apagava-a. Fora do DOI, exige-se
    # o formato de autor citado mais um ano.
    return bool(_ANO.search(linha)) and bool(_AUTOR_CITADO.search(linha))


def strip_reference_lines(texto: str) -> tuple[str, int]:
    """Texto sem as linhas de referência, mais quantas foram removidas."""
    linhas = texto.splitlines()
    ficam = [linha for linha in linhas if not _is_reference_line(linha)]
    return "\n".join(ficam).strip(), len(linhas) - len(ficam)


# Um título de secção NUMERADO, sozinho na linha: "4.1. Curbing illegal
# deforestation", "2.1 High development ambitions", "Chapter 2: Development…",
# "CHAPTER 6: MAKING IT ALL HAPPEN" (ADR 345). A numeração com PONTO é o que o
# separa de uma nota de rodapé ("7 See https://…", "8 Christophe Briere…").
_TITULO_NUMERADO = re.compile(
    r"^(?:(?P<num>\d{1,2}(?:\.\d{1,2}){1,3})\.?|(?P<cap1>\d{1,2})\.|(?P<cap>Chapter|CHAPTER)"
    r"\s+\d{1,2}[.:]?)\s+(?P<t>[A-Z][^\n]{3,160})$"
)
# Um título partido em duas linhas acaba numa palavra que não fecha frase.
_CONTINUA = re.compile(
    r"\b(and|of|the|for|to|in|on|with|a|an|from|by|its|their|e|de|da|do|y|et)$|[-–—,]$", re.I
)
_PAGINA_NO_FIM = re.compile(r"(\s+\d{1,3}|\s*>>)\s*$")


def section_headings(texto: str) -> list[tuple[int, str]]:
    """(posição, título) de cada título de secção numerado, pela ordem do texto.

    Lido do CORPO do documento e não do índice nem dos marcadores do PDF:
    medido nos 12 documentos do corpus, só 4 têm marcadores utilizáveis e o
    índice tem um formato por documento, enquanto a numeração das secções está
    nos 12. Rejeitado: o que tem mais de uma frase ("4. Soil erosion adaptation.
    Historical erosion…"), números de tabela, e uma linha sem duas palavras."""
    titulos: list[tuple[int, str]] = []
    linhas = list(re.finditer(r"^.*$", texto, re.M))
    for i, m in enumerate(linhas):
        linha = m.group(0).strip()
        t = _TITULO_NUMERADO.match(linha)
        if not t:
            continue
        resto = _PAGINA_NO_FIM.sub("", t["t"]).strip()
        if _CONTINUA.search(resto) and i + 1 < len(linhas):
            seguinte = linhas[i + 1].group(0).strip()
            if seguinte and len(seguinte) <= 100 and not _TITULO_NUMERADO.match(seguinte):
                resto = _PAGINA_NO_FIM.sub("", f"{resto} {seguinte}").strip()
        palavras = re.findall(r"[A-Za-zÀ-ÿ’']{2,}", resto)
        if len(palavras) < 2 or re.search(r"\.\s+[A-Z]|\d{3,}|%|\.{4,}|https?:", resto):
            continue
        if resto.endswith((".", ",", ";", ":")) and not t["cap"]:
            continue
        numero = t["num"] or t["cap1"]
        if numero and int(numero.split(".")[0]) > 12:
            continue
        titulo = re.sub(r"\s+", " ", linha.split(t["t"])[0] + resto).strip()
        titulos.append((m.start(), titulo))
    return titulos


def _titulo_da_posicao(posicao: int | None, titulos: list[tuple[int, str]]) -> str:
    """O último título antes desta posição do texto, ou "" sem nenhum."""
    if posicao is None or not titulos:
        return ""
    i = bisect.bisect_right([p for p, _ in titulos], posicao) - 1
    return titulos[i][1] if i >= 0 else ""


def chunk_document(texto: str, source_file: str) -> tuple[list[Chunk], list[dict], list[dict]]:
    """Folhas da árvore, os rejeitados com motivo, e os fragmentos fundidos.

    Fundir NÃO é rejeitar: o conteúdo entra no índice, dentro da folha
    anterior. Vai num relatório à parte para a contagem de perdas continuar
    a ser uma contagem de perdas (ADR 125).

    A `posicao` é atribuída ANTES do filtro da janela, de propósito: assim
    os ids das folhas aceites não deslizam se MIN_LEAF_TOKENS mudar, e a
    reingestão continua a ser um upsert idempotente."""
    # SentenceSplitter em cada nível: a folha é a unidade embebida E a
    # unidade citada, por isso tem de acabar numa fronteira de frase. Um
    # divisor por tokens não parte palavras mas parte frases a meio (medido:
    # 4 em 5 folhas), o que degrada o vetor denso e produz citações
    # mutiladas no eixo de grounding — onde não há verificação
    # determinística a apanhar o erro (ADR 121, corrige a ADR 120).
    # O NLTK por trás deste divisor exige `link-mode = "copy"` no
    # pyproject: ver a nota lá.
    # Sem `chunk_sizes`: o construtor recusa os dois em simultâneo, e os
    # tamanhos passam a viver nos próprios divisores.
    parser = HierarchicalNodeParser.from_defaults(
        node_parser_ids=[f"nivel_{i}" for i, _ in enumerate(HIERARCHY_CHUNK_SIZES)],
        node_parser_map={
            f"nivel_{i}": SentenceSplitter(chunk_size=tamanho, chunk_overlap=32)
            for i, tamanho in enumerate(HIERARCHY_CHUNK_SIZES)
        },
    )
    nos = parser.get_nodes_from_documents([Document(text=texto)])
    folhas = get_leaf_nodes(nos)
    titulos = section_headings(texto)
    # Onde cada folha começa NO DOCUMENTO. O `start_char_idx` do llama-index é
    # relativo ao nó-pai na árvore hierárquica, não ao texto inteiro — medido:
    # com ele, 0 de 210 folhas da Etiópia tinham título. As folhas vêm pela
    # ordem do texto, e procurar a partir da anterior (menos a sobreposição de
    # 32 caracteres do divisor) mantém a correspondência certa.
    cursor = 0

    # A árvore existe só aqui dentro; sem isto seria construída e deitada
    # fora, e a folha chegaria ao índice sem saber a que secção pertence.
    # `ordinal_do_pai` numera os pais pela ordem em que aparecem no
    # documento; `dentro_da_seccao` conta as folhas dentro de cada um.
    ordinal_do_pai: dict[str, int] = {}
    dentro_da_seccao: dict[str, int] = {}

    aceites: list[Chunk] = []
    rejeitados: list[dict] = []
    referencias_removidas = 0
    fundidos: list[dict] = []
    for posicao, no in enumerate(folhas):
        # Antes do filtro, pelo mesmo motivo que a `posicao`: mudar a janela
        # de aceitação não pode deslocar os ids das folhas que ficam.
        # Uma folha sem pai é um documento que coube num nível só — a secção
        # é o documento inteiro, e o ordinal 0 diz exatamente isso.
        pai = no.relationships.get(NodeRelationship.PARENT)
        ordinal = ordinal_do_pai.setdefault(
            pai.node_id if pai is not None else "", len(ordinal_do_pai)
        )
        parent_id = section_id_for(source_file, ordinal)
        section_position = dentro_da_seccao.get(parent_id, 0)
        dentro_da_seccao[parent_id] = section_position + 1

        bruto = no.get_content()
        inicio = texto.find(bruto[:120], max(0, cursor - 200)) if bruto else -1
        if inicio < 0 and bruto:
            inicio = texto.find(bruto[:120])
        if inicio >= 0:
            cursor = inicio + 1
        inicio = inicio if inicio >= 0 else None
        conteudo, linhas_removidas = strip_reference_lines(bruto)
        if linhas_removidas:
            referencias_removidas += linhas_removidas
        if not conteudo:
            continue
        tokens = estimate_tokens(conteudo)

        if tokens > MAX_LEAF_TOKENS:
            # Inalcançável enquanto o nível mais profundo de
            # HIERARCHY_CHUNK_SIZES for menor — é um guarda contra alguém
            # mexer nos tamanhos, não um filtro (ADR 125).
            rejeitados.append(
                {
                    "source_file": source_file,
                    "position": posicao,
                    "tokens": tokens,
                    "reason": "acima do máximo",
                }
            )
            continue

        # Uma cauda curta de secção é conteúdo real — medido num relatório do
        # Banco Mundial: frases completas sobre planeamento urbano, mercados
        # de carbono, prioridades de um CCDR. Funde-se com a folha anterior
        # da MESMA secção em vez de se descartar; só fica sozinha se a fusão
        # estourasse o máximo, e nesse caso indexa-se curta. Nada se perde.
        aceites.append(
            Chunk(
                chunk_id=chunk_id_for(source_file, posicao),
                text=conteudo,
                metadata={
                    "source_file": source_file,
                    "position": posicao,
                    "parent_id": parent_id,
                    "section_position": section_position,
                    # O título da secção em que a folha COMEÇA (ADR 345): é o que
                    # a nota de fontes da resposta nomeia.
                    "section_title": _titulo_da_posicao(inicio, titulos),
                },
            )
        )

    if referencias_removidas:
        logger.info(
            "ingestion_reference_lines_stripped",
            extra={"file": source_file, "lines": referencias_removidas},
        )
    aceites, fundidos = _merge_short_leaves(aceites, source_file)
    sobreviventes = []
    for chunk in aceites:
        if count_words(chunk.text) >= MIN_LEAF_WORDS:
            sobreviventes.append(chunk)
            continue
        rejeitados.append(
            {
                "source_file": source_file,
                "position": chunk.metadata["position"],
                "tokens": estimate_tokens(chunk.text),
                "words": count_words(chunk.text),
                "reason": "sem prosa suficiente",
            }
        )
    aceites = sobreviventes
    return aceites, rejeitados, fundidos


# Campos que o manifest tem de trazer por documento. A ausência é um
# problema reportado, não um campo que desaparece em silêncio: um excerto
# sem data não é citável nem filtrável por ano, e descobri-lo ao consultar
# é tarde demais (ADR 124).
MANIFEST_REQUIRED = ("file", "title", "source_url", "publication_date")


def _como_lista(valor: Any) -> list[str]:
    """País e tema são plurais. Um escalar é aceite como lista de um, para o
    caso comum de um documento sobre um só país — mas o payload guarda
    sempre uma lista, para o filtro ter uma forma só a que responder."""
    if valor is None:
        return []
    if isinstance(valor, str):
        return [valor]
    return [str(v) for v in valor]


def manifest_header(entrada_manifest: dict) -> str:
    """Identidade do documento, a partir do manifest e nunca do modelo.

    Medido (ADR 129): dada só a secção, o modelo inventou um título de
    relatório plausível num excerto em cinco — e esse título seria embebido
    como se fosse proveniência. O que é curado afirma-se; ao modelo pede-se
    apenas o que ele consegue saber e nós não: onde dentro do documento."""
    linhas = [f"Document: {entrada_manifest.get('title', '')}"]
    if entrada_manifest.get("publication_date"):
        linhas.append(f"Published: {entrada_manifest['publication_date']}")
    paises = entrada_manifest.get("countries") or []
    temas = entrada_manifest.get("themes") or []
    if paises:
        linhas.append(f"Countries: {', '.join(_como_lista(paises))}")
    if temas:
        linhas.append(f"Themes: {', '.join(_como_lista(temas))}")
    return "\n".join(linhas)


def sections_of(chunks: Iterable[Chunk]) -> dict[str, str]:
    """Texto de cada secção, reconstruído das suas folhas por ordem de leitura.

    A secção substitui o documento inteiro no prompt de contextualização: com
    a quota do deployment (50k tokens/minuto, medida), enviar o documento a
    cada excerto custava 47x mais tokens e tornava os relatórios grandes
    literalmente impossíveis de ingerir — o da Polónia tem 126k tokens num
    só prompt (ADR 129)."""
    por_seccao: dict[str, list[tuple[int, str]]] = {}
    for c in chunks:
        por_seccao.setdefault(c.metadata["parent_id"], []).append(
            (c.metadata["section_position"], c.text)
        )
    return {
        pid: "\n\n".join(texto for _, texto in sorted(folhas)) for pid, folhas in por_seccao.items()
    }


async def contextualize(
    chunks: Iterable[Chunk],
    entrada_manifest: dict,
    descrever: Callable[[str, str, str], Any],
) -> list[Chunk]:
    """Uma frase situacional por excerto, gerada por `descrever`.

    `descrever(cabecalho, seccao, excerto)` é injetado: assim os testes
    exercitam a composição sem gastar modelo, e o piloto de custo (ADR 52)
    troca-o por uma versão instrumentada sem tocar no pipeline."""
    chunks = list(chunks)
    cabecalho = manifest_header(entrada_manifest)
    seccoes = sections_of(chunks)
    saida = []
    for chunk in chunks:
        seccao = seccoes.get(chunk.metadata["parent_id"], chunk.text)
        try:
            contexto = (await descrever(cabecalho, seccao, chunk.text)) or ""
        except Exception:  # noqa: BLE001 - um excerto sem contexto é pior indexado, não perdido
            logger.exception("ingestion_context_failed", extra={"chunk_id": chunk.chunk_id})
            contexto = ""
        saida.append(
            Chunk(
                chunk_id=chunk.chunk_id,
                text=chunk.text,
                metadata=chunk.metadata,
                context=str(contexto).strip(),
            )
        )
    return saida


def enrich(chunks: Iterable[Chunk], entrada_manifest: dict) -> tuple[list[Chunk], list[dict]]:
    """Metadados do manifest, validados contra o vocabulário controlado.

    Um documento fala tipicamente de vários países e vários temas, e a
    anotação é por DOCUMENTO — ninguém etiqueta excerto a excerto. Por isso
    `countries` e `themes` são listas, copiadas inteiras para cada folha: o
    Qdrant faz correspondência por qualquer elemento de um campo em lista, o
    que dá o filtro "documentos que falam do Brasil" sem uma segunda tabela.

    País e tema NUNCA são texto livre: um valor fora do vocabulário é
    rejeitado e reportado, porque um metadado inventado torna a filtragem
    por metadados silenciosamente incompleta. A rejeição é do documento
    inteiro — um erro de curadoria afeta todas as folhas daquele PDF, e
    indexar metade seria pior do que não indexar."""
    from src.ingestion import vocab

    paises = _como_lista(entrada_manifest.get("countries"))
    temas = _como_lista(entrada_manifest.get("themes"))
    problemas: list[dict] = []

    for campo in MANIFEST_REQUIRED:
        if not entrada_manifest.get(campo):
            problemas.append({"campo": campo, "valor": None})
    if not paises:
        problemas.append({"campo": "countries", "valor": None})
    if not temas:
        problemas.append({"campo": "themes", "valor": None})

    # vocab.MULTI é a saída explícita para o documento transversal (um
    # capítulo do WDR, uma secção do SDG Atlas). Explícita de propósito:
    # obriga a uma declaração em vez de deixar o campo vazio a significar
    # duas coisas diferentes.
    for valor in paises:
        if vocab.COUNTRIES and valor not in vocab.COUNTRIES and valor != vocab.MULTI:
            problemas.append({"campo": "countries", "valor": valor})
    for valor in temas:
        if vocab.THEMES and valor not in vocab.THEMES and valor != vocab.MULTI:
            problemas.append({"campo": "themes", "valor": valor})

    if problemas:
        return [], [
            {
                "source_file": entrada_manifest.get("file"),
                "reason": "metadado em falta ou fora do vocabulário",
                "problemas": problemas,
            }
        ]

    comuns = {
        "countries": paises,
        "themes": temas,
        # Derivado, não declarado: dá o filtro ao nível do pilar E/S/G sem
        # pedir a quem preenche o manifest que o repita.
        "pillars": sorted({p for t in temas if (p := vocab.pillar_of(t))}),
        # O yaml devolve `2023-05-01` como datetime.date, que não é JSON —
        # o payload do Qdrant tem de ser serializável.
        "publication_date": str(entrada_manifest["publication_date"]),
        "title": entrada_manifest["title"],
        "source_url": entrada_manifest["source_url"],
    }
    return [
        Chunk(
            chunk_id=c.chunk_id,
            text=c.text,
            metadata={**c.metadata, **comuns},
            context=c.context,
        )
        for c in chunks
    ], []


SPARSE_MODEL = "Qdrant/bm25"
_INDEX_BATCH = 64
_sparse_model = None


def sparse_vectors(textos: list[str]) -> list[dict]:
    """Vetores esparsos locais (fastembed). Modelo carregado uma vez por
    processo — é um trabalho one-shot, não o caminho de serviço."""
    from fastembed import SparseTextEmbedding

    global _sparse_model
    if _sparse_model is None:
        _sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL)
    return [
        {"indices": list(map(int, e.indices)), "values": list(map(float, e.values))}
        for e in _sparse_model.embed(textos)
    ]


async def index_chunks(chunks: list[Chunk], version: int, *, collection: str | None = None) -> str:
    """Denso + esparso por excerto, em lotes, para a coleção versionada.

    `collection` desvia para uma coleção fora da rotação blue/green (o corpus
    adversarial do caso X-08). Nenhum outro uso: a versão é o que torna a troca
    de índice reversível."""
    from src.tools import embeddings, qdrant

    colecao = await qdrant.ensure_corpus_collection(version, name=collection)
    for inicio in range(0, len(chunks), _INDEX_BATCH):
        lote = chunks[inicio : inicio + _INDEX_BATCH]
        textos = [c.embedding_text for c in lote]
        densos = await embeddings.embed(textos)
        esparsos = sparse_vectors(textos)
        await qdrant.upsert_chunks(
            colecao,
            [
                {
                    "chunk_id": c.chunk_id,
                    "dense": denso,
                    "sparse": esparso,
                    "payload": {**c.metadata, "text": c.text, "context": c.context},
                }
                for c, denso, esparso in zip(lote, densos, esparsos, strict=True)
            ],
        )
        logger.info(
            "ingestion_batch_indexed",
            extra={"collection": colecao, "from": inicio, "size": len(lote)},
        )
    return colecao


def _embedded_instructions(chunks: list[Chunk]) -> list[dict]:
    """Excertos que contêm texto parecido com uma instrução, por documento."""
    from src.tools import injection

    achados: list[dict] = []
    for chunk in chunks:
        _, frases = injection.redact(chunk.text)
        if frases:
            achados.append(
                {
                    "source_file": chunk.metadata.get("source_file"),
                    "chunk_id": chunk.chunk_id,
                    "spans": frases,
                }
            )
    return achados


def build_report(
    *,
    documentos: int,
    chunks: list[Chunk],
    rejeitados: list[dict],
    fundidos: list[dict] | None = None,
    modelo_denso: str,
    modelo_esparso: str,
    colecao: str,
) -> dict:
    """Uma corrida sem relatório é uma corrida que ninguém pode auditar."""
    return {
        "documents": documentos,
        "chunks": len(chunks),
        "rejected": rejeitados,
        "rejected_count": len(rejeitados),
        # Um excerto sem contexto é indexado, mas pior: entra sem dizer de
        # que relatório veio. Silencioso seria não o contar (ADR 130).
        "without_context_count": sum(1 for c in chunks if not c.context),
        # Separado dos rejeitados de propósito: um fragmento fundido está no
        # índice, um rejeitado não. Somá-los faria a contagem de perdas
        # mentir para cima.
        "merged_count": len(fundidos or []),
        # Camada 1 do reporte de injeção (§5.15): curadoria. Um documento do
        # corpus com uma instrução embutida merece ser olhado por uma pessoa —
        # pode ser um ataque, ou pode ser um relatório que cita um prompt. Não
        # é rejeitado aqui: a decisão é humana, e a recuperação redige de
        # qualquer maneira (ADR 162).
        "embedded_instructions": _embedded_instructions(chunks),
        "dense_model": modelo_denso,
        "sparse_model": modelo_esparso,
        # A VERSÃO da biblioteca que gerou os vetores esparsos, e não só o nome
        # do modelo. O invariante deste pacote diz "models + VERSIONS used" e a
        # versão não estava a ser gravada — o nome "Qdrant/bm25" é estável e a
        # implementação que o calcula não é.
        #
        # Porque importa, medido: ao subir o `fastembed` de 0.8.0 para 0.9.1
        # (exigido pelo `pillow` 13, dez CVEs) não havia como saber se os
        # vetores do índice continuavam comparáveis com os da consulta. Tive de
        # os confrontar à mão contra a coleção — 127, 113 e 144 termos, índices
        # iguais, pesos a divergir 8e-8, que é arredondamento de float32. Desta
        # vez não mudaram; a próxima não se sabe sem isto gravado.
        "sparse_library": f"fastembed {version('fastembed')}",
        "collection": colecao,
    }


def write_report(relatorio: dict, destino: Path) -> None:
    destino.write_text(json.dumps(relatorio, indent=2, ensure_ascii=False) + "\n")
