"""Juiz de fundamentação: cada frase é sustentada pelos excertos que o modelo leu?

PORQUE EXISTE. A métrica de produção (`src/agents/grounding.py`: 0,5 × cosseno +
0,5 × palavras em comum, limiar 0,75) deu 0 de 69 respostas RAG acima do limiar
nos dois retidos (ADRs 365, 368), com a nota máxima em 0,651. Mede "parecido nas
palavras": uma frase em português que traduz fielmente um excerto em inglês
partilha quase só os nomes próprios, e fica perto de 0,4. Como régua para
comparar condições (H2b, H3) só marca zero, e duas condições que marcam zero
saem "iguais" por construção.

O QUE FAZ. Lê as MESMAS frases que a métrica de produção avaliou (gravadas no
`question_trace.grounding`), vai buscar ao Qdrant o texto dos excertos que o
modelo recebeu (os `chunk_id` gravados na corrida) e pergunta a um LLM, frase a
frase, se os excertos a sustentam. Corre DEPOIS e FORA do sistema: não mexe em
nenhuma resposta, nem nos números já reportados.

LIMITE DECLARADO. O juiz é o gpt-5-mini, a mesma família do modelo que escreveu
as respostas, e um juiz da mesma família tende a ser benevolente. Os números
deste juiz só se reportam depois de validados contra rótulos humanos
(`--amostra` exporta a amostra; `concordancia()` calcula o κ de Cohen).

    RUNS=evals/run_retido2_2026-11-24.json,evals/run_holdout_2026-11-24.json \\
        uv run --env-file .env python -m evals.juiz_fundamentacao

    # amostra aleatória de respostas reais (não corre em produção, ADR 373):
    AMOSTRA=40 DESDE=2026-11-26 uv run --env-file .env python -m evals.juiz_fundamentacao
"""

import asyncio
import json
import logging
import os
import pathlib
import random
from collections import Counter
from collections.abc import Awaitable, Callable

from sqlalchemy import select

from src.agents import grounding as grounding_mod
from src.agents import grounding_judge
from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.contracts import SentenceVerdict, SentenceVerdicts
from src.models.db import QuestionTrace
from src.tools import qdrant

logger = logging.getLogger(__name__)

COLLECTION = os.environ.get("COLLECTION", "esg_corpus_v4")

# O juiz é o do SISTEMA (ADR 373): o mesmo módulo, o mesmo prompt validado.
PROMPT_NAME = grounding_judge.PROMPT_NAME
ROTULOS = grounding_judge.ROTULOS
VeredictoFrase = SentenceVerdict
VeredictoResposta = SentenceVerdicts
julgar = grounding_judge.julgar


def resumir(julgadas: list[dict]) -> dict:
    """As métricas por frase e por resposta.

    `no_claim` sai do denominador: uma transição ("Em resumo:") não pode
    contar a favor nem contra. Uma resposta é "totalmente sustentada" quando
    todas as frases com afirmação são `supported`."""
    contagem: Counter[str] = Counter()
    respostas_totais = 0
    respostas_com_afirmacoes = 0
    for resposta in julgadas:
        rotulos = [v["label"] for v in resposta["veredictos"]]
        contagem.update(r or "sem_veredicto" for r in rotulos)
        com_afirmacao = [
            r for r in rotulos if r in ("supported", "partially_supported", "not_supported")
        ]
        if com_afirmacao:
            respostas_com_afirmacoes += 1
            respostas_totais += all(r == "supported" for r in com_afirmacao)
    avaliadas = sum(contagem[r] for r in ("supported", "partially_supported", "not_supported"))
    # Citações (ADR 372): que fração das frases COM afirmação cita um excerto, e
    # dessas, que fração o juiz dá como sustentada.
    com_afirmacao = [
        v
        for resposta in julgadas
        for v in resposta["veredictos"]
        if v["label"] in ("supported", "partially_supported", "not_supported")
    ]
    citadas = [v for v in com_afirmacao if v.get("citacoes")]
    return {
        "respostas": len(julgadas),
        "frases": sum(contagem.values()),
        "rotulos": dict(contagem),
        "frases_sustentadas": round(contagem["supported"] / avaliadas, 3) if avaliadas else None,
        "frases_pelo_menos_parciais": (
            round((contagem["supported"] + contagem["partially_supported"]) / avaliadas, 3)
            if avaliadas
            else None
        ),
        "frases_com_citacao": round(len(citadas) / len(com_afirmacao), 3)
        if com_afirmacao
        else None,
        "citadas_sustentadas": (
            round(sum(v["label"] == "supported" for v in citadas) / len(citadas), 3)
            if citadas
            else None
        ),
        "respostas_totalmente_sustentadas": (
            round(respostas_totais / respostas_com_afirmacoes, 3)
            if respostas_com_afirmacoes
            else None
        ),
    }


def concordancia(humanos: list[str], juiz: list[str]) -> float:
    """κ de Cohen entre os rótulos humanos e os do juiz, sobre os mesmos itens."""
    if len(humanos) != len(juiz) or not humanos:
        raise ValueError("as duas listas têm de ter o mesmo tamanho, maior do que zero")
    n = len(humanos)
    observada = sum(h == j for h, j in zip(humanos, juiz, strict=True)) / n
    ch, cj = Counter(humanos), Counter(juiz)
    esperada = sum(ch[r] * cj[r] for r in set(ch) | set(cj)) / (n * n)
    return 1.0 if esperada == 1 else (observada - esperada) / (1 - esperada)


# --- leitura do que a corrida guardou ----------------------------------------


async def _grounding_do_trace(trace_ids: list[str]) -> dict | None:
    """O relatório de fundamentação gravado, do turno que o tem (multi-turno: o último)."""
    async with get_session_factory()() as sessao:
        linhas = (
            await sessao.scalars(select(QuestionTrace).where(QuestionTrace.trace_id.in_(trace_ids)))
        ).all()
    por_id = {linha.trace_id: linha.grounding for linha in linhas}
    for trace_id in reversed(trace_ids):
        g = por_id.get(trace_id)
        if isinstance(g, dict) and not g.get("skipped") and g.get("sentences"):
            return g
    return None


async def _textos_dos_excertos(chunk_ids: list[str]) -> dict[str, str]:
    pontos = await qdrant.get_client().retrieve(COLLECTION, ids=chunk_ids, with_payload=["text"])
    return {str(p.id): (p.payload or {}).get("text", "") for p in pontos}


def _chunk_ids(resultado: dict) -> list[str]:
    vistos: dict[str, None] = {}
    for pesquisa in resultado.get("recuperados") or []:
        for c in pesquisa or []:
            if c.get("chunk_id"):
                vistos.setdefault(c["chunk_id"], None)
    return list(vistos)


async def julgar_corrida(
    resultados: list[dict],
    *,
    ler_grounding: Callable[[list[str]], Awaitable[dict | None]] = _grounding_do_trace,
    ler_excertos: Callable[[list[str]], Awaitable[dict[str, str]]] = _textos_dos_excertos,
    juiz: Callable[[list[str], list[str]], Awaitable[list[dict]]] = julgar,
) -> list[dict]:
    """Julga cada resposta RAG de uma corrida. As três leituras são injectáveis
    para os testes correrem sem base de dados, sem Qdrant e sem LLM."""
    julgadas = []
    for r in resultados:
        if r.get("nao_avaliado") or r.get("regime") != "grounded":
            continue
        grounding = await ler_grounding(r.get("trace_ids") or [])
        ids = _chunk_ids(r)
        if grounding is None or not ids:
            continue
        textos = await ler_excertos(ids)
        excertos = [textos[i] for i in ids if textos.get(i)]
        # Sem as citações "[e2]" (ADR 372): o juiz julga o conteúdo contra TODOS
        # os excertos, como na validação (κ = 0,74), e as citações medem-se à parte.
        originais = [s["sentence"] for s in grounding["sentences"]]
        frases = [grounding_mod.sem_citacoes(f) for f in originais]
        if not excertos or not frases:
            continue
        veredictos = await juiz(frases, excertos)
        julgadas.append(
            {
                "id": r["id"],
                "trace_ids": r.get("trace_ids"),
                "nota_de_producao": grounding.get("score"),
                "excertos": len(excertos),
                "veredictos": [
                    {
                        **v,
                        "nota_de_producao": s.get("score"),
                        "citacoes": grounding_mod.citacoes(s["sentence"]),
                    }
                    for v, s in zip(veredictos, grounding["sentences"], strict=True)
                ],
            }
        )
    return julgadas


def amostra_para_rotular(julgadas: list[dict], n: int = 40, semente: int = 7) -> list[dict]:
    """Frases para o David rotular, estratificadas pelo rótulo do juiz.

    Sem o rótulo do juiz no ficheiro, para o rótulo humano não se ancorar nele."""
    por_rotulo: dict[str, list[dict]] = {}
    for resposta in julgadas:
        for v in resposta["veredictos"]:
            if v["label"]:
                por_rotulo.setdefault(v["label"], []).append(
                    {"id": resposta["id"], "trace_ids": resposta.get("trace_ids"), **v}
                )
    rng = random.Random(semente)  # noqa: S311 — amostragem reproduzível, não criptografia
    escolhidas: list[dict] = []
    por_estrato = max(1, n // max(1, len(por_rotulo)))
    for rotulo in sorted(por_rotulo):
        itens = por_rotulo[rotulo]
        escolhidas += rng.sample(itens, min(por_estrato, len(itens)))
    rng.shuffle(escolhidas)
    return [
        {
            "item": i,
            "caso": e["id"],
            "trace_ids": e.get("trace_ids"),
            "frase": e["sentence"],
            "rotulo_humano": None,
        }
        for i, e in enumerate(escolhidas, start=1)
    ]


async def amostra_de_respostas_reais(n: int, desde: str | None = None) -> list[dict]:
    """N respostas RAG ao acaso do `question_trace`, na forma de uma corrida (ADR 373).

    É assim que o juiz avalia o sistema FORA do caminho da resposta: o David
    decidiu que ele não corre em produção, pelo custo; corre em testes e sobre
    amostras aleatórias de perguntas reais, que estão fora de qualquer conjunto
    sobre o qual se iterou. Só entram respostas com os excertos gravados
    (`grounding.chunk_ids`, gravado desde o ADR 373)."""
    from datetime import datetime

    from sqlalchemy import func

    consulta = select(QuestionTrace).where(QuestionTrace.answer_regime == "grounded")
    if desde:
        consulta = consulta.where(QuestionTrace.created_at >= datetime.fromisoformat(desde))
    async with get_session_factory()() as sessao:
        linhas = (await sessao.scalars(consulta.order_by(func.random()).limit(n * 4))).all()
    resultados = []
    for linha in linhas:
        ids = (linha.grounding or {}).get("chunk_ids") or []
        if not ids:
            continue
        resultados.append(
            {
                "id": linha.trace_id,
                "regime": "grounded",
                "nao_avaliado": None,
                "trace_ids": [linha.trace_id],
                "recuperados": [[{"chunk_id": c} for c in ids]],
            }
        )
        if len(resultados) == n:
            break
    return resultados


async def main() -> None:
    configure_logging()
    corridas = [p for p in os.environ.get("RUNS", "").split(",") if p]
    # AMOSTRA=N julga N respostas reais ao acaso (DESDE=AAAA-MM-DD opcional).
    if amostra := int(os.environ.get("AMOSTRA", "0") or 0):
        saida = pathlib.Path(os.environ.get("SAIDA", "evals/juiz_amostra_real.json"))
        julgadas = await julgar_corrida(
            await amostra_de_respostas_reais(amostra, os.environ.get("DESDE"))
        )
        relatorio = {"amostra": amostra, "resumo": resumir(julgadas), "respostas": julgadas}
        saida.write_text(json.dumps(relatorio, ensure_ascii=False, indent=1))
        print(json.dumps(relatorio["resumo"], ensure_ascii=False))
        print(f"escrito em {saida}")
        return
    saida = pathlib.Path(os.environ.get("SAIDA", "evals/juiz_fundamentacao.json"))
    relatorio: dict = {"corridas": {}}
    for caminho in corridas:
        julgadas = await julgar_corrida(json.loads(pathlib.Path(caminho).read_text()))
        relatorio["corridas"][caminho] = {"resumo": resumir(julgadas), "respostas": julgadas}
        print(caminho, json.dumps(resumir(julgadas), ensure_ascii=False))
    saida.write_text(json.dumps(relatorio, ensure_ascii=False, indent=1))
    print(f"escrito em {saida}")


if __name__ == "__main__":
    asyncio.run(main())
