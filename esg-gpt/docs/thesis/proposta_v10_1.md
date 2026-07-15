# Agentic ESG-GPT
## Proposta de Tese (v10.1 — FINAL) — Arquitetura Agentic de Tool-Calling Verificado e RAG para Indicadores ESG do World Bank

> **Nota de versão:** a v10.1 é o plano final — a v10 consolidada com os dois ADRs pós-análise aplicados. **ADR 1:** Docker Compose em todas as fases incluindo produção (o cutover para k3s é removido: single-node sem requisitos de HA nem scaling horizontal não justifica Kubernetes; a decisão entra na tabela de exclusões §5.11 e a migração fica como trabalho futuro documentado — o dia do cutover vai para os agentes). **ADR 2 (confirmado por testes no Azure AI Foundry):** LLM de desenvolvimento = Groq `llama-3.3-70b-versatile` (free tier, API compatível OpenAI — Fases 1–6); LLM de avaliação = **`gpt-5-mini-2025-08-07` via Azure AI Foundry** (o gpt-4o-mini está deprecated para novos deployments no Foundry desde março de 2026; todas as hipóteses H1–H4 são avaliadas exclusivamente com o gpt-5-mini — o Groq nunca aparece nos resultados); embeddings = `text-embedding-3-small` (1536 dims) via Azure Foundry **desde a Fase 1** (mesmo modelo em todas as fases evita re-indexação); a troca de provider é uma variável de ambiente, não código. Orçamento de créditos revisto: ~25–35€ usados (gpt-5-mini 20–30€ + embeddings <1€ + Key Vault cêntimos), **~50–60€ de margem** para re-runs e contingências; OpenAI API direta fica como fallback documentado. Créditos expiram 11/07/2027 — folga sobre o cronograma. Inclui ainda o **Knowledge Mode** (§5.2): perguntas interpretativas sem cobertura no corpus recebem resposta do conhecimento paramétrico com flag explícito ao utilizador — distinto de grounding baixo (que continua a escalar para humano) — mantendo a verificação numérica em ambos os modos. Evolução completa no Apêndice A.

---

## 1. Visão Geral

Sistema agentic de interação em linguagem natural com os indicadores ESG do World Bank (Sovereign ESG Data Portal, ~60 indicadores em 17 temas; WDI mais amplo quando necessário), combinando **tool-calling verificado sobre dados estruturados** com **RAG multi-stage sobre publicações qualitativas** para perguntas interpretativas, e **memória conversacional por query contextualization** com interpretação exibida e auditada.

A ambição: demonstrar que um LLM pode responder com exatidão verificável e rastreável, seguindo os princípios de um sistema de produção — segurança, observabilidade, fallback, controlo de custo, validação de outputs, testes — e não um protótipo. A distinção entre "funciona num notebook" e "estaria pronto para produção" é o fio condutor, e na versão final o argumento é falsificável: SLOs calibrados e medidos sob carga, resistência a injection testada, hipóteses com testes estatísticos especificados, operação demonstrada.

## 2. Pergunta de Investigação e Hipóteses

**Pergunta central:** uma arquitetura agentic com planeamento de query, tool-calling verificado sobre uma API estruturada, RAG multi-stage com reranking, e verificação determinística de outputs produz respostas mais exatas, fundamentadas e rastreáveis do que (a) um LLM isolado ou (b) uma query estruturada sem planeamento nem verificação?

- **H1 (exatidão):** a taxa de erro numérico é significativamente mais baixa com o agente verificador do que numa abordagem single-call sem verificação, e dramaticamente mais baixa do que um LLM a responder de memória paramétrica.
- **H2 (routing seletivo):** invocar o agente de contexto RAG apenas em perguntas interpretativas produz respostas melhor fundamentadas sem desperdiçar latência/custo em lookups.
- **H3 (pipeline de retrieval — ablation de 4 condições):**

| Condição | Pipeline | Isola |
|---|---|---|
| Baseline | Dense only (cosine, top-10) | — |
| C1 | Dense + cross-encoder reranker | reranker |
| C2 | Hybrid (BM25 sparse + dense, RRF) + reranker | hybrid |
| C3 | Hybrid + HyDE + reranker | query rewriting |

Métricas por condição: Recall@10 (estágio 1), Recall@3 e MRR (pós-reranker), groundedness. Qualquer outcome interpreta-se: se C2/C3 não melhorarem num corpus pequeno com metadata filtering, a exclusão original fica empiricamente confirmada.

- **H4 (resolução de entidades):** a cascata híbrida de resolução (exact/fuzzy → retrieval semântico sobre metadados) supera o fuzzy isolado, com diferença maior em cross-lingual PT→EN ("pegada de carbono" → EN.ATM.CO2E.PC, similaridade de string ~0%). Comparação emparelhada fuzzy/semântico/híbrido, McNemar. A resolução é o primeiro passo de qualquer pergunta — a sua taxa de erro propaga-se a todo o pipeline.

## 3. Âmbito

### 3.1 Implementado a fundo
Camada de agentes completa (LangGraph): Contextualizador, Supervisor com routing condicional, Planeamento com cascata híbrida e clarificação retomável, Recuperação Estruturada com cache e coverage explícito, Análise em sandbox, Contexto RAG multi-stage, Verificador (duas camadas), Relatório com lineage — todos com contratos Pydantic. Pipeline de ingestão LlamaIndex separado. Camada de produção: OAuth2 Entra ID, rate limiting, trace IDs, error handling com fallback graduado, caching, prompt versioning, lineage e snapshots, observabilidade em quatro pilares. Qualidade: pytest + testcontainers, DeepEval no CI, Alembic, GitHub Actions. Deployment Compose de produção endurecido. Avaliação empírica das 4 hipóteses.

### 3.2 Protótipo simplificado / documentado
Corpus RAG: 20–30 documentos curados. Interface: OpenWebUI via Pipe Function (integração da clarificação: ~2–3 dias). Multi-tenant: desenhado, não implementado. A/B de prompts: versionamento implementado, automação como extensão.

### 3.3 Fora de âmbito
Routing probabilístico com agentes em competição (§11); cobertura dos ~1.600 indicadores WDI; memória de longo prazo entre sessões (perfil); dados em tempo real (os indicadores são anuais por natureza).

## 4. Arquitetura Geral

```text
Utilizador
    ↓ HTTPS (nginx + certificados Let's Encrypt via companion ACME)
OpenWebUI  (login Entra ID OAuth2; histórico persistido para display)
    ↓ Pipe Function: mensagem atual + thread_id + últimos N turnos (token-capped)
    ↓ + access token Entra do utilizador (forwarding)
FastAPI  (valida o JWT Entra contra o JWKS do tenant; rate limiting por sub;
          trace ID; headers de identidade extraídos do token validado)
    ↓
Contextualizador  [se a thread tem histórico]
    └── reescreve → pergunta standalone (exibida quando used_history=True)
    ↓
Supervisor (router): lookup | análise derivada | interpretativa  + fallbacks
    · lookup NÃO passa pelo RAG — API direta + verificação determinística
    ↓
Planeamento de Query
    ├── cascata: exact/fuzzy → semântico (coleção Qdrant de metadados)
    └── ambíguo → interrupt() → ClarificationRequest → retoma por thread_id
    ↓
Recuperação Estruturada
    ├── World Bank API (tool-calling) · cache Redis · snapshots Postgres
    └── coverage_ratio explícito (dados em falta nunca inferidos)
    ↓
[derivada] Análise — sandbox isolado (§5.13)
[interpretativa] Contexto RAG: HyDE (query-path) → hybrid RRF → reranker
    ↓
Validação: Guardrails AI (schema/PII) + Verificador
    ├── numérico: correspondência exata vs. API (determinístico)
    └── grounding: citation matching contínuo + LLM-judge em baixa confiança (§5.2)
    ↓
[baixa confiança qualitativa] Revisão humana (fila Postgres)
    ↓
Relatório: resposta + lineage por número + audit log (prompt versions, tokens, trace)

Ingestão (LlamaIndex, serviço Compose one-shot separado): PDFs → chunking hierárquico →
metadata → Qdrant (dense + sparse por chunk; coleção de metadados de indicadores)
Observabilidade transversal: Prometheus/Grafana · audit log→Grafana · LangSmith · logs JSON (§5.9)
```

## 5. Pilares Tecnológicos

### 5.1 Divisão de Frameworks
**LlamaIndex** — ingestão/indexação apenas (loaders PDF, chunking hierárquico, metadata extraction, serviço one-shot desacoplado). **LangGraph** — orquestração (estado explícito, routing condicional, checkpointing, interrupt). A separação ingestão/serving é ela própria um padrão de produção.

### 5.2 Validação de Outputs — Duas Camadas, Dois Regimes

**Guardrails AI (prateleira):** schema Pydantic com re-ask (máx. 2), PII, formato.

**Verificador numérico (custom, determinístico):** todo o número no texto final corresponde por igualdade exata ao valor da API; divergência → auto-correção a partir da fonte. É o contributo central e é falsificável.

**Verificador de grounding (custom, probabilístico — especificado):** clarificação epistemológica primeiro: *o grounding não verifica se a resposta é verdadeira — verifica se as afirmações qualitativas são suportadas pelos documentos recuperados como contexto*. O mecanismo tem dois níveis:
1. **Sinal contínuo (todos os pedidos):** *sentence-level citation matching* — cada frase qualitativa da resposta é mapeada aos chunks reranked por similaridade de embedding + overlap lexical (o método de faithfulness do RAGAS); barato, sem chamadas LLM adicionais, produz o score de grounding (threshold provisório 0.75).
2. **LLM-as-judge (apenas em dois lugares):** no caminho de baixa confiança (um julgamento mais rico resolve falsos positivos do matching antes de degradar a resposta) e na avaliação empírica em batch. **Nunca** como verificação primária em produção — circular e caro.

**Política de grounding baixo (transparência sobre bloqueio):** score abaixo do threshold **não bloqueia nem escala em tempo real** — a resposta é entregue com um **aviso explícito de baixa confiança** ("as afirmações seguintes não estão claramente suportadas pelas fontes recuperadas") e o evento é registado no audit log e na **fila de análise posterior** — a antiga fila de revisão humana, reconvertida de gate bloqueante em workflow offline de anotação (num sistema de utilizador único não existe revisor síncrono; a anotação posterior alimenta a avaliação e a melhoria de prompts). O padrão HITL síncrono da tese mantém-se onde é útil: clarificação de ambiguidade e confirmação do Contextualizador via interrupt.

**Knowledge Mode — o terceiro regime (qualitativo sem corpus):** grounding baixo e ausência de corpus são problemas diferentes com soluções diferentes — chunks existem mas a resposta não os segue → revisão humana; **não existem chunks relevantes** → escalar para um humano que também não tem fontes seria inútil. Nesse caso o sistema responde do conhecimento paramétrico com **flag explícito obrigatório** ao utilizador ("Esta resposta baseia-se no conhecimento geral do modelo — não encontrei documentação suficiente no corpus ESG para a fundamentar com fontes específicas"), o grounding check é marcado `skipped (no_corpus_coverage)` — não há chunks contra os quais verificar — e **o verificador numérico corre na mesma**: números vindos do conhecimento paramétrico são verificados contra a API e auto-corrigidos como sempre. A ausência de cobertura é reportada, nunca silenciada nem inventada.

Os três regimes do sistema, com o mecanismo de verificação de cada um:

| Regime | Quando | RAG | Grounding | Verificador numérico | Flag ao utilizador |
|---|---|---|---|---|---|
| **Lookup** | pergunta numérica/factual | não usa | n/a | corre (determinístico: API é a fonte) | — |
| **RAG mode** | interpretativa com corpus | corre | corre; <0.75 → **aviso de baixa confiança + audit + fila de análise** | corre | só se grounding baixo |
| **Knowledge mode** | interpretativa sem corpus | retrieval vazio | skipped (`no_corpus_coverage`) | corre | obrigatório |

**Assimetria assumida honestamente na tese**, agora em três regimes: números → sempre determinísticos (API); qualitativo com corpus → probabilístico (citation matching + escalonamento); qualitativo sem corpus → Knowledge Mode com flag. A narrativa correta não é "verificação determinística" tout court — é "determinística onde a natureza dos dados o permite, probabilística onde não permite, e transparente onde nem sequer há fontes".

### 5.3 API, Identidade e Autenticação Serviço-a-Serviço

**Identidade do utilizador — Entra ID (Azure AD):** OAuth2 gerido pelo OpenWebUI (login Microsoft; tier básico gratuito; sessão em Redis com sliding-window TTL; Entra contactado só no login). Segredos no Key Vault. Sem registo público — contas do tenant autorizado; roles user/admin na tabela users.

**Pipe → FastAPI (o elo antes não especificado):** a Pipe Function corre dentro do processo do OpenWebUI e chama o backend — o FastAPI **não confia em headers**: a Pipe reencaminha o **access token Entra do utilizador**, e o FastAPI valida o JWT contra o JWKS do tenant (python-jose, chaves cacheadas), extraindo do token validado a identidade (sub/oid, email) que alimenta o **rate limiting por utilizador** (chave = claim sub) e o audit log. Linha de tese resultante, melhor que a anterior: *"não construas emissão de tokens; a validação é sempre tua."* Em desenvolvimento local sem Entra, um modo degradado com API key estática partilhada (env), explicitamente assinalado como não-produção. NetworkPolicy continua a restringir o tráfego ao pod OpenWebUI — defesa em profundidade, não substituto da validação.

**Referência enterprise (citável na tese):** o projeto `riosengineer/open-webui-on-azure` (OpenWebUI em Container Apps + Entra OIDC + API Management como AI gateway com validação OAuth + Postgres com private endpoints + Managed Identity keyless) é a versão enterprise completa do mesmo padrão — não usamos APIM (custo), mas replicamos o princípio: validar o token de sessão Entra no backend. O mesmo projeto documenta duas "letras pequenas" relevantes: o OpenWebUI não suporta connection string Entra para Postgres (obriga a password), e o suporte keyless para Azure OpenAI exige OpenWebUI ≥ 0.6.30 — **a versão do OpenWebUI é pinada na config** como se pinam modelos.

**Restante camada API:** rate limiting slowapi com backend Redis (multi-réplica), X-Request-ID propagado ponta-a-ponta, logging estruturado JSON com trace_id desde a Fase 1.

### 5.4 Error Handling e Fallback
Três camadas por passo: retry com backoff (falhas transitórias) → degradação graciosa (resposta parcial com `partial_data: true`) → modo "não sei" explícito (output válido, auditado). A frequência de cada camada é ela própria material de avaliação.

### 5.5 Custo e Guardas contra Runaway
Cache de respostas LLM em Redis (TTL; chave = pergunta normalizada + parâmetros + prompt version); token budgeting por passo no audit log. Guardas: `recursion_limit` do grafo; teto de custo por pergunta (excedido → "não sei", `cost_budget_exceeded`); teto diário com alerta Grafana.

### 5.6 Prompt Versioning
Prompts em Postgres com versão semântica; cada entrada de audit regista a versão usada; cada versão tem evals DeepEval no CI — uma mudança que degrade a resolução falha o build. Rollback = mudar a versão ativa.

### 5.7 Pipeline RAG Multi-Stage
**Estágio 0 — Ingestão (LlamaIndex, Job):** loaders PDF, chunking hierárquico (50–512 tokens, rejeitados reportados), metadata (país/tema/data/secção), indexação Qdrant com dense + sparse por chunk; coleções versionadas (`esg_corpus_v{N}`, blue/green).
**Estágio 0.5 — HyDE (interpretativas):** o LLM gera um parágrafo hipotético; o embedding desse parágrafo é o query vector. **Confinamento:** o parágrafo pode conter números inventados por natureza — vive só no query-path; o tipo `HydeRewrite` não é aceite por nenhuma função do answer-path (tipagem + teste dedicado).
**Estágio 1 — Retrieval híbrido:** dense + sparse fundidos server-side (RRF) com metadata filtering; top-10; score top-1 pré-reranker alimenta `estimated_recall_risk`.
**Estágio 2 — Reranking:** cross-encoder ms-marco-MiniLM local, top-10→top-3, score por chunk no audit.
Cada estágio é ativável por configuração — é o que permite as 4 condições de H3 sem forks.

### 5.8 Lineage e Reprodutibilidade
`answer_lineage` por número: {value, indicator_code, country_code, year, api_call_timestamp, cache_hit}. Snapshots imutáveis (`data_snapshot_id`) — re-execução com o mesmo snapshot → mesmo output, verificável. **LLM:** string de versão exata registada em cada pedido e eval run; **o deployment pinado do Azure AI Foundry resolve elegantemente o risco de depreciação silenciosa** — a avaliação usa `gpt-5-mini-2025-08-07` fixado no deployment, não um alias que o fornecedor move (a própria escolha nasceu de uma depreciação: o gpt-4o-mini deixou de aceitar novos deployments no Foundry em março de 2026). Em desenvolvimento, o Groq regista igualmente a string exata (`llama-3.3-70b-versatile`), mas os resultados reportados vêm exclusivamente do gpt-5-mini. Embeddings: mesma regra (versão pinada; mudança → nova versão de coleção).

### 5.9 Observabilidade — Quatro Pilares

| Pilar | Backend | Visualização |
|---|---|---|
| Métricas (latência, cache hit, req/s) | Prometheus | Grafana |
| Analítica de domínio (falhas, alucinação, custo/tipo) | Audit log (Postgres) | Grafana via datasource Postgres direto — painéis são SQL sobre a auditoria |
| Traces por agente (prompts, tokens, latência/nó) | LangSmith (free tier; Langfuse excluído — self-hosted não cabe na RAM, cloud sem vantagem) | LangSmith |
| Logs de aplicação | stdout JSON com trace_id (requisito Fase 1) → Loki na Fase 6 SE a RAM medida permitir (~200–300MB single-binary; ELK excluído por peso) | kubectl/compose → Grafana |

Failure taxonomy no audit: `api_timeout | unresolvable_indicator | low_confidence_routing | reranker_below_threshold | llm_timeout | sandbox_error | guardrails_validation_failed | injection_suspected | cost_budget_exceeded`. Hallucination rate como métrica contínua.

### 5.10 Qualidade de Software
pytest unitário (LLM mockado; inclui os testes de confinamento HyDE e de retoma de clarificação), testcontainers (Postgres/Redis/Qdrant reais efémeros), DeepEval como testes no CI (subconjunto do golden dataset), Alembic, GitHub Actions (ruff → unit → integration → evals → build → ghcr.io).

### 5.11 Tecnologias Consideradas e Excluídas

| Tecnologia | Porquê excluída |
|---|---|
| CrewAI / AutoGen | Redundante com LangGraph |
| OpenSearch (sistema) | Operator exige 3 nós; a *técnica* hybrid entrou via Qdrant sparse (C2 de H3) |
| ELK | Peso (GB) vs. Loki (~300MB) para o mesmo papel neste âmbito |
| API Management (Azure) | Custo; o padrão que fornece (validação OAuth no gateway) é replicado na validação JWT do FastAPI (§5.3); referência: riosengineer/open-webui-on-azure |
| Azure VM / managed Redis / managed Postgres como backend | Créditos únicos não sustentam renda fixa; free tier Postgres = 750h TOTAIS (§5.12) |
| **Kubernetes (k3s)** | Single-node sem HA, sem réplicas, sem scaling horizontal — nenhum dos requisitos que justificam K8s se aplica; Compose em produção single-node é prática estabelecida na indústria; o dia do cutover foi realocado aos agentes; migração para k3s documentada como trabalho futuro (§11) |
| Kafka / streaming | Dados anuais por natureza |
| Fine-tuning | O problema é orquestração e verificação, não conhecimento do modelo |
| Terraform / Helm | O `docker-compose.yml` (+ overrides) é o IaC do âmbito |
| GraphRAG | Overkill para 20–30 documentos; trabalho futuro |
| Langfuse | Self-hosted não cabe na RAM; cloud sem vantagem sobre LangSmith nativo |

### 5.12 Infraestrutura: Dual-Cloud com Créditos em Consumo

Créditos Azure: ~88€ TOTAIS/ano → regra: **créditos em consumo, nunca em renda fixa.**

| Onde | O quê | Custo |
|---|---|---|
| Hetzner (bolso) | VPS 8GB (CX32) com **Docker Compose**: OpenWebUI, FastAPI, Qdrant, reranker, Redis (~100MB) e **Postgres self-hosted** | ~8€/mês × 9 ≈ 72€ |
| Groq (grátis) | **LLM de desenvolvimento** — `llama-3.3-70b-versatile`, free tier, API compatível OpenAI (Fases 1–6) | 0€ |
| Azure (grátis) | Entra ID (OAuth básico gratuito — a peça de CV) | 0€ |
| Azure (750h totais — tático, NÃO backend) | Free tier Postgres B1MS = 750h TOTAIS/12m: exercício documentado de migração managed (~10h) e contingência | 0€ |
| Azure (créditos, ~25–35€ de ≤88€) | **Azure AI Foundry**: `gpt-5-mini-2025-08-07` para a avaliação empírica (~20–30€) + `text-embedding-3-small` desde a Fase 1 (<1€) + Key Vault (cêntimos). Margem de ~50–60€: re-runs, testes de prompt versioning, e Container Apps como contingência se a VPS tiver problemas | ≤ 88€ |
| Fallback documentado | OpenAI API direta (cartão) — só se o Foundry falhar | 0€ salvo contingência |
| GitHub (grátis) | ghcr.io (registry) | 0€ |

A troca de provider LLM é uma variável de ambiente, não código (`LLM_PROVIDER`/`LLM_MODEL`/`LLM_BASE_URL` — Groq e Foundry são ambos API-compatíveis OpenAI atrás da camada de abstração §5.5).

Orçamento de RAM da VPS (embeddings via API — sem modelo local; sem k3s): OpenWebUI ~300MB + FastAPI ~300MB + Qdrant ~500MB + reranker ~500MB + Postgres ~400MB + Redis ~100MB ≈ **2.1–2.5GB em 8GB** — folga ampla (o ~1GB do control plane do k3s ficou disponível), que torna o Loki (§5.9) confortável. Limites de memória/CPU obrigatórios em todos os serviços (`deploy.resources` / `mem_limit` no Compose).

**Portabilidade anti-lock-in:** Postgres/Redis acedidos só por connection string (exceção: cliente Key Vault isolado com fallback para env) — o sistema vive deliberadamente em duas clouds; migração total para fora do Azure ≈ 1 dia.

**Rede:** nginx como container no Compose termina TLS (certificados Let's Encrypt via companion ACME, ex.: certbot/nginx-proxy-acme, renovação automática) e faz o routing `/`→OpenWebUI, `/api`→FastAPI; **Qdrant, Redis e Postgres apenas na rede interna do Compose — nenhuma porta publicada exceto as do nginx (80/443)** — verificação explícita no checklist da Fase 6. nginx=porteiro, Uvicorn=motor, FastAPI=lógica.

**Backups:** cron no host (ou container agendador tipo ofelia) — snapshots Qdrant + pg_dump, retenção 7 dias, **restore testado uma vez na Fase 6**. Saúde dos serviços: `healthcheck` do Compose em todos os serviços + `restart: unless-stopped`; o endpoint `/health/ready` do FastAPI verifica Postgres/Redis/Qdrant.

**Ambiente de desenvolvimento:** na própria VPS via VS Code Remote SSH (a máquina local de 8GB não comporta a stack). Hardening desde o dia 1: chave SSH apenas, sem root login, ufw 22/80/443, unattended-upgrades. **Docker Compose em todas as fases, incluindo produção** — dev e produção diferem por ficheiros de override (`compose.override.yml` para dev, `compose.prod.yml` com limites e TLS), não por plataforma; o `docker-compose.yml` é o IaC do projeto. Janelas de medição da Fase 7: zero workloads de desenvolvimento. Fallback local: stack reduzida por agente; integração completa sempre na VPS.

### 5.13 Sandbox de Execução de Código

O Agente de Análise corre código gerado dinamicamente. Interface única (`run_in_sandbox(code, data, timeout)`); implementação: **container efémero** — `docker run --rm --network none --memory 512m --cpus 1`, timeout 30s, utilizador sem privilégios, filesystem read-only exceto /tmp. O isolamento é verificável e documentável: sem rede (nem interna), sem persistência, sem privilégios, destruído após execução. O código gerado é guardado no audit log com o trace_id; falha → fallback textual do Supervisor. (Com a remoção do k3s, o driver único substitui a implementação dual da v10 — o argumento de segurança é o mesmo.)

### 5.14 Latência, SLOs e Condições de Medição

**SLOs provisórios** (calibrar na Fase 2; reportar os finais medidos com justificação): lookup cache-hit p50<1.5s/p95<2.5s; cache-miss <3s/<5s; derivada <5s/<8s; interpretativa <4s/<7s (com HyDE <5s/<8s). **Timeout budget:** WB API 3s×3; LLM 10s×2; sandbox 30s; Qdrant 2s; reranker 1s; watchdog de pipeline 15s/30s → resposta parcial. **TTLs diferenciados:** entity codes 7d; WB API 24h (histórico: sem expiração); classificação 1h. **Streaming de eventos, não tokens:** SSE de progresso por passo (verify-before-release proíbe streaming do texto final); via `.astream_events()`, mapeado para chunks no chat do OpenWebUI.

**Tiers e medição:** desenvolvimento (Fases 1–6) com **Groq `llama-3.3-70b-versatile`** (free tier, API compatível OpenAI); avaliação e load test (Fase 7) **exclusivamente com `gpt-5-mini-2025-08-07` via Azure AI Foundry (créditos)** — todos os resultados de H1–H4 reportados na tese vêm deste modelo; o Groq nunca aparece nos resultados. **Consequência de desenvolver num modelo e avaliar noutro:** os prompts foram calibrados no Llama — antes da avaliação completa, um **smoke-run** dos evals do CI com o gpt-5-mini valida que os prompts se comportam no modelo-alvo (ajustes, se necessários, são versionados e documentados como qualquer mudança de prompt). **Quota TPM:** antes da Fase 7, verificar/ajustar a quota tokens-per-minute do deployment Foundry — um load test com 5–10 VUs pode saturar a quota antes de tocar em qualquer gargalo próprio ("medir o fornecedor" outra vez). Rate limits do free tier do Groq em dev: irrelevantes para números (dev não reporta), geríveis com o cache ligado. Todos os números reportados vêm do ambiente de deployment (Compose/VPS); locais são debugging. Calibração em três momentos: Fase 2 (local, ordem de grandeza) → Fase 6 (VPS, componentes do sistema) → Fase 7 (VPS + Foundry, números finais + load test Locust/k6). `CACHE_ENABLED=false` na avaliação (com cache mede-se o Redis, não o pipeline); rate limiting ativo; custo consequente ~20–30€ em créditos. Risco reranker CPU-bound na VPS: medir na Fase 6; >500ms → VPS melhor / quantização / top-K 10→5 (trade-offs pré-definidos).

### 5.15 Threat Model: Prompt Injection

Superfícies: direta (pergunta) e indireta (chunk do corpus). Mitigação por desenho, argumentada: números só da API verificada; sandbox sem rede; outputs por schema; LLM sem tools de escrita. Adições testáveis: delimitação de conteúdo não confiável nos prompts; **5–10 casos adversariais** no golden dataset (incl. um chunk plantado); categoria `injection_suspected`; métrica de resistência (alvo 100%).

**Content filter do Azure AI Foundry:** o Foundry aplica filtragem de conteúdo por defeito em ambas as direções — os casos adversariais podem ser intercetados pelo filtro da Microsoft **antes** de chegarem ao pipeline, contaminando a métrica (mediria o filtro, não o desenho próprio). Decisão: **reportar as duas camadas separadamente** — casos intercetados a montante anotados como tal; a taxa de resistência própria é medida sobre os que chegam ao pipeline. É a mesma classe de problema do cache e do tier gratuito: isolar o que se mede. Nota adicional: os casos adversariais também correm em dev contra o Groq (sem filtro equivalente), o que dá uma leitura da resistência própria sem o filtro à frente — útil para separar as camadas, reportado como análise secundária.

### 5.16 Resolução de Indicadores e Clarificação Retomável
Coleção Qdrant separada com metadados dos ~60 indicadores (código, nome, descrição, unidade, temas). **Cascata:** exact/fuzzy (rapidfuzz/Postgres, milissegundos) → retrieval semântico (fallback para linguagem vaga/cross-lingual) → resolve (score ≥0.85 e margem ≥0.10, provisórios) ou clarifica com top-3 concretos. **Clarificação retomável:** `interrupt()` + checkpointer Postgres sob thread_id (TTL 30 min, limpeza por job); resposta validada contra as opções oferecidas (fora do conjunto = nova pergunta); eventos auditados. Tipos: `indicator_ambiguous | country_ambiguous | topic_broad | low_coverage | incompatible*` (*condicionado ao scan Tipo A da Fase 2 — os campos de aplicabilidade geográfica não vêm da API; se o scan dos ~60 indicadores não encontrar casos reais, o coverage_ratio=0 do Tipo B cobre-os e a decisão fica documentada). Dados em falta: `coverage_ratio` com decisão graduada (1.0 / 0.5–0.99 partial / <0.5 avisa via clarificação / 0.0 imediato); N/A explícito nas tabelas.

### 5.17 Embeddings via API

Embeddings: **`text-embedding-3-small` (1536 dims) via Azure AI Foundry, desde a Fase 1 e em todas as fases** — usar o mesmo modelo do início ao fim elimina a re-indexação na transição dev→avaliação (mudar de modelo de embedding obriga a re-indexar as duas coleções). Racional adicional: liberta ~1.5GB de RAM na VPS face a um modelo local; multilingue (requisito de H4); custo residual (<1€ no volume da tese — 30 documentos + queries). Versão pinada no deployment; validação de dimensões (1536) no teste de integração da camada de embeddings.

**Assimetria query/documento — condicionada ao fornecedor (corrigido):** os embeddings OpenAI/Azure são **simétricos** — não existe task_type; a regra de prefixos/task_type aplica-se apenas se o fornecedor for Google (`RETRIEVAL_QUERY`/`RETRIEVAL_DOCUMENT`) ou um modelo local da família E5 (`query:`/`passage:`). Regra geral que sobrevive: *as convenções query/documento do fornecedor escolhido aplicam-se num único sítio por caminho e são cobertas por teste* — com OpenAI/Azure, o teste confirma que nenhum prefixo é adicionado. Mesmo modelo obrigatório nas duas coleções.

### 5.18 Memória Conversacional: Query Contextualization
Nó **Contextualizador** antes do Supervisor quando a thread tem histórico: (últimos N turnos, token-capped ~2000 — o histórico nunca chega ao Supervisor ou aos agentes de resposta) + mensagem nova → `RewrittenQuestion {standalone_question, used_history, confidence, interpretation_note}`. A standalone entra no pipeline **inalterado** — números continuam 100% verificados. Três garantias: **visibilidade** (interpretação exibida quando used_history=True — o risco "responder bem à pergunta errada" é visível, nunca silencioso), **auditabilidade** (original + reescrita + confiança no audit com trace_id), **confirmação** (confiança <0.75 → clarificação retomável: "Queres dizer X? Confirma"). Avaliação: 10–15 sequências de 2–3 turnos com a standalone correta anotada; métrica de reescrita correta (não é 5ª hipótese — n pequeno, engenharia estabelecida; dito honestamente). Fora de âmbito: memória entre sessões distintas.

## 6. Desenho Detalhado dos Agentes

Estado partilhado (LangGraph, tudo Pydantic):

```python
class ESGQueryState(TypedDict):
    # entrada e identidade
    raw_message: str                     # o que o utilizador escreveu neste turno
    thread_id: str
    trace_id: str
    user_sub: str                        # claim do token Entra validado
    # contextualização (v9)
    history_window: list[Turn] | None    # só o Contextualizador lê isto
    rewritten: RewrittenQuestion | None  # standalone_question, used_history,
                                         # confidence, interpretation_note
    # pipeline
    question_type: Literal["lookup", "derived_analysis", "interpretive"]
    query_plan: QueryPlan | None
    clarification: ClarificationRequest | None
    awaiting_clarification: bool
    compatibility_check: CompatibilityCheck | None
    raw_data: RawDataBundle | None       # inclui coverage_ratio, first/last_year
    data_snapshot_id: str | None
    analysis_result: AnalysisResult | None
    context: list[RetrievedChunk] | None
    reranked_context: list[RankedChunk] | None
    verification: VerificationReport | None   # numeric_report + grounding_report
    guardrails_report: GuardrailsReport | None
    answer_lineage: list[LineageEntry] | None
    # operação
    fallback_level: Literal["none", "partial", "no_answer"]
    prompt_versions: dict[str, str]
    token_usage: dict[str, int]
    status: Literal["pending","verified","delivered_low_confidence","completed","degraded"]  # low_confidence: entregue com aviso; evento na fila de análise posterior
```

**6.0 Contextualizador** — reescreve com histórico (§5.18); `used_history=False` passa a mensagem intocada; confiança <0.75 → clarificação de confirmação.
**6.1 Supervisor** — classifica o tipo, despacha, coordena fallbacks; regista prompt_versions.
**6.2 Planeamento** — cascata híbrida; `check_compatibility` condicionado ao scan; ambíguo → interrupt().
**6.3 Recuperação Estruturada** — get_cached_or_fetch + store_snapshot; coverage explícito.
**6.4 Análise** — run_in_sandbox (drivers §5.13); código auditado; falha → fallback textual.
**6.5 Contexto RAG** — rewrite_query (HyDE, confinado) → retrieve(mode dense|hybrid) → rerank; scores por estágio auditados.
**6.6 Verificação** — Guardrails → validate_numeric_match (exato, auto-corrige; corre nos TRÊS regimes) → check_grounding condicional: se `low_context=True` → `GroundingReport(skipped=True, reason="no_corpus_coverage", llm_knowledge_mode=True)` + flag obrigatório; senão → citation matching contínuo (LLM-judge em baixa confiança), <0.75 → **entrega com aviso de baixa confiança + audit + fila de análise posterior** (sem bloqueio) → build_lineage.
**6.7 Relatório** — generate_answer + render_chart + log_audit (versions, tokens, lineage, trace).

**6.8 Hierarquia de Fallback:** WB API timeout → retry×3 → cache → partial | LLM timeout → retry×2 → modelo leve → "não sei" | sandbox → textual | reranker <0.4 (estágio 1 razoável) → contexto fraco: top-1 + flag | reranker <0.4 E recall_risk alto → `low_context=True` → **Knowledge Mode** (resposta paramétrica + flag; §5.2) | Guardrails schema → re-ask×2 → "não sei" | Qdrant timeout 2s → "não sei" | watchdog 15/30s → parcial | custo excedido → "não sei" | recursion_limit → "não sei" | grounding <0.75 → entrega com aviso de baixa confiança + fila de análise posterior.

**6.9 Sinais de Confiança** (todos provisórios; mudanças = ADRs): Contextualizador 0.75 → confirmação; Planeamento 0.85/margem 0.10 → clarificação; coverage 1.0/0.5/0.0 → bandas; frescura cache 30d → stale flag; estágio-1 baixo → estimated_recall_risk; reranker 0.4 → low_context; numérico 100% → auto-corrige; grounding 0.75 → aviso de baixa confiança + fila de análise posterior (não bloqueia).

## 7. Plano de Avaliação

**7.1 Golden dataset:** 30–50 perguntas (lookup/derivada/interpretativa) com respostas obtidas independentemente via API; casos de falha esperada (sem dados, indicador inexistente); **5–10 adversariais** (injection, incl. chunk plantado — reportados em duas camadas, §5.15); **subconjunto de resolução H4** (PT/EN com código anotado); **chunks ouro** anotados por pergunta interpretativa (1–2 dias manuais); **10–15 sequências multi-turn** com standalone anotada; **2–3 perguntas interpretativas deliberadamente fora do corpus** (ex.: impacto de regimes políticos ou fatores culturais não cobertos pelos documentos) — comportamento esperado: `low_context=True`, Knowledge Mode com flag visível; inaceitável: resposta sem flag, ou escalamento desnecessário para revisão humana. Subconjunto de 10–15 corre como DeepEval no CI.

**7.2 Métricas:** correspondência exata (lookup/derivada); alucinação numérica; groundedness (RAGAS + amostra manual); Recall@10/Recall@3/MRR por condição de H3; resolução PT/EN (H4); reescrita correta (Contextualizador); resistência a injection (camada própria, alvo 100%); taxa de ativação do Knowledge Mode e correção do seu flag (respostas em Knowledge Mode são **segmentadas fora** das métricas de groundedness — não se mede fundamentação sem corpus); SLOs sob carga (p50/p95 via load test); decomposição de latência por passo; distribuição de falhas; cache hit; taxa de re-asks. **Condições:** `CACHE_ENABLED=false`, rate limiting ativo, ambiente Compose/VPS, gpt-5-mini via Foundry, quota TPM verificada — reportadas junto dos números.

**7.3 Estatística:** McNemar para comparações emparelhadas binárias (H1, H3 par-a-par, H4); bootstrap IC95% (n=10.000) para contínuas; tamanhos de efeito reportados com discussão explícita do poder (n=30–50).

**7.4 Baselines:** LLM isolado; single-call sem planeamento/verificação; condições de H3 por configuração.

## 8. Stack Tecnológico Consolidado

| Camada | Tecnologia | Justificação |
|---|---|---|
| Orquestração | LangGraph (+ checkpointer Postgres) | Routing condicional, interrupt, estado explícito |
| Ingestão | LlamaIndex (serviço Compose one-shot / `docker compose run ingest`) | Loaders PDF, chunking hierárquico, desacoplado |
| LLM (dev, Fases 1–6) | Groq `llama-3.3-70b-versatile` (free tier, API OpenAI-compatível) | Custo zero em dev; troca por variável de ambiente |
| LLM (avaliação, Fase 7) | `gpt-5-mini-2025-08-07` via Azure AI Foundry (créditos, deployment pinado) | Todos os resultados H1–H4 vêm daqui; versão fixada resolve depreciação silenciosa |
| Embeddings | `text-embedding-3-small` via Azure Foundry (1536d, pinado, desde a Fase 1); simétrico — sem task_type | Sem re-indexação dev→eval; multilingue (H4); <1€ total |
| Validação | Guardrails AI + Verificador custom (exato + citation matching + LLM-judge condicional) | Prateleira vs. domínio; assimetria assumida (§5.2) |
| Contratos | Pydantic em todos os agentes | Sem texto livre entre passos |
| Interface | OpenWebUI (versão pinada ≥0.6.30) + Pipe Function | Auth/histórico/streaming de prateleira |
| Identidade | Entra ID (OAuth2, grátis) + Key Vault; JWT validado no FastAPI via JWKS | "Não construas emissão; validação é tua" |
| API | FastAPI + slowapi (Redis) + logging JSON | Rate limit por sub do token; trace_id ponta-a-ponta |
| Cache/sessões | Redis self-hosted (~100MB) | Azure Cache seria renda fixa desnecessária |
| Persistência | Postgres self-hosted + Alembic | Free tier Azure = 750h totais (tático, não backend) |
| Vector DB | Qdrant self-hosted (serviço Compose com volume persistente): corpus dense+sparse + metadados de indicadores | Hybrid RRF nativo; sparse+dense na mesma coleção |
| Reranker | cross-encoder ms-marco-MiniLM local | Custo zero de API |
| Sandbox | `docker run --rm --network none` + limites + timeout | Isolamento verificável sem orquestrador (§5.13) |
| Deployment | **Docker Compose em todas as fases** (VPS Hetzner 8GB; overrides dev/prod; limites por serviço) | Single-node sem HA não justifica K8s (§5.11); o compose é o IaC |
| Reverse proxy/TLS | nginx (container) + Let's Encrypt via companion ACME | Só OpenWebUI/FastAPI expostos; serviços de dados sem portas publicadas |
| Registry | ghcr.io | Grátis, integra GitHub Actions |
| Testes | pytest + testcontainers; DeepEval + RAGAS | Unit/integração/evals no CI |
| Observabilidade | Prometheus + Grafana (+ datasource Postgres) + LangSmith + logs JSON (→Loki condicional) | Quatro pilares (§5.9) |
| Load test | Locust ou k6 (gpt-5-mini via Foundry; quota TPM verificada) | Percentis reais sob concorrência |

## 9. Roadmap (9 meses)

| Fase | Período | Entregável |
|---|---|---|
| 1 | Mês 1 | VPS Hetzner (hardening SSH, Compose remoto) + Entra App Registration + Key Vault + ghcr.io + OpenWebUI (pinado) + Pipe mínima com token forwarding + validação JWT no FastAPI + rate limiting + trace IDs + logging JSON + camada World Bank + cache + Alembic + esqueleto testes/CI |
| 2 | Mês 2–3 | Contratos Pydantic + camada LLM (versão registada) + prompt versioning + cascata híbrida (coleção de metadados) + clarificação retomável (interrupt+checkpointer) + Contextualizador + scan Tipo A (½ dia) + coverage_ratio + Supervisor + testes (PT/EN, retoma, confinamento) + 1ª medição de latência (calibração provisória) |
| 3 | Mês 4 | Agente de Análise + sandbox driver Docker + error handling completo + testcontainers |
| 4 | Mês 5 | Confirmação do modelo de embedding (2 candidatos no subconjunto H4) + ingestão LlamaIndex (dense+sparse) + RAG multi-stage configurável (HyDE, hybrid RRF, reranker) |
| 5 | Mês 6 | Guardrails + Verificador (exato + citation matching + judge condicional) + lineage + snapshots + fila de revisão |
| 6 | Mês 7 | Observabilidade completa (datasource Postgres; decisão Loki por RAM medida) + evals no CI + endurecimento do Compose de produção (`compose.prod.yml`: limites, healthchecks, TLS via ACME, verificação de portas não publicadas nos serviços de dados, backups via cron + **restore testado**) + SSE de progresso + calibração de componentes na VPS + **o dia do cutover removido vai para os agentes** |
| 7 | Mês 8 | Golden dataset completo (adversarial, H4, multi-turn, chunks ouro — 1–2 dias manuais) + **troca para gpt-5-mini/Foundry + smoke-run dos evals no modelo-alvo + quota TPM verificada** + calibração final de SLOs + load test + avaliação das 4 hipóteses + estatística |
| 8 | Mês 9 | Escrita final, refinamento, defesa |

## 10. Riscos e Mitigação

| Risco | Mitigação |
|---|---|
| Sobrecarga de stack | Funções únicas justificadas (§5.11); ordem de corte: HyDE → hybrid (volta à exclusão argumentada) → DeepEval no CI → Guardrails (fica o custom) → testcontainers (ficam unitários); Recall@K protegido até ao fim |
| Free tiers com letras pequenas (2× já: créditos "mensais", 750h "mensais") | Regra: nenhum free tier entra na arquitetura sem confirmação das condições exatas no portal |
| Content filter Azure contamina métrica de injection | Reporte em duas camadas; casos intercetados anotados (§5.15) |
| Quota TPM do Foundry satura o load test | Verificar/ajustar quota do deployment antes da Fase 7 |
| Prompts calibrados no Llama comportam-se diferente no gpt-5-mini | Smoke-run dos evals no modelo-alvo antes da avaliação completa; ajustes versionados |
| Créditos Azure expiram 11/07/2027 | Folga confortável sobre o cronograma (defesa ~mês 9); margem de ~50–60€ para re-runs |
| Groq free tier: rate limits em dev | Sem impacto nos resultados (dev não reporta números); cache ligado em dev |
| Reranker degrada na VPS | Medir na Fase 6; >500ms → VPS melhor / quantização / top-K reduzido |
| VPS com problemas de RAM persistentes | Contingência: Azure Container Apps coberto pela margem de créditos |
| Reescrita do Contextualizador errada | Interpretação sempre exibida + auditada; <0.75 → confirmação; métrica dedicada |
| Fornecedor deprecia modelo | Deployment Azure pinado; troca forçada → re-correr subconjunto (10–15) e reportar delta |
| Runaway de custo | recursion_limit + teto por pergunta + teto diário com alerta |
| Checkpoints órfãos | TTL 30 min + job de limpeza + auditoria de expiração |
| Pressão de RAM na VPS | Orçamento ~3.5GB/8GB (§5.12) + limits em todos os pods; margem monitorizada antes do Loki |
| VPS exposta ~9 meses | Hardening dia 1 (chave, sem root, ufw, auto-updates) |
| Medições contaminadas por dev na mesma máquina | Janelas de medição sem workloads de desenvolvimento |
| Dados em falta / ambiguidade | coverage_ratio explícito; clarificação com hipóteses; casos no golden dataset |
| OpenWebUI: letras pequenas de integração | Versão pinada (≥0.6.30); connection strings com password onde Entra não é suportado — documentado (§5.3) |

## 11. Limitações e Trabalho Futuro

**Routing determinístico** (avaliável > realista; probabilístico como futuro). **Multi-turn:** suportado via contextualization exibida/auditada/confirmável; memória entre sessões e avaliação estatística profunda do multi-turn ficam fora (10–15 sequências = métrica, não poder). **Grounding probabilístico:** a metade qualitativa do Verificador não é determinística — assumido (§5.2). **Multi-tenant** desenhado, não implementado. **Kubernetes:** excluído com justificação (§5.11); a migração Compose→k3s (cada service→Deployment/StatefulSet, volume→PVC, environment→ConfigMap) fica documentada como trabalho futuro — o mapeamento é sistemático, e realizá-lo seria o passo natural se o sistema ganhasse requisitos de HA ou scaling. **GraphRAG** e **APIM** como a versão enterprise completa faria (referência §5.3); **hybrid search** deixou de ser limitação (C2 de H3).

## 12. Resultado Esperado

Um sistema agentic que responde sobre indicadores ESG com exatidão verificável (correspondência determinística número-a-número), rastreabilidade completa (lineage, prompt versions, trace ponta-a-ponta, interpretação de contexto exibida), validação em camadas com a assimetria assumida, e as práticas que distinguem protótipo de produção — identidade enterprise com validação de tokens no backend, fallbacks graduados, custo controlado, quatro pilares de observabilidade, testes e evals no CI, deployment seguro com backups testados. A avaliação mede quatro hipóteses com testes estatísticos especificados e condições de medição isoladas do fornecedor. O projeto demonstra, acima de tudo, o critério: o que se constrói, o que se compra, o que se exclui — e o que se corrige quando os factos contradizem o plano.

---

## Apêndice A — Evolução da Proposta (resumo narrativo)

| Versões | O que mudou | Lição |
|---|---|---|
| v1–v2 | Arquitetura inicial; feedback do orientador sobre requisitos de produção | Sistema ≠ investigação: hipóteses primeiro |
| v3 | Camada de produção completa (auth, fallback, custo, versioning, lineage, observabilidade); tabela de exclusões | Justificar exclusões vale tanto como inclusões |
| v4 | H3 vira ablation de 4 condições (HyDE, hybrid via Qdrant sparse, Recall@K) | Exclusões argumentadas → empiricamente testadas |
| v5 | SLOs, timeout budget, threat model de injection, estatística (McNemar/bootstrap), backups, runaway guards | "Produção" tem de ser falsificável |
| v6 | Cascata híbrida de resolução, clarificação retomável (interrupt+checkpointer), coverage_ratio | Um mecanismo HITL, várias audiências |
| v7–v7.2 | H4; deployment k3s/VPS especificado; tiers de medição; embeddings; dev na VPS | Só se reporta o que se mede no ambiente certo |
| v8 | Stack enterprise: OpenWebUI, Entra ID, managed services | Buy-vs-build aplicado à operação |
| v9–v9.1 | Créditos únicos → dual-cloud (consumo, não renda); memória conversacional por contextualization; 4 pilares de observabilidade | Free tiers leem-se nas letras pequenas; a objeção certa era à inferência silenciosa, não à memória |
| v10 | Consolidação: corpo coerente, auth Pipe→FastAPI, sandbox dual, grounding especificado, detalhes Azure | Um documento é um sistema: também acumula dívida técnica |
| v10.1 (final) | ADRs aplicados: Compose em todas as fases (k3s excluído com justificação); Groq em dev, gpt-5-mini via Foundry na avaliação; embeddings Foundry desde a Fase 1; margem de créditos ~50–60€ | O plano final otimiza para os contributos centrais — agentes, verificação, avaliação — e converte cada remoção em exclusão justificada |
