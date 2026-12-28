#!/usr/bin/env bash
# Second test of H1 (ADR 467): 40 unseen calculation questions, C0 to C3, once, at commit $C.
#   C=<commit> evals/correr_teste2.sh
# For the smoke test on old questions: DS=retido1 IDS=HD-01,HD-15 REP=1 OUT=smoke_teste2_h1
set -u
C=${C:?}; DS=${DS:-teste2}; REP=${REP:-3}; OUT=${OUT:-teste2}; IDS=${IDS:-}; PAUSA=${PAUSA:-5}
M=/home/david/ESG_Thesis/esg-gpt; D=$M/evals/runs/$OUT; Y=$M/evals/${DS}_dataset.yaml
cd /home/david/ESG_Thesis_T2/esg-gpt || exit 1
export UV_PROJECT_ENVIRONMENT=$M/.venv CONTEXTUALIZADOR=2.29.0
[ "$(git rev-parse --short=7 HEAD)" = "$C" ] || { echo "worktree is not at $C"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "worktree is dirty"; exit 1; }
mkdir -p "$D"; sha256sum "$Y" | tee -a "$D/dataset.sha256"
BASE=(VERIFY_NUMBERS_ENABLED=true PROSE_CHECK_ENABLED=true SANDBOX_ENABLED=true SENTENCE_CHECK_ENABLED=true
  RETRIEVAL_MODE=hybrid RERANK_ENABLED=true HYDE_ENABLED=false FORCE_RETRIEVAL=false LANGSMITH_TRACING=false)
corre() {  # name extra-args env...
  local out=$D/$1.json nome=$1 extra=$2; shift 2
  [ -e "$out" ] && { echo "EXISTS $out, skipped"; return; }
  echo "== $nome $(date '+%d %H:%M')"
  # shellcheck disable=SC2086
  env "${BASE[@]}" "$@" uv run --no-sync --env-file "$M/.env" python "$M/evals/c1_prosa.py" --dataset "$Y" \
    --types lookup,derived_analysis ${IDS:+--ids "$IDS"} $extra --pause "$PAUSA" --repeat "$REP" --out "$out" \
    2>>"$D/$nome.err" >>"$D/$nome.log"
}
SEM="VERIFY_NUMBERS_ENABLED=false PROSE_CHECK_ENABLED=false"
corre C0 "--arm closed_book"
corre C1 "" $SEM SANDBOX_ENABLED=false
corre C2 "" $SEM
corre C3 ""
sha256sum "$Y" | tee -a "$D/dataset.sha256"
echo "END $(date '+%d %H:%M')"
