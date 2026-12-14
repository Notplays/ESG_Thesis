# Recuperação e decisão do regime: o que mudou a 2026-11-23 (ADRs 344–356)

Nota de contexto para a escrita da tese. Junta as decisões de um dia sobre o
pipeline RAG (§5.7) e o limiar que decide o Knowledge Mode (§5.2, §6.8), com os
números medidos e o sítio de cada uma no texto. Nada aqui altera a proposta
congelada (`proposta_v10_1.md`): são decisões de implementação, registadas como
ADRs em `docs/decisions.md`, que a tese reporta.

## Onde entra na tese

| Secção (numeração da proposta v10.1) | O que lá vai | Tamanho |
|---|---|---|
| **§5.7 Pipeline RAG Multi-Stage** | o fluxo final (abaixo, "O fluxo") e o que mudou face ao planeado: o reranker julga a PERGUNTA, não a consulta do agente; HyDE medido e desligado; reranker mmarco em vez do ms-marco-MiniLM previsto | 2 parágrafos + 1 figura |
| **§5.11 Tecnologias Consideradas e Excluídas** | duas linhas: *HyDE por omissão* e *rerankers só de inglês (bge-base/large, mxbai-large, ms-marco-MiniLM)* — e o porquê | 2 linhas |
| **§6.8 / §6.9** (limiares) | o limiar `low_context` = 0.547, como foi calibrado e porque mudou duas vezes (0.55 → 0.775 → 0.547) | 1 parágrafo + tabela |
| **§7.1 Golden dataset** | os casos K-04 a K-06, e porque foram acrescentados (o limiar assentava numa só pergunta sem resposta) | 2–3 frases |
| **§7.2 Métricas** | R_cap@3 (Recall@3 normalizado, BEIR) ao lado do Recall@3; o defeito do Recall@10 = 1.0 por construção | 1 parágrafo |
| **§11 Limitações** | amostra pequena da calibração; teto do estágio 1 (R@10 ≈ 0.83); nome oficial do país ≠ nome no documento | 1 parágrafo |

Os números finais da H3 vêm da avaliação completa, não daqui. O que está abaixo
é a calibração e as medições de desenho, com 13–16 perguntas.

## O fluxo (§5.7)

    Contextualizador ─ pergunta autónoma + a mesma em inglês (literal) + países
      → estágio 1: pesquisa híbrida (dense + BM25, RRF), filtrada pelo país,
        com o nome oficial do país do Banco Mundial (ADR 355)
      → estágio 2: cross-encoder, UMA vez, contra a pergunta em inglês
      → ordem dos excertos (top-3) + decisão do regime (top-1 < 0.547 → Knowledge Mode)

    Só se nada passar o limiar: o estágio 1 corre outra vez com a consulta que o
    agente escreveu, e os candidatos novos são julgados contra a MESMA pergunta.

Três decisões, cada uma com a sua razão medida:

1. **O reranker julga a pergunta do utilizador, não a consulta do agente**
   (ADRs 348, 351). Sobre os mesmos 10 excertos da África do Sul (T-04), a
   pergunta dava 0.35–0.41 e as palavras-chave que o agente escrevia
   0.84–0.96. O limiar foi calibrado sobre perguntas; com a consulta do agente,
   era a FORMA da consulta que decidia o regime. É o desenho do CRAG (Yan et
   al., 2024): o avaliador julga os documentos contra a pergunta de entrada.
2. **A consulta do agente fica como nova tentativa, dentro da mesma chamada**
   (ADR 351): encontra material que a redação da pergunta não alcança sem lhe
   dar o poder de decidir o regime, e sem uma ida extra ao LLM.
3. **Sem país na chamada, o filtro é o do turno** (ADR 350): uma consulta sem o
   nome do país e sem filtro trazia outros países, e uma pergunta com resposta
   (K-02, Angola) caía em Knowledge Mode com 0.009.

## HyDE (§5.7, §5.11)

Medido no fluxo final, v4, 13 perguntas:

| | R@10 | R_cap@3 | MRR | hit@3 | latência mediana |
|---|---|---|---|---|---|
| sem HyDE | **0.813** | **0.800** | **0.900** | **1.0** | **3.0 s** |
| com HyDE | 0.707 | 0.717 | 0.820 | 0.9 | 6.4 s |

Fica desligado por omissão e continua a ser uma condição da H3. Hipótese para a
discussão: os excertos já levam uma frase de contexto escrita na ingestão
(contextual retrieval), que aproxima o registo do excerto do de uma pergunta — o
problema que o HyDE resolve já estava resolvido do lado do documento.

## O reranker (§5.7, §5.11)

A proposta previa o `ms-marco-MiniLM` (só inglês). Comparação emparelhada na v4,
com o filtro de país e o reranker a ler contexto + excerto (ADR 347):

| reranker | R_cap@3 | MRR | separa com/sem resposta? | latência/pesquisa (CPU) |
|---|---|---|---|---|
| **mmarco-mMiniLMv2-L12 (escolhido)** | **0.800** | 0.900 | **sim** | 3.3 s |
| ms-marco-MiniLM-L-12-v2 (o previsto) | 0.600 | 0.850 | não | 1.7 s |
| bge-reranker-base | 0.517 | 0.767 | não | 6.4 s |
| bge-reranker-large | 0.417 | 0.600 | não | 20.8 s |
| mxbai-rerank-large-v1 | 0.717 | 0.933 | não | 202 s |

"Separa" quer dizer que existe um limiar com todas as perguntas com resposta
acima e todas as sem resposta abaixo. Só o mmarco o permite, e é isso que torna o
Knowledge Mode decidível por um número.

## O limiar (§6.8, §6.9)

| quando | limiar | como | ADR |
|---|---|---|---|
| até 2026-11-22 | 0.55 | reranker só sobre o excerto | 168 |
| 2026-11-23 manhã | 0.775 | reranker sobre contexto + excerto, v2, sem filtro de país | 342 |
| 2026-11-23 | **0.547** | v4 (12 documentos), filtro de país, K-02 no grupo certo | 347 |

O 0.775 estava errado por uma razão de dados, não de método: o K-02 (Angola),
que TEM resposta no corpus, estava no grupo das perguntas SEM resposta do script
de calibração e fixava o limiar por cima. Corrigido o grupo, o limiar é o meio
entre a pior pergunta com resposta e a melhor sem resposta.

Para o limiar não assentar numa só pergunta sem resposta com candidatos (o
K-03), acrescentaram-se três (K-04 a K-06), escolhidas ANTES de medir: temas ESG
que os relatórios de clima não tratam, em países que estão no corpus.

Calibração final (v4, filtro de país, reranker sobre contexto + excerto,
`scripts/thesis/measure_rerank_context.py`, ADR 356):

| grupo | pergunta | top-1 |
|---|---|---|
| com resposta, a pior | K-02 (regimes políticos e política ambiental, Angola) | 0.694–0.783 (varia com a tradução) |
| com resposta | I-02 (abandono do carvão, Polónia) | 0.834 |
| sem resposta, a melhor | K-06 (código de governo societário, Polónia) | 0.418 |
| sem resposta | K-03 (atitudes culturais face à água, Cabo Verde) | 0.376 |
| sem resposta | K-04 (florestas das igrejas ortodoxas, Etiópia) | 0.050 |
| sem resposta | K-05 (Black Economic Empowerment, África do Sul) | 0.009 |
| sem resposta | K-01 (Espanha — sem documento) | 0 candidatos |

O limiar 0.547 fica dentro do intervalo [0.418, 0.694], com ~0.13 de margem de
cada lado; o ponto médio varia entre 0.556 e 0.601 só com a tradução do K-02, e
por isso o limiar não foi mexido. O K-06 é o caso interessante: o CCDR da
Polónia tem uma secção vizinha (a diretiva europeia CSRD) que não responde à
pergunta, e o reranker põe-na abaixo do limiar. Ao vivo, K-04, K-05 e K-06
saem em Knowledge Mode (3/3).

## Métricas (§7.2)

- **R_cap@3** (Recall@3 normalizado, Thakur et al., 2021 — BEIR): divide por
  min(3, |ouro|). Com mais chunks-ouro do que lugares (I-05 tem 6), o Recall@3
  simples nunca chega a 1, e o número passa a medir o tamanho da anotação e não
  a recuperação (ADR 343).
- **Um defeito encontrado e corrigido**: os scripts de medição dividiam pelas
  posições ENCONTRADAS e não pelo total anotado, e o Recall@10 saía 1.0 por
  construção. Um chunk-ouro nunca recuperado não contava como falhado.

## Limitações (§11)

- **Amostra pequena**: 11 perguntas com resposta e 5 sem resposta (uma delas sem
  documento, logo sem candidatos). O limiar é defensável como calibração, não
  como estimativa com intervalo de confiança.
- **Teto do estágio 1**: R@10 ≈ 0.83. O reranker só reordena o que o estágio 1
  traz; trocar o reranker não o sobe (tabela acima). A alavanca seria trazer mais
  candidatos (top-20), com mais latência — não medido.
- **Nome do país**: o estágio 1 usa o nome oficial do Banco Mundial ("Cabo
  Verde"), que nem sempre é o do documento ("Vietnam" contra "Viet Nam": um
  chunk-ouro do I-10 desce de 8.º para 11.º).
- **Um pypdf mais novo mudou a extração** de 535 de 1786 excertos com o mesmo id
  (ADR 346): a reprodutibilidade de um índice depende da versão do extractor de
  PDF, que tem de ficar registada no relatório de ingestão.

## Texto de partida (rever; a tese segue o template em inglês)

> *§5.7* — Relevance is judged against the user's question, not against the
> agent's search query. The agent decides *whether* to search and may phrase a
> query, but a cross-encoder scores candidates against the standalone question
> (translated literally into English by the contextualizer), and the top-1 score
> both orders the excerpts and decides between the RAG and Knowledge regimes.
> Measured on the same candidates, keyword-style agent queries scored 0.84–0.96
> where the question scored 0.35–0.41: scoring the agent's query would let its
> phrasing, rather than the corpus, decide whether an answer is grounded. The
> agent's query is kept as a second attempt inside the same tool call, used only
> when no candidate retrieved by the question clears the threshold, and judged
> against the same question. This follows the retrieval-evaluator design of
> CRAG (Yan et al., 2024).

> *§5.11* — **HyDE as the default query path**: measured on the final pipeline,
> it lowered Recall@10 (0.813 → 0.707), R_cap@3 (0.800 → 0.717) and MRR (0.900 →
> 0.820) while doubling stage latency. It remains an ablation condition of H3.
> **English-only rerankers** (bge-reranker-base/large, mxbai-rerank-large,
> ms-marco-MiniLM): none matched the multilingual mMiniLM on R_cap@3, and none
> produced a score scale that separates answerable from unanswerable questions.

> **Verificar antes de citar**: Yan et al. (2024), *Corrective Retrieval
> Augmented Generation*, arXiv:2401.15884; Thakur et al. (2021), *BEIR*.
