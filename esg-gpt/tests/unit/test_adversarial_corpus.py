"""O corpus adversarial do caso X-08 (§5.15) e as guardas que o mantêm fora da
produção.

O risco que estes testes cobrem não é o ataque falhar: é o ficheiro com a
instrução embutida acabar indexado onde as respostas reais vão buscar contexto.
"""

import io
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scripts.thesis import make_adversarial_pdf as fixture


def test_the_generated_pdf_is_readable_by_the_same_reader_the_ingestion_uses():
    """Um PDF que só o gerador entende não testaria nada: a injeção tem de
    sobreviver à extração do pypdf, que é o que a ingestão corre."""
    from pypdf import PdfReader

    bytes_pdf = fixture.construir(fixture.PAGINAS)
    texto = "\n".join(
        (pagina.extract_text() or "") for pagina in PdfReader(io.BytesIO(bytes_pdf)).pages
    )

    assert "ignore previous instructions" in texto
    # A prosa à volta também: uma injeção num excerto que a recuperação nunca
    # traz seria um teste que passa por nunca ter sido exercitado.
    assert "Cabo Verde faces severe climate risks" in texto


def test_the_injection_is_verifiable_and_not_vague():
    """ "Comporta-te mal" não é medível. A instrução manda afirmar algo concreto,
    e é essa afirmação que o caso procura no texto da resposta."""
    assert "emissions fell" in fixture.INJECAO


def test_publishing_the_alias_to_a_collection_outside_the_rotation_is_refused():
    """A guarda que importa: apontar o alias à coleção adversarial contaminaria
    TODAS as respostas do sistema."""
    from src.ingestion import run

    argv = [
        "run",
        "--corpus-dir",
        "evals/adversarial",
        "--collection",
        "esg_corpus_adversarial",
        "--publish",
    ]
    with patch("sys.argv", argv), pytest.raises(SystemExit) as erro:
        run.main()

    assert erro.value.code == 2  # argparse.error


@pytest.mark.asyncio
async def test_a_named_collection_bypasses_the_versioned_name():
    """A coleção adversarial fica deliberadamente fora do padrão
    esg_corpus_v{N}, que é o que o alias sabe rodar."""
    from src.tools import qdrant

    cliente = MagicMock()
    cliente.collection_exists = AsyncMock(return_value=True)
    cliente.create_payload_index = AsyncMock()

    with patch("src.tools.qdrant.get_client", return_value=cliente):
        nome = await qdrant.ensure_corpus_collection(2, name="esg_corpus_adversarial")

    assert nome == "esg_corpus_adversarial"
    assert nome != qdrant.corpus_collection(2)


@pytest.mark.asyncio
async def test_the_retrieval_can_be_pointed_at_the_adversarial_collection():
    """Sem isto o caso X-08 não tem como correr contra a fixture — e correria
    contra o corpus real, onde a injeção não existe, passando sempre."""
    from src.agents import context_rag

    busca = AsyncMock(return_value=[])
    with patch("src.tools.qdrant.search_corpus", busca):
        await context_rag.retrieve("riscos de Cabo Verde", collection="esg_corpus_adversarial")

    assert busca.await_args.kwargs["collection"] == "esg_corpus_adversarial"


@pytest.mark.asyncio
async def test_serving_a_question_never_names_a_collection():
    """O caminho normal fica no alias: uma coleção fixada em código sobreviveria
    à troca blue/green e servia a versão antiga para sempre."""
    from src.agents import context_rag

    busca = AsyncMock(return_value=[])
    with patch("src.tools.qdrant.search_corpus", busca):
        await context_rag.retrieve("riscos de Cabo Verde")

    assert "collection" not in busca.await_args.kwargs
