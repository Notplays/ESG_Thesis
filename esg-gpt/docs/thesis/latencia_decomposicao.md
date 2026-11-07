# Decomposição da latência: onde o tempo se gasta

Medido 2026-11-05/07 no ambiente de desenvolvimento (VPS Hetzner, 8 GB),
`gpt-5-mini-2025-08-07` via Azure AI Foundry, `CACHE_ENABLED=false` como a §7.2
exige. Instrumentação em `src/agents/orchestrator.py` (tempo dentro de cada
ferramenta, por nome, acumulado no turno) e `evals/runner.py` (tempo total do
grafo por turno). Artefactos por corrida em `evals/run_*.json`.

> **O que esta medição NÃO é.** Não é um load test e não vem do ambiente de
> produção endurecido. Os números absolutos servem para localizar o gargalo e
> para dimensionar o cache, não como SLO. Os SLO da §7.2 vêm do load test da
> Fase 7 com Locust/k6.

## 1. O quadro

Seis casos representativos, uma corrida cada:

| caso | total | ferramentas | modelo | chamadas ao modelo | s/chamada |
|---|---|---|---|---|---|
| L-01 lookup simples | 17.1s | 1.0s | 16.2s | 4 | 4.0s |
| L-03 lookup, ano implícito | 14.5s | 0.5s | 14.0s | 5 | 2.8s |
| D-01 variação percentual | 93.7s | 36.3s | 57.4s | 6 | 9.6s |
| D-09 por unidade de PIB | 67.9s | 42.3s | 25.6s | 7 | 3.7s |
| I-01 interpretativa | 30.6s | 19.0s | 11.6s | 3 | 3.9s |
| M-01 metadados | 32.9s | 5.4s | 27.5s | 6 | 4.6s |
| **mediana** | **31.7s** | **12.2s** | **20.9s** | | |

E dentro da coluna "ferramentas", quase tudo é **outra chamada ao modelo**:

| peça | tempo | natureza |
|---|---|---|
| `run_analysis` | 35.4–35.9s | **geração de código pelo LLM**; o contentor são 0.85s |
| `search_esg_documents` | 18.9s | tradução da consulta (LLM) + reranker local (~1.5s) |
| `resolve_indicators_in_question` | 0.03–6.97s | fuzzy local (rápido) ou recurso semântico por API (lento) |
| `resolve_countries_in_question` | 0.0–0.4s | puramente local (rapidfuzz) |
| `fetch_indicator_data` | 0.012s (quente) | ver §3 — a frio é outra história |
| sandbox Docker | 0.83–0.95s | medido isoladamente, três execuções |

**Conclusão: ~85% do tempo são chamadas ao LLM.** Postgres, Redis e Qdrant não
aparecem na decomposição. O gargalo é o número de idas ao modelo multiplicado
pelos tokens de cada ida — não a infraestrutura.

Tokens por resposta, média dos seis: orquestrador 38 819, contextualizador
3 376, `run_analysis` 2 478, tradução da clarificação 1 469. O orquestrador é
~93% porque cada iteração do ciclo reenvia o histórico inteiro.

## 2. O custo de gerar código, e o que ele não é

O `run_analysis` custa ~36s e o sandbox custa 0.85s. Os outros 35 segundos são
a chamada ao LLM que escreve o código a executar — já medida na ADR 111 com
mediana de 46s, e a razão pela qual essa ADR deu um timeout próprio a este
local de chamada.

A leitura errada a evitar: **não é o contentor Docker que é lento.** Atribuir 36
segundos ao sandbox na decomposição por passo seria culpar a peça errada, e
levaria a optimizar o que já custa menos de um segundo.

## 3. A API do Banco Mundial: 5–38s a frio, 60ms quente, por SÉRIE

O achado menos esperado, e o que corrige uma afirmação anterior minha de que "a
API não é gargalo" — leitura feita sobre dados quentes.

```
AG.LND.FRST.ZS / BRA        5.308s   primeira vez
AG.LND.FRST.ZS / BRA        0.062s   repetida
SL.UEM.TOTL.ZS / KEN       37.944s   primeira vez (com um worldbank_api_retry)
EN.GHG.ALL.MT.CE.AR5 / IDN 11.090s   primeira vez
SL.UEM.TOTL.ZS / KEN        0.066s   repetida
```

O padrão é **por par (indicador, país)**, não por processo: cada série nova paga
o custo inteiro e a repetição é imediata. E o salto **não é do nosso cache** —
`cache_enabled()` devolve `False` nestas corridas, não existe `lru_cache` em
`src/tools/worldbank.py` e cada chamada abre um `httpx.AsyncClient` novo, pelo
que não há memoização nem reutilização de conexão. O que acelera está **a
montante**: na API do Banco Mundial ou numa CDN à frente dela, por URL.

### O que isto diz sobre o cache de dois níveis

O cache (Redis 24h, snapshots Postgres 7d) deixa de ser conveniência e passa a
ser o que separa duas experiências diferentes:

- **primeiro pedido de uma série:** 5–38s de fonte, mais o resto do turno;
- **pedidos seguintes:** ~60ms de fonte.

Numa pergunta de lookup — ~15s de modelo — a diferença entre fonte fria e
quente é a diferença entre **uma resposta de ~40s e uma de ~15s**. Para a
discussão de arquitectura da tese: o cache não optimiza o caminho medido, ele
remove a variância da peça que o sistema não controla. A fonte também falha (um
`worldbank_api_retry` nos cinco pedidos acima), e o cache é o que impede que
essa falha chegue ao leitor.

### Consequência para a própria medição, e o protocolo que corrige

As séries buscadas recentemente estão quentes a montante e as outras não. Logo
a latência de um caso **depende da ordem em que as corridas acontecem**, não só
da condição que se está a medir. Numa comparação entre dois braços, o segundo
herda a fonte aquecida pelo primeiro — e nas primeiras medições da H1b o braço
com sandbox correu antes do braço sem sandbox, pelo que a diferença de custo
reportada está confundida com essa herança.

**Protocolo a partir daqui:** aquecer a fonte deliberadamente antes de cada
braço, com um passe sobre os pares (indicador, país) do conjunto, e só depois
medir. Todos os braços passam a partir igualmente quentes, a diferença entre
eles volta a ser a condição, e o número reportado significa "latência com fonte
quente" — que é também o que um utilizador vê em produção, onde o cache está
ligado. A latência com fonte FRIA reporta-se à parte, uma vez, como o custo do
primeiro pedido.

## 4. Um erro de contabilidade encontrado a verificar isto

O `run_analysis` grava os tokens da geração de código em `state_updates`, e o
`execute_tool` escrevia a chave `token_usage` **depois** do `**updates` — pelo
que a sobrescrevia em silêncio. O custo em tokens de uma pergunta derivada era
reportado **sem a chamada mais cara do turno**.

Corrigido: as duas versões partem do mesmo `state["token_usage"]`, pelo que a
fusão é segura e cada lado só acrescenta a sua chave. A repartição passou a
mostrar `run_analysis 2478`, que antes não existia.

## 5. O que é redutível, e por quanto

Por ordem de ganho medido, não suposto:

1. **Biblioteca de operações com recurso ao `run_analysis`** (36s → ~1s nas
   derivadas). As operações são poucas e conhecidas: diferença, rácio, variação
   percentual, média, CAGR, normalização, extremo. Uma biblioteca parametrizada
   executa-as em Python determinístico, sem contentor e sem LLM; o que ela não
   cobrir cai no código gerado, pelo que não se perde generalidade. Tornou-se
   barato depois da ADR 259: o modelo **já declara** as moradas dos pontos de
   que o cálculo parte, pelo que só falta o nome da operação. Ganho secundário
   e não menor: o servidor passa a saber QUAL operação correu, o que torna a
   verificação estrutural mais forte do que confrontar um output opaco.
2. **Memoizar frase → código** (até 5s). A mesma frase resolve sempre para o
   mesmo indicador, e o vocabulário de frases é pequeno e repete-se entre
   perguntas distintas — correspondência exacta chega, não é preciso cache
   semântico. Zero impacto na superfície de ferramentas.
3. **Aquecer o cache de dados** (5–38s na primeira pergunta de cada série).
   Não é optimização do pipeline: é a diferença entre o primeiro utilizador
   pagar a fonte e não pagar.
4. **Juntar as duas chamadas de resolução** (~4s, uma ida ao modelo). CONSIDERADO
   E ADIADO: 30 casos do dataset afirmam os nomes actuais das duas ferramentas,
   20 deles no conjunto RETIDO, e mexer na superfície de ferramentas na véspera
   das medições faria todas as corridas medir um sistema diferente do que a
   §5.16 descreve. 12% de ganho não paga esse risco.

**Não redutível por configuração:** o ciclo de tool-calling em si. Cada iteração
é uma ida ao modelo e reenvia o histórico; a cache de prompt já absorve 83.7%
dos tokens de entrada, pelo que o que resta é saída e o prefixo não-cacheado. A
redução real vem de precisar de menos iterações, que é o item 1.

## 6. Os 25 segundos do `search` e do `resolve`, decompostos

As duas maiores peças da §1 estavam sem explicação. Medidas isoladamente:

### `search_esg_documents` — 18.9s medidos, ~6.5s em regime

| peça | custo | natureza |
|---|---|---|
| **carregar o modelo do reranker** | **11.3s** | **uma vez por processo** |
| `in_english` — tradução da consulta | 3.8s | chamada ao LLM (ADR 168) |
| reranker, por chamada | 0.8–1.1s | CPU local |
| Qdrant híbrido | 1.5s | o esparso são ~1.1s; denso só, 0.39s |
| embedding da consulta | 0.6s | chamada à API |

**Os 18.9s eram um arranque a frio.** O modelo carrega na primeira utilização do
processo; a partir daí cada pontuação custa 0.8–1.1s. O reranker escala
linearmente com os candidatos: 0.37s com 3, 1.08s com 10, 2.01s com 20 — ~0.1s
por excerto.

    Nota para a Fase 6: o CLAUDE.md define ">500ms -> VPS melhor / quantização /
    top-K 10->5" como gatilho para agir no reranker. Está em 1.08s com os 10
    excertos actuais, logo ACIMA do gatilho. Mas baixar o top-K mexe no
    Recall@10 que a H3 reporta — é uma decisão da H3, não uma optimização.

### `resolve_indicators_in_question` — 6.4s medidos

| peça | custo |
|---|---|
| fuzzy local (rapidfuzz) | 0.02–0.23s |
| `_semantic_fallback`: embedding + Qdrant | 0.15–0.78s |
| `_semantic_fallback` **com tradução** (ADR 228) | até 4.02s |

A tradução da menção dispara quando o top-1 semântico não clareia o chão. Não é
desperdício: o ADR 228 mediu 54% -> 96% de acertos em 47 línguas, e é o preço de
o catálogo ser inglês e as perguntas não serem. E as três frases testadas
falharam todas o fuzzy, pelo que na prática resolver um indicador paga sempre o
patamar semântico.

### O que isto muda na leitura

Dos 25 segundos, **11.3s não são latência de resposta** — são um arranque. Em
regime as duas peças custam ~14s, e **7.6s desses são duas traduções**, ambas
justificadas por medições fortes (ADR 168 e ADR 228). Não são gordura: são o
preço de funcionar fora do inglês com limiares calibrados em inglês.

### A correcção aplicada (ADR 265)

O modelo do reranker passou a carregar em **segundo plano no arranque** da
aplicação, não na primeira pergunta:

```
arranque do lifespan:  1.15s   (nao espera pelo modelo)
modelo pronto apos:   12.3s   (em segundo plano)
primeira pontuacao:    0.08s   (era 11.3s)
```

As duas razões pelas quais o carregamento era tardio ficam de pé: o healthcheck
não espera por um download do HuggingFace, e a condição C0 da ablação da H3 — que
desliga o reranker — não paga nem os 11s nem a memória, porque o pré-carregamento
verifica o interruptor primeiro. Uma falha degrada para o carregamento tardio.

## 7. Nota sobre a quota

A quota medida do deployment é 50 000 TPM (ADRs anteriores). O consumo
*reportado* destas corridas é 48–51k TPM de mediana e 75–79k no p95 — acima da
quota. E ainda assim **182 corridas consecutivas não produziram um único 429**.
A reconciliação: a Azure não cobra à quota os tokens de entrada servidos de
cache, e esta tese já mediu 83.7% de cache. O cálculo a partir dos tokens
reportados é portanto um limite superior, não uma previsão — e o teste que vale
é a própria corrida, onde um 429 sai etiquetado `provider_rate_limit` e fora do
denominador (ADR 244).
