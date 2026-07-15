# IMPLEMENTATION PLAN — v10.1 FINAL (ordem exata de passos)

Guião de execução. Cada passo diz o que fazer e o que deve funcionar antes de
avançar. Fases = roadmap da proposta (§9). Decisões que contrariem a proposta
→ ADR curto em docs/decisions.md (a proposta congela; não há v10.2).

---

## FASE 0 — Ambiente (dias 1–2)
0.0 **Provisionar e endurecer a VPS** (Hetzner CX32 8GB, Ubuntu LTS) ANTES de
    código: ssh-copy-id; PasswordAuthentication no; PermitRootLogin no;
    ufw allow 22,80,443 + enable; unattended-upgrades. VS Code Remote SSH —
    todo o desenvolvimento é na VPS (a máquina local não comporta a stack).
0.1 Na VPS: uv (curl -LsSf https://astral.sh/uv/install.sh | sh) + Docker
    Engine + compose plugin. `uv sync` cria o .venv (uv.lock commitado).
0.2 Contas: Groq API key (free) · Azure: AI Foundry (deployments:
    gpt-5-mini-2025-08-07 [só Fase 7] e text-embedding-3-small [já]) — API
    key do recurso, sem Entra/Key Vault (ADR 3, docs/decisions.md) ·
    ghcr.io via GitHub.
0.3 `cp .env.example .env` (preencher) → `docker compose up -d` →
    ✅ `make check-env` verde (postgres, redis, qdrant).

## FASE 1 — Fundações (mês 1)
1. Esqueleto FastAPI: /health/live + /health/ready (verifica os 3 serviços).
2. Alembic init + 1ª migração: users, audit_log, indicator_catalog, api_cache,
   data_snapshots, prompt_versions, analysis_queue (fila de análise posterior).
3. **Logging estruturado JSON com trace_id** (requisito, pré-Loki).
4. **OpenWebUI (pinado ≥0.6.30) com login local** + Pipe Function mínima com
   **forwarding de API key**; FastAPI valida a key contra `.env`/secrets
   (ADR 3, docs/decisions.md — Entra bloqueado no tenant institucional);
   rate-limit key = user_id lógico da key.
5. Rate limiting (slowapi+Redis) + middleware X-Request-ID.
6. Cliente World Bank (LER a skill worldbank-api ANTES): retry, null-checks,
   cache, snapshots imutáveis; ingerir catálogo → indicator_catalog.
7. CI (.github/workflows/ci.yml): ruff → unit. 
✅ Pergunta via OpenWebUI → Pipe → FastAPI autenticado → valor real da API.

## FASE 2 — Contextualizador + Supervisor + Planeamento (meses 2–3)
1. Contratos Pydantic (src/models/): ESGQueryState (raw_message, thread_id,
   user_sub, history_window, rewritten, clarification, coverage, low_context,
   status incl. delivered_low_confidence), RewrittenQuestion, QueryPlan,
   RawDataBundle (coverage_ratio, first/last_year), ClarificationRequest.
2. Camada LLM (src/tools/llm.py): abstração única, OpenAI-compatível
   (Groq/Foundry por env), token counting, timeout, string EXATA de versão
   registada por chamada.
3. Prompt versioning (tabela + loader; nunca editar versão em vigor).
4. **Contextualizador**: histórico token-capped (~2000) SÓ neste nó;
   used_history=True → interpretation_note exibida; confiança <0.75 →
   confirmação via clarificação. Teste: histórico nunca chega ao Supervisor.
5. **Cascata híbrida de resolução**: exact/fuzzy (rapidfuzz/Postgres) →
   semântico (coleção Qdrant indicator_metadata — criar já com
   text-embedding-3-small) → thresholds provisórios 0.85/margem 0.10.
6. **Clarificação retomável**: interrupt() + checkpointer Postgres
   (uv add langgraph-checkpoint-postgres), thread_id, TTL 30min + limpeza;
   escolha validada contra as opções oferecidas.
7. Scan Tipo A (½ dia) sobre os ~60 indicadores → decisão em docs/decisions.md.
8. Supervisor (routing lookup/derived/interpretive; lookup NÃO usa RAG).
9. Testes: routing, cascata PT/EN, retoma, confinamento de histórico.
10. 1ª medição de latência por passo (calibração provisória; só debugging).
✅ "emissões de Portugal" (ambígua) → clarificação → escolha → retoma →
resposta exata; "e em Espanha?" → reescrita exibida → resposta.

## FASE 3 — Análise + Sandbox (mês 4)
1. Sandbox: `docker run --rm --network none --memory 512m --cpus 1` +
   timeout 30s + user sem privilégios + fs read-only (driver ÚNICO — sem K8s).
2. Agente de Análise: código pandas gerado → sandbox → auditado com trace_id.
3. Fallback: sandbox falha → descrição textual (Supervisor).
4. testcontainers: suite de integração (Postgres+Redis+Qdrant reais).

## FASE 4 — Ingestão + RAG (mês 5)
1. `uv add fastembed` (sparse) + llama-index embeddings via Azure Foundry.
2. Pipeline LlamaIndex (LER src/ingestion/CLAUDE.md): load → chunk → enrich →
   index dense+sparse; coleções versionadas (blue/green). Embeddings
   SIMÉTRICOS — teste confirma AUSÊNCIA de prefixos; dimensão 1536 validada.
3. Corpus: 20–30 PDFs do World Bank → data/corpus/ + manifest.yaml.
4. Agente de Contexto com 3 estágios CONFIGURÁVEIS (ablation H3):
   HyDE (confinado — teste primeiro) → retrieve(mode dense|hybrid RRF) →
   rerank (cross-encoder local). Scores do estágio 1 auditados (Recall@K).
5. `low_context` = reranker<0.4 AND recall_risk alto → **Knowledge Mode**.
✅ A mesma pergunta corre nas 4 condições (Baseline/C1/C2/C3) só por config.

## FASE 5 — Verificação + Lineage (mês 6)
1. Guardrails AI (schema/PII, re-ask máx.2) → 2. Verificador numérico (exact
match, auto-corrige, corre nos TRÊS regimes) → 3. Grounding: citation
matching contínuo (método RAGAS); <0.75 → **entrega com aviso de baixa
confiança + audit + analysis_queue** (NÃO bloqueia; LLM-judge só no caminho
de baixa confiança) → 4. Knowledge Mode: GroundingReport(skipped,
no_corpus_coverage) + flag obrigatório → 5. build_lineage + snapshots.

## FASE 6 — Observabilidade + Compose de produção (mês 7)
1. LangSmith wiring → 2. failure taxonomy (incl. injection_suspected,
cost_budget_exceeded) → 3. Prometheus/Grafana + datasource Postgres (painéis
SQL: falhas, alucinação, custo/tipo, Knowledge-Mode rate) → 4. decisão Loki
pela RAM medida → 5. **compose.prod.yml**: mem limits por serviço,
healthchecks, restart policies, nginx + companion ACME (TLS), serviços de
dados SEM portas publicadas (verificar!) → 6. backups via cron do host
(qdrant snapshots + pg_dump, retenção 7d) + **restore TESTADO** →
7. SSE de progresso por passo (nunca tokens) → 8. calibração de componentes
na VPS (ainda Groq). O dia que era do cutover k3s vai para os agentes.

## FASE 7 — Avaliação (mês 8)
0. **Trocar para gpt-5-mini/Foundry** (env) + **smoke-run dos evals no
   modelo-alvo** (prompts calibrados no Llama!) + quota TPM verificada.
   CACHE_ENABLED=false; rate limiting ON; zero dev workloads nas janelas.
1. Golden dataset completo (LER a skill llm-evaluation): normais + falhas
   esperadas + adversariais (2 camadas: filtro Foundry anotado; Groq como
   análise secundária sem filtro) + resolution_h4 PT/EN + multi-turn +
   **2–3 fora do corpus (Knowledge Mode: flag visível = correto)** +
   chunks ouro (1–2 dias manuais).
2. Load test Locust/k6 → 3. run_full.py: baselines × ablation H3 × H4 →
4. McNemar + bootstrap IC95% → 5. análise para a tese.

## FASE 8 — Escrita (mês 9). docs/thesis/ + skill doc-coauthoring.

---
## Regras transversais
- Um passo = um branch = um PR; commits convencionais; nada avança sem testes.
- Groq NUNCA aparece nos resultados reportados — só gpt-5-mini.
- Créditos Azure: só consumo (≤88€; margem ~50–60€); expiram 11/07/2027.
