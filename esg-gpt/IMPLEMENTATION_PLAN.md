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

## FASE 4 — Ingestão + RAG + três regimes (mês 5)
Reescrita a 2026-09-14 sobre a arquitetura real: ciclo de tool-calling (ADR
53), sem Supervisor — a recuperação é uma FERRAMENTA que o modelo escolhe
chamar (H2 reformulada, ADR 82). Absorve o grounding e o Knowledge Mode que
estavam na Fase 5: sem eles os três regimes não existem e a H3 não mede
groundedness. Ordem fixa: nada a jusante é testável sem corpus indexado.

**4.0 Corpus e fixtures (bloqueia tudo).**
- 20–30 PDFs do World Bank em `data/corpus/`, heterogéneos de propósito
  (artigos, relatórios técnicos, livros — é o que justifica a ADR 52);
  proveniência de cada um em `manifest.yaml` (tema do vocabulário controlado).
- 2 PDFs reais e pequenos em `tests/fixtures/corpus_sample/`, nunca sintéticos.
- Conjunto de desenvolvimento de ~10 perguntas interpretativas com os chunks
  ouro anotados à mão — sem ele não há Recall@K para calibrar; o golden
  dataset completo continua na Fase 7.
- Corrigir `src/ingestion/CLAUDE.md`: ainda diz "Kubernetes Job" (ADR 1).
✅ manifest preenchido; fixtures com hierarquia de secções real.

**4.1 Pipeline de ingestão (ADR 52) — `src/ingestion/`, job one-shot.**
Estágios como funções separadas: load → chunk (`HierarchicalNodeParser`,
folhas 50–512 tokens, fora disso → rejeitados no relatório) → contextualizar
(contextual retrieval, gpt-5-mini, chunks AGRUPADOS por documento para a
cache de prompt) → enrich (metadados só do vocabulário) → index dense+sparse
em `esg_corpus_v1`, apontado por alias (blue/green).
- **Piloto antes do corpus inteiro:** 1 documento, medir
  `usage.prompt_tokens_details.cached_tokens` — o custo da ADR 52 é
  estimativa até isto correr.
- IDs determinísticos (hash de fonte + posição) → re-ingestão idempotente.
- `ingestion_report.json`: documentos, chunks, rejeitados com motivo, modelos
  dense e sparse com versão.
✅ testes: ausência de prefixos no embedding (modelo simétrico), dimensão
1536, re-ingestão do mesmo corpus = mesmo índice, filtro por metadado
devolve os chunks esperados (testcontainers Qdrant).

**4.2 Pipeline de recuperação com 3 estágios configuráveis (H3).**
`src/tools/qdrant.hybrid_search` + reranker cross-encoder local, com
`RetrievalConfig(hyde: bool, mode: dense|hybrid, rerank: bool)`. As 4
condições da H3 são 4 valores desta config, nunca 4 caminhos de código.
- **HyDE: teste de confinamento PRIMEIRO** — `HydeRewrite` rejeitado por
  tipagem em qualquer função do answer-path, com teste dedicado (invariante
  #6). O parágrafo hipotético pode conter números inventados por natureza.
- Score top-1 pré-reranker registado → `estimated_recall_risk`.
- Medir a latência do reranker na VPS já aqui: >500ms dispara os trade-offs
  pré-definidos (top-K 10→5, quantização).
✅ a mesma pergunta corre em Baseline/C1/C2/C3 mudando só a config;
Recall@10, Recall@3 e MRR calculados sobre o conjunto de desenvolvimento.

**4.3 Ferramenta `search_esg_documents` (H2).**
Registada em `tools_registry.py`, devolvendo chunks com id de proveniência
(documento, secção, página) — a mesma disciplina de `source_tool_call_id`
dos números: uma afirmação interpretativa cita o chunk de onde veio.
- Nova versão do `orchestrator_system` (nunca editar uma versão enviada).
- Flag `FORCE_RETRIEVAL` para a H2b: a MESMA grafo com recuperação forçada
  em todas as perguntas — uma única variável, como a §7.4 exige.
- Números vindos de um chunk continuam proibidos: a verificação numérica
  corre nos três regimes (invariante #1).
✅ pergunta interpretativa → chama a ferramenta; factual → não chama;
com `FORCE_RETRIEVAL` → chama sempre.

**4.4 Knowledge Mode — decidido deterministicamente, não por prompt.**
`low_context = reranker < 0.4 AND recall_risk alto` calculado DENTRO da
ferramenta, que devolve `no_corpus_coverage` em vez de chunks fracos. O
`report` acrescenta o aviso obrigatório ao utilizador a partir desse facto
estruturado — o modelo não decide se avisa (mesmo princípio das ADRs
59/65/74: intercetar estrutura, não confiar em instrução).
- Aviso no catálogo i18n para os 47 locales, pelo `translate_report_notes.py`.
- Limiares 0.4 e recall_risk são provisórios: calibrar contra o conjunto de
  desenvolvimento, registar numa ADR com os números.
✅ pergunta fora do corpus → resposta com flag visível, sempre; dentro →
sem flag.

**4.5 Grounding e `analysis_queue`.**
Citation matching frase a frase entre a resposta e os chunks recuperados,
por **similaridade de embeddings + sobreposição lexical, sem chamadas LLM**.
Redação a usar na tese: *inspirado na decomposição por afirmações do RAGAS,
implementado sem juiz LLM* — a métrica `faithfulness` do RAGAS É um
LLM-judge, e chamar "método RAGAS" a um cálculo sem LLM é contraditório à
letra (§5.2 diz "sem chamadas LLM adicionais"; a imprecisão é da redação da
proposta, não do desenho). O juiz LLM existe só no caminho de baixa
confiança — e aí decidir se é o RAGAS ou código nosso, e se pode ser o mesmo
modelo que escreveu a resposta (julgar-se a si próprio correlaciona os
erros).
`< 0.75` → **entrega na mesma**, com aviso de baixa confiança + audit +
inserção em `analysis_queue` (a tabela já existe desde a migração inicial,
nunca escrita). Nunca bloqueia. LLM-judge só no caminho de baixa confiança.
- Knowledge Mode → `GroundingReport(skipped, no_corpus_coverage)`: não se
  mede fundamentação sem corpus, e estas respostas ficam segmentadas FORA das
  métricas de groundedness (§7.2).
- **Status próprio `delivered_low_grounding`** (decidido 2026-09-14), não
  reutilizar `delivered_unverified_content`: aquele é prosa SEM fonte, este
  é prosa COM fonte que a fonte não sustenta — quem revê a `analysis_queue`
  precisa de distinguir os dois.
- **Rejeitado: cair para os pesos do modelo (Knowledge Mode) com grounding
  baixo.** Deitaria fora a parte sustentada e ficaria com a que não é, e
  tiraria as falhas da métrica de groundedness (Knowledge Mode fica fora
  dela, §7.2), inflacionando a H3 por viés de sobrevivência.
- Opcional, a medir: uma reescrita limitada aos chunks recuperados antes de
  marcar `delivered_low_grounding` (mesmo padrão do retry de cobertura).
✅ grounding baixo → resposta entregue com `delivered_low_grounding` +
aviso + linha em `analysis_queue`, e contada como falha na groundedness.

**4.6 Métrica RAG vs. modelo no audit.**
Colunas deterministas em `question_trace`, preenchidas pelo `report`:
- `tools_invoked` — lista das ferramentas chamadas no turno (a mesma
  janela de `tool_failures`, ADR 102);
- `answer_regime` — `lookup | rag | knowledge | none`, derivado dessa lista
  e do `no_corpus_coverage` da 4.4, nunca declarado pelo modelo.
A percentagem RAG vs. modelo passa a ser uma query, não um campo retrofitado.
Mantém-se como sinal operacional; a H2a mede-se na Fase 7 contra as etiquetas
do golden dataset, porque em produção não há etiqueta de "interpretativa"
fiável.
✅ migração com as tabelas de checkpoint removidas à mão; triagem mostra a
distribuição por regime.

**Gate da fase:** os três regimes produzem-se ao vivo no `/v1/chat`; as 4
condições da H3 e a variante forçada da H2b correm só por configuração;
suites unitária e de integração verdes; ADR por cada limiar calibrado.

## FASE 5 — Verificação + Lineage (mês 6)
1. Guardrails AI (schema/PII, re-ask máx.2) → 2. Verificador numérico (exact
match, auto-corrige, corre nos TRÊS regimes) → 3. build_lineage + snapshots.
(Grounding e Knowledge Mode passaram para a Fase 4, passos 4.4–4.5.)

## FASE 6 — Observabilidade + Compose de produção (mês 7)
1. LangSmith wiring → 2. failure taxonomy (incl. injection_suspected,
cost_budget_exceeded) → 3. Prometheus/Grafana + datasource Postgres (painéis
SQL: falhas, alucinação, custo/tipo, Knowledge-Mode rate) → 4. decisão Loki
pela RAM medida → 5. **compose.prod.yml**: mem limits por serviço,
healthchecks, restart policies, nginx + companion ACME (TLS), serviços de
dados SEM portas publicadas (verificar!) → 6. backups via cron do host
(qdrant snapshots + pg_dump, retenção 7d) + **restore TESTADO** →
7. ~~SSE de progresso por passo~~ feito (ADR 100) → 8. calibração de componentes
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
