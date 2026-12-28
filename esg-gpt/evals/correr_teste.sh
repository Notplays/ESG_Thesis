#!/usr/bin/env bash
# Every condition of H1, H2 and H3 on one dataset, with the system frozen at $C (ADR 463, 464).
# The same script does the smoke test (old questions) and the test set:
#   DS=retido1 IDS=HL-01,HD-01,HI-01 REP=1 OUT=smoke_teste evals/correr_teste.sh
#   DS=teste REP=3 OUT=teste evals/correr_teste.sh
# <condition>.log keeps every model call by trace_id: run_full's tokens leave out the judge and HyDE.
# Every switch is set explicitly, so nothing depends on the .env of the day.
set -u
C=8a1d1e7; DS=${DS:?}; REP=${REP:?}; OUT=${OUT:?}; IDS=${IDS:-}; PAUSA=${PAUSA:-5}
M=/home/david/ESG_Thesis/esg-gpt; D=$M/evals/runs/$OUT; Y=$M/evals/${DS}_dataset.yaml
cd /home/david/ESG_Thesis_T/esg-gpt || exit 1
export UV_PROJECT_ENVIRONMENT=$M/.venv
[ "$(git rev-parse --short=7 HEAD)" = $C ] || { echo "worktree is not at $C"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "worktree is dirty"; exit 1; }
mkdir -p "$D"; sha256sum "$Y" | tee -a "$D/dataset.sha256"
BASE=(VERIFY_NUMBERS_ENABLED=true PROSE_CHECK_ENABLED=true SANDBOX_ENABLED=true SENTENCE_CHECK_ENABLED=true
  RETRIEVAL_MODE=hybrid RERANK_ENABLED=true HYDE_ENABLED=false FORCE_RETRIEVAL=false LANGSMITH_TRACING=false)
RUN=(uv run --no-sync --env-file "$M/.env")
filtro() { grep --line-buffered -vE '^\{|^ *$'; }
corre() {  # name types extra-args env...
  local nome=$1 tipos=$2 extra=$3; shift 3
  local out=$D/$nome.json; [ -e "$out" ] && { echo "EXISTS $out, skipped"; return; }
  echo "== $nome $(date '+%d %H:%M')"
  # shellcheck disable=SC2086
  env "${BASE[@]}" "$@" "${RUN[@]}" python ${MOD:--m evals.run_full} --dataset "$Y" --types "$tipos" ${IDS:+--ids "$IDS"} \
    $extra --pause "$PAUSA" --repeat "$REP" --out "$out" 2>>"$D/$nome.err" | tee -a "$D/$nome.log" | filtro
}
N=lookup,derived_analysis; I=interpretive; SEM="VERIFY_NUMBERS_ENABLED=false PROSE_CHECK_ENABLED=false"
# H1
corre C0 $N "--arm closed_book"
# C1 has its own prompt file: the active one asks for placeholders nothing fills (ADR 465)
MOD=$M/evals/c1_prosa.py; corre C1 $N "" $SEM SANDBOX_ENABLED=false; MOD=
corre C2 $N "" $SEM
corre C3 $N,$I ""
corre producao $N,$I "" VERIFY_NUMBERS_ENABLED=false
# Knowledge Mode: the four uncovered validation questions (the test set has none)
Y0=$Y; IDS0=$IDS
Y=$M/evals/retido1_dataset.yaml; IDS=HK-01,HK-02; corre knowledge_mode_1 $I ""
Y=$M/evals/retido2_dataset.yaml; IDS=HK2-01,HK2-02; corre knowledge_mode_2 $I ""
Y=$Y0; IDS=$IDS0
# H3: answers (R2 is C3), forced retrieval, ranking measures
corre R0 $I "" RETRIEVAL_MODE=dense RERANK_ENABLED=false
corre R1 $I "" RETRIEVAL_MODE=dense
corre R3 $I "" HYDE_ENABLED=true
corre forcada $I "" FORCE_RETRIEVAL=true
rank() { local n=$1; shift; [ -e "$D/recuperacao_$n.json" ] && return; echo "== recuperacao $n"
  env "${BASE[@]}" "$@" "${RUN[@]}" python -m scripts.thesis.measure_h3 --datasets "$Y" ${IDS:+--ids "$IDS"} \
    --out "$D/recuperacao_$n.json" 2>>"$D/recuperacao.err" | filtro; }
rank R0 RETRIEVAL_MODE=dense RERANK_ENABLED=false
rank R1 RETRIEVAL_MODE=dense
rank R2 X=1
rank R3 HYDE_ENABLED=true
[ -e "$D/recuperacao_bm25.json" ] || { echo "== recuperacao bm25"
  env "${BASE[@]}" RERANK_ENABLED=false "${RUN[@]}" python "$M/evals/h3_bm25.py" --datasets "$Y" ${IDS:+--ids "$IDS"} \
    --out "$D/recuperacao_bm25.json" 2>>"$D/recuperacao.err" | filtro; }
[ -e "$D/h3_sem_recuperacao.json" ] || { echo "== h3 baseline without retrieval"
  env "${BASE[@]}" "${RUN[@]}" python "$M/evals/h3_sem_recuperacao.py" --dataset "$DS" --sistema "$D/C3.json" \
    ${IDS:+--ids "$IDS"} --repeat "$REP" --out "$D/h3_sem_recuperacao.json" 2>>"$D/h3.err" | filtro; }
# H2: capture C3 once, inject the defects, resume the model after the refusal
S=$D/h2.states.jsonl
[ -e "$S" ] || { echo "== h2 capture $(date '+%d %H:%M')"
  # shellcheck disable=SC2086
  env "${BASE[@]}" "${RUN[@]}" python "$M/evals/h2_captura.py" --states "$S" --dataset "$Y" --types $N ${IDS:+--ids "$IDS"} \
    --pause "$PAUSA" --repeat 1 --out "$D/h2_captura.json" 2>>"$D/h2.err" | filtro; }
[ -e "$D/h2a_morada.json" ] || env "${BASE[@]}" "${RUN[@]}" python "$M/evals/h2_defeitos.py" "$S" --out "$D/h2a_morada.json" 2>>"$D/h2.err" | filtro
[ -e "$D/h2a_prosa.json" ] || env "${BASE[@]}" "${RUN[@]}" python "$M/evals/h2_prosa.py" "$S" --regua inferida --out "$D/h2a_prosa.json" 2>>"$D/h2.err" | filtro
[ -e "$D/h2b_prosa.json" ] || { echo "== h2b $(date '+%d %H:%M')"
  # shellcheck disable=SC2086
  env "${BASE[@]}" $SEM "${RUN[@]}" python "$M/evals/h2_correcao_prosa.py" --variantes "$D/h2a_prosa.json" "$S" \
    --versao-prompt 1.5.0 \
    --out "$D/h2b_prosa.json" 2>>"$D/h2.err" | filtro; }
[ -e "$D/h2b_prosa_pontuado.json" ] || env "${BASE[@]}" "${RUN[@]}" python "$M/evals/h2_correcao_prosa.py" --pontuar "$D/h2b_prosa.json" "$S" \
  --out "$D/h2b_prosa_pontuado.json" 2>>"$D/h2.err" | filtro
sha256sum "$Y" | tee -a "$D/dataset.sha256"
echo "END $(date '+%d %H:%M')"
