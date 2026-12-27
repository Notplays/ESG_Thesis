# Spec do site público e da Ártemis (ADR 392) — rascunho para decisão

Estado: **rascunho, 2026-12-09**. Nada disto está implementado. As decisões em aberto estão na
secção 10; o código só começa depois de fechadas.

## 1. Objetivo e público

O site existe para **vender o projeto a um recrutador** que chega pelo link do CV. Em 30 segundos
tem de perceber três coisas:

1. o que é: um assistente que responde a perguntas sobre dados ESG do Banco Mundial, com números
   verificados contra a fonte;
2. que funciona: pode experimentar ali mesmo, no widget da **Ártemis**;
3. que há engenharia a sério por trás: arquitetura agêntica, verificação, avaliação medida.

Público secundário: o júri da tese e quem quiser fazer perguntas sobre ESG.

## 2. Identidade

- **Ártemis** é o nome da assistente (o widget e a voz do chat). **ESG-GPT** continua a ser o nome
  do projeto e da tese.
- O site é **inspirado** no Sovereign ESG Data Portal do Banco Mundial (esgdata.worldbank.org) na
  estrutura e no tom de portal de dados. **Não o imita**: sem o logótipo, o nome, as cores de marca
  nem textos do Banco Mundial. O rodapé diz: "Independent academic project. Not affiliated with or
  endorsed by the World Bank. Data: World Bank Open Data (CC BY 4.0)."
- Língua do site: **inglês** (recrutadores). A Ártemis responde na língua de quem pergunta (47
  línguas no catálogo).

## 3. O que se aproveita do template do Banco Mundial

| No portal do Banco Mundial | No nosso site |
|---|---|
| Hero com foto e três contadores grandes (195 indicadores, 66 anos, 214 economias) | Hero com a chamada para a Ártemis e três contadores do sistema (ver §4.1) |
| Os três pilares E / S / G, cada um com foto e definição | Os três modos de resposta da Ártemis como três cartões (dados, análise, contexto) |
| Cartões "Featured items" com etiqueta, título, resumo e "Read more" | Cartões de perguntas de exemplo, que abrem o widget com a pergunta já escrita |
| "Country snapshot": tabela indicador / valor / ano | Uma resposta real da Ártemis, com a linhagem de cada número |
| Tom formal, títulos em sentence case, CTAs curtos ("Explore …") | O mesmo tom; CTAs "Ask Ártemis", "See how it works" |

## 4. Páginas

Uma página longa com âncoras (`/`), mais `/architecture` e `/privacy`. Pouco para manter, e o
recrutador não precisa de navegar.

### 4.1 Página inicial, por ordem

1. **Cabeçalho**: logótipo próprio "ESG-GPT", links Ask Ártemis · How it works · Results · About.
2. **Hero**: "Ask Ártemis about the ESG data of 200+ economies — every number checked against the
   World Bank." Botão **Ask Ártemis** (abre o widget). Três contadores: indicadores no catálogo,
   economias, línguas (valores a confirmar no catálogo, §10).
3. **What Ártemis does**: três cartões, um por modo de resposta:
   - *Look up the data*: "CO₂ per capita in Portugal, 2010–2022", números do World Bank API;
   - *Analyse it*: diferenças, médias, rácios calculados num sandbox e nunca pelo modelo;
   - *Explain it*: contexto dos relatórios do Banco Mundial (RAG), com as fontes citadas.
4. **Try these questions**: 6 cartões de perguntas de exemplo; um clique abre o widget com a
   pergunta.
5. **Verified by design**: uma resposta real lado a lado com a sua linhagem (indicador, país, ano,
   `data_snapshot_id`), e as três regras em linguagem simples: os números vêm sempre da fonte;
   as afirmações sem suporte saem; o que falta é dito, nunca inventado.
6. **How it works**: o diagrama da arquitetura (SVG) com 5–6 caixas: Contextualizer → Supervisor →
   ferramentas (World Bank API, RAG híbrido com reranker, sandbox) → verificador → resposta.
   Link para `/architecture`.
7. **Results**: 3–4 números da avaliação da tese, com o n ao lado (por exemplo 91,7 % no conjunto
   retido, 220/240; a fidelidade; a latência mediana). Lista a fechar com a tese (§10).
8. **Tech stack**: chips — LangGraph, FastAPI, Qdrant, PostgreSQL, Redis, Docker Compose, nginx,
   Grafana, gpt-5-mini (Azure AI Foundry).
9. **About**: "David Duarte — AI Engineer" e o link do LinkedIn (§10.6).
10. **Rodapé**: o aviso de não afiliação, a licença dos dados, link para `/privacy`.

### 4.2 `/architecture`

A versão longa do diagrama, adaptada de `docs/arquitetura.md`: os três regimes, o verificador, a
avaliação (H1–H3 em linguagem de engenharia) e o deploy (uma VPS, Compose, TLS, alertas).

### 4.3 `/privacy`

O que se guarda de cada pergunta (o texto, a resposta e os eventos na auditoria, para qualidade),
por quanto tempo, que não há contas nem cookies de rastreio, e que as perguntas vão ao modelo na
Azure. Exigido antes de ligar o LangSmith em produção (ADR 415).

## 5. O widget da Ártemis

- Botão flutuante no canto inferior direito ("Ask Ártemis"); abre um painel de ~400×600 px; em
  ecrãs pequenos ocupa o ecrã inteiro.
- Mostra o progresso real por SSE (os eventos que o `/v1/chat/stream` já emite): "Understanding
  the question…", "Fetching World Bank data…", "Checking every number…". A resposta chega inteira,
  depois da verificação (invariante 7: nunca se transmitem tokens da resposta).
- Cada resposta leva o selo do estado (verified / with caveats / …) e as fontes, como hoje.
- Conversa com memória dentro da sessão (um `thread_id` guardado em `sessionStorage`).
- Perguntas sugeridas quando o painel abre vazio; aviso curto: "Answers are generated by AI and
  checked against World Bank data. See privacy."
- Um único ficheiro JS sem dependências, incluído em todas as páginas.

## 6. Acesso por pedido, aprovado pelo David, com 0,50 USD por utilizador

Decisão do David (2026-12-09): a Ártemis **não é anónima**. Quem quer experimentar pede acesso, o
David aprova por email, e cada pessoa tem um orçamento.

### 6.1 O fluxo

```
visitante ──► "Request access" (email + motivo) ──► POST /v1/access/requests
                                                      │ guarda o pedido (pending)
                                                      ▼
David recebe email: "fulano@x.com quer acesso: <motivo>"  [Rever pedido]
                                                      │ link assinado, uso único, 7 dias
                                                      ▼
página de confirmação (GET mostra, POST aprova; os leitores de links do Gmail
fazem GET e não podem aprovar sozinhos) ──► cria o utilizador com 0,50 USD
                                                      ▼
visitante recebe email: "Your access to Ártemis" [Open Ártemis]  (link mágico)
                                                      │ prova que o email é dele
                                                      ▼
o link troca-se por uma sessão (cookie HttpOnly, Secure, SameSite=Strict, 30 dias)
                                                      ▼
widget ativo, com o saldo à vista ("$0.37 left")
```

Quando o saldo acaba, o widget mostra "Request more credit" com o mesmo formulário (só o motivo).
O David recebe o pedido e, se aprovar, o mesmo utilizador ganha mais 0,50 USD. Sem pedido não há
mais crédito.

### 6.2 Regras

- **Um email = um utilizador.** O email é normalizado (minúsculas, sem espaços). Um segundo pedido do
  mesmo email com acesso ativo é um pedido de crédito, não um utilizador novo.
- **Orçamento: 0,50 USD por aprovação** (~80 perguntas a 0,006 USD). O gasto é a soma dos
  `token_usage` dos turnos desse utilizador na auditoria, com os preços do alerta de custo; uma
  única fórmula partilhada pelos dois. A verificação é **antes** de cada pergunta: a última pergunta
  pode passar um pouco do limite (no máximo o custo de uma pergunta, que já tem teto próprio,
  `cost_budget_exceeded`).
- Os limites de sempre continuam: 5 perguntas/min por utilizador; o alerta global de 2 USD/dia.
- O formulário de pedido é público e é o único ponto anónimo: 3 pedidos por hora por IP, um campo
  armadilha (honeypot) contra bots, motivo com 10–500 caracteres. Turnstile só se aparecer abuso.
- O David pode **recusar** (o visitante recebe um email curto, ou nada — §10) e **revogar** um
  utilizador.
- O link de aprovação é um token aleatório guardado com hash, de uso único, válido 7 dias. Quem tem
  o email do David aprova — a mesma fronteira de confiança da API key (ADR 3).
- A sessão do visitante é um token aleatório por utilizador, com hash na base de dados, nunca a API
  key mestra. Logout e revogação apagam-no.

### 6.3 O que muda no código

- Tabelas novas (Alembic): `access_requests` (email, motivo, estado, ip_hash, created_at,
  decided_at), `public_users` (email, estado, crédito total, created_at) e `sessions` (hash do
  token, user, expira). O utilizador público também entra em `users` com o papel `visitor`, para a
  auditoria e os limites não terem um caminho à parte.
- Rotas: `POST /v1/access/requests`, `GET|POST /v1/access/review/{token}`, `GET /v1/access/login/{token}`,
  `GET /v1/access/me` (estado e saldo), `POST /v1/access/logout`. O chat do widget usa o
  `/v1/chat/stream` existente, autenticado pela sessão em vez da key.
- Um verificador de orçamento antes do grafo: "saldo esgotado" é uma resposta própria, não um erro.
- Envio de email pela API, com a mesma conta Gmail do Grafana (as variáveis `GF_SMTP_*` passam também
  para a API, sem duplicar a palavra-passe). O Gmail permite ~500 emails/dia, que chega.
- O cache de utilizadores em memória (ADR 393) passa a ser atualizado no momento da aprovação.
- Grafana: um painel "acessos" (pedidos, aprovados, gasto por utilizador).

### 6.4 Dados pessoais (RGPD)

Guardam-se emails e motivos, por isso: a página `/privacy` diz o que se guarda e porquê, por quanto
tempo (proposta: 12 meses depois do último uso) e como pedir a eliminação (responder ao email). Os
IP só com hash. Sem cookies além da sessão.

## 7. O OpenWebUI

> **Retirado a 2026-12-15.** O widget do site, com login por email e o histórico no browser, substituiu-o; o `app.esg-gpt.me` só redireciona para o site. A decisão abaixo fica como registo da altura.

O OpenWebUI não funciona num subcaminho (`/chat`), por isso não pode ficar em `esg-gpt.me` ao lado
do site. Opções: passa para `app.esg-gpt.me` (mais um registo A e o certificado com dois nomes), ou
deixa de estar público e passa a ser acedido só por túnel SSH. Recomendo `app.esg-gpt.me`: mostra
ao recrutador que há também uma aplicação completa, com contas e histórico.

## 8. Como se faz

- Site estático: HTML, CSS e um JS, **sem passo de build** e sem framework, na pasta `site/`. Para
  meia dúzia de secções é o suficiente, e não há Node para manter. O `edge` serve `site/` em `/` e
  reencaminha `/v1/access/` e `/v1/chat/` para a API.
- Estilo: fundo claro, muito espaço em branco, uma paleta própria de verde-azulado com acentos por
  modo, a fonte Inter, fotos do Unsplash com o crédito, como no portal de referência.
- Diagrama em SVG desenhado à mão, não em imagem.

## 9. Aceitação

- Lighthouse ≥ 90 em performance e acessibilidade, no telemóvel.
- Do widget: uma pergunta de dados, uma de análise e uma interpretativa respondem com o selo certo.
- Fluxo completo de ponta a ponta com um email real: pedido → email ao David → aprovação → email ao
  visitante → widget ativo com 0,50 USD → saldo esgotado → pedido de crédito → +0,50 USD.
- Um GET ao link de aprovação não aprova; um link usado ou expirado é recusado.
- Testes unitários: normalização do email, utilizador novo vs. pedido de crédito, verificação do
  saldo antes do grafo, tokens de uso único, honeypot e limite do formulário.
- O aviso de não afiliação aparece em todas as páginas.

## 10. Decisões em aberto (do David)

1. ✅ OpenWebUI em `app.esg-gpt.me` (David, 2026-12-09).
2. ✅ Recusa: o visitante recebe um email curto.
3. ✅ Retenção: 12 meses depois do último uso.
4. ✅ "Results": 91.7 % de respostas corretas no conjunto retido, corrido uma vez (220/240, ADR 368);
   nenhum número inventado; answer relevancy 0.993; context precision 0.975 com o reranker;
   ~0.006 USD por pergunta. Sem "100 % depois de correções" (ver a conversa de 2026-12-09).
5. ⏸ Público, mas mais tarde: o site sai sem o link do GitHub. O repositório no GitHub fica público? O link "GitHub" do site depende disso. Se ficar, rever
   antes o histórico e o `.gitignore` (nenhum segredo, nenhum endpoint da Azure).
6. ✅ "About": "David Duarte — AI Engineer" e o LinkedIn
   (https://www.linkedin.com/in/david--miguel--duarte/). Sem a tese nem o CV.

## 11. Plano, por fases

Cada fase acaba com testes a passar, commit e o resultado visto em `esg-gpt.me`.

| Fase | O quê | Quem | Depende de |
|---|---|---|---|
| 0 ✅ | UptimeRobot para `https://esg-gpt.me/health/ready` (e `app.esg-gpt.me`) | David, guiado | — |
| 1 ✅ | Decisões da §10 fechadas; ADR do acesso por pedido (ADR 437) | David | — |
| 2 ✅ | Backend do acesso: migração, rotas, emails, orçamento, sessão; testes unitários e de integração (ADR 437) | Claude | 1 |
| 3 | Site estático: página inicial, `/architecture`, `/privacy`; o `edge` serve `site/` | Claude; textos revistos pelo David | 1 (4, 6) |
| 4 | Widget da Ártemis: pedido de acesso, estados (sem acesso / pendente / ativo / sem saldo), chat por SSE, saldo | Claude | 2, 3 |
| 5 | OpenWebUI em `app.esg-gpt.me` (registo A + certificado com dois nomes) | David (DNS), Claude | 1 |
| 6 | Ensaio de ponta a ponta com um email real; Lighthouse; leitura à mão de 5 respostas no widget | os dois | 2–5 |
| 7 | Link no CV e no LinkedIn | David | 6 |

Fora deste plano: o LangSmith em produção (fica desligado, ADR 415) e o Turnstile (só se houver
abuso).
