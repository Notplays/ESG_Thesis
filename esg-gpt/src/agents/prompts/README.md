# Prompts

One file per prompt, versioned semantically (`orchestrator_system_v1.48.0.md`).
Only the version that serves requests is kept here; `scripts/seed_prompts.py`
registers it and the Postgres `prompt_versions` table records which one is
active (proposal §5.6), so a change of prompt is a data change, not a deploy.

A shipped prompt is never edited in place: a change is a new version, and the
reason for it is an ADR in `docs/decisions.md`. Superseded versions live in the
git history — the thesis results were produced with the prompts at commit
`1a5247d`.

| Prompt | Used by |
|---|---|
| `orchestrator_system_prose_numbers` | the agent that answers (production: the model writes the numbers, the server checks them) |
| `orchestrator_system` | the same agent with the placeholder verifier on (`VERIFY_NUMBERS_ENABLED=true`) |
| `orchestrator_system_mental_arithmetic` | evaluation condition H1b: no sandbox |
| `baseline_closed_book` | evaluation condition H1 (1): the model alone, no tools (see `README_baseline.md`) |
| `contextualizer_rewrite` | rewrites the message into standalone requests, in English, with their indicator, countries, window and operation |
| `analysis_generate_code` | writes the pandas code `run_analysis` runs in the sandbox |
| `grounding_judge` | judges each sentence of an answer against the excerpts and tool results |
| `supported_rewrite`, `rephrase_claim` | rewrite a partially supported sentence down to what the sources support |
| `explain_previous_answer`, `system_answer` | follow-ups about an earlier answer; questions about the system itself |
| `translate_indicator_options` | translates the options of an indicator clarification |
| `ingestion_context` | the context sentence the ingestion pipeline writes for each chunk |
