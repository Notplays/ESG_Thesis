"""Quanto é que tabelas e figuras poluem os excertos indexados? (ADR 159)

A limitação foi declarada — nenhum caso do golden dataset depende de um número
que só exista numa tabela ou figura. Uma declaração com um número por trás é
melhor do que uma declaração: este script conta.

Não decide se um excerto é "bom" ou "mau" — mede três sinais mecânicos e
mostra exemplos, para a leitura ser feita por quem escreve a tese e não por
uma heurística:

  digitos     fração de caracteres que são dígitos ou separadores numéricos
  palavras    fração de tokens que são palavras (>=3 letras seguidas)
  rotulo      o excerto começa por "Figure N" / "Table N" / "Figura N" ...

Um excerto de prosa de relatório tem tipicamente muitas palavras e poucos
dígitos; uma tabela achatada em texto tem o inverso. O corte usado para contar
(<35% de palavras OU >25% de dígitos) é uma convenção deste levantamento, e o
relatório imprime a distribuição inteira para quem quiser outro.
"""

import asyncio
import collections
import re

from src.tools import qdrant

_PALAVRA = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_TOKEN = re.compile(r"\S+")
_DIGITO = re.compile(r"[\d.,%)(]")
_ROTULO = re.compile(
    r"^\s*(figure|fig\.|table|tabela|figura|quadro|chart|exhibit)\s*[\d.]+", re.IGNORECASE
)

LIMIAR_PALAVRAS = 0.35
LIMIAR_DIGITOS = 0.25


def sinais(texto: str) -> dict:
    tokens = _TOKEN.findall(texto)
    return {
        "digitos": len(_DIGITO.findall(texto)) / max(len(texto), 1),
        "palavras": len(_PALAVRA.findall(texto)) / max(len(tokens), 1),
        "rotulo": bool(_ROTULO.match(texto)),
        "chars": len(texto),
    }


async def main() -> None:
    cliente = qdrant.get_client()
    colecao = (await cliente.get_aliases()).aliases
    nome = next(a.collection_name for a in colecao if a.alias_name == qdrant.CORPUS_ALIAS)

    pontos: list[dict] = []
    proximo = None
    while True:
        lote, proximo = await cliente.scroll(
            nome, limit=256, offset=proximo, with_payload=True, with_vectors=False
        )
        pontos.extend(p.payload for p in lote)
        if proximo is None:
            break

    print(f"coleção: {nome}  excertos: {len(pontos)}\n")

    suspeitos = []
    por_documento = collections.Counter()
    total_por_documento = collections.Counter()
    histograma = collections.Counter()
    rotulados = 0

    for payload in pontos:
        texto = payload.get("text") or ""
        s = sinais(texto)
        ficheiro = payload.get("source_file") or "?"
        total_por_documento[ficheiro] += 1
        histograma[round(s["palavras"], 1)] += 1
        rotulados += s["rotulo"]
        if s["palavras"] < LIMIAR_PALAVRAS or s["digitos"] > LIMIAR_DIGITOS:
            suspeitos.append((s, ficheiro, texto))
            por_documento[ficheiro] += 1

    print(f"Excertos que começam por um rótulo de figura/tabela: {rotulados}")
    print(
        f"Excertos suspeitos (palavras<{LIMIAR_PALAVRAS} ou dígitos>{LIMIAR_DIGITOS}): "
        f"{len(suspeitos)}  ({len(suspeitos) / len(pontos) * 100:.1f}%)\n"
    )

    print("Distribuição da fração de palavras (arredondada a 0.1):")
    for faixa in sorted(histograma):
        barra = "#" * max(1, round(histograma[faixa] / len(pontos) * 200))
        print(f"  {faixa:.1f}  {histograma[faixa]:5}  {barra}")

    print("\nPor documento (suspeitos / total):")
    for ficheiro in sorted(total_por_documento):
        s, t = por_documento[ficheiro], total_por_documento[ficheiro]
        print(f"  {ficheiro:32} {s:4}/{t:4}  {s / t * 100:5.1f}%")

    print("\nOs 8 mais extremos (menos palavras):")
    for s, ficheiro, texto in sorted(suspeitos, key=lambda x: x[0]["palavras"])[:8]:
        recorte = " ".join(texto.split())[:180]
        print(f"\n  [{ficheiro} | palavras={s['palavras']:.2f} digitos={s['digitos']:.2f}]")
        print(f"  {recorte}")


if __name__ == "__main__":
    asyncio.run(main())
