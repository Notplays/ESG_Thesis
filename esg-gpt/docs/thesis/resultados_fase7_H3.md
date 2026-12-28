# Resultados da Fase 7 — H3 (ablação da recuperação)

> **Validação.** Os resultados principais da tese passam a ser os do conjunto de teste: `resultados_teste.md` (ADR 465).

Sistema congelado em `eb707c9` (ADR 390), gpt-5-mini. Subconjunto pré-registado
`interpretativas_H3_H2a`: 14 casos do retido 1 + 14 do retido 2. Quatro condições, cada
uma a mudar uma variável em relação à anterior:

| Condição | Estágio 1 | Reranker | HyDE |
|---|---|---|---|
| C0 | denso | não | não |
| C1 | denso | sim | não |
| C2 (completo, 2.ª base) | híbrido (RRF) | sim | não |
| C3 | híbrido | sim | sim |

As métricas de recuperação vêm do `scripts/thesis/measure_h3.py`, que regista as posições do ouro no top-10
de cada condição (ADR 383). As métricas de resposta vêm de uma corrida do `run_full` por caso e por
condição. Dos 28 casos, 22 têm ouro. Os outros 6 estão fora por desenho: 4 são perguntas sem cobertura
no corpus (HK), que deram knowledge mode nas quatro condições, como devem; 2 são mistas
numéricas (HZ), sem excertos de ouro.

## Resultado pré-registado

Métrica principal: Recall@3 normalizado (n = 22). IC95% por bootstrap dos casos.

| Degrau | Variável | R@3 norm. | Δ [IC95%] |
|---|---|---|---|
| C0 → C1 | reranker | 0,500 → 0,515 | +0,015 [−0,091; +0,136] |
| C1 → C2 | híbrido | 0,515 → 0,530 | +0,015 [−0,030; +0,061] |
| C2 → C3 | HyDE | 0,530 → 0,515 | −0,015 [−0,121; +0,106] |

**Nenhum degrau tem efeito detetável na métrica principal.** Sem os casos tocados (n = 18)
o resultado é o mesmo, e todos os intervalos contêm 0.

## Métricas secundárias

| Degrau | R@10 | MRR | Hit@3 | Fidelidade | Juiz interveio | Latência p50 |
|---|---|---|---|---|---|---|
| C0 → C1 | +0,033 [−0,006; +0,085] | +0,034 | 0,77 → 0,86 (p = 0,63) | **−0,059 [−0,113; −0,003]** | 0,64 → 0,73 | +1,3 s |
| C1 → C2 | **−0,071 [−0,136; −0,010]** | +0,037 | 0,86 → 0,86 | +0,022 | 0,73 → 0,73 | −3,5 s [−6,1; +0,2] |
| C2 → C3 | −0,050 | −0,095 [−0,239; +0,021] | 0,86 → 0,86 | −0,018 | 0,73 → 0,64 | **+4,7 s [+1,4; +7,3]** |

## Métricas descritivas: Precision@K e NDCG@K

Calculadas depois, sobre os mesmos registos de `evals/runs/fase7/condicoes/recuperacao/`
(sem nova corrida; ADR 433). Não entram na correção de Holm nem decidem a H3.
Relevância binária: só os chunks-ouro anotados contam.

| Condição | P@3 | P@10 | NDCG@3 | NDCG@10 |
|---|---|---|---|---|
| C0 denso | 0,485 | 0,332 | 0,518 | 0,618 |
| C1 + reranker | 0,500 | 0,345 | 0,543 | 0,646 |
| C2 + híbrido | 0,515 | 0,318 | 0,564 | 0,618 |
| C3 + HyDE | 0,500 | 0,291 | 0,521 | 0,556 |

| Degrau | NDCG@3 | NDCG@10 | P@10 |
|---|---|---|---|
| C0 → C1 | +0,025 [−0,111; +0,169] | +0,028 [−0,049; +0,111] | +0,014 [−0,005; +0,036] |
| C1 → C2 | +0,021 [−0,021; +0,075] | −0,028 [−0,072; +0,022] | −0,027 [−0,055; +0,000] |
| C2 → C3 | −0,043 [−0,144; +0,062] | −0,062 [−0,158; +0,030] | −0,027 [−0,077; +0,018] |

Nenhum intervalo exclui 0. A P@3 dá os mesmos Δ que o R@3 normalizado, porque quase todas as
perguntas têm 3 ou mais chunks-ouro e aí as duas dividem por 3. A precisão está subestimada: o
ouro é um subconjunto do que é relevante, e um chunk útil não anotado conta como erro.

### Context Precision (juiz LLM)

A P@K acima só conta o ouro anotado. Aqui um juiz LLM (gpt-5-mini, `evals/metricas_juiz.py`,
ADR 434) decide se cada excerto que CHEGOU AO MODELO ajuda a responder à pergunta, e a métrica
é a Context Precision da RAGAS (média de P@k nas posições relevantes). O juiz vê só a pergunta:
cada excerto único de uma pergunta é julgado uma vez e o rótulo serve às quatro condições.
Corridas do `eb707c9`, 22 interpretativas.

| Condição | Excertos por resposta | Context Precision |
|---|---|---|
| C0 denso | 6,1 | 0,952 |
| C1 + reranker | 3,5 | 0,975 |
| C2 + híbrido | 3,5 | 0,939 |
| C3 + HyDE | 3,5 | 0,967 |

| Degrau | Δ [IC95%] |
|---|---|
| C0 → C1 | **+0,023 [+0,005; +0,048]** |
| C1 → C2 | −0,037 [−0,114; +0,003] |
| C2 → C3 | +0,028 [−0,002; +0,085] |

O reranker é o único degrau cujo intervalo exclui 0: o modelo recebe menos excertos e mais
deles servem. Descritivo, sem Holm; e os valores estão perto do teto (o juiz aceita a maior
parte dos excertos), o que deixa pouca margem para distinguir condições.

## Leitura caso a caso

1. **A recuperação está perto do teto, e é por isso que a H3 não consegue separar as condições.** Em 19 dos
   22 casos há ouro no top-3 já com o reranker (Hit@3 = 0,86 de C1 a C3), e a posição 1 é ouro em
   mais de metade dos casos (13 de 22 em C0, 15 de 22 em C2). O teto NÃO vem do filtro por país (ver a
   ablação abaixo). Vem de o país estar escrito na pergunta, num corpus com um relatório por país (12
   documentos no total). Mesmo sem filtro, o nome do país leva a pesquisa densa ao relatório certo.
   Com n = 22 e um teto destes, só um efeito grande seria detetável. A H3, tal como foi
   desenhada, tem pouca potência neste corpus, e isso faz parte do resultado.

2. **Perder o ouro não estraga a resposta.** Há 5 ocorrências de casos sem nenhum ouro no top-10: HI-04 em C0, C1 e C3,
   HI-10 em C0 e HI-05 em C3. As cinco respostas passam e são fundamentadas. No HI-05 em C3, por exemplo,
   a resposta sobre a escassez de água em Angola é correta e cita o CCDR de Angola. As
   etiquetas de ouro marcam um subconjunto dos excertos que respondem. Com o filtro por país, outras
   secções do mesmo relatório também respondem. As métricas de recuperação medem a coincidência com
   o ouro, não se a resposta tem base, e por isso SUBESTIMAM o que chega ao modelo.

3. **A descida da fidelidade de C0 para C1 (−0,059) não se pode atribuir ao reranker.** Sem reranker,
   o C0 entrega 5 excertos ao modelo (5 a 10 por resposta). Com reranker, entregam-se 3 (3 a 6),
   os que passam o limiar. O degrau muda portanto DUAS coisas: a ordem e o número de excertos.
   O tamanho da resposta não explica a diferença: a correlação entre o número de afirmações e a fidelidade é de −0,15.
   Para separar os dois fatores, correu-se uma condição exploratória, o C0 com 3 excertos
   (`STAGE1_TOP_K_WITHOUT_RERANK = 3`, só nesta corrida). Confirmou-se que entregou 3 excertos por pesquisa, como o C1.

   | | C0 (5 excertos) | C0 com 3 | C1 (reranker, 3) |
   |---|---|---|---|
   | fidelidade (n = 22) | 0,920 | 0,895 | 0,861 |
   | juiz interveio | 0,636 | 0,636 | 0,727 |

   - **Passar de 5 para 3 excertos:** −0,025 [−0,069; +0,018].
   - **Aplicar o reranker com os mesmos 3 excertos:** −0,034 [−0,105; +0,037], e o juiz passa de 0,64 para 0,73 (p = 0,75).
   - **Nenhuma das metades se distingue de 0,** e as duas têm o tamanho do ruído entre corridas da mesma condição (ponto 6).
   O único Δ da H3 com o intervalo fora de 0 é, portanto, a soma de dois efeitos pequenos e não separáveis com
   n = 22. Não é um efeito do reranker. Quanto muito, o reranker escolhe excertos tão bons como os da
   ordem densa, mas não melhores.

4. **O híbrido perde R@10 sem perder nada no que chega ao modelo.** O ramo esparso do
   RRF traz outros candidatos para o top-10 e afasta algum ouro das posições 4 a 10 (R@10 −0,071).
   Só os 3 primeiros chegam ao modelo, e aí não há diferença: R@3, Hit@3 e o juiz ficam iguais.

5. **A HyDE custa tempo e não dá nada em troca.** A mediana da latência sobe 4,7 s, com o intervalo fora de 0: é
   uma chamada a mais ao modelo para escrever o documento hipotético. Nenhuma métrica de recuperação melhora, e o MRR
   desce 0,095 (intervalo com 0). No HI-05 a HyDE afasta TODO o ouro do top-10. Isto confirma a decisão
   de a deixar desligada por omissão (ADR 351), agora no conjunto retido.

6. **A variância entre corridas é grande.** O número de afirmações da mesma pergunta varia,
   entre condições, por um fator mediano de 2 (até 4,8). No HI-05, o C2 responde com 2 frases e o C3 com um texto longo.
   O C2 tem 3 corridas (a 2.ª base e as duas do `completo_rep`, da H2a). Com elas, mede-se a variância DENTRO da mesma
   condição, nos mesmos 22 casos:

   | C2, mesma configuração | corrida 1 | corrida 2 | corrida 3 |
   |---|---|---|---|
   | fidelidade média | 0,882 | 0,842 | 0,873 |
   | juiz interveio | 0,727 | 0,727 | 0,773 |

   - **Médias:** entre corridas idênticas, as médias da fidelidade diferem até 0,04.
   - **Por caso:** a diferença absoluta mediana entre duas corridas é de 0,06 a 0,10.
   - **Leitura:** todas as diferenças de fidelidade e de intervenção do juiz entre degraus da H3 (|Δ| ≤ 0,06 e ≤ 0,09) têm o
     tamanho do que a mesma configuração produz de uma corrida para a outra. Com uma corrida por caso e por condição, a H3
     não pode atribuir estas diferenças aos componentes.

## Análise exploratória: a ablação do filtro de país

Decidida DEPOIS de ver o resultado nulo, para o explicar. Não é confirmatória. As mesmas 22
perguntas e as mesmas 4 condições foram medidas com o mesmo `scripts/thesis/measure_h3.py` e o mesmo commit, mas
com `countries=None`: a pesquisa corre nos 12 relatórios
(`evals/runs/fase7/condicoes/h3_sem_filtro.sh`).

| | C0 | C1 | C2 | C3 |
|---|---|---|---|---|
| R@3 normalizado, com / sem filtro | 0,500 / 0,500 | 0,515 / 0,530 | 0,530 / 0,530 | 0,515 / 0,500 |
| R@10, com / sem filtro | 0,702 / 0,720 | 0,736 / 0,739 | 0,665 / 0,628 | 0,615 / 0,596 |
| Hit@3, com / sem filtro | 0,77 / 0,77 | 0,86 / 0,82 | 0,86 / 0,82 | 0,86 / 0,86 |

- **O efeito do filtro (sem → com) é nulo no R@3 normalizado em todas as condições.** Todos os intervalos contêm 0, e no C0
  o Δ é exatamente 0. No R@10 o filtro só ajuda o híbrido, +0,037 [+0,009; +0,068].
- **Os degraus continuam nulos sem filtro.** R@3 normalizado: C0→C1 +0,030 [−0,076; +0,136], C1→C2
  0,000, C2→C3 −0,030. O nulo pré-registado não é, por isso, um artefacto do filtro.
- **Porquê: o nome do país faz o papel do filtro.** Sem filtro, 95 % do top-10 do C0 vem do relatório
  esperado, e em 20 dos 22 casos o top-10 inteiro é desse relatório. O ramo esparso do híbrido é o que
  traz excertos de outros relatórios (só 8 dos 22 casos ficam a 100 % no C2), e por isso o R@10 desce com o
  híbrido, mais sem filtro (−0,111 [−0,189; −0,042]) do que com filtro (−0,071). O reranker põe-os
  de novo abaixo do top-3.
- **O que isto NÃO mede: perguntas sem país.** Retirar o país da pergunta é outro problema, e
  é aí que o filtro e os componentes poderiam valer. Por exemplo, "How does water scarcity affect farmers?" sem
  filtro devolve excertos da África do Sul, Portugal, Moçambique e Polónia, e o de Angola só em 9.º. Com o
  ouro atual isto não se pode avaliar. Numa pergunta sem país, um excerto sul-africano que responda é tão válido
  como o angolano, e seria preciso rotular ouro novo. Fica como trabalho futuro.

## O que a tese deve dizer

- Pré-registado: nenhum degrau melhora o Recall@3 normalizado de forma detetável (n = 22).
- O resultado nulo explica-se por um teto que a pergunta cria: o país está escrito nela e o corpus tem um relatório por
  país. A ablação do filtro mostra que nem o filtro é necessário quando o país está na pergunta. A
  conclusão honesta é "neste corpus e com perguntas sobre um país, a configuração mais simples (denso,
  sem reranker, sem filtro) já recupera o suficiente", e não "o reranker e o híbrido não servem". O valor
  destes componentes num corpus maior, com vários relatórios por país, ou em perguntas sem país, não foi testado.
- O C0→C1 confunde dois fatores (a ordem e o número de excertos). Isto é uma limitação do desenho da
  ablação e deve ser declarado. A condição exploratória com k = 3 no C0 divide a descida da fidelidade em duas metades
  (−0,025 pelo número de excertos, −0,034 pela ordem do reranker), nenhuma distinguível de 0 nem do ruído entre corridas.
  Num desenho futuro, k deve ser fixo em todas as condições.
- As métricas de resposta (fidelidade, juiz) variam entre corridas idênticas tanto quanto entre condições. Comparações
  destas métricas exigem várias corridas por caso.
- A HyDE é a única variável com um custo medido (latência) e sem nenhum benefício, e por isso fica fora da
  configuração de produção.

## Revisão da orientadora (2026-12) — bases BM25 e sem recuperação

Análises **pedidas na revisão da orientadora, não pré-registadas**. Correm no commit entregue `1a5247d`. C0–C3 são do
`eb707c9`, mas o código de recuperação não mudou entre os dois.

### Base lexical: BM25 puro

O `evals/h3_bm25.py` faz a pesquisa só com o vetor esparso do Qdrant (`Qdrant/bm25`, BM25 genuíno), sem reranker, e
corre o `scripts/thesis/measure_h3.py` (n = 22, `recuperacao/BM25.json`).

| Métrica | BM25 | C0 denso | C1 | C2 | C3 |
|---|---|---|---|---|---|
| Recall@3 normalizado | 0,295 | 0,500 | 0,515 | 0,530 | 0,515 |
| Recall@10 | 0,428 | 0,702 | 0,736 | 0,665 | 0,615 |
| MRR | 0,475 | 0,714 | 0,748 | 0,785 | 0,689 |

Denso − BM25 (IC95% bootstrap): Recall@3 +0,205 [0,053; 0,356], Recall@10 +0,275 [0,140; 0,403], MRR +0,239
[0,068; 0,398]. O denso ganha ao BM25 em todas as métricas, ao contrário do que o BEIR encontra em média. Uma
explicação provável é que as perguntas são paráfrases em linguagem natural e os relatórios CCDR usam outro
vocabulário. O resultado vale para este corpus.

### Base sem recuperação de documentos

O braço closed-book (`closed_book.responder`, o mesmo modelo sem ferramentas) responde às perguntas com ouro. Um juiz
LLM (`h3_gold_coverage_judge:1.0.0`) extrai até 10 pontos-chave dos excertos de ouro e marca cada um como coberto, não
coberto ou contradito, na resposta closed-book e nas respostas do completo final (3 corridas). Script
`evals/h3_sem_recuperacao.py`, 3 corridas, saída `h3_sem_recuperacao.json`.

**Resultado (n = 22, 3 corridas por condição, média por caso):**

| | Sem recuperação (closed-book) | Sistema (completo) | Δ [IC95%] |
|---|---|---|---|
| Cobertura dos pontos-chave do ouro | 0,267 | 0,343 | +0,076 [+0,023; +0,134] |
| Contradições por resposta | 0,061 | 0,000 | |

Por caso, o sistema cobre mais em 11, menos em 5 e o mesmo em 6. Os maiores ganhos estão onde o relatório tem
conteúdo específico do país que o modelo não sabe de memória: HI-08 0,03 → 0,43, HI-07 0,07 → 0,41, HQ2-02
0,13 → 0,40, HI2-08 0,21 → 0,42. Onde o closed-book ganha (HI-04, HI-10, HI2-01, HI2-03, HI2-10), o tema é conhecido
em geral, e o sistema, preso aos excertos recuperados, responde a uma parte mais estreita da pergunta. O closed-book é
o único que contradiz o ouro (0,06 contradições por resposta, contra 0).

**Leitura.** A recuperação acrescenta cobertura, mas pouca em valor absoluto: o sistema cobre cerca de um terço dos
pontos-chave do ouro. Isto é coerente com o Recall@3 normalizado de ~0,5. Metade dos excertos certos não chega ao
modelo, e o que chega cobre só parte dos pontos. O ganho mais claro é qualitativo: sem documentos, o modelo responde
com generalidades e, às vezes, contradiz o relatório. Com documentos, não contradiz.

**Variabilidade e enviesamentos a declarar.** O teste inicial do HI-01 deu 0,67 contra 0,07, e a corrida completa
deu 0,19 contra 0,19. Uma corrida isolada não serve para ler um caso. Os pontos-chave são extraídos por um LLM a partir
dos excertos de ouro, e o mesmo juiz marca a cobertura nas duas condições (o mesmo prompt, versão
`h3_gold_coverage_judge:1.0.0`). O prompt do closed-book pede "algumas frases", o que pode pesar contra ele. Para
países muito conhecidos, o modelo sabe muito de memória (efeito de popularidade, Mallen et al.).
