# Arquitetura: quem é responsável por quê

Referência para a defesa. Cada secção diz **de que é que o componente é dono**,
**como** o faz, e o **detalhe que um júri pode picar**. Os números estão todos
no código — a secção final diz onde.

---

## O caminho de um pedido

```
OpenWebUI (login local, histórico só display)
   │  Pipe Function: mensagem + thread_id + janela de histórico + API key do utilizador
   ▼
FastAPI ─── valida a API key · rate-limit por user_id · gera trace_id
   │
   ▼
LangGraph  ← Postgres (checkpointer: o estado inteiro, por thread_id)
   │
   ├─ contextualize ── reescreve para pergunta autónoma (só este nó vê histórico)
   │
   ├─ agent_step ⇄ execute_tool ──┬── World Bank API ← Redis (24h) ← Postgres (7d)
   │       (até 16 iterações)     ├── Postgres: indicator_catalog
   │                              ├── Qdrant: 2 coleções (denso + esparso, RRF)
   │                              └── Docker: container efémero (sandbox)
   ├─ 5 nós de recusa ── devolvem o erro como resultado do submit_final_answer
   │
   ├─ verify ── verificação numérica + fundamentação
   └─ report ── linhagem por número + nota de estado + auditoria
```

---

## FastAPI — a fronteira de confiança

**Dono de:** autenticação, limite de pedidos, identidade do pedido.

A confiança é **posse do segredo**, não um token federado. A API key é validada
contra `.env`/Key Vault; o rate-limit tem por chave o `user_id`, não o IP, porque
o IP é o do contentor do OpenWebUI e seria partilhado por todos. **60 pedidos por
minuto** (`DEFAULT_RATE_LIMIT`).

**Para a defesa:** o Entra ID / OAuth2 foi excluído com justificação (ADR 3) — o
tenant institucional bloqueia App Registrations e a identidade federada está fora
do âmbito de investigação, pelo mesmo critério que excluiu o Kubernetes. Não é
uma simplificação por conveniência; é uma decisão registada com alternativa
avaliada.

---

## LangGraph — o ciclo do agente

**Dono de:** a ordem das operações e as condições de saída.

Um grafo de 12 nós. O ciclo é `agent_step ⇄ execute_tool`, e sai por
`submit_final_answer` ou por um dos travões. **Dois números protegem-no**, e o
segundo é derivado do primeiro de propósito:

- `MAX_TOOL_ITERATIONS = 16` — o travão do orquestrador, calibrado pela
  distribuição medida de iterações por turno;
- `RECURSION_LIMIT = 55` — o travão do LangGraph, **derivado** (ADR 213). Eram
  dois números à mão e andaram a par até alguém subir um só: o grafo passou a
  bater primeiro e o turno morria com `GraphRecursionError` em vez de degradar
  para `cost_budget_exceeded`.

**Cinco nós de recusa** (coverage, calculation, search, placeholder, year_field).
Todos usam o mesmo padrão (ADR 73): o erro volta **como resultado da própria
chamada `submit_final_answer` do modelo**, que é o canal a que ele já reage. Cada
recusa dá +1 iteração de orçamento, uma vez por tipo e por turno.

**Para a defesa:** o grafo não "tenta outra vez" — ele **recusa com o motivo
nomeado**. A diferença importa: duas tentativas de corrigir comportamento pelo
prompt deram 2/3 e 1/3 contra uma base de 0/6 (inconclusivo); as recusas
determinísticas funcionaram.

---

## Postgres — quatro papéis, não um

**Dono de:** tudo o que tem de sobreviver ao fim do turno. Dez tabelas, em
quatro grupos com naturezas diferentes:

| grupo | tabelas | papel |
|---|---|---|
| identidade e prova | `users`, `audit_log`, `question_trace` | quem perguntou, o que o sistema fez, com que fundamentação |
| catálogo | `indicator_catalog` | os códigos de indicador REAIS + metadados ricos (unidade, metodologia, notas) |
| cache durável + imutável | `api_cache`, `bulk_api_cache`, `data_snapshots`, `bulk_data_snapshots` | camada 2 do cache (7 dias) e os snapshots que dão linhagem |
| configuração e fila | `prompt_versions`, `analysis_queue` | que versão de prompt está ativa; respostas com fundamentação fraca para análise posterior |

**Mais as tabelas do checkpointer** (`checkpoints`, `checkpoint_blobs`,
`checkpoint_writes`, `checkpoint_migrations`), que **não** são geridas pelo
Alembic: são infraestrutura da biblioteca, criadas pelo `.setup()` do
`AsyncPostgresSaver` na primeira vez que o processo pede o checkpointer.

**O detalhe do `api_cache` que não é óbvio:** o Postgres não tem TTL nativo. O
`expires_at` é verificado à mão, e a linha fica lá depois de expirar — de
propósito, porque é preciso saber se a linha EXISTE para decidir `UPDATE` contra
`INSERT` (o `cache_key` é PK, e um `INSERT` cego sobre uma linha expirada levanta
`IntegrityError`).

**Para a defesa:** `data_snapshots` é o que torna a linhagem auditável meses
depois. O número que o leitor viu em Janeiro pode ser reconstruído, mesmo que o
Banco Mundial tenha revisto a série.

---

## Redis — cache quente e nada mais

**Dono de:** a camada 1 do cache, com TTL nativo de **24 horas**.

**O erro comum é tratar as duas camadas como a mesma coisa com tempos
diferentes.** Não são:

| | Redis | Postgres `api_cache` |
|---|---|---|
| TTL | 24h | 7 dias |
| porquê | rotação diária, absorve rajadas | **a cadência real a que os indicadores WDI mudam** |
| garantia | nenhuma — é um acelerador | é esta a garantia de frescura |

Quando o Postgres tem a linha válida e o Redis não, o TTL do Redis é **limitado
ao que resta** do Postgres, nunca os 24h cheios: doutro modo a camada rápida
prometia frescura que a durável já não tinha.

---

## Qdrant — duas coleções, e a razão de serem duas

**Dono de:** toda a busca vetorial.

| coleção | o que indexa | quem a usa |
|---|---|---|
| `indicator_metadata` | nomes e descrições dos indicadores do catálogo | `resolve_indicators_in_question`, no patamar semântico da cascata |
| `esg_corpus_v{N}` | os chunks dos relatórios | `search_esg_documents` |

**O mesmo modelo de embedding nas duas** (`text-embedding-3-small`, 1536
dimensões). Misturar modelos torna os vetores incomparáveis — e o modelo é
**simétrico**, pelo que não há prefixos de query/passage nem `task_type`. Há um
teste dedicado a confirmar a **ausência** desses prefixos, porque uma versão
anterior da proposta usava E5 e a regra ficou obsoleta.

**A coleção do corpus é versionada no nome.** A configuração de serviço aponta
para a versão ativa, o que faz da re-ingestão um **blue/green** e nunca uma
mutação no sítio.

**Cada chunk tem DOIS vetores:** denso (semântico) e esparso (BM25 via
fastembed). É isso que permite busca híbrida com **fusão RRF do lado do
servidor** — e é também a condição C2 da ablação do H3.

---

## LlamaIndex — só a ingestão, e está fora do caminho de serviço

**Dono de:** construir o índice do Qdrant. Corre como `make ingest`, um serviço
one-shot. **Nada em `src/agents/` pode importar daqui** — o único artefacto
partilhado é a coleção do Qdrant e o seu esquema.

Cinco fases, e as três do meio são onde está a substância.

### Chunking: small-to-big, não corte fixo

`HierarchicalNodeParser` + `AutoMergingRetriever` (ADR 52). O corpus mistura
artigos, livros e relatórios técnicos, cada um com estrutura natural diferente —
um só tamanho de chunk não se adapta a todos. O `SentenceWindowNodeParser` foi
considerado e rejeitado como mecanismo primário pela mesma razão.

**Três regras de tamanho das folhas, e nenhuma perde conteúdo em silêncio:**

| regra | o que faz | consequência |
|---|---|---|
| `MAX_LEAF_TOKENS` | guarda de regressão | um parágrafo longo é **partido**, nunca rejeitado |
| `MIN_LEAF_TOKENS` | **funde** com um vizinho da mesma secção | para trás ou para a frente, nunca a atravessar a fronteira da secção |
| `MIN_LEAF_WORDS` | a **única** regra de rejeição | o comprimento não distingue uma frase curta real de restos de tabela; a prosa distingue |

A contagem de tokens usa o tokenizer **do próprio splitter**: a heurística
`chars/4` sobrestima texto de PDF em ~20% e descartava conteúdo real. As
rejeições vão para `ingestion_report.json` com motivo, e as fusões contam-se em
separado — para a contagem de perdas continuar a ser uma contagem de perdas.

### Contextualize: cada chunk ganha o seu contexto, antes de ser embebido

*Contextual retrieval.* Uma chamada ao `gpt-5-mini` por chunk, que gera uma frase
curta a situar o chunk no documento, **prependida ao texto** antes do embedding.

O detalhe de engenharia que paga esta fase: o prompt leva o **documento inteiro
primeiro** (estável) e o **chunk no fim** (variável), para explorar o *prompt
caching* automático. E os chunks são processados **agrupados por documento, de
seguida** — a cache limpa após 5–10 min de inatividade e nunca sobrevive a 1h,
pelo que intercalar documentos derrotava a própria cache de que a fase depende
para ser viável em custo.

### Enrich: os países são por DOCUMENTO, não por chunk

Metadados por chunk: `{countries, themes, pillars, publication_date, title,
source_url, source_file, position, parent_id, section_position}`.

**`countries` e `themes` são LISTAS anotadas por documento** (ADR 124), não por
chunk. Um relatório cobre vários de cada, e o Qdrant casa um campo de lista em
**qualquer** elemento — o que dá "documentos sobre o Brasil" sem uma segunda
tabela. O `["multi"]` é a fuga explícita para uma publicação transversal.

Três consequências práticas:

- **`pillars` é derivado de `themes`, nunca declarado** — um campo derivado que
  alguém pode declarar é um campo que vai divergir;
- **país e tema vêm de vocabulário controlado** (`src/ingestion/vocab.py`), nunca
  texto livre: é isso que torna o filtro do Qdrant fiável;
- **todo o campo do manifesto é obrigatório** — um que falte **rejeita o
  documento** para o relatório, em vez de o fazer desaparecer.

O `parent_id` + `section_position` localizam a folha dentro da secção, e são o
que torna a expansão para vizinhos segura (ADR 122): o
`qdrant.fetch_section_neighbours` filtra por `source_file` **E** `parent_id`
internamente, pelo que atravessar a fronteira de um documento ou de uma secção
**não é algo em que um chamador possa optar**.

**Não produzidos ainda:** `section_title` e `page`. Ambos dependem de extração de
PDF que não tem corpus real contra o qual ser calibrada — declarado, não
escondido.

### Invariantes da ingestão

**Idempotente:** reprocessar o mesmo corpus produz o mesmo índice (IDs de chunk
determinísticos = hash da fonte + posição). Cada corrida escreve
`ingestion_report.json` com documentos, chunks, rejeições com motivo, e os
modelos de embedding **denso e esparso** com versão. Mudar qualquer um deles
exige **nova versão de coleção**.

---

## Docker — duas responsabilidades distintas

**1. Orquestração dos serviços.** Compose em **todas** as fases, produção
incluída (VPS Hetzner, 8GB). Os serviços de dados **não publicam portas** — rede
interna apenas. O Kubernetes foi excluído com justificação (nó único, sem HA nem
escala).

**2. O sandbox de execução de código** — e aqui o Docker não é deployment, é
**isolamento de segurança**:

```
docker run --rm --network none --memory 512m --cpus 1   # timeout 30s
           utilizador sem privilégios · filesystem read-only exceto /tmp
```

`--network none` impede **qualquer** instalação em runtime — por isso a imagem já
traz o pandas, e nunca há `pip install` lá dentro.

**O detalhe que foi apanhado ao vivo:** matar o cliente `docker run` do lado do
asyncio **não para o contentor** — o daemon continua. Daí um `--name` fixo por
execução e um `docker rm -f` explícito no timeout. E `rm -f` e não `kill`, porque
é síncrono até à remoção completa; o `--rm` sozinho remove em segundo plano e
deixa uma janela de corrida em que o contentor ainda aparece no `docker ps -a`.

**Para a defesa:** o sandbox é o único sítio onde corre código gerado por um LLM,
e o código gerado vai para o audit log com o `trace_id`. Uma falha do sandbox
**nunca** é promovida a `capability_gap` — de dentro, um `KeyError` não distingue
uma quantidade ausente de uma chave mal escrita (ADR 46a).

---

## Modelos: onde corre cada um

| papel | modelo | onde |
|---|---|---|
| agente, análise, contextualização | `gpt-5-mini-2025-08-07` | Azure AI Foundry (deployment fixado) |
| embeddings (densos) | `text-embedding-3-small`, 1536d | Azure AI Foundry |
| embeddings (esparsos) | BM25 via fastembed | local |
| reranker | CrossEncoder, `max_length=512` | **local, CPU** |

Dev nas fases 1–6 em Groq `llama-3.3-70b-versatile` (grátis). **Todos os
resultados H1–H4 reportados vêm do `gpt-5-mini`** — o Groq nunca aparece em
resultados. A troca de provider são variáveis de ambiente atrás de
`src/tools/llm.py`, e o modelo exacto é registado por chamada.

---

## Limites e tectos: o número, e porque é esse

| limite | valor | onde | a razão |
|---|---|---|---|
| pool do Postgres | **10 + 15 = 25** | `src/api/db.py` | o Postgres tem `max_connections=100`, **partilhado com a base do OpenWebUI**. 25 cobre o pico interno conhecido (`SURVEY_FETCH_CONCURRENCY=20`) sem fila ao nível do pool, e deixa a maioria dos 100 livre para o OpenWebUI e ligações manuais. O default da SQLAlchemy (5+10) foi escolhido pela biblioteca, não por nós. |
| concorrência do survey | 20 | `tools_registry.py` | um survey é um país × todos os indicadores do catálogo |
| concorrência da cobertura | 5 | `tools_registry.py` | poucos indicadores por chamada; 20 era desnecessário |
| iterações por turno | 16 | `orchestrator.py` | calibrado pela distribuição medida |
| recursão do grafo | 55 | `graph.py` | **derivado** das iterações + nós de recusa |
| surveys por conversa | 3 | `tools_registry.py` | ~80 chamadas à API cada |
| buscas infrutíferas no corpus | 2 | `orchestrator.py` | reformular devolve o mesmo nada (ADR 184) |
| folhas por secção | 64 | `qdrant.py` | tecto da expansão para vizinhos |
| sandbox | 512MB · 1 CPU · 30s | `sandbox.py` | isolamento, não desempenho |
| reranker | 512 tokens | `reranker.py` | janela do CrossEncoder |
| pedidos por minuto | 60 | `rate_limit.py` | por `user_id`, não por IP |
| retries de rate-limit | 5, backoff ≤ 65s | `llm.py` | respeita o cabeçalho do provider quando existe |

### A limitação que o pool revela, e que vale dizer na defesa

**O pool de 25 não é um limite de desempenho — é uma partilha negociada.** O
Postgres desta VPS serve dois clientes: o sistema e a base do OpenWebUI. Um pool
generoso teria estrangulado a interface pela qual o utilizador fala com o
sistema.

E o `SURVEY_FETCH_CONCURRENCY = 20` é o que define o pico: **o pool foi
dimensionado a partir do pico conhecido da aplicação**, não ao contrário. Se
alguém subir a concorrência do survey sem olhar para o pool, o sintoma aparece
como latência inexplicada na interface, não como erro no sistema — e é por isso
que os dois números estão comentados um em função do outro.

---

## O que NÃO está feito, e é declarado

- **Observabilidade** (Prometheus/Grafana, LangSmith) — Fase 6, não começada.
  Hoje há logs JSON em stdout com `trace_id` desde o dia 1.
- **`compose.prod.yml`**, nginx/TLS, backups com restauro testado — Fase 6.
- **`section_title` e `page`** nos metadados dos chunks — dependem de extração de
  PDF sem corpus de calibração.
- **MCP** — avaliado e excluído com critério registado (ADR 219).
