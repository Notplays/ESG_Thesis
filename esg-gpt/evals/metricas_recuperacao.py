"""Métricas de recuperação da H3 (§7.1), num sítio só.

Cada pergunta é descrita pelas POSIÇÕES (1-based) dos seus chunks-ouro no
ranking final; uma pergunta sem ouro não entra na média — não há o que medir.

Quatro métricas, porque respondem a perguntas diferentes:

- `recall_at_k`         fração do ouro que chega ao top-k. Com mais ouro do que
                        lugares, o máximo é k/|ouro| e não 1 — penaliza o
                        sistema por um limite que é do corte, não do ranking.
- `capped_recall_at_k`  o mesmo, dividido por min(k, |ouro|): 1.0 quando o top-k
                        está CHEIO de ouro. É o R_cap@k do BEIR (Thakur et al.,
                        2021), pela mesma razão: o número de relevantes varia
                        entre perguntas e o corte não.
- `mrr`                 1 / posição do primeiro ouro — quão cedo aparece o melhor.
- `hit_at_k`            fração de perguntas com PELO MENOS um ouro no top-k — o
                        que decide se o modelo recebe alguma fonte certa.

Medido no conjunto-ouro de 2026-11-23, reranker sobre contexto + excerto (ADR
343): Recall@3 0.633, normalizado 0.650; com os chunks-ouro propostos na revisão
(evals/gold_chunks_revisao_2026-11-23.md), 0.667 e 0.783.
"""

from collections.abc import Sequence


def _com_ouro(posicoes: Sequence[Sequence[int]]) -> list[list[int]]:
    return [sorted(p) for p in posicoes if p]


def recall_at_k(posicoes: Sequence[Sequence[int]], k: int) -> float:
    perguntas = _com_ouro(posicoes)
    if not perguntas:
        return 0.0
    return sum(len([x for x in p if x <= k]) / len(p) for p in perguntas) / len(perguntas)


def capped_recall_at_k(posicoes: Sequence[Sequence[int]], k: int) -> float:
    perguntas = _com_ouro(posicoes)
    if not perguntas:
        return 0.0
    return sum(len([x for x in p if x <= k]) / min(k, len(p)) for p in perguntas) / len(perguntas)


def mrr(posicoes: Sequence[Sequence[int]]) -> float:
    perguntas = _com_ouro(posicoes)
    if not perguntas:
        return 0.0
    return sum(1 / p[0] for p in perguntas) / len(perguntas)


def hit_at_k(posicoes: Sequence[Sequence[int]], k: int) -> float:
    perguntas = _com_ouro(posicoes)
    if not perguntas:
        return 0.0
    return sum(1 for p in perguntas if p[0] <= k) / len(perguntas)


def todas(posicoes: Sequence[Sequence[int]]) -> dict[str, float]:
    """As métricas que a §7.1 reporta, arredondadas, prontas para um relatório."""
    return {
        "recall_at_10": round(recall_at_k(posicoes, 10), 3),
        "recall_at_3": round(recall_at_k(posicoes, 3), 3),
        "capped_recall_at_3": round(capped_recall_at_k(posicoes, 3), 3),
        "mrr": round(mrr(posicoes), 3),
        "hit_at_3": round(hit_at_k(posicoes, 3), 3),
    }
