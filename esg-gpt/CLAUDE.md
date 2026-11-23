# ESG-GPT — Agentic system over World Bank ESG indicators (proposal v10.1 FINAL)

MSc thesis project. A verified multi-agent system answering natural-language
questions about World Bank ESG indicators via tool-calling (exact data) +
multi-stage RAG (qualitative context) + conversational memory by query
contextualization, with three explicit operating regimes.

## Architecture (one-paragraph mental model)
OpenWebUI (local login; history display-only) → Pipe Function (current
message + thread_id + token-capped history window + forwarded user API key)
→ FastAPI (validates API key against Key Vault/.env; rate-limit key =
user_id; trace ID) → Contextualizer (rewrites to standalone question when thread
has history; interpretation ALWAYS shown when used) → Supervisor routes
`lookup | derived_analysis | interpretive` → Query Planning (hybrid cascade:
fuzzy → semantic over indicator-metadata collection; ambiguous → interrupt()
+ resumable clarification) → Structured Retrieval (World Bank API, Redis
cache, Postgres snapshots, explicit coverage_ratio) → [derived] sandboxed
code exec / [interpretive] RAG (English question → hybrid RRF, country
filter → reranker ONCE against the question; HyDE measured and off by
default, ADR 351) → Guardrails +
Verifier → Report with per-number lineage. Ingestion is a SEPARATE LlamaIndex
pipeline (one-shot compose service) — never mix into the serving path.

## The three regimes (§5.2 of the proposal — core logic)
| Regime | When | RAG | Grounding | Numeric verifier | User flag |
|---|---|---|---|---|---|
| Lookup | numeric/factual | not used | n/a | runs (deterministic) | — |
| RAG mode | interpretive, corpus covers | runs | runs; <0.75 → deliver WITH low-confidence warning + audit + posterior-analysis queue (never blocks) | runs | only if grounding low |
| Knowledge mode | interpretive, no corpus coverage (reranker top-1 < **0.547** over context + excerpt, ADR 347 — excerpts dropped, ADR 158) | empty retrieval | skipped (`no_corpus_coverage`) | runs | MANDATORY |

Philosophy in one line: numbers get corrected, weak claims get flagged,
missing sources get admitted — nothing blocks, everything is audited.
Grounding checks SUPPORT-BY-SOURCES, not truth.

## Key invariants (never violate)
1. **No LLM-generated numbers.** Every numeric value comes from the World
   Bank API and is verified by exact match — in ALL three regimes (Knowledge
   Mode included). Divergence → auto-correct from source, never LLM "fixes".
2. **Every agent returns a Pydantic model.** No free text between agents.
3. **Every answer carries lineage** per number + data_snapshot_id.
4. **Missing data is reported, never inferred.** coverage_ratio drives a
   graduated decision (1.0 / 0.5–0.99 partial / <0.5 warn via clarification /
   0.0 immediate "no data"); missing years appear as N/A, never omitted.
5. **Inference must be explicit, shown, logged, confirmable.** Contextualizer
   rewrites are displayed when used_history=True and audited; confidence
   <0.75 → confirmation via the same interrupt() clarification mechanism.
   History feeds ONLY the Contextualizer — never Supervisor or answer agents.
6. **HyDE output is query-path only.** HydeRewrite is never accepted by any
   answer-path function. Enforced by typing + a dedicated unit test.
7. **Verify before release — never stream answer tokens.** SSE streams
   per-step progress events; final text is delivered whole, post-verification.

## Prioridades do produto (instrução do David, 2026-11-18)

**Um sistema que FUNCIONE e responda com pouca latência.** Quando o modelo
precisa de mais contexto para acertar, dá-lho — mais variáveis do servidor no
que ele lê, em vez de o deixar adivinhar e corrigir depois.

Onde pôr esse contexto, e isto está medido: **no resultado da ferramenta, não no
prompt**. É o canal a que ele reage — as recusas deste sistema funcionam todas
por aí — e quatro versões do prompt do orquestrador não mudaram um hábito
estabelecido (ADR 268). Uma nota local, ao lado dos dados, chega no momento em
que a decisão é tomada (`_com_a_nota_do_servidor`, ADR 298).

E serve a latência pela mesma razão: **cada correcção evitada é uma ida ao
modelo que não acontece.** O caminho "modelo erra → servidor repara → recusa →
nova ida" custa idas; dizer-lhe antes custa zero.

Ordem de preferência quando há escolha:
1. o servidor **decide** o que pode determinar (critério, operação, janela, ano)
2. o servidor **diz** ao modelo o que sabe, no resultado da ferramenta
3. o servidor **recusa** e manda refazer (custa uma ida)
4. pedir pelo prompt — última opção, e medida a falhar quatro vezes

## Repository layout
- `src/api/` — FastAPI, API key validation, rate limiting, middleware
- `src/agents/` — LangGraph graph + one module per agent (see src/agents/CLAUDE.md)
- `src/ingestion/` — LlamaIndex pipeline (see src/ingestion/CLAUDE.md)
- `src/tools/` — worldbank.py, llm.py, embeddings.py, qdrant.py, sandbox.py
- `src/models/` — shared Pydantic contracts (the spine — agents never import agents)
- `evals/` — golden dataset YAML + ci/ subset + run_full.py
- `tests/` — unit/ (mocked LLM) + integration/ (testcontainers)
- `migrations/` — Alembic · `deploy/` — compose overrides, nginx, loadtest
- `docs/thesis/proposta_v10_1.md` — frozen proposal (cite § numbers)
- `docs/decisions.md` — ADRs; implementation reality vs. proposal intent

## Commands
- `docker compose up -d` — local/dev stack (postgres, redis, qdrant, openwebui)
- `make dev` — API hot-reload · `make test` — unit · `make test-integration`
- `make evals` — DeepEval CI subset · `make lint` · `make migrate` · `make ingest`

## Tech stack decisions (do not re-litigate without asking me)
- LLM dev (Fases 1–6): Groq `llama-3.3-70b-versatile` (free, OpenAI-compatible).
  LLM eval (Fase 7): `gpt-5-mini-2025-08-07` via Azure AI Foundry (credits,
  pinned deployment). ALL reported H1–H4 results come from gpt-5-mini; Groq
  never appears in results. Provider switch = env vars only (LLM_PROVIDER/
  LLM_MODEL/LLM_BASE_URL) behind src/tools/llm.py. Exact model string logged
  per call. Smoke-run evals on gpt-5-mini BEFORE full Phase-7 evaluation.
- Embeddings: `text-embedding-3-small` (1536d) via Azure Foundry from Phase 1
  in ALL phases (avoids re-indexing). SYMMETRIC model — NO query/passage
  prefixes, no task_type; a test confirms their ABSENCE. Same model for both
  Qdrant collections. Dimension check (1536) in integration tests.
- Deployment: **Docker Compose in ALL phases incl. production** (Hetzner VPS
  8GB; compose.prod.yml with mem limits, healthchecks, TLS). Kubernetes was
  excluded WITH justification (single node, no HA/scaling — proposal §5.11);
  don't reintroduce it. nginx container + ACME companion for TLS; data
  services publish NO ports (internal network only); backups via host cron
  (qdrant snapshots + pg_dump) with a tested restore.
- Identity: **API key, not Entra ID/OAuth2** (ADR 3, docs/decisions.md —
  Entra is blocked on the institutional tenant, no control over App
  Registrations/Conditional Access; federated identity is also out of the
  thesis's research scope, same reasoning as the Kubernetes exclusion).
  OpenWebUI (pinned ≥ 0.6.30) does local login; Pipe forwards the user's API
  key (never exposed to the browser); FastAPI validates it against
  `.env`/secrets — trust boundary is possession of the secret, not a
  federated token. Secrets in `.env` (dev) / GitHub Actions Secrets or
  Compose secrets (CI/deployment); manual rotation every 3 months.
- Qdrant/Postgres/Redis self-hosted on the VPS (connection strings only —
  never Azure SDKs). Azure Postgres free tier = 750h TOTAL → tactical only.
- Observability: Prometheus+Grafana (metrics), Grafana Postgres datasource
  over audit log (domain analytics), LangSmith (traces; Langfuse excluded —
  RAM), JSON stdout logs with trace_id from day 1 (Loki conditional, Phase 6).
- Runaway guards: graph recursion_limit; per-question token budget
  (`cost_budget_exceeded` → "não sei"); daily cap alert.

## Environment
Python 3.12 via uv (`uv add`, never pip; uv.lock committed). Secrets in .env
(see .env.example). Dev happens ON the VPS via VS Code Remote SSH.
