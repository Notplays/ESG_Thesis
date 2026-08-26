"""ADR 58 — multilingual resolution eval harness.

Standalone, NOT part of evals/golden_dataset.yaml (still an empty Fase-7
stub for end-to-end LLM answers) — this measures the RESOLUTION CASCADE
component in isolation: fuzzy (src.tools.resolution) vs. semantic
(embeddings + Qdrant), independently, per question, per language.

Replicates the REAL production gate, not a simplified top-1 comparison:
fetches top_k=TOP_K candidates (matching tools_registry.py) and calls
resolution.is_confident() with the same thresholds the live pipeline
uses (SCORE_THRESHOLD/MARGIN_THRESHOLD for fuzzy, SEMANTIC_SCORE_THRESHOLD
for semantic) — an earlier top_k=1 version of this script was
misleading: raw top-1 accuracy looked terrible (~15%) purely because
natural-language sentences score fuzzy candidates in a noisy 0.45-0.55
band that the real system would never auto-accept in the first place
(it requires score>=0.85 AND a clear margin over the runner-up). What
actually matters for ADR 58's decision is measured here as two numbers
per language:
- confident_rate: how often the gate would let this method answer at all
  without asking for clarification
- confident_accuracy: OF the cases it was confident about, how many were
  actually right — this is the false-positive risk that decides whether
  a language is safe to enable fuzzy for. A low confident_rate with high
  confident_accuracy is safe-but-cautious (falls through to clarification/
  semantic often); a high confident_rate with low confident_accuracy is
  dangerous (confidently wrong).

This is a smoke test (~70 questions), not a statistically powered
decision — treat the output as a directional signal, same caveat as
every other provisional threshold in this project (ADR 56).

Needs the real indicator catalog (Postgres) and Qdrant collection:
    uv run --env-file .env python -m scripts.eval_multilingual_resolution
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from src.agents.tools_registry import SEMANTIC_SCORE_THRESHOLD, TOP_K
from src.tools import embeddings, qdrant, resolution
from src.tools.resolution import ScoredMatch

DATASET_PATH = Path(__file__).parent / "multilingual_resolution_eval.json"
RESULTS_PATH = Path(__file__).parent / "multilingual_resolution_eval_results.json"


async def _fuzzy_matches(question: str) -> list[ScoredMatch]:
    return await resolution.resolve_indicator(question, top_k=TOP_K)


async def _semantic_matches(question: str) -> list[ScoredMatch]:
    vectors = await embeddings.embed([question])
    results = await qdrant.search_indicators(vectors[0], top_k=TOP_K)
    return [
        ScoredMatch(code=code, name=name, score=score, method="semantic")
        for code, name, score in results
    ]


def _top1(matches: list[ScoredMatch]) -> tuple[str | None, float]:
    if not matches:
        return None, 0.0
    return matches[0].code, matches[0].score


async def _evaluate_case(case: dict) -> dict:
    question = case["question"]
    expected = case.get("expected_indicator_code")

    fuzzy_matches = await _fuzzy_matches(question)
    fuzzy_code, fuzzy_score = _top1(fuzzy_matches)
    fuzzy_confident = resolution.is_confident(fuzzy_matches)

    semantic_matches = await _semantic_matches(question)
    semantic_code, semantic_score = _top1(semantic_matches)
    semantic_confident = resolution.is_confident(
        semantic_matches, score_threshold=SEMANTIC_SCORE_THRESHOLD
    )

    return {
        "id": case["id"],
        "language": case.get("language"),
        "question": question,
        "expected": expected,
        "fuzzy_code": fuzzy_code,
        "fuzzy_score": round(fuzzy_score, 4),
        "fuzzy_confident": fuzzy_confident,
        "fuzzy_confident_correct": fuzzy_confident and fuzzy_code == expected,
        "fuzzy_false_positive": fuzzy_confident and fuzzy_code != expected,
        "semantic_code": semantic_code,
        "semantic_score": round(semantic_score, 4),
        "semantic_confident": semantic_confident,
        "semantic_confident_correct": semantic_confident and semantic_code == expected,
        "semantic_false_positive": semantic_confident and semantic_code != expected,
    }


def _rate(rows: list[dict], key: str) -> float:
    return sum(bool(r[key]) for r in rows) / len(rows) if rows else 0.0


def _print_summary(rows: list[dict]) -> None:
    by_language: dict[str, list[dict]] = {}
    for row in rows:
        by_language.setdefault(row["language"] or "n/a", []).append(row)

    header = (
        f"{'language':<10} {'n':>3}  {'fuzzy_conf%':>11} {'fuzzy_FP':>8} "
        f"{'fuzzy_conf_acc':>14}  {'sem_conf%':>9} {'sem_FP':>7} {'sem_conf_acc':>12}"
    )
    print(header)
    print("-" * len(header))
    for language, group in sorted(by_language.items()):
        n = len(group)
        fuzzy_confident_rows = [r for r in group if r["fuzzy_confident"]]
        semantic_confident_rows = [r for r in group if r["semantic_confident"]]
        print(
            f"{language:<10} {n:>3}  "
            f"{_rate(group, 'fuzzy_confident'):>10.0%}  "
            f"{sum(r['fuzzy_false_positive'] for r in group):>8} "
            f"{_rate(fuzzy_confident_rows, 'fuzzy_confident_correct'):>13.0%}   "
            f"{_rate(group, 'semantic_confident'):>8.0%}  "
            f"{sum(r['semantic_false_positive'] for r in group):>7} "
            f"{_rate(semantic_confident_rows, 'semantic_confident_correct'):>11.0%}"
        )

    fp_rows = [r for r in rows if r["fuzzy_false_positive"] or r["semantic_false_positive"]]
    if fp_rows:
        print("\nConfident-but-wrong cases (the ones that matter for ADR 58):")
        for r in fp_rows:
            if r["fuzzy_false_positive"]:
                print(
                    f"  [fuzzy/{r['language']}] {r['id']}: expected={r['expected']!r} "
                    f"got={r['fuzzy_code']!r} score={r['fuzzy_score']}"
                )
            if r["semantic_false_positive"]:
                print(
                    f"  [semantic/{r['language']}] {r['id']}: expected={r['expected']!r} "
                    f"got={r['semantic_code']!r} score={r['semantic_score']}"
                )


async def run() -> None:
    dataset: dict[str, Any] = json.loads(DATASET_PATH.read_text())
    rows = [await _evaluate_case(case) for case in dataset["cases"]]

    _print_summary(rows)
    RESULTS_PATH.write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    print(f"\nFull results written to {RESULTS_PATH}")


if __name__ == "__main__":
    asyncio.run(run())
