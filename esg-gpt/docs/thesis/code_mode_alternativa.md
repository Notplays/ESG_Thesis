# Code mode: a alternativa considerada ao fallback ReAct

Nota de contexto para a escrita da tese. Discutida e medida a 2026-11-22. **Não
foi implementada**: o David decidiu não acrescentar uma H4 (ver "Porque não é
uma hipótese"). Fica como alternativa considerada e trabalho futuro.

## Onde entra na tese

| Secção (numeração da proposta v10.1) | O que lá vai | Tamanho |
|---|---|---|
| **§5.11 Tecnologias Consideradas e Excluídas** | uma linha na tabela: *Code mode / programmatic tool calling* — e o porquê (abaixo) | 1 linha |
| **§6 Desenho Detalhado dos Agentes**, onde se descreve o ciclo do Orquestrador | um parágrafo: o plano é do servidor, o fallback é ReAct, e porque não um programa escrito pelo LLM | 1 parágrafo |
| **§11 Limitações e Trabalho Futuro** | a comparação de fallbacks (ReAct vs. code mode) como hipótese a testar, com o desenho já pensado | 1 parágrafo |

Não vai para os resultados nem para a discussão das hipóteses: **nada aqui foi
medido entre arquiteturas.** Os números abaixo são do sistema actual.

## O que é

- **Cloudflare Code Mode** (blog da Cloudflare, ~setembro 2025): em vez de o
  modelo chamar ferramentas uma a uma (MCP/tool calling), as ferramentas são
  expostas como uma API tipada e o modelo escreve um programa que as chama; o
  programa corre numa sandbox e só o resultado final volta ao contexto.
- **Programmatic tool calling da Anthropic** (anúncio "advanced tool use",
  ~novembro 2025): a mesma ideia na API do Claude — o modelo escreve Python
  que chama as ferramentas do cliente dentro da execução de código.

> **Verificar antes de citar**: títulos, datas e URLs exactos das duas fontes.
> Foram referidos de memória nesta discussão.

## O desenho actual, para contraste

Três maneiras de decidir as chamadas às ferramentas:

| | Quem decide | Idas ao LLM (D-06, "quantos pontos separam a África do Sul da Polónia…") |
|---|---|---|
| ReAct puro (`PRERESOLVE_ENABLED=false`, `PREFETCH_MODE=off`) | o LLM, passo a passo, vendo cada resultado | 5 (~20 s) |
| **Plano determinístico do servidor** (o sistema) | código fixo, a partir das intenções do Contextualizador | **1** (~8 s) |
| Code mode | o LLM, tudo de uma vez, num programa | 2 (~10 s, estimado) |

O sistema usa o plano do servidor e cai em ReAct quando o plano não cobre a
pergunta (`prefetch_skipped`, com o motivo). ADRs: 269 (pré-resolução), 325 e
327 (fetch antecipado), 302/326 (cálculos e escolha), 338 (explicações
encadeadas), 339 (listas de indicadores partidas).

## Números medidos (sistema actual, 2026-11-22)

As 12 perguntas derivadas (D) do golden set, uma corrida cada, 12/12 a passar
(`evals/run_idas_D.json`):

| Idas ao orquestrador | Casos | Latência |
|---|---|---|
| 1 | D-01, 02, 03, 05, 06, 07, 11, 12 (8 de 12) | 6–10,6 s |
| 2 | D-04 (rácio, código no `run_analysis`), D-08 (índice) | 13–14 s |
| 3 | D-09 (por unidade de PIB: `fetch_denominator` + `run_analysis`) | 14 s |
| 6 | D-10 (6 WGI × 3 países + explicações) | 37 s, 123k tokens |

O D-10 — o caso típico em que o code mode ganharia — passou a 2 idas e ~43k
tokens **no servidor** (ADR 338), sem code mode. Testado em pt, es, fr, de e ru.

## Porque o fallback é ReAct e não code mode (o argumento para §5.11 / §6)

1. **O que cai no fallback é, por construção, o irregular.** Tudo o que tem
   padrão o plano do servidor já faz sem LLM. Sobra: passos que dependem do
   resultado anterior, dados inesperados, perguntas fora do padrão.
2. **Nos dados do Banco Mundial, o inesperado é frequente**: anos em falta,
   séries que acabam em anos diferentes por país, cobertura parcial. O ReAct vê
   cada resultado antes do passo seguinte e adapta-se; um programa é escrito
   antes de ver os dados. Quando o resultado não é o esperado, o programa:
   - trata-o, se o modelo o previu (p. ex. usar o `shared_year`) — sem ida extra;
   - rebenta, e o erro volta ao modelo, que reescreve o programa INTEIRO — uma
     ida, como no ReAct, mas mais cara;
   - **ou não rebenta e dá um resultado errado** (um `.get(ano, 0)` que faz a
     conta com zero) — o caso perigoso; o verificador apanha um número sem
     morada, mas uma conta feita sobre um valor por omissão é difícil de apanhar.
3. **A poupança de tokens é menor do que parece** quando a resposta cita os
   dados: os 18 valores do D-10 têm de voltar ao modelo para ele escrever. Só
   se poupa o que não aparece na resposta (p. ex. 27 países da UE para eleger um).
4. **Decisões interpretativas** — pesquisar documentos depois de ver os números —
   exigem ler resultados intermédios, o que o code mode evita por desenho.
5. **Qualidade do código do gpt-5-mini**: o `run_analysis` já gera código
   (~3 s por geração, falhas ocasionais); em code mode isso passaria a ser todas
   as perguntas do fallback.

**Leitura honesta**: ganharia nas perguntas de muitas chamadas independentes,
empataria ou perderia nas de passos dependentes. É uma estimativa, não uma
medição — não escrever "seria melhor" nem "seria pior".

## Porque não é uma hipótese (decisão do David, 2026-11-22)

- A tese já tem conteúdo suficiente (H1, H2, H3).
- **A H1 e a H2 são medidas no grafo com fallback ReAct.** Introduzir outro
  fallback obrigava a fixar qual condiciona essas medições, e punha em dúvida
  o que já foi medido.

## Desenho para o trabalho futuro (§11)

Se alguém o quiser testar, o desenho que ficou pensado:

- **Uma variável**: o mecanismo de fallback, com o plano do servidor igual nos
  dois braços — braço A ReAct, braço B code mode.
- **Medir só no subconjunto que cai no fallback**, e reportar a percentagem que
  lá cai (é, ela própria, um resultado: quanto cobre um plano determinístico).
- **Conjunto novo de 30–50 perguntas** fora do padrão de propósito: vários
  passos dependentes, muitas chamadas independentes, contas fora da biblioteca
  de operações — escritas ou revistas por quem não constrói o sistema.
- **O critério de "não coberto" fixado antes de medir** (o `prefetch_skipped`).
- **Linhagem por número como condição**: a sandbox chama as ferramentas através
  do servidor, cada chamada com `tool_call_id`; a completude da linhagem é
  métrica, não pressuposto.
- **Clarificação antes do programa** (o `interrupt()` não pára um programa a meio).
- **O prompt do code mode é uma segunda variável**: partilhar tudo menos a secção
  que descreve as ferramentas, e declará-lo como limitação.
- Métricas: idas, latência p50/p95, tokens, exatidão numérica, completude da
  linhagem; McNemar para o sucesso, bootstrap IC95% para as contínuas (§7.3).

## Texto de partida (rever; a tese segue o template em inglês)

> *§5.11 (linha da tabela)* — **Code mode / programmatic tool calling** | The
> deterministic server plan already answers most questions in a single model
> call; what falls back is, by construction, the irregular case, where each step
> depends on data the model has not yet seen — the case a step-by-step ReAct loop
> handles and a program written up front does not.

> *§11* — A natural extension is to compare fallback mechanisms when the server
> plan does not cover a question: the current ReAct loop against a code-mode
> agent that writes one program over a typed tool API. This was not pursued
> because H1 and H2 are measured on the graph with the ReAct fallback; changing
> it would condition those results. A fair comparison would hold the server plan
> fixed, measure only the uncovered subset on a purpose-built set of multi-step
> questions, and treat per-number lineage as a requirement of the code-mode arm.
