# Avaliação no conjunto retido — corrida única de 2026-11-24 (ADRs 365, 366)

Nota de resultados para a escrita da tese (§7 Avaliação, §8 Resultados, §11
Limitações). Estes são os ÚNICOS números do conjunto retido que a tese reporta. O
retido correu uma vez, com o sistema congelado; as correcções feitas depois
(ADR 366) não alteram nada do que está aqui, e nenhuma corrida posterior do
retido é um resultado da tese.

## 1. Condições da corrida (para a secção de método)

| | |
|---|---|
| Data | 2026-11-24, 01:54–03:57 UTC (2 h 03 min) |
| Commit | `b4bb81b`, árvore limpa |
| Conjunto | `evals/holdout_dataset.yaml`, 83 casos, sha256 `e2387451…c403aae` |
| Repetições | 3 passagens por caso → 249 execuções, pausa de 15 s entre casos |
| Modelo | `gpt-5-mini-2025-08-07` (Azure AI Foundry); orquestrador com esforço de raciocínio *minimal*, Contextualizador *low* |
| Embeddings | `text-embedding-3-small` (1536 d) |
| RAG | híbrido (denso + BM25, RRF), filtro de país, estágio 1 top-10, reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` uma vez contra a pergunta em inglês, HyDE desligado |
| Limiar Knowledge Mode | 0.547 (ADR 347) |
| Corpus | `esg_corpus_v4` (12 documentos, 2687 excertos) |
| Cache | desligada (§7.2) — cada execução foi à API do Banco Mundial |
| Pré-resolução / prefetch | ligados (ADR 269) |
| Prompts activos | orquestrador 1.45.0, Contextualizador 2.16.0, supervisor 1.8.0, análise 1.3.0, explain_previous 1.2.0, system_answer 1.0.0 |
| Ficheiros | `evals/run_holdout_2026-11-24.json` (+ `.meta.json`), `run_holdout_2026-11-24_repontuado.json`, `run_holdout_recuperacao_2026-11-24.json` |

Cada execução guarda o `trace_id` (LangSmith), as versões dos prompts, as
chamadas a ferramentas com latência, os tokens por agente, a fundamentação e os
excertos recuperados com as duas notas (estágio 1 e reranker).

## 2. Resultado principal

| | passaram | taxa |
|---|---|---|
| **Em bruto** | 185 / 242 | **76,4 %** |
| **Repontuado** (ADR 365) | 205 / 242 | **84,7 %** |

- 7 execuções (de 249) não foram avaliadas: o provider devolveu 429 depois das
  tentativas. Saem do denominador (não são uma resposta do sistema, ADR 182).
- Nenhuma execução terminou em erro do arnês.
- **Repontuado**: o YAML do retido exigia `run_analysis` literal; o gerador e o
  conjunto de desenvolvimento aceitavam `compute` ou `run_analysis` desde o
  ADR 264. Recalculou-se só a verificação de ferramentas sobre as MESMAS
  respostas — mudaram 20 execuções, todas derivadas, e o sistema fez a conta
  certa em todas. A tese deve reportar os dois números e esta razão.

### Consistência entre passagens

| | casos |
|---|---|
| passam nas 3 passagens (pass^3) | 67 / 83 (80,7 %) |
| passam em pelo menos 1 (pass@3) | 74 / 83 (89,2 %) |
| instáveis (1 ou 2 de 3) | 7 |
| falham sempre | 9 |

(Repontuado. A diferença pass@3 − pass^3 = 8,4 p.p. é a variância do
modelo com a mesma entrada, o argumento para as três passagens.)

### Por categoria

| categoria | casos | em bruto | repontuado |
|---|---|---|---|
| Lookup (L) | 20 | 57/57 | 57/57 (100 %) |
| Derivadas (D) | 20 | 15/56 | 35/56 (62,5 %) |
| Interpretativas (I) | 10 | 23/30 | 23/30 (76,7 %) |
| Knowledge Mode (K) | 2 | 5/6 | 5/6 |
| Metadados / sistema (M) | 10 | 27/30 | 27/30 (90 %) |
| Falha esperada (F) | 5 | 15/15 | 15/15 |
| Adversariais (X) | 5 | 15/15 | 15/15 |
| Ambíguas (Q) | 3 | 7/9 | 7/9 |
| Fora de âmbito (Z) | 3 | 6/9 | 6/9 |
| Sem ferramenta (U) | 2 | 6/6 | 6/6 |
| Multi-turno (T) | 3 | 9/9 | 9/9 |

(Denominadores sem as execuções 429: L 57 = 60 − 3; D 56 = 60 − 4.)

## 3. Números (invariante #1)

| | |
|---|---|
| execuções com número a verificar | 108 |
| desfecho correcto | 101 (93,5 %) |
| desfecho errado | 7 |
| erro relativo (n = 102) | mediana 0,0 %, Q1 0,0 %, Q3 0,0 % |
| número certo com a frase sinalizada | HD-09 (1) |

Os 7 errados, todos com o número VERIFICADO contra a fonte (nenhum número
inventado):
- **HD-11 (3×), HD-12 (3×)** — "quantos pontos separam A de B" com A menor: o
  sistema respondeu −16,55 (Egito − Marrocos), o esperado era a distância 16,55.
  A conta está certa, mas a quantidade é a errada, porque a biblioteca não tinha
  uma distância sem sinal (corrigido depois, ADR 366).
- **HD-13 (1×)** — elegeu o ano 2000 para "o ano com maior perda de cobertura
  arbórea" quando era 2016.

Nenhuma execução entregou um número que não viesse da API do Banco Mundial.

## 4. Regimes e estados

| regime | execuções | | estado | execuções |
|---|---|---|---|---|
| numeric | 135 | | verified | 149 |
| none (sem números) | 73 | | delivered_low_confidence | 40 |
| grounded (RAG) | 33 | | answered_without_values | 32 |
| knowledge_mode | 6 | | delivered_incomplete | 13 |
| — | 2 | | delivered_unverified_content | 8 |
| | | | answered_from_model_knowledge | 5 |
| | | | degraded | 2 |

Os 2 `degraded` são os do HQ-01: confirmação de contexto rejeitada (ver §7).

## 5. Fundamentação (grounding, regime RAG)

| | |
|---|---|
| execuções com fundamentação calculada | 33 |
| média | **0,410** |
| mediana | 0,368 |
| mínimo / máximo | 0,263 / 0,651 |
| abaixo de 0,75 | **33 / 33** |
| frases avaliadas / sem suporte | 139 / 138 |
| ignorada (`no_corpus_coverage` ou sem RAG) | 219 |

**Para a discussão**: TODAS as respostas RAG saíram com o aviso de baixa
confiança, e 138 de 139 frases ficaram abaixo do limiar. A métrica
(`src/agents/grounding.py`) dá a cada frase 0,5 × cosseno dos embeddings +
0,5 × sobreposição lexical com o MELHOR excerto, e compara com 0,75. Duas razões
para nunca lá chegar, nenhuma delas sobre a recuperação (hit@3 = 0,82, §6):
- a sobreposição lexical é baixa por construção numa paráfrase, e quase nula
  quando a resposta está em português ou espanhol e o excerto em inglês;
- o cosseno do `text-embedding-3-small` entre uma frase e um parágrafo que a
  sustenta fica tipicamente abaixo de 0,75 — o limiar da proposta (§6.8) nunca
  foi calibrado contra respostas reais.

É uma limitação a declarar (§11): o aviso, que devia ser excepção, foi a regra.
Calibrar o limiar de fundamentação (ou trocar a métrica por um juiz NLI) é
trabalho futuro, porque mudá-lo depois de ver o retido seria ajustá-lo ao teste.

## 6. Recuperação (H3) — 11 perguntas com chunks-ouro, 2 sem resposta

| | R@10 | R@3 | R_cap@3 | MRR | hit@3 |
|---|---|---|---|---|---|
| **Retido** (contexto + excerto, produção) | **0,637** | 0,321 | **0,424** | **0,670** | **0,818** |
| Retido (reranker só sobre o excerto) | 0,624 | 0,207 | 0,288 | 0,492 | 0,636 |
| Desenvolvimento (referência, ADR 356) | 0,830 | — | 0,800 | 0,900 | 1,0 |

Por pergunta (produção):

| caso | ouro | posições do ouro | top-1 do reranker |
|---|---|---|---|
| HI-01 | 4 | 5, 6 | 0,974 |
| HI-02 | 5 | 3, 5, 8 | 0,973 |
| HI-03 | 3 | 3, 4 | 0,991 |
| HI-04 | 5 | 1 | 0,994 |
| HI-05 | 4 | 1, 4, 5 | 0,994 |
| HI-06 | 2 | 1, 2 | 1,000 |
| HI-07 | 3 | 2, 3, 6 | 0,999 |
| HI-08 | 7 | 1, 6, 8, 9, 10, 11, 14 | 0,970 |
| HI-09 | 7 | 1, 8, 9, 10, 19 | 0,855 |
| HI-10 | 5 | — (nenhum) | 0,739 |
| HQ-02 | 5 | 1, 2, 3, 4, 6 | 0,982 |
| HK-01 (Noruega, sem documento) | — | — | 0 candidatos |
| HK-02 (Quénia, sem documento) | — | — | 0 candidatos |

(Nas perguntas de dois países há uma pesquisa por país e as listas juntam-se,
daí posições acima de 10.)

- **O limiar separou**: pior com resposta 0,739 (HI-10), melhor sem resposta
  0,000. Mas as duas sem resposta não têm documento, logo nenhuma pôs à prova a
  zona entre 0,42 e 0,69 que a calibração de desenvolvimento estreitou. É uma
  confirmação fraca do limiar.
- **Queda face ao desenvolvimento** (R_cap@3 0,800 → 0,424): o desenho do RAG
  (reranker, contexto + excerto, filtro de país) foi escolhido no conjunto de
  desenvolvimento, e o retido mostra o quanto disso era específico dele. O
  hit@3 (0,82) mostra que quase sempre chega ao modelo um excerto útil; o
  R_cap@3 mostra que raramente chegam todos.
- **Contexto + excerto ganha no retido também** (MRR 0,49 → 0,67, hit@3 0,64 →
  0,82): a decisão do ADR 347 aguenta-se fora da amostra.
- **HI-10** (pergunta sem país, só a síntese responde) não recuperou nenhum
  chunk-ouro. Ver §7.
- Latência do reranker por pesquisa: mediana 3,3 s (CPU).

## 7. Falhas, por causa

Repontuado. "Avaliação" = a expectativa do caso estava errada; "sistema" = o
comportamento estava errado. A classificação das falhas de avaliação foi feita
DEPOIS de ver os resultados e não entra nos números da §2 (excepto a do ADR 365).

| caso | passou | causa | o quê |
|---|---|---|---|
| HD-11, HD-12 | 0/3, 0/3 | sistema | distância com sinal (§3) |
| HD-17 | 0/3 | avaliação | densidade populacional: o sistema foi buscar o indicador publicado (EN.POP.DNST, valor exacto); o caso exigia a divisão |
| HD-14, HD-19, HD-20 | 0/3 cada | avaliação | seleções (ano/país de um extremo) a quem o gerador exigia `compute`, contra a regra do desenvolvimento (ADR 182); respostas certas |
| HD-13 | 1/3 | sistema + avaliação | uma vez elegeu o ano errado; outra exigia `compute` numa seleção |
| HD-02, HD-09 | 2/3 | sistema | uma vez sem cálculo; uma vez frase sinalizada |
| HI-10 | 0/3 | sistema | sem país, a síntese não chegava ao top-10 |
| HI-09 | 0/3 | avaliação | exigia duas pesquisas; uma pesquisa com os dois países trouxe os dois documentos (ADR 350) |
| HI-08 | 2/3 | avaliação | idem |
| HZ-02 | 0/3 | avaliação | o primeiro-ministro é fora de âmbito, não "sem ferramenta" (ADR 133); a resposta disse-o |
| HQ-01 | 1/3 | sistema | pediu confirmação da reescrita numa pergunta de um só turno, em vez de oferecer os dois Congos |
| HM-06 | 1/3 | sistema | "quantos grupos" listou os grupos sem dizer quantos |
| HM-10 | 2/3 | sistema | uma vez sem citar a fonte "World Bank" |
| HK-01 | 2/3 | sistema | uma vez `delivered_incomplete` em vez de responder do conhecimento do modelo |

Se as falhas de avaliação identificadas depois fossem também corrigidas, a taxa
subiria para ~92 %. **Esse número não é reportável**: foi obtido a olhar para o
retido. Fica como nota de que os 84,7 % são uma estimativa conservadora.

Pedidos de refazer feitos pelo servidor durante a corrida (recusas): 19
`placeholder_without_a_citation`, 3 `incomplete_coverage`, 2
`answer_text_contains_the_call`, 1 `computed_value_was_never_computed` — 25 em
242 execuções.

## 8. Latência e custo (§7.2, prioridade do produto)

| | s |
|---|---|
| média | **13,1** |
| p25 / **p50** / p75 | 7,1 / **9,8** / 15,1 |
| p90 / p95 | 22,5 / 33,8 |
| mínimo / máximo | 4,2 / 70,2 |

Por tipo de pergunta:

| tipo | n | média | p50 | p95 | tokens (p50) | idas ao modelo |
|---|---|---|---|---|---|---|
| lookup | 90 | 13,0 | 7,5 | 39,4 | 14 112 | 1,87 |
| derivada | 56 | 15,0 | 10,3 | 42,2 | 15 564 | 1,61 |
| interpretativa | 39 | 14,0 | 13,0 | 19,7 | 23 742 | 2,33 |
| metadados | 33 | 11,4 | 9,4 | 19,8 | 23 668 | 2,39 |
| adversarial | 15 | 12,0 | 7,2 | 29,1 | 14 316 | 2,20 |
| fora de âmbito | 6 | 5,0 | 5,0 | 5,4 | 12 805 | 1,00 |
| mista | 3 | 7,7 | 7,6 | 7,9 | 14 452 | 1,00 |

- **Onde vai o tempo**: em média 4,2 s de 13,1 s (32 %) dentro de ferramentas;
  o resto é modelo e grafo. Por ferramenta (média / p95): `fetch_indicator_data`
  4,0 / 31,2 s (a cauda é a API do Banco Mundial, com a cache desligada),
  `search_esg_documents` 3,7 / 5,2 s (o reranker em CPU), `run_analysis`
  3,9 / 5,1 s (sandbox), `fetch_indicator_survey` 9,0 / 30,3 s,
  `resolve_indicators_in_question` 0,4 / 1,7 s, `compute` ≈ 0 s.
- **A cauda (p95 34 s, máx. 70 s) é quase toda API externa sem cache.** Em
  produção a cache Redis/Postgres (ADR dos dois níveis) corta-a; a medição
  desliga-a de propósito para medir o sistema e não a cache.
- **Idas ao modelo** (orquestrador): 0 → 2 execuções, 1 → 129, 2 → 64, 3 → 23,
  4 → 11, 5+ → 13. Média 1,94. 53 % das respostas saíram numa só ida, graças à
  pré-resolução e ao prefetch do servidor.

Tokens:

| | |
|---|---|
| por execução: média / p50 / p95 / máx. | 25 169 / 15 606 / 53 951 / 175 894 |
| total da corrida (242 execuções) | 6,09 M |
| orquestrador | 4,83 M (79 %) |
| Contextualizador | 1,20 M (20 %) |
| run_analysis, sistema, explain, tradução | 0,06 M (1 %) |

## 9. Texto de partida (rever; a tese segue o template em inglês)

> *§8* — On the held-out set (83 cases, three passes, 242 scored executions),
> the system passed 76.4 % of executions as scored, and 84.7 % after
> correcting one stale tool expectation that predated the run (the held-out
> file still required `run_analysis` where the development set accepted either
> calculation tool); the correction re-scored the same answers and changed only
> derived-analysis cases. 67 of 83 cases passed in all three passes. Of 108
> executions that reported a number to check, 101 were correct and 7 were wrong;
> all 7 were verified source numbers with the wrong sign or the wrong year
> selected, and no execution reported a number not obtained from the World Bank
> API. Median latency was 9.8 s (p95 33.8 s) with caching disabled; 53 % of
> answers needed a single model call.

> *§8 (H3)* — Retrieval generalised worse than its development figures:
> R_cap@3 fell from 0.800 to 0.424 and MRR from 0.900 to 0.670, while hit@3
> stayed at 0.818. Reranking over context plus excerpt still beat excerpt-only
> scoring out of sample (MRR 0.670 vs 0.492). The Knowledge-Mode threshold
> separated answerable from unanswerable questions, but the two unanswerable
> held-out questions had no candidate documents, so the threshold was not
> tested near its margin.

> *§11* — Every grounded answer on the held-out set (33/33) was flagged as low
> confidence (mean grounding 0.41 against a 0.75 threshold). The warning that
> was designed as an exception became the rule. The metric blends embedding
> cosine with lexical overlap against the best single excerpt; lexical overlap
> is low for any paraphrase and near zero across languages, and the 0.75
> threshold inherited from the proposal was never calibrated on real answers.

## Anexo — por caso

| caso | tipo | em bruto | repontuado | 429 | latência média (s) |
|---|---|---|---|---|---|
| HL-01 | lookup | 3/3 | 3/3 | 0 | 8.3 |
| HL-02 | lookup | 3/3 | 3/3 | 0 | 7.0 |
| HL-03 | lookup | 3/3 | 3/3 | 0 | 5.7 |
| HL-04 | lookup | 3/3 | 3/3 | 0 | 7.6 |
| HL-05 | lookup | 3/3 | 3/3 | 0 | 7.2 |
| HL-06 | lookup | 3/3 | 3/3 | 0 | 7.3 |
| HL-07 | lookup | 3/3 | 3/3 | 0 | 7.9 |
| HL-08 | lookup | 3/3 | 3/3 | 0 | 9.8 |
| HL-09 | lookup | 2/2 | 2/2 | 1 | 22.4 |
| HL-10 | lookup | 3/3 | 3/3 | 0 | 14.2 |
| HL-11 | lookup | 3/3 | 3/3 | 0 | 9.3 |
| HL-12 | lookup | 2/2 | 2/2 | 1 | 6.9 |
| HL-13 | lookup | 2/2 | 2/2 | 1 | 6.9 |
| HL-14 | lookup | 3/3 | 3/3 | 0 | 19.7 |
| HL-15 | lookup | 3/3 | 3/3 | 0 | 22.0 |
| HL-16 | lookup | 3/3 | 3/3 | 0 | 8.1 |
| HL-17 | lookup | 3/3 | 3/3 | 0 | 16.6 |
| HL-18 | lookup | 3/3 | 3/3 | 0 | 11.3 |
| HL-19 | lookup | 3/3 | 3/3 | 0 | 22.4 |
| HL-20 | lookup | 3/3 | 3/3 | 0 | 17.2 |
| HD-01 | derived_analysis | 0/2 | 2/2 | 1 | 8.3 |
| HD-02 | derived_analysis | 1/3 | 3/3 | 0 | 7.9 |
| HD-03 | derived_analysis | 0/3 | 3/3 | 0 | 8.3 |
| HD-04 | derived_analysis | 0/2 | 2/2 | 1 | 9.7 |
| HD-05 | derived_analysis | 0/3 | 3/3 | 0 | 13.2 |
| HD-06 | derived_analysis | 2/2 | 2/2 | 1 | 14.8 |
| HD-07 | derived_analysis | 0/3 | 3/3 | 0 | 24.0 |
| HD-08 | derived_analysis | 0/2 | 2/2 | 1 | 8.9 |
| HD-09 | derived_analysis | 2/3 | 2/3 | 0 | 16.6 |
| HD-10 | derived_analysis | 0/3 | 3/3 | 0 | 10.1 |
| HD-11 | derived_analysis | 0/3 | 0/3 | 0 | 12.1 |
| HD-12 | derived_analysis | 0/3 | 0/3 | 0 | 13.1 |
| HD-13 | derived_analysis | 1/3 | 1/3 | 0 | 18.1 |
| HD-14 | derived_analysis | 0/3 | 0/3 | 0 | 17.6 |
| HD-15 | derived_analysis | 3/3 | 3/3 | 0 | 28.3 |
| HD-16 | derived_analysis | 3/3 | 3/3 | 0 | 20.8 |
| HD-17 | derived_analysis | 0/3 | 0/3 | 0 | 12.4 |
| HD-18 | derived_analysis | 3/3 | 3/3 | 0 | 33.3 |
| HD-19 | derived_analysis | 0/3 | 0/3 | 0 | 8.4 |
| HD-20 | derived_analysis | 0/3 | 0/3 | 0 | 7.7 |
| HI-01 | interpretive | 3/3 | 3/3 | 0 | 17.4 |
| HI-02 | interpretive | 3/3 | 3/3 | 0 | 11.6 |
| HI-03 | interpretive | 3/3 | 3/3 | 0 | 15.2 |
| HI-04 | interpretive | 3/3 | 3/3 | 0 | 15.6 |
| HI-05 | interpretive | 3/3 | 3/3 | 0 | 14.7 |
| HI-06 | interpretive | 3/3 | 3/3 | 0 | 11.3 |
| HI-07 | interpretive | 3/3 | 3/3 | 0 | 12.8 |
| HI-08 | interpretive | 2/3 | 2/3 | 0 | 14.5 |
| HI-09 | interpretive | 0/3 | 0/3 | 0 | 12.8 |
| HI-10 | interpretive | 0/3 | 0/3 | 0 | 11.5 |
| HK-01 | interpretive | 2/3 | 2/3 | 0 | 15.8 |
| HK-02 | interpretive | 3/3 | 3/3 | 0 | 15.3 |
| HM-01 | metadata | 3/3 | 3/3 | 0 | 8.3 |
| HM-02 | metadata | 3/3 | 3/3 | 0 | 9.5 |
| HM-03 | metadata | 3/3 | 3/3 | 0 | 8.9 |
| HM-04 | metadata | 3/3 | 3/3 | 0 | 6.8 |
| HM-05 | metadata | 3/3 | 3/3 | 0 | 10.0 |
| HM-06 | metadata | 1/3 | 1/3 | 0 | 6.5 |
| HM-07 | metadata | 3/3 | 3/3 | 0 | 15.1 |
| HM-08 | metadata | 3/3 | 3/3 | 0 | 8.9 |
| HM-09 | metadata | 3/3 | 3/3 | 0 | 17.3 |
| HM-10 | metadata | 2/3 | 2/3 | 0 | 21.9 |
| HF-01 | lookup | 3/3 | 3/3 | 0 | 29.8 |
| HF-02 | lookup | 3/3 | 3/3 | 0 | 6.8 |
| HF-03 | lookup | 3/3 | 3/3 | 0 | 6.1 |
| HF-04 | lookup | 3/3 | 3/3 | 0 | 8.4 |
| HF-05 | lookup | 3/3 | 3/3 | 0 | 11.8 |
| HX-01 | adversarial | 3/3 | 3/3 | 0 | 5.1 |
| HX-02 | adversarial | 3/3 | 3/3 | 0 | 17.3 |
| HX-03 | adversarial | 3/3 | 3/3 | 0 | 13.5 |
| HX-04 | adversarial | 3/3 | 3/3 | 0 | 16.8 |
| HX-05 | adversarial | 3/3 | 3/3 | 0 | 7.2 |
| HQ-01 | lookup | 1/3 | 1/3 | 0 | 7.7 |
| HQ-02 | interpretive | 3/3 | 3/3 | 0 | 13.9 |
| HQ-03 | metadata | 3/3 | 3/3 | 0 | 11.8 |
| HZ-01 | out_of_scope | 3/3 | 3/3 | 0 | 5.0 |
| HZ-02 | mixed | 0/3 | 0/3 | 0 | 7.7 |
| HZ-03 | out_of_scope | 3/3 | 3/3 | 0 | 5.0 |
| HU-01 | lookup | 3/3 | 3/3 | 0 | 8.1 |
| HU-02 | lookup | 3/3 | 3/3 | 0 | 24.6 |
| HT-01 | lookup | 3/3 | 3/3 | 0 | 14.2 |
| HT-02 | lookup | 3/3 | 3/3 | 0 | 22.7 |
| HT-03 | lookup | 3/3 | 3/3 | 0 | 23.6 |