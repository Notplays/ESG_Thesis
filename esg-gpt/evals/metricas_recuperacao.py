"""Métricas de recuperação da H3 (§7.1), num sítio só.

Cada pergunta é um par (POSIÇÕES 1-based dos chunks-ouro ENCONTRADOS no ranking,
TOTAL de chunks-ouro anotados). O total é necessário: um chunk-ouro que a
recuperação nunca trouxe não tem posição, e sem o total não conta como falhado.
Foi o defeito dos scripts de medição até 2026-11-23 (ADR 343): dividiam pelas
posições encontradas, e o Recall@10 saía 1.0 por construção. Uma pergunta sem
ouro anotado não entra na média.

Quatro métricas, porque respondem a perguntas diferentes:

- `recall_at_k`         fração do ouro que chega ao top-k. Com mais ouro do que
                        lugares, o máximo é k/|ouro| e não 1.
- `capped_recall_at_k`  o mesmo, dividido por min(k, |ouro|): 1.0 quando o top-k
                        está CHEIO de ouro. É o R_cap@k do BEIR (Thakur et al.,
                        2021), pela mesma razão: o número de relevantes varia
                        entre perguntas e o corte não.
- `mrr`                 1 / posição do primeiro ouro (0 se nenhum foi trazido).
- `hit_at_k`            fração de perguntas com PELO MENOS um ouro no top-k — o
                        que decide se o modelo recebe alguma fonte certa.

Duas descritivas, fora das comparações da H3 (ADR 433):

- `precision_at_k`      ouro no top-k / k. O ouro é um SUBCONJUNTO do que é
                        relevante, por isso subestima a precisão real.
- `ndcg_at_k`           relevância binária, ganho 1/log2(posição+1), dividido
                        pelo ideal de min(k, |ouro|) ouros nos primeiros lugares.
"""

import math
from collections.abc import Sequence

Pergunta = tuple[Sequence[int], int]


def _com_ouro(perguntas: Sequence[Pergunta]) -> list[tuple[list[int], int]]:
    saida = []
    for posicoes, total in perguntas:
        if total <= 0:
            continue
        if len(posicoes) > total:
            raise ValueError(f"{len(posicoes)} posições para {total} chunks-ouro")
        saida.append((sorted(posicoes), total))
    return saida


def recall_at_k(perguntas: Sequence[Pergunta], k: int) -> float:
    validas = _com_ouro(perguntas)
    if not validas:
        return 0.0
    return sum(len([x for x in p if x <= k]) / t for p, t in validas) / len(validas)


def capped_recall_at_k(perguntas: Sequence[Pergunta], k: int) -> float:
    validas = _com_ouro(perguntas)
    if not validas:
        return 0.0
    return sum(len([x for x in p if x <= k]) / min(k, t) for p, t in validas) / len(validas)


def mrr(perguntas: Sequence[Pergunta]) -> float:
    validas = _com_ouro(perguntas)
    if not validas:
        return 0.0
    return sum((1 / p[0]) if p else 0.0 for p, _ in validas) / len(validas)


def hit_at_k(perguntas: Sequence[Pergunta], k: int) -> float:
    validas = _com_ouro(perguntas)
    if not validas:
        return 0.0
    return sum(1 for p, _ in validas if p and p[0] <= k) / len(validas)


def precision_at_k(perguntas: Sequence[Pergunta], k: int) -> float:
    validas = _com_ouro(perguntas)
    if not validas:
        return 0.0
    return sum(len([x for x in p if x <= k]) / k for p, _ in validas) / len(validas)


def ndcg_at_k(perguntas: Sequence[Pergunta], k: int) -> float:
    validas = _com_ouro(perguntas)
    if not validas:
        return 0.0

    def ganho(posicoes: Sequence[int]) -> float:
        return sum(1 / math.log2(x + 1) for x in posicoes)

    return sum(
        ganho([x for x in p if x <= k]) / ganho(range(1, min(k, t) + 1)) for p, t in validas
    ) / len(validas)


def todas(perguntas: Sequence[Pergunta]) -> dict[str, float]:
    """As métricas que a §7.1 reporta, arredondadas, prontas para um relatório."""
    return {
        "recall_at_10": round(recall_at_k(perguntas, 10), 3),
        "recall_at_3": round(recall_at_k(perguntas, 3), 3),
        "capped_recall_at_3": round(capped_recall_at_k(perguntas, 3), 3),
        "mrr": round(mrr(perguntas), 3),
        "hit_at_3": round(hit_at_k(perguntas, 3), 3),
    }
