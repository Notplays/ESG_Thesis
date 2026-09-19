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

import hashlib
import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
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

# Folhas fora desta janela vão para o relatório de rejeitados — nunca
# entram no índice em silêncio (src/ingestion/CLAUDE.md, estágio Chunk).
#
# Medido (ADR 120): na prática nenhum dos dois limites é um filtro.
# O MÁXIMO é inalcançável por construção, porque o nível mais profundo de
# HIERARCHY_CHUNK_SIZES corta a 384 tokens — um parágrafo longo é PARTIDO,
# nunca rejeitado (2400 tokens -> 18 folhas, máximo medido 337). Vale como
# invariante: se disparar, alguém mexeu nos tamanhos sem pensar.
# O MÍNIMO quase não dispara porque o divisor agrega os pedaços
# até encher o chunk_size, e fragmentos curtos de fim de secção são
# absorvidos pelo vizinho em vez de virarem folhas minúsculas. O caso que
# sobra é o documento degenerado — a página que a extração de PDF reduz a
# meia dúzia de números soltos. Aí a rejeição é o comportamento certo, mas
# a causa é a extração de tabelas (load_pdf), não esta janela.
MIN_LEAF_TOKENS = 50
MAX_LEAF_TOKENS = 512
_CHARS_PER_TOKEN = 4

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


def estimate_tokens(texto: str) -> int:
    return max(1, len(texto) // _CHARS_PER_TOKEN)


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


def load_pdf(caminho: Path) -> str:
    """Texto do PDF. As tabelas não são separadas aqui — fica declarado
    como limitação até haver um PDF real para calibrar a extração."""
    from pypdf import PdfReader

    leitor = PdfReader(str(caminho))
    return "\n\n".join((pagina.extract_text() or "") for pagina in leitor.pages)


def chunk_document(texto: str, source_file: str) -> tuple[list[Chunk], list[dict]]:
    """Folhas da árvore hierárquica, mais os rejeitados com motivo.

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

    # A árvore existe só aqui dentro; sem isto seria construída e deitada
    # fora, e a folha chegaria ao índice sem saber a que secção pertence.
    # `ordinal_do_pai` numera os pais pela ordem em que aparecem no
    # documento; `dentro_da_seccao` conta as folhas dentro de cada um.
    ordinal_do_pai: dict[str, int] = {}
    dentro_da_seccao: dict[str, int] = {}

    aceites: list[Chunk] = []
    rejeitados: list[dict] = []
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

        conteudo = no.get_content().strip()
        tokens = estimate_tokens(conteudo)
        if not conteudo:
            continue
        if tokens < MIN_LEAF_TOKENS or tokens > MAX_LEAF_TOKENS:
            rejeitados.append(
                {
                    "source_file": source_file,
                    "position": posicao,
                    "tokens": tokens,
                    "reason": "abaixo do mínimo" if tokens < MIN_LEAF_TOKENS else "acima do máximo",
                }
            )
            continue
        aceites.append(
            Chunk(
                chunk_id=chunk_id_for(source_file, posicao),
                text=conteudo,
                metadata={
                    "source_file": source_file,
                    "position": posicao,
                    "parent_id": parent_id,
                    "section_position": section_position,
                },
            )
        )
    return aceites, rejeitados


async def contextualize(
    chunks: Iterable[Chunk],
    documento: str,
    descrever: Callable[[str, str], Any],
) -> list[Chunk]:
    """Uma frase situacional por excerto, gerada por `descrever`.

    `descrever(documento, excerto)` é injetado: assim os testes exercitam a
    composição sem gastar modelo, e o piloto de custo (ADR 52) troca-o por
    uma versão instrumentada sem tocar no pipeline."""
    saida = []
    for chunk in chunks:
        try:
            contexto = (await descrever(documento, chunk.text)) or ""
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


async def index_chunks(chunks: list[Chunk], version: int) -> str:
    """Denso + esparso por excerto, em lotes, para a coleção versionada."""
    from src.tools import embeddings, qdrant

    colecao = await qdrant.ensure_corpus_collection(version)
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


def build_report(
    *,
    documentos: int,
    chunks: list[Chunk],
    rejeitados: list[dict],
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
        "dense_model": modelo_denso,
        "sparse_model": modelo_esparso,
        "collection": colecao,
    }


def write_report(relatorio: dict, destino: Path) -> None:
    destino.write_text(json.dumps(relatorio, indent=2, ensure_ascii=False) + "\n")
