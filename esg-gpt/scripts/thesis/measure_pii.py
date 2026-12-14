"""Existe PII no corpus e nas perguntas? (Fase 5.1, decisão da dependência)

Porquê medir antes de implementar. O `guardrails-ai` está no pyproject desde a
Fase 0 e não tem um único import. Metade do propósito que lhe estava atribuído já
foi cumprido por outra via — o re-ask de esquema da ADR 173 — e o que resta é
PII. Abrir a frente sem saber se há PII é construir contra um risco suposto; e
uma dependência que não se usa é dívida, não segurança.

DUAS superfícies, e não valem o mesmo:

  CORPUS   — relatórios públicos do Banco Mundial. PII aqui é incidental
             (autores, contactos institucionais) e já é pública. O risco é o
             sistema REPETIR um contacto numa resposta.
  PERGUNTAS — texto livre do utilizador. É a superfície que importa: vai para a
             API do Azure e fica no question_trace 90 dias. É aqui que um
             pedido com um nome, um email ou um número de telefone criaria dado
             pessoal que não existia antes.

Precisão antes de recall, de propósito. Os padrões são estreitos e
verificáveis — email, telefone internacional, IBAN, cartão, número
nacional — e cada acerto é impresso REDIGIDO para ser lido à mão. Um detector
de nomes de pessoa (Presidio, NER) teria recall maior e uma taxa de falsos
positivos que ninguém aqui consegue auditar: "Angola" e "Mekong" são entidades,
"Forest Area" parece um nome próprio, e o corpus é sobre países.

Corre: uv run --env-file .env python -m scripts.thesis.measure_pii
"""

import asyncio
import json
import pathlib
import re
from collections import Counter

import yaml
from sqlalchemy import select

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.db import QuestionTrace
from src.tools import qdrant

RAIZ = pathlib.Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "evals" / "pii_scan.json"
COLECAO = "esg_corpus"

# Padrões estreitos. Cada um tem de ser explicável numa linha, porque cada acerto
# vai ser lido à mão.
PADROES: dict[str, re.Pattern] = {
    # Um email precisa de @ e de um TLD alfabético: exclui "a@b" e handles.
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[A-Za-z]{2,}\b"),
    # Telefone com indicativo internacional explícito (+NN ...), 7 a 14 dígitos.
    # Sem o "+" não se distingue de um ano, de um código de indicador ou de um
    # valor — e o corpus é feito de números.
    "telefone_internacional": re.compile(r"\+\d{1,3}[\s().-]?(?:\d[\s().-]?){7,14}\d"),
    # IBAN: dois caracteres de país, dois dígitos de controlo, 11+ alfanuméricos.
    "iban": re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
    # Cartão de crédito: 13-16 dígitos em grupos, com separador ou sem ele.
    "cartao": re.compile(r"\b(?:\d[ -]?){12,15}\d\b"),
    # SSN dos EUA e NIF/NISS portugueses de 9 dígitos precedidos de rótulo: o
    # rótulo é o que evita apanhar qualquer número de nove dígitos.
    "numero_nacional": re.compile(
        r"\b(?:SSN|social security|NIF|NISS|VAT|tax id)\b[\s:#]*[\d-]{9,15}", re.IGNORECASE
    ),
}


def _luhn(digitos: str) -> bool:
    """O dígito de controlo de um cartão real. Sem isto o padrão tinha precisão
    ZERO neste corpus: apanhou 269 eixos de gráficos — "2020 2025 2030 2035
    2040" é indistinguível de um número de cartão para uma expressão regular, e
    este corpus é feito de séries de anos (o mesmo detrito de tabelas da ADR
    159). Com Luhn, um falso positivo exige que a sequência passe uma soma de
    controlo, o que acontece a ~1 em 10 por acaso — e as que sobram leem-se à
    mão."""
    numeros = [int(c) for c in digitos if c.isdigit()]
    if not 13 <= len(numeros) <= 16:
        return False
    total = 0
    for i, n in enumerate(reversed(numeros)):
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


# Contactos INSTITUCIONAIS não são dados pessoais: um email de departamento é o
# canal público de uma organização. Separados para não inflacionar a contagem.
INSTITUCIONAL = re.compile(
    r"^(?:info|contact|press|media|data|help|support|library|pubrights|feedback)@", re.IGNORECASE
)


def _redigir(texto: str, inicio: int, fim: int, volta: int = 45) -> str:
    """O acerto com contexto, mas com o acerto tapado: isto vai para um ficheiro
    versionado, e imprimir o dado ao medi-lo seria o próprio problema."""
    antes = texto[max(0, inicio - volta) : inicio].replace("\n", " ")
    depois = texto[fim : fim + volta].replace("\n", " ")
    return f"...{antes}[REDIGIDO:{fim - inicio} car]{depois}..."


def _varrer(texto: str) -> list[tuple[str, str, bool]]:
    """[(categoria, acerto redigido, é_institucional)] para um texto."""
    achados = []
    for categoria, padrao in PADROES.items():
        for m in padrao.finditer(texto or ""):
            if categoria == "cartao" and not _luhn(m.group()):
                continue
            institucional = categoria == "email" and bool(INSTITUCIONAL.match(m.group()))
            achados.append((categoria, _redigir(texto, m.start(), m.end()), institucional))
    return achados


async def _corpus() -> tuple[int, list[dict]]:
    cliente = qdrant.get_client()
    total = 0
    achados = []
    proximo = None
    while True:
        pontos, proximo = await cliente.scroll(
            COLECAO, limit=256, offset=proximo, with_payload=True
        )
        if not pontos:
            break
        for ponto in pontos:
            total += 1
            texto = (ponto.payload or {}).get("text") or ""
            for categoria, amostra, institucional in _varrer(texto):
                achados.append(
                    {
                        "onde": "corpus",
                        "categoria": categoria,
                        "institucional": institucional,
                        "source_file": (ponto.payload or {}).get("source_file"),
                        "amostra": amostra,
                    }
                )
        if proximo is None:
            break
    return total, achados


async def _perguntas() -> tuple[int, int, list[dict]]:
    """As perguntas REAIS (question_trace) e as do dataset."""
    achados = []
    async with get_session_factory()() as sessao:
        reais = (await sessao.execute(select(QuestionTrace.raw_message))).scalars().all()
    for texto in reais:
        for categoria, amostra, institucional in _varrer(texto or ""):
            achados.append(
                {
                    "onde": "pergunta_real",
                    "categoria": categoria,
                    "institucional": institucional,
                    "amostra": amostra,
                }
            )
    casos = yaml.safe_load((RAIZ / "evals" / "golden_dataset.yaml").read_text())["cases"]
    textos = [c["question"] for c in casos if "question" in c]
    textos += [t for c in casos for t in (c.get("turns") or [])]
    for texto in textos:
        for categoria, amostra, _ in _varrer(texto):
            achados.append({"onde": "pergunta_dataset", "categoria": categoria, "amostra": amostra})
    return len(reais), len(textos), achados


async def main() -> None:
    configure_logging()
    chunks, do_corpus = await _corpus()
    n_reais, n_dataset, das_perguntas = await _perguntas()
    achados = do_corpus + das_perguntas

    print(f"\ncorpus: {chunks} excertos")
    print(f"perguntas reais (question_trace): {n_reais}")
    print(f"perguntas do dataset: {n_dataset}\n")

    por_onde = Counter(a["onde"] for a in achados)
    por_categoria = Counter((a["onde"], a["categoria"], a.get("institucional")) for a in achados)
    print("acertos por superfície:", dict(por_onde) or "NENHUM")
    for (onde, categoria, institucional), n in sorted(por_categoria.items()):
        marca = " (institucional)" if institucional else ""
        print(f"  {onde:18s} {categoria:22s}{marca} {n}")

    print("\namostras redigidas (todas, para leitura à mão):")
    for a in achados[:40]:
        print(f"  [{a['onde']}/{a['categoria']}] {a.get('source_file') or ''} {a['amostra']}")
    if len(achados) > 40:
        print(f"  ... e {len(achados) - 40} mais em {SAIDA}")

    SAIDA.write_text(
        json.dumps(
            {
                "chunks": chunks,
                "perguntas_reais": n_reais,
                "perguntas_dataset": n_dataset,
                "achados": achados,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    print(f"\nescrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())
