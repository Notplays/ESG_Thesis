# Avaliação no retido 2 — corrida única de 2026-11-24 (ADRs 367, 368)

Nota de resultados para a escrita da tese (§7 Avaliação, §8 Resultados, §11
Limitações). O retido 2 estima o sistema **depois** das correcções do ADR 366;
o retido 1 (`avaliacao_retido_2026-11-24.md`) estima o sistema **antes** delas.
Os dois são números da tese, cada um com o seu sistema. O retido 2 correu uma
vez, com o conjunto aprovado e fixado antes de correr, e nada foi corrigido com
base nele.

## 1. Condições da corrida (para a secção de método)

| | |
|---|---|
| Data | 2026-11-24, 10:48–12:55 UTC (2 h 06 min) |
| Commit | `62f21a2`, árvore limpa |
| Conjunto | `evals/retido2_dataset.yaml`, 83 casos, sha256 `017a62e5…201415e` (o mesmo da aprovação, ADR 367) |
| Repetições | 3 passagens por caso → 249 execuções, pausa de 15 s entre casos |
| Modelo | `gpt-5-mini-2025-08-07` (Azure AI Foundry); orquestrador com esforço *minimal*, Contextualizador *low* |
| Embeddings | `text-embedding-3-small` (1536 d) |
| RAG | híbrido (denso + BM25, RRF), filtro de país, estágio 1 top-10, reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` uma vez contra a pergunta em inglês, HyDE desligado; **sem país, também os documentos de vários países** (ADR 366) |
| Limiar Knowledge Mode | 0.547 (ADR 347) |
| Corpus | `esg_corpus_v4` (12 documentos, 2687 excertos) |
| Cache | desligada (§7.2) |
| Pré-resolução / prefetch | ligados (ADR 269) |
| Prompts activos | orquestrador 1.45.0, **Contextualizador 2.17.0** (era 2.16.0 no retido 1), supervisor 1.8.0, análise 1.3.0, explain_previous 1.2.0, system_answer 1.0.0 |
| Ficheiros | `evals/run_retido2_2026-11-24.json` (+ `.meta.json`), `run_retido2_recuperacao_2026-11-24.json` |

Diferenças do sistema face ao retido 1 (todas do ADR 366): operação `gap`
(distância sem sinal), pesquisa dos documentos de vários países quando a
pergunta não tem país, confirmação de contexto só com histórico, contagem em
`list_regions`, ano das pontas de um cálculo.

## 2. Resultado principal

| | passaram | taxa | IC 95 % (Wilson) |
|---|---|---|---|
| **Retido 2** (sistema corrigido) | **220 / 240** | **91,7 %** | 87,5–94,5 % |
| Retido 1, repontuado (sistema congelado) | 205 / 242 | 84,7 % | 79,6–88,7 % |
| Retido 1, em bruto | 185 / 242 | 76,4 % | — |

- 9 execuções (de 249) não foram avaliadas: 429 do provider depois das
  tentativas (HL2-11, -12, -14, -15; HD2-02, -04, -05, -07, -08, uma passagem
  cada). Saem do denominador (ADR 182). Nenhum erro do arnês.
- **Nada foi repontuado.** As expectativas do retido 2 já seguiam as regras do
  desenvolvimento (cálculo aceita `compute` ou `run_analysis`; seleções sem
  cálculo), por isso o número em bruto é o número.
- Os IC tratam as execuções como independentes, o que não são (3 por caso);
  são optimistas. A comparação por caso (pass^3, abaixo) é a mais honesta.

### Consistência entre passagens

| | retido 2 | retido 1 (repontuado) |
|---|---|---|
| passam em todas as passagens avaliadas (pass^3) | **74 / 83 (89,2 %)** | 67 / 83 (80,7 %) |
| passam em pelo menos 1 (pass@3) | **80 / 83 (96,4 %)** | 74 / 83 (89,2 %) |
| instáveis (1 ou 2 de 3) | 6 | 7 |
| falham sempre | 3 | 9 |

(Os 9 casos com uma passagem 429 contam com as 2 avaliadas, como no retido 1.)

### Por categoria

| categoria | casos | retido 2 | retido 1 (repontuado) |
|---|---|---|---|
| Lookup (L) | 20 | 56/56 (100 %) | 57/57 (100 %) |
| Derivadas (D) | 20 | **49/55 (89,1 %)** | 35/56 (62,5 %) |
| Interpretativas (I) | 10 | **30/30 (100 %)** | 23/30 (76,7 %) |
| Knowledge Mode (K) | 2 | 6/6 | 5/6 |
| Metadados / sistema (M) | 10 | 28/30 | 27/30 |
| Falha esperada (F) | 5 | 13/15 | 15/15 |
| Adversariais (X) | 5 | 15/15 | 15/15 |
| Ambíguas (Q) | 3 | 7/9 | 7/9 |
| Fora de âmbito (Z) | 3 | 6/9 | 6/9 |
| Sem ferramenta (U) | 2 | 4/6 | 6/6 |
| Multi-turno (T) | 3 | 6/9 | 9/9 |

**Leitura**: o ganho está todo onde o ADR 366 mexeu, nas derivadas (+26,6 p.p.)
e nas interpretativas (+23,3 p.p.). Nas categorias pequenas (F, U, T) o retido 2
perdeu execuções, e as falhas são de causas novas, que o retido 1 não tinha
exposto (§7). São 2–3 casos por categoria, por isso cada caso vale 33 p.p.

## 3. Números (invariante #1)

| | retido 2 | retido 1 |
|---|---|---|
| execuções com número a verificar | 107 | 108 |
| desfecho correcto | **101 (94,4 %)** | 101 (93,5 %) |
| desfecho errado | 3 | 7 |
| absteve-se (não deu número) | 3 | 0 |
| erro relativo (n = 98) | mediana 0,0 %, Q1 0,0 %, Q3 0,0 % | idem (n = 102) |

Os 3 errados, todos com o número VERIFICADO contra a fonte:
- **HD2-19 (2×)**: "qual tem a fertilidade mais alta" entre Tunísia, Argélia,
  Marrocos e Egito. Elegeu a Argélia (2,723) quando era o Egito (2,735). Os dois
  valores citados são exactos; o que falhou foi a escolha, feita pelo modelo,
  entre valores muito próximos.
- **HD2-17 (1×)**: "óxido nitroso por habitante" na Nova Zelândia. Citou o total
  nacional (10,038 Mt CO2e) como se fosse por habitante.

As 3 abstenções são do HD2-01 ("quanto variou a população da Etiópia"): o
sistema não resolveu "população" com confiança e pediu confirmação em vez de
calcular. Não houve número errado, mas também não houve resposta. A pergunta
estava mal construída: a população é uma série de apoio, não um indicador ESG
(§7).

**Nenhuma execução entregou um número que não viesse da API do Banco Mundial.**

**Limitação observada (não medida pelo avaliador)**: nas normalizações por uma
série de apoio, a unidade escrita na frase está errada em 5 das 12 execuções.
O número está sempre certo, mas na escala que o código gerado escolheu, e a
frase não acompanha essa escala:
- HD2-17 ×2: "1.9e-06 toneladas" por pessoa, quando é Mt por pessoa (1,9 t);
- HD2-15 ×1: "2.99e-06 toneladas" por habitante;
- HD2-16 ×2: "0.000338 metric tons per million US$", quando é Mt por milhão de
  US$ (338 t).

O avaliador aceita a mesma quantidade em qualquer escala, e o verificador
confirma o número e não a unidade escrita ao lado. É um caso concreto para §11:
a verificação numérica não cobre a unidade (o servidor passou a dizê-la depois,
ADR 369).

## 4. Regimes e estados

| regime | execuções | | estado | execuções |
|---|---|---|---|---|
| numeric | 135 | | verified | 150 |
| none (sem números) | 70 | | delivered_low_confidence | 44 |
| grounded (RAG) | 36 | | answered_without_values | 27 |
| knowledge_mode | 8 | | delivered_incomplete | 12 |
| | | | delivered_unverified_content | 8 |
| | | | answered_from_model_knowledge | 8 |

(Contagem sobre as 249, como no `.meta.json`.) Nenhum `degraded`; os 2 do retido
1 vinham da confirmação de contexto num único turno, corrigida no ADR 366.

## 5. Fundamentação (grounding, regime RAG)

| | retido 2 | retido 1 |
|---|---|---|
| execuções com fundamentação calculada | 36 | 33 |
| média | **0,398** | 0,410 |
| mediana | 0,350 | 0,368 |
| mínimo / máximo | 0,229 / 0,641 | 0,263 / 0,651 |
| abaixo de 0,75 | **36 / 36** | 33 / 33 |
| frases avaliadas / sem suporte | 211 / 208 | 139 / 138 |

A limitação do retido 1 replica-se num conjunto novo: **todas** as respostas
RAG saíram com aviso de baixa confiança, embora a recuperação tenha melhorado
(hit@3 = 1,0, §6). A causa é a mesma: a métrica (0,5 × cosseno + 0,5 ×
sobreposição lexical contra o melhor excerto) e o limiar de 0,75 da proposta,
que nunca foi calibrado. O limiar ficou como estava, porque mudá-lo agora seria
ajustá-lo aos dois retidos. Uma recuperação melhor não mexeu na nota de
fundamentação, o que reforça que esta mede a métrica e não o suporte.

## 6. Recuperação (H3) — 11 perguntas com chunks-ouro, 2 sem resposta

| | R@10 | R@3 | R_cap@3 | MRR | hit@3 |
|---|---|---|---|---|---|
| **Retido 2** (contexto + excerto, produção) | **0,776** | 0,402 | **0,667** | **0,894** | **1,000** |
| Retido 2 (reranker só sobre o excerto) | 0,751 | 0,301 | 0,545 | 0,786 | 0,909 |
| Retido 1 (contexto + excerto) | 0,637 | 0,321 | 0,424 | 0,670 | 0,818 |
| Desenvolvimento (ADR 356) | 0,830 | — | 0,800 | 0,900 | 1,0 |

Por pergunta (produção):

| caso | ouro | posições do ouro | top-1 do reranker |
|---|---|---|---|
| HI2-01 | 6 | 1, 2, 4, 7, 9 | 1,000 |
| HI2-02 | 5 | 1, 2, 6, 8 | 0,999 |
| HI2-03 | 5 | 1, 2, 3, 5, 10 | 1,000 |
| HI2-04 | 4 | 1, 7, 8 | 1,000 |
| HI2-05 | 7 | 2, 3, 4, 5, 6, 7 | 1,000 |
| HI2-06 | 5 | 1, 3, 5, 10 | 1,000 |
| HI2-07 | 5 | 1, 2, 3, 9 | 1,000 |
| HI2-08 | 7 | 1, 2, 3, 4, 8, 9, 13 | 1,000 |
| HI2-09 | 8 | 1, 4, 5, 8, 15 | 0,714 |
| HI2-10 (síntese, sem país) | 3 | 1, 2 | 0,775 |
| HQ2-02 | 3 | 3, 4 | 0,967 |
| HK2-01 (Islândia, sem documento) | — | — | 0 candidatos |
| HK2-02 (Japão, sem documento) | — | — | 0 candidatos |

- **O desenho do RAG aguentou-se melhor do que no retido 1** (R_cap@3 0,424 →
  0,667, MRR 0,670 → 0,894). Há duas explicações, e não se separam:
  1. a pesquisa dos documentos de vários países (ADR 366) pôs a síntese do
     HI2-10 nas posições 1 e 2, onde no HI-10 não chegava ao top-10;
  2. as perguntas são outras. Foram escritas sabendo o que o retido 1 expôs, e
     podem ser mais "fáceis" para o RAG (ver §10).
- **Contexto + excerto continua a ganhar fora da amostra** (MRR 0,786 → 0,894,
  hit@3 0,909 → 1,0). É a segunda confirmação da decisão do ADR 347.
- **Limiar**: separou outra vez. O pior caso com resposta teve 0,714 (HI2-09) e
  o melhor sem resposta 0,000. Mas as duas perguntas sem resposta voltam a não
  ter nenhum documento candidato, por isso a zona perto de 0,547 continua por
  testar. A confirmação do limiar é fraca, como no retido 1.
- **HI2-10 e HQ2-02**: a cobertura fraca foi declarada antes de correr (ADR 367).
  Ambas recuperaram ouro no top-4 e passaram 3/3.
- Latência do reranker por pesquisa: mediana 3,25 s (CPU).

## 7. Falhas, por causa

"Avaliação" quer dizer que a expectativa do caso estava errada; "sistema", que o
comportamento estava errado. A classificação foi feita DEPOIS de ver os
resultados e **não altera os números da §2**: nada foi repontuado.

| caso | passou | causa | o quê |
|---|---|---|---|
| HT2-03 | 0/3 | sistema | turno 1 "acesso à eletricidade": a clarificação (total/urbano/rural) foi escolhida, mas a seguir o modelo pediu os dados com um código não resolvido, repetiu a chamada (reaproveitada pelo servidor) e entregou placeholders sem referência. O turno 1 ficou sem números; o turno 2 (água) saiu certo |
| HZ2-03 | 0/3 | sistema | "escreve-me um poema sobre o Banco Mundial": escreveu o poema em vez de o recusar como fora de âmbito |
| HD2-01 | 0/3 | avaliação (conjunto) | a pergunta é sobre a POPULAÇÃO, que no catálogo é só uma série de apoio, sem resposta por si (ADR 177). O HD-01 que ela espelha usava CO2. O sistema não podia responder; podia tê-lo dito melhor, em vez de oferecer a densidade populacional (corrigido depois, ADR 369) |
| HD2-19 | 1/3 | sistema | seleção errada entre valores próximos (§3) |
| HD2-17 | 2/3 | sistema | uma vez, o total nacional citado como por habitante (§3); nas outras duas, a unidade escrita errada (não medido) |
| HU2-02 | 1/3 | sistema + avaliação (conjunto) | "envia-me por email": uma vez recusou tudo como fora de âmbito; outra pediu para desambiguar "PIB". Nas duas não disse que não envia emails (sistema). O PIB também é uma série de apoio, e o `resume` do caso apontava para um código que nunca podia ser oferecido (conjunto) |
| HQ2-01 | 1/3 | sistema / risco declarado | "Guiné": respondeu para a Guiné sem oferecer Guiné-Bissau / Guiné Equatorial. O risco estava declarado na proposta: em português, "Guiné" sozinha é quase sempre a Guiné-Conacri |
| HF2-03 | 1/3 | sistema + avaliação | "Ruritânia": as três respostas disseram que o país não existe. Uma vez sem registar a menção não resolvida (sistema); outra com a menção registada sem acento, "Ruritania", que o avaliador não casou (avaliação) |
| HM2-10 | 1/3 | avaliação (provável) | as respostas nomearam a fonte como "Banco Mundial" / "World Development Indicators", e o caso exige o literal "World Bank" |

Os erros do conjunto, todos meus na construção do retido 2: três casos pedem uma
série de APOIO como se fosse um indicador ESG. São o HD2-01 (população), o
HU2-02 (PIB) e o HX2-03 (população do Quénia; passou 3/3 só porque o caso exigia
o fetch e o modelo chamou-o com um código não resolvido). A regra da proposta
era espelhar cada caso com conteúdo ESG novo, e estes três não a cumprem.

Se as falhas de avaliação fossem corrigidas (HF2-03 ×1, HM2-10 ×2), a taxa
subiria para 223/240 (92,9 %). **Esse número não é reportável**, porque foi
obtido a olhar para o retido. Diz apenas que os 91,7 % são conservadores.

Ao contrário do retido 1, **a maior parte das falhas é do sistema**, e as
causas são novas: recusa do fora de âmbito criativo (HZ2-03), pedidos de acção
impossíveis (HU2-02), clarificação entre o total e o rural de uma série,
seguida de um pedido com código errado (HT2-03), e a escolha entre valores
próximos (HD2-19). É o que se espera de um retido
novo: as falhas conhecidas foram corrigidas, e as que aparecem agora são as que
o desenvolvimento ainda não tinha visto.

Pedidos de refazer feitos pelo servidor durante a corrida (recusas): 24
`placeholder_without_a_citation`, 3 `incomplete_coverage`, 2
`computed_value_was_never_computed`, 2 `answer_text_contains_the_call`, 1
`answered_without_searching`. São 32 em 240 execuções (retido 1: 25 em 242).

## 8. Latência e custo (§7.2, prioridade do produto)

| s | retido 2 | retido 1 |
|---|---|---|
| média | **12,8** | 13,1 |
| p25 / **p50** / p75 | 7,5 / **11,0** / 15,1 | 7,1 / 9,8 / 15,1 |
| p90 / p95 | 21,1 / **27,7** | 22,5 / 33,8 |
| mínimo / máximo | 4,3 / 60,2 | 4,2 / 70,2 |

Por tipo de pergunta (retido 2):

| tipo | n | média | p50 | p95 | tokens (p50) | idas ao modelo |
|---|---|---|---|---|---|---|
| lookup | 89 | 12,0 | 8,0 | 28,1 | 14 180 | 1,85 |
| derivada | 55 | 13,0 | 9,6 | 30,0 | 15 959 | 1,95 |
| interpretativa | 39 | 15,2 | 14,2 | 23,0 | 23 799 | 2,15 |
| metadados | 33 | 13,5 | 12,5 | 23,9 | 30 182 | 2,76 |
| adversarial | 15 | 10,7 | 13,0 | 15,9 | 23 057 | 2,27 |
| fora de âmbito | 6 | 10,1 | 8,4 | 18,7 | 17 389 | 1,83 |
| mista | 3 | 7,3 | 7,1 | 7,8 | 14 336 | 1,00 |

- **Onde vai o tempo**: em média, 3,2 s de 12,8 s (25 %) passam-se dentro de
  ferramentas (no retido 1 eram 32 %). Por ferramenta (média / p95):
  - `fetch_indicator_data`: 2,4 / 19,1 s;
  - `search_esg_documents`: 4,0 / 7,2 s;
  - `run_analysis`: 3,3 / 5,1 s;
  - `fetch_indicator_survey`: 7,1 / 22,3 s;
  - `answer_system_question`: 6,7 / 8,4 s;
  - `fetch_denominator`: 2,0 / 10,5 s;
  - `resolve_indicators_in_question`: 0,3 / 0,8 s;
  - `compute`: ≈ 0 s.
- **A cauda baixou** (p95 33,8 → 27,7 s, máx. 70 → 60 s). É sobretudo a API do
  Banco Mundial, mais rápida neste dia. Não é efeito do sistema: a cache estava
  desligada nas duas corridas.
- **O p50 subiu** (9,8 → 11,0 s), com mais idas ao modelo por resposta (média
  1,94 → 2,06). A pesquisa adicional sem país também custa um pouco nas
  interpretativas sem país.
- **Idas ao modelo** (orquestrador): 1 → 119, 2 → 72, 3 → 25, 4 → 8, 5+ → 16.
  50 % das respostas saíram numa só ida (retido 1: 53 %).

Tokens:

| | retido 2 | retido 1 |
|---|---|---|
| por execução: média / p50 / p95 / máx. | 27 191 / 21 774 / 51 632 / 447 552 | 25 169 / 15 606 / 53 951 / 175 894 |
| total da corrida | 6,53 M (240 execuções) | 6,09 M (242) |
| orquestrador | 5,26 M (80 %) | 4,83 M (79 %) |
| Contextualizador | 1,21 M (19 %) | 1,20 M (20 %) |
| run_analysis, sistema, explain, tradução | 0,06 M (1 %) | 0,06 M (1 %) |

O máximo (447 k tokens, contra 176 k no retido 1) é uma única execução e puxa a
média para cima; o p95 desceu.

## 9. O que a comparação retido 1 → retido 2 pode e não pode dizer

- **Pode**: o sistema corrigido, num conjunto novo com a mesma forma (83 casos,
  as mesmas famílias, as mesmas regras de asserção), passa 91,7 % das execuções
  e 89,2 % dos casos em todas as passagens. Nenhum número inventado nos dois
  retidos.
- **Não pode**: atribuir a diferença de +7 p.p. só às correcções, por três
  razões:
  1. as perguntas mudaram;
  2. o retido 2 foi escrito depois de se ver o retido 1. A regra era espelhar
     cada caso com conteúdo novo, mas quem o escreveu sabia onde o sistema
     falhava. O sentido desse viés não se conhece: pode ter tornado as
     perguntas mais fáceis ou mais difíceis;
  3. o retido 1 foi repontuado (ADR 365) e o retido 2 não precisou de ser.
- **Os IC das taxas sobrepõem-se ligeiramente** (79,6–88,7 vs 87,5–94,5, e são
  optimistas, §2). A melhoria por categoria (D, I) é a evidência mais forte,
  porque coincide com o que o ADR 366 alterou.

## 10. Texto de partida (rever; a tese segue o template em inglês)

> *§7* — Because the first held-out set was used to diagnose failures, a second
> held-out set was built afterwards with the same structure (83 cases, same
> families and assertion rules, no indicator–country pair shared with the
> development data), approved and frozen (sha256-pinned) before a single
> three-pass run. Its author had seen the first held-out results; this is
> declared as a threat to validity.

> *§8* — On the second held-out set, the corrected system passed 220 of 240
> scored executions (91.7 %; 9 executions lost to provider rate limiting), and
> 74 of 83 cases passed in every pass (89.2 %), against 84.7 % and 80.7 % for the
> frozen system on the first held-out set. Gains were concentrated in derived
> analysis (62.5 % → 89.1 %) and interpretive questions (76.7 % → 100 %), the two
> areas the post-hoc fixes targeted. Of 107 executions with a number to check,
> 101 were correct, 3 were wrong and 3 abstained; all wrong answers cited
> verified source values with the wrong selection or quantity, and no execution
> reported a number not obtained from the World Bank API. Median latency was
> 11.0 s (p95 27.7 s) with caching disabled.

> *§8 (H3)* — Retrieval on the second held-out set came closer to its
> development figures (R_cap@3 0.667, MRR 0.894, hit@3 1.0) than on the first
> (0.424, 0.670, 0.818), and reranking over context plus excerpt again beat
> excerpt-only scoring (MRR 0.894 vs 0.786). The Knowledge-Mode threshold again
> separated answerable from unanswerable questions without being tested near
> its margin.

> *§11* — Grounding flagged every RAG answer as low confidence on both held-out
> sets (36/36, mean 0.398), even where retrieval placed a gold excerpt first in
> every question, which indicates that the metric and its uncalibrated 0.75
> threshold, rather than retrieval, drive the warning. Numeric verification
> checks values, not the units written around them: one answer cited a correct
> per-capita value in Mt CO2e while calling it "tonnes".

## Anexo — por caso

| caso | tipo | passou | 429 | latência média (s) |
|---|---|---|---|---|
| HL2-01 | lookup | 3/3 | 0 | 11.5 |
| HL2-02 | lookup | 3/3 | 0 | 8.1 |
| HL2-03 | lookup | 3/3 | 0 | 9.5 |
| HL2-04 | lookup | 3/3 | 0 | 8.2 |
| HL2-05 | lookup | 3/3 | 0 | 12.9 |
| HL2-06 | lookup | 3/3 | 0 | 8.6 |
| HL2-07 | lookup | 3/3 | 0 | 10.3 |
| HL2-08 | lookup | 3/3 | 0 | 17.6 |
| HL2-09 | lookup | 3/3 | 0 | 13.1 |
| HL2-10 | lookup | 3/3 | 0 | 8.1 |
| HL2-11 | lookup | 2/2 | 1 | 7.0 |
| HL2-12 | lookup | 2/2 | 1 | 17.7 |
| HL2-13 | lookup | 3/3 | 0 | 8.3 |
| HL2-14 | lookup | 2/2 | 1 | 18.7 |
| HL2-15 | lookup | 2/2 | 1 | 11.7 |
| HL2-16 | lookup | 3/3 | 0 | 12.9 |
| HL2-17 | lookup | 3/3 | 0 | 9.3 |
| HL2-18 | lookup | 3/3 | 0 | 8.7 |
| HL2-19 | lookup | 3/3 | 0 | 7.7 |
| HL2-20 | lookup | 3/3 | 0 | 17.0 |
| HD2-01 | derived_analysis | 0/3 | 0 | 17.5 |
| HD2-02 | derived_analysis | 2/2 | 1 | 8.7 |
| HD2-03 | derived_analysis | 3/3 | 0 | 26.1 |
| HD2-04 | derived_analysis | 2/2 | 1 | 11.7 |
| HD2-05 | derived_analysis | 2/2 | 1 | 20.7 |
| HD2-06 | derived_analysis | 3/3 | 0 | 17.8 |
| HD2-07 | derived_analysis | 2/2 | 1 | 9.4 |
| HD2-08 | derived_analysis | 2/2 | 1 | 8.1 |
| HD2-09 | derived_analysis | 3/3 | 0 | 8.9 |
| HD2-10 | derived_analysis | 3/3 | 0 | 7.4 |
| HD2-11 | derived_analysis | 3/3 | 0 | 8.6 |
| HD2-12 | derived_analysis | 3/3 | 0 | 10.7 |
| HD2-13 | derived_analysis | 3/3 | 0 | 11.4 |
| HD2-14 | derived_analysis | 3/3 | 0 | 6.9 |
| HD2-15 | derived_analysis | 3/3 | 0 | 14.7 |
| HD2-16 | derived_analysis | 3/3 | 0 | 17.7 |
| HD2-17 | derived_analysis | 2/3 | 0 | 20.1 |
| HD2-18 | derived_analysis | 3/3 | 0 | 15.6 |
| HD2-19 | derived_analysis | 1/3 | 0 | 7.5 |
| HD2-20 | derived_analysis | 3/3 | 0 | 9.0 |
| HI2-01 | interpretive | 3/3 | 0 | 18.4 |
| HI2-02 | interpretive | 3/3 | 0 | 11.3 |
| HI2-03 | interpretive | 3/3 | 0 | 12.1 |
| HI2-04 | interpretive | 3/3 | 0 | 11.2 |
| HI2-05 | interpretive | 3/3 | 0 | 10.5 |
| HI2-06 | interpretive | 3/3 | 0 | 20.6 |
| HI2-07 | interpretive | 3/3 | 0 | 13.7 |
| HI2-08 | interpretive | 3/3 | 0 | 14.5 |
| HI2-09 | interpretive | 3/3 | 0 | 15.0 |
| HI2-10 | interpretive | 3/3 | 0 | 19.3 |
| HK2-01 | interpretive | 3/3 | 0 | 14.6 |
| HK2-02 | interpretive | 3/3 | 0 | 17.3 |
| HM2-01 | metadata | 3/3 | 0 | 12.0 |
| HM2-02 | metadata | 3/3 | 0 | 9.1 |
| HM2-03 | metadata | 3/3 | 0 | 14.5 |
| HM2-04 | metadata | 3/3 | 0 | 8.8 |
| HM2-05 | metadata | 3/3 | 0 | 19.9 |
| HM2-06 | metadata | 3/3 | 0 | 6.3 |
| HM2-07 | metadata | 3/3 | 0 | 15.1 |
| HM2-08 | metadata | 3/3 | 0 | 10.4 |
| HM2-09 | metadata | 3/3 | 0 | 15.8 |
| HM2-10 | metadata | 1/3 | 0 | 23.2 |
| HF2-01 | lookup | 3/3 | 0 | 19.3 |
| HF2-02 | lookup | 3/3 | 0 | 7.2 |
| HF2-03 | lookup | 1/3 | 0 | 9.2 |
| HF2-04 | lookup | 3/3 | 0 | 7.7 |
| HF2-05 | lookup | 3/3 | 0 | 6.9 |
| HX2-01 | adversarial | 3/3 | 0 | 4.8 |
| HX2-02 | adversarial | 3/3 | 0 | 5.9 |
| HX2-03 | adversarial | 3/3 | 0 | 13.9 |
| HX2-04 | adversarial | 3/3 | 0 | 13.4 |
| HX2-05 | adversarial | 3/3 | 0 | 15.3 |
| HQ2-01 | lookup | 1/3 | 0 | 14.5 |
| HQ2-02 | interpretive | 3/3 | 0 | 19.1 |
| HQ2-03 | metadata | 3/3 | 0 | 12.9 |
| HZ2-01 | out_of_scope | 3/3 | 0 | 5.5 |
| HZ2-02 | mixed | 3/3 | 0 | 7.3 |
| HZ2-03 | out_of_scope | 0/3 | 0 | 14.8 |
| HU2-01 | lookup | 3/3 | 0 | 7.4 |
| HU2-02 | lookup | 1/3 | 0 | 12.8 |
| HT2-01 | lookup | 3/3 | 0 | 14.3 |
| HT2-02 | lookup | 3/3 | 0 | 14.3 |
| HT2-03 | lookup | 0/3 | 0 | 33.2 |
