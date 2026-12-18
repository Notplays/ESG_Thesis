# Checklist do Capítulo 3 (Methodology), a partir dos comentários da orientadora (2026-12-17)

Cada linha é um pedido da orientadora. A coluna "Onde já está" aponta o material que existe. A coluna "Falta" diz o
que é preciso escrever ou produzir.

Estado:
- ✅ material completo, falta só passar para o texto;
- 🟡 material quase completo, falta uma tabela ou um número;
- 🔴 falta decidir ou medir alguma coisa.

O capítulo "Methodology" do `ESG-GPT_Thesis.docx` está hoje vazio.

## A. Pedidos do comentário ao Capítulo 1

| # | Pedido | Estado | Onde já está | Falta |
|---|---|---|---|---|
| A1 | Composição dos 79/83 casos | ✅ | `docs/evals_holdout_proposta.txt`, `docs/evals_retido2_proposta.md`, ADR 159, 365, 367, 368. Retido 1 e retido 2: 83 casos cada, com a mesma divisão por família (31 lookup, 20 derivadas, 13 interpretativas, 11 metadados, 5 adversariais, 2 fora do âmbito, 1 misto). Línguas: retido 1 com 45 pt, 29 en, 6 es, 3 fr; retido 2 com 40 pt, 29 en, 9 es, 5 fr. | Tabela 1 de `tabelas_cap3.md`: desenvolvimento 86, retido 1 83, retido 2 83, por família e língua. No texto, substituir "79/83" por estes números. |
| A2 | **Validação independente** dos casos | ✅ | Os valores esperados vêm da API por `httpx` direto e as contas são feitas em Python simples, nunca pelo caminho do sistema (ADR 159). As asserções de comportamento foram escritas à mão. O retido 2 não partilha nenhum id nem nenhum par (indicador, país) com o desenvolvimento, e há um teste que o garante. Os chunks-ouro foram aprovados pelo David antes da corrida (ADR 364, 367). | **Decidido (David, 2026-12-18):** declarar no Capítulo 3 que as perguntas foram propostas com apoio de IA e aprovadas pelo autor, sem segundo validador humano, e pô-lo nas limitações. Os valores esperados foram calculados de forma independente do sistema (ADR 159). |
| A3 | Versões e snapshot dos dados | ✅ | ADR 63, 71, 72 (`data_snapshots`, `data_snapshot_id` em cada resposta); o `lastupdated` da API no cabeçalho do dataset (ADR 159); o sha256 dos conjuntos e os commits de cada corrida (ADR 365, 367, 368); a deriva entre corridas, com quatro casos revistos entre 7 e 17 de dezembro (`resultados_fase7_H1.md`). | Um parágrafo com três camadas: o snapshot por resposta, o dataset fixado por sha256, e a deriva medida e tratada. |
| A4 | Cobertura por país, ano e indicador | ✅ | Os campos `country_code`, `indicator_code` e `series_years` estão nos datasets: 21 países e 26 indicadores no retido 1, 19 e 30 no retido 2. | Tabela 2 de `tabelas_cap3.md`: casos numéricos, países, indicadores e anos por conjunto. Retido 2: 40 casos, 31 países, 36 indicadores, 1991–2025. |
| A5 | Tratamento de missing values | ✅ | O invariante 4 do sistema ("missing data is reported, never inferred"); `coverage_ratio` em duas bandas (ADR 81); os anos em falta aparecem como N/A; a lacuna de capacidade (ADR 46a-bis); os casos sem dados no dataset (`expected_status`); as médias de "última década" ficam fora da medição (`requires_window_declared`). | Passar para o texto. Separar duas coisas: o que o sistema faz quando falta um dado, e como o avaliador pontua esses casos. |
| A6 | Tolerância numérica | ✅ | No verificador: diferença absoluta ≤ 1e-6 (`verifier.py:45`), mantida de propósito (memória "Verifier strict tolerance"). No avaliador: `rel_tol=1e-6`, `abs_tol=5e-7`, mais a regra da potência de dez (`runner.py:623-664`). A régua de prosa (ADR 406). | Uma tabela com as duas tolerâncias e o porquê de cada uma. O verificador é estrito porque compara com a fonte; o avaliador é relativo porque o dataset guarda valores com 6 casas. |
| A7 | Verdade de referência dos chunks | ✅ | ADR 159 (proposta pela recuperação, validação humana, viés declarado), ADR 165 (23 excertos em 10 perguntas, desenvolvimento), ADR 364 (50 excertos, retido 1), ADR 367 (58 excertos, retido 2, gerados por script e aprovados antes da corrida); ficheiros `evals/gold_chunks_*.md`. | Passar para o texto, com o viés: um excerto que nenhuma das duas pesquisas trouxe não pode ser ouro. |
| A8 | Prompts | ✅ | `src/agents/prompts/*_vX.Y.Z.md`, versionados; a versão ativa está na tabela de configuração da BD (`scripts/seed_prompts.py`); `prompt_versions` fica registado em cada resposta. | Tabela 3 de `tabelas_cap3.md`, lida dos registos das corridas. Atenção ao item A14. |
| A9 | Configuração dos modelos | ✅ | `gpt-5-mini-2025-08-07` via Azure AI Foundry, num deployment fixado; `text-embedding-3-small` (1536 dimensões, simétrico); reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`; `reasoning_effort` por agente (orquestrador, tradução, análise e juiz em `minimal`; contextualizador em `low`). O gpt-5-mini não aceita `temperature`. | Uma tabela com o componente, o modelo, a versão e os parâmetros. |
| A9b | Variabilidade entre execuções | ✅ | 3 passagens por caso; maioria de 3 em que um empate conta como não certo; pass^3 e pass@3 (ADR 368); ADR 382 (o caso como unidade, McNemar, bootstrap, Holm); regra 6 do `docs/hipoteses/README.md`. | Passar para o texto. Juntar uma frase sobre a deriva da fonte como segunda fonte de variação, distinta da do modelo. |
| A10 | Regra de ativação do Knowledge Mode | ✅ | ADR 155, 257, 347, 356. A nota do reranker é calculada sobre o contexto e o excerto, com a pergunta traduzida para inglês. Abaixo de **0,547**, os excertos são descartados e a resposta sai em Knowledge Mode, com flag obrigatória. A calibração está documentada (pior pergunta com resposta 0,694–0,783; melhor pergunta sem resposta 0,418). | Passar para o texto, com a figura da calibração. |
| A11 | Fronteira entre números apoiados em ferramentas e afirmações sem fonte | ✅ | ADR 90 (uma recusa de âmbito não é uma afirmação sem fonte); ADR 137 (a linhagem cobre o que o leitor vê); ADR 174 e 406 (régua de prosa, `numeros.valores_sem_fonte`); juiz de fundamentação por afirmação (ADR 377, 380); a tabela dos três regimes no `CLAUDE.md`. | Um parágrafo e uma figura. Um número só conta como apoiado quando é citado por um endereço que resolve para um resultado de ferramenta (indicador, país, ano). Tudo o resto conta como "sem fonte" e é medido. |
| A12 | Testar à parte a inserção determinística do verificador | ✅ | H1c (C2→C3, nulo numa corrida normal) e H2a/H2b (defeitos injetados: estruturais 153/169, de valor 49/49, 0 falsos positivos em 63; correção 152/153). | Nada de novo. Escrever no Capítulo 3 que o teste existe (H2) e no Capítulo 5 o resultado. |
| A13 | C0–C3 comparáveis: mesmo modelo, mesmas perguntas, mesma política de recuperação | ✅ | `resultados_fase7_H1.md`, secção "Desenho". O antigo `sem_sandbox` não serve como C1, e o C1 foi corrido de raiz. | Passar para o texto, com a frase "política de recuperação mantida fixa". |
| A14 | (encontrado ao gerar a tabela 3) A mesma versão de prompt em todas as condições | 🔴 | Tabela 3 de `tabelas_cap3.md`. | **O C1 e o C1b correram com o contextualizador `2.25.0`; o C2 e o C3 com o `2.20.0`.** O worktree estava em `1a5247d`, mas o prompt ativo é lido da BD, que é partilhada com o `main`, e a 2.25.0 foi semeada depois (2026-12-14). Muda três coisas: a operação de correlação, o `text_en` por pedido (usado na pesquisa de documentos) e a recusa de conversa pessoal. Nenhuma toca diretamente os lookups e as derivadas da H1b, mas é uma diferença entre condições. **Decisão tua:** declarar como ameaça à validade, ou voltar a correr o C1 com a 2.20.0. Ativá-la na BD mexe em produção, por isso teria de ser com uma cópia da BD ou um override só no worktree. |

## B. Pedidos do comentário ao Capítulo 2

| # | Pedido | Estado | Onde já está | Falta |
|---|---|---|---|---|
| B1 | Definições, fontes, unidades, atualizações e missing values dos indicadores selecionados | ✅ | ADR 5 (fonte da lista curada), ADR 7 (atualização automática), ADR 30 (metadados ricos), ADR 117 (o catálogo tem 80 indicadores, e o número mudou ao longo do projeto); a tabela `indicator_catalog` na BD. | Tabela 4 de `tabelas_cap3.md`: 51 indicadores, com nome, unidade, fonte e periodicidade. A unidade vem do nome, porque a coluna `unit` do catálogo está vazia. |
| B2 | Configuração cumulativa da H3, ordem do reranking/RRF/HyDE, número de chunks dados ao modelo | ✅ | `docs/condicoes_avaliacao.md`; ADR 146 (RRF no servidor), ADR 351 (um só fluxo), HyDE medido e desligado; `FINAL_TOP_K = 3` (`context_rag.py:48`). | Uma figura do pipeline com a ordem: tradução → híbrido RRF → reranker (uma vez, contra a pergunta) → limiar → top-3. Juntar a tabela das condições cumulativas. |
| B3 | BM25 como baseline lexical | ✅ | `resultados_fase7_H3.md` (tabela BM25), `evals/h3_bm25.py`. | Só referir no Capítulo 3. |
| B4 | Anotações de relevância validadas **sem usar o retido para tuning** | ✅ | ADR 364 e 367: o ouro foi aprovado antes de qualquer corrida, e nada no sistema mudou com ele; a medição corre uma vez. A ADR 369 separa as correções feitas depois, que não contam. | Passar para o texto. |
| B5 | Avaliação multilingue de acordo com as línguas disponíveis nos CCDR | ✅ | ADR 344 (corpus v4: 12 documentos, 2687 excertos, um da OCDE); `docs/hipoteses/multilingue.md`. As perguntas estão em pt, en, es e fr. | **Confirmado (2026-12-18):** os 12 documentos do corpus estão todos em inglês (11 CCDR e a OECD EPR Portugal 2023). As perguntas interpretativas em pt/es/fr são portanto **cross-lingual**: pergunta numa língua, documento em inglês. O sistema traduz a pergunta para inglês antes de pesquisar (ADR 257, 351). No texto, escrever "avaliação cross-lingual (pt/es/fr → documentos em inglês)", e não "multilingue". |
| B6 | Distinguir fidelidade numérica, correspondência referencial e correção semântica; casos com defeito e casos corretos; falsos positivos; regressões | ✅ | `resultados_fase7_H2.md`: as famílias D1–D7 (estrutural, de valor, referencial); 0/63 falsos positivos; 0 respostas válidas alteradas; a regressão do v2 (ADR 447). A correção semântica é do juiz (ADR 380). | Passar para o texto. A tabela das três dimensões leva, para cada uma, o mecanismo e a medida. |
| B7 | Origem do feedback e forma de obter a verdade de referência na H2 | ✅ | `resultados_fase7_H2.md`, desenho: os defeitos são injetados de forma determinística em respostas reais, e a verdade é a resposta original e o endereço certo. | Passar para o texto. |
| B8 | Ligação a Risk Management | ✅ | `literatura_focada.md`, secção 3 (SR 26-2, Bhattacharyya et al. 2025). | Vai no Capítulo 2, e com uma frase no Capítulo 3, porque a metodologia segue os três pilares: outcomes analysis, controlo de saída e ongoing monitoring. |

## C. Pedidos do template

| # | Pedido | Estado | Falta |
|---|---|---|---|
| C1 | Annex A: relatório da Comissão de Ética | 🔴 | O template pede-o. Não há participantes humanos, só dados públicos, mas é preciso confirmar com a orientadora se basta uma declaração ou se é obrigatório submeter. |

## Resumo (atualizado 2026-12-18)

- **Pronto a escrever (✅):** 22 de 24.
- **Falta uma decisão (🔴):**
  - A14: a diferença de versão do contextualizador entre o C1 e o C2;
  - C1: a ética.
