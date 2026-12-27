# Observabilidade do ESG-GPT: o que fica em cada sítio

Três ferramentas, cada uma responde a uma pergunta diferente. Decidido no ADR 415.

| Ferramenta | Pergunta a que responde | Onde corre |
|---|---|---|
| **Grafana** | "O sistema está a correr bem? Alguma coisa está a piorar?" | Na VPS, ao lado do resto |
| **LangSmith** | "Porque é que ESTA pergunta correu mal? O que é que o modelo leu e fez?" | Serviço externo |
| **UptimeRobot** | "O site está no ar?" | Serviço externo, fora da VPS |

O que liga as três é o **`trace_id`**: o Grafana lista o `trace_id` das perguntas com problema, e é esse
id que se procura no LangSmith.

## Grafana: o sistema, ao longo do tempo

**Fonte:** só o nosso Postgres, pelo papel `grafana_ro`, que lê `question_trace`, `audit_log` e
`ops_runs` e mais nada. Não há Prometheus: cada pergunta já fica gravada na auditoria, e numa VPS com um só
nó um segundo armazém de métricas repetiria o mesmo. Desvio da proposta (§5), pelo mesmo argumento da
exclusão do Kubernetes.

**Os números oficiais vêm daqui.** Tokens e custo aparecem também no LangSmith, mas lá a retenção é curta
e o serviço não é nosso. Aqui ficam 90 dias (`question_trace`) e 180 dias (`audit_log`).

**Painéis** (`deploy/grafana/dashboards/esg-gpt.json`, painel "ESG-GPT — sistema"):

| Painel | De onde vem | Para que serve |
|---|---|---|
| Perguntas por dia, por estado | `question_trace.status` | Volume e mistura: `verified`, sem números, Knowledge Mode… |
| Turnos degradados, por motivo | `question_trace.terminal_reason` | A taxonomia de falhas; `cost_budget_exceeded` costuma ser um ciclo |
| Custo por dia | `audit_log.token_usage` (`report_completed`) | USD a preços de tabela do gpt-5-mini (0,25 / 0,025 em cache / 2 $ por milhão) |
| Latência p50 e p95 | `question_trace.latency_s` (ADR 414) | Do início do pedido HTTP ao fim da resposta |
| Taxas por dia | `status` e `verification.prose_unsourced` | Knowledge Mode, confiança baixa, números sem fonte (deve ficar perto de zero) |
| Perguntas com problema | `question_trace` | A lista de `trace_id` a abrir no LangSmith |
| Tarefas do host | `ops_runs` | A última corrida do backup e do teste de restore |

**Alertas, por email** (`deploy/grafana/provisioning/alerting/esg-gpt.yml`, avaliados de 5 em 5 minutos):

| Alerta | Dispara quando |
|---|---|
| Backup em falta | Não há backup bem-sucedido há mais de 26 h |
| Teste de restore em falta | Não há teste de restore aprovado há mais de 8 dias |
| Custo diário acima do teto | O custo de hoje (UTC) passa 2 USD |
| Turnos degradados na última hora | 3 ou mais respostas degradadas na última hora |

O envio é pelo SMTP do Gmail, com uma palavra-passe de aplicação (`GF_SMTP_*` e `ALERT_EMAIL` no `.env`).
Testado em 2026-12-09: o teste do contacto `email` pela API do Grafana saiu `ok` e o email chegou. Para repetir:
`POST /api/alertmanager/grafana/config/api/v1/receivers/test`. O erro `535 5.7.8` quer dizer que o
`GF_SMTP_USER` não é a conta que gerou a palavra-passe.

Os dois primeiros disparam pela **falta** de uma corrida boa, e não pela presença de uma má: um script que
morre a meio e não escreve nada também é apanhado. O `backup.sh` e o `restore_test.sh` escrevem uma linha
em `ops_runs` no fim, com sucesso ou falha.

**O que os painéis não mostram, de propósito:**
- As avaliações e os scripts: só conta o tráfego com utilizador (`user_id IS NOT NULL`).
- Tokens das avaliações: só os pedidos HTTP são contados (o middleware liga o contador).

**Acesso:** publicado só em `127.0.0.1:3002`. Abre-se por túnel SSH (no VS Code Remote, a porta 3002 é
reencaminhada sozinha). Utilizador `admin`, palavra-passe em `GRAFANA_ADMIN_PASSWORD` no `.env`. Em
produção não publica porta nenhuma; quando houver nginx, entra por lá com autenticação.

## LangSmith: o que o modelo fez, numa pergunta

**Conteúdo:** cada pergunta é uma árvore com os nós do grafo; dentro, cada ida ao modelo com as mensagens
completas, a resposta, as chamadas de ferramenta com os argumentos e o resultado, a versão do prompt, os
tokens e o tempo de cada passo.

**Quando se usa:** para depurar uma pergunta concreta. Exemplo real: no ciclo do T-09 (ADR 411) o modelo
repetiu a mesma chamada 20 vezes. Os logs só diziam o nome do evento e os tokens; o LangSmith mostrava o
texto exato que ele leu em cada ida.

**Como encontrar uma pergunta:** pelo metadado `trace_id`, o mesmo que aparece no Grafana e nos logs. Numa
clarificação retomada, o pedido HTTP da retoma tem um id seu; procura-se também pelo `thread_id`.

**Como está ligado:**
- Sem código no grafo: o LangGraph envia os nós sozinho, e o cliente da OpenAI é embrulhado
  (`langsmith.wrappers.wrap_openai`) para cada ida ao modelo aparecer com tokens.
- Só a API envia traces. As avaliações correm no host com o mesmo `.env` e não enviam nada, para não
  gastarem a quota.
- No desenvolvimento liga-se sozinho quando existe `LANGSMITH_API_KEY` no `.env`. Sem a chave fica
  desligado e calado.
- A conta está na região da UE: `LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com`. Sem isto a
  biblioteca envia para os EUA e recebe 403.
- **Em produção está desligado** (`compose.prod.yml`). Liga-se quando o site público tiver um aviso de
  privacidade a dizer que as perguntas vão para o LangSmith: as perguntas, os resultados das ferramentas e
  as respostas saem da VPS. Os segredos (chaves do Azure, chaves de API) não saem, porque não entram nas
  mensagens.

## UptimeRobot: o site está no ar?

**Porque não fica no Grafana:** se a VPS cair, o Grafana cai com ela e não avisa ninguém. Quem verifica a
disponibilidade tem de estar fora da máquina.

**O que verifica:** um pedido ao `/health/ready` de 5 em 5 minutos. Esse endpoint confirma também o
Postgres, o Redis e o Qdrant. Avisa por email.

**Estado:** ativo desde a chegada do domínio. Dois monitores: `https://esg-gpt.me/health/ready` e
`https://app.esg-gpt.me`, ambos de 5 em 5 minutos (confirmado nos logs do `edge` a 2026-12-24).

## O que nenhuma das três cobre

- Métricas da máquina (CPU, disco): `docker stats` e `df -h` quando for preciso.
- Pesquisa confortável em logs antigos: os logs ficam em JSON no `docker compose logs`, com `trace_id`, e
  rodam a 10 MB × 5 por serviço (ADR 414). Sem Loki (ADR 413).

## O que falta configurar

Nada: o UptimeRobot foi o último e está ativo (ver acima).
