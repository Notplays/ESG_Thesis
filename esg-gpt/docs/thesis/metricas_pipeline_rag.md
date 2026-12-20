# Métricas da pipeline de RAG

Todas as métricas que a tese tem sobre o RAG, num sítio, organizadas pelos três níveis da
pipeline: o que se recupera, o que chega ao modelo, e o que o modelo escreve com isso. Os
números vêm das corridas congeladas da Fase 7 (gpt-5-mini); nada aqui foi corrido de novo.

Só o R@3 normalizado, a fidelidade da H2a e o juiz interveio são métricas pré-registadas das
hipóteses. As restantes são secundárias ou descritivas: não decidem hipóteses e não entram na
correção de Holm. Os intervalos são IC95% por bootstrap emparelhado dos casos (10 000
reamostragens). A **negrito**, as diferenças cujo intervalo exclui 0.

| Nível | O que avalia | Como avalia |
|---|---|---|
| 1. Recuperação | Se os documentos certos são encontrados | Chunks-ouro anotados + métricas de IR |
| 2. Reranking e contexto | Se os excertos dados ao modelo são relevantes e bem ordenados | Cross-encoder (degrau C0 → C1) + Context Precision |
| 3. Geração | Se a resposta é relevante e fundamentada | Answer Relevancy + fidelidade + acerto numérico |

## As condições

A ablação da H3 junta um componente de cada vez (detalhe em `resultados_fase7_H3.md`):

| Condição | Recuperação | Reranker | HyDE |
|---|---|---|---|
| C0 | densa | não | não |
| C1 | densa | sim (cross-encoder) | não |
| C2 | híbrida (RRF) — o sistema final | sim | não |
| C3 | híbrida (RRF) | sim | sim |

## 1. Recuperação

22 perguntas interpretativas, com o top-10 de cada condição comparado com os chunks-ouro
anotados à mão. Fonte: `evals/runs/fase7/condicoes/recuperacao/C0..C3.json` (`scripts/thesis/measure_h3.py`).

| Métrica | C0 | C1 | C2 | C3 |
|---|---|---|---|---|
| **R@3 normalizado** (principal da H3) | 0,500 | 0,515 | 0,530 | 0,515 |
| R@3 | 0,328 | 0,336 | 0,343 | 0,345 |
| R@10 | 0,702 | 0,736 | 0,665 | 0,615 |
| MRR | 0,714 | 0,748 | 0,785 | 0,689 |
| Hit@3 | 0,773 | 0,864 | 0,864 | 0,864 |
| P@3 | 0,485 | 0,500 | 0,515 | 0,500 |
| P@10 | 0,332 | 0,345 | 0,318 | 0,291 |
| NDCG@3 | 0,518 | 0,543 | 0,564 | 0,521 |
| NDCG@10 | 0,618 | 0,646 | 0,618 | 0,556 |

| Degrau | R@3 norm. | R@10 | MRR | NDCG@10 |
|---|---|---|---|---|
| C0 → C1 (reranker) | +0,015 [−0,091; +0,136] | +0,033 [−0,006; +0,085] | +0,034 [−0,155; +0,225] | +0,028 [−0,049; +0,111] |
| C1 → C2 (híbrida) | +0,015 [−0,030; +0,061] | **−0,071 [−0,136; −0,010]** | +0,037 [−0,020; +0,134] | −0,028 [−0,072; +0,022] |
| C2 → C3 (HyDE) | −0,015 [−0,121; +0,106] | −0,050 [−0,159; +0,056] | −0,095 [−0,239; +0,021] | −0,062 [−0,158; +0,030] |

**Leitura.** Nenhum degrau muda a métrica principal. A única diferença detetável é a perda de
R@10 com a recuperação híbrida: menos ouro no top-10, sem perda no top-3.

**Definições e limites.**
- R@K divide pelo ouro todo; com mais ouro do que lugares o máximo é K/|ouro|. O R@K normalizado
  divide por min(K, |ouro|), como o R_cap@k do BEIR (Thakur et al., 2021).
- NDCG com relevância binária e o desconto logarítmico de Järvelin e Kekäläinen (2002).
- A P@K subestima a precisão: o ouro é um subconjunto do que é relevante, e um chunk útil não
  anotado conta como erro. A P@3 tem os mesmos Δ que o R@3 normalizado, porque quase todas as
  perguntas têm 3 ou mais chunks-ouro.
- Código: `evals/metricas_recuperacao.py` (ADR 343, 433).

## 2. Reranking e contexto

O reranker é um cross-encoder que reordena os candidatos contra a pergunta; o antes/depois é o
degrau C0 → C1. A Context Precision mede os excertos que CHEGAM ao modelo, depois do corte,
e não o top-10.

| Métrica | C0 | C1 | C2 | C3 |
|---|---|---|---|---|
| Excertos dados ao modelo (média) | 6,1 | 3,5 | 3,5 | 3,5 |
| Context Precision (juiz LLM) | 0,952 | 0,975 | 0,939 | 0,967 |

| Degrau | Context Precision |
|---|---|
| C0 → C1 (reranker) | **+0,023 [+0,005; +0,048]** |
| C1 → C2 (híbrida) | −0,037 [−0,114; +0,003] |
| C2 → C3 (HyDE) | +0,028 [−0,002; +0,085] |

Os excertos são por país pedido: o top-3 do reranker (top-5 sem ele, em C0) para cada país. Das
22 perguntas, 18 falam de um país e recebem 3 excertos; 4 comparam dois países (HI-08, HI-09,
HI2-08, HI2-09) e recebem 6. Daí (18 × 3 + 4 × 6) / 22 = 3,5. As 6 interpretativas que caem em
Knowledge Mode não recebem excertos e ficam fora desta métrica.

**Leitura.** O reranker é o único degrau com efeito detetável em todo o RAG: o modelo recebe
quase metade dos excertos, e uma parte maior deles é útil. No ranking medido contra o ouro
(NDCG@10, MRR) o efeito tem o mesmo sinal, mas o intervalo inclui 0.

**O degrau muda duas coisas: a ordem e o número de excertos (5 → 3 por país).** Para as
separar, usou-se a corrida exploratória C0 com 3 excertos (`condicoes/C0_k3`, a mesma da
ablação da fidelidade em `resultados_fase7_H3.md`). Sem nova corrida do sistema: os rótulos
são os de `metricas_juiz.json`; só 1 excerto (HI-01) não tinha rótulo e foi julgado agora,
sozinho, com o mesmo prompt. n = 22.

| | Excertos por país | Context Precision |
|---|---|---|
| C0 denso | 5 | 0,952 |
| C0 denso | 3 | 0,963 |
| C1 + reranker | 3 | 0,975 |

| O que muda | Δ [IC95%] |
|---|---|
| Só o corte, 5 → 3 | +0,011 [−0,000; +0,029] |
| Só o reranker, com os mesmos 3 | **+0,012 [+0,002; +0,025]** |
| Total C0 → C1 | +0,023 [+0,005; +0,048] |

Cerca de metade do ganho vem do corte; a outra metade vem da escolha do reranker, com o mesmo
número de excertos. Efeito pequeno, perto do teto, descritivo e fora da Holm. Resultado em
`evals/runs/fase7/context_precision_C0_k3.json` (gitignorado, como as outras corridas).

**Definições e limites.**
- Context Precision da RAGAS (Es et al., 2024): média de P@k nas posições que têm um excerto
  relevante; premeia os relevantes à frente.
- O juiz (gpt-5-mini) vê a pergunta e não a resposta. Cada excerto único de uma pergunta é
  julgado uma vez, e o rótulo serve às quatro condições: a diferença vem do que foi recuperado,
  não da variação do juiz.
- Perto do teto: o juiz aceita a maior parte dos excertos, o que deixa pouca margem entre condições.
- Corridas do `eb707c9`, 22 interpretativas. Código: `evals/metricas_juiz.py` (ADR 434).

## 3. Geração

| Métrica | Corrida | Valor |
|---|---|---|
| Answer Relevancy | sistema final (`1a5247d`), n = 124 | 0,993 (interpretativas 0,980) |
| Fidelidade | H3, interpretativas, n = 22 | C0 0,920 · C1 0,861 · C2 0,882 · C3 0,864 |
| Fidelidade | H2a, interpretativas, n = 22 | completo 0,875 · recuperação forçada 0,919 |
| Juiz interveio (principal da H2a) | H2a, n = 22 | completo 0,727 · forçada 0,591 |
| Acerto numérico | H2a, factuais com verdade, n = 14 | 1,000 nos dois braços |

| Diferença | Δ [IC95%] |
|---|---|
| Fidelidade, C0 → C1 (reranker) | **−0,059 [−0,113; −0,003]** |
| Fidelidade, C1 → C2 (híbrida) | +0,022 [−0,028; +0,069] |
| Fidelidade, C2 → C3 (HyDE) | −0,018 [−0,084; +0,045] |
| Fidelidade, completo → forçada | **+0,044 [+0,002; +0,086]** |
| Juiz interveio, completo → forçada | −0,136 [−0,409; +0,136], p = 0,508 (nulo) |

**Answer Relevancy por tipo** (sistema final):

| Tipo | n | Answer Relevancy |
|---|---|---|
| lookup | 50 | 1,000 |
| derived_analysis | 40 | 1,000 |
| metadata | 6 | 0,993 |
| interpretive | 26 | 0,980 |
| mixed | 2 | 0,833 |
| **todas** | **124** | **0,993** |

**Leitura.**
- A resposta quase não se desvia da pergunta. Das 284 frases, 6 foram julgadas irrelevantes, e
  lidas à mão: 4 são ofertas de continuação ("Se quiser, posso…"), 1 é a recusa de âmbito numa
  pergunta mista, 1 vai além do que foi perguntado.
- Com o reranker, o contexto melhora mas a fidelidade não acompanha (−0,059, frágil): ver a
  secção seguinte.
- O valor de C2 na H3 (0,882) e o do completo na H2a (0,875) são a mesma configuração em
  corridas diferentes; a diferença é a variação entre corridas.

### Porque desce a fidelidade com o reranker

**É estatisticamente frágil.** Δ = −0,059 [−0,113; −0,003]: o intervalo exclui 0 por pouco, e é
uma métrica secundária, sem Holm. Sem o HI2-06, que sozinho desce 0,381, fica −0,044
[−0,090; +0,007] e o intervalo já inclui 0. Caso a caso: 12 perguntas pioram, 4 ficam iguais
e 6 melhoram. As afirmações sem suporte passam de 36 para 62.

**O que deixou de estar sustentado.** Nas 12 perguntas que pioram, o juiz retirou ou reescreveu
24 frases em C1 (`audit_log`, evento `sentence_check`). Cada uma foi julgada outra vez com o juiz
atual, três vezes: contra os mesmos excertos de C1, contra os excertos de C0 e contra a união.

| Causa | Como se identifica | Frases |
|---|---|---|
| Extrapolação do modelo | Sem suporte completo em C1, em C0 e na união | 17 de 24 |
| Variação do juiz | Sustentada (ou `meta`) ao repetir contra os MESMOS excertos de C1 | 5 de 24 |
| Excertos insuficientes | Sem suporte em C1, sustentada com os excertos de C0 que o reranker cortou | 2 de 24 |

A maior parte é extrapolação: listas com pormenores que nenhum excerto tem. Três exemplos:

- No HI2-06, "biogás, fertilização de precisão" (o excerto só fala em transferência de tecnologia).
- No HI2-10, "polinização, nutrientes" (o excerto só fala em regulação de cheias).
- No HI2-01, "pesca, deslocações".

O mesmo hábito aparece em C0: as frases sobre o calor e a saúde no HI-06, sobre a pesca no
HI2-01 e sobre o turismo e a pesca no HI2-03 foram reescritas nas duas condições.

**O mecanismo provável.** O modelo escreve quase o mesmo com menos material: 21,0 afirmações por
resposta em C0 e 19,0 em C1, mas com 6,1 e 3,5 excertos. São 3,4 afirmações por excerto em C0
contra 5,4 em C1. Com menos contexto, e mais relevante, o modelo não encurta a resposta:
completa-a com conhecimento próprio, e é isso que o juiz apanha. Os excertos que o reranker
cortou explicam pouco (2 de 24 frases).

**Formulação para a tese.** O reranker melhorou a relevância do contexto (Context Precision
+0,023), mas essa melhoria não foi acompanhada por uma melhoria da fidelidade: com menos
excertos, o modelo manteve o comprimento da resposta e extrapolou mais. Não se deve escrever
"o reranker piorou a geração".

**Limites desta análise.**
- O juiz da nova avaliação é a versão atual (1.5.0); as corridas usaram a 1.4.0. Parte da
  "variação do juiz" pode ser a mudança de versão: a frase do HI2-04, que só diz de que
  relatório vêm as recomendações, é agora `meta`, um rótulo que a 1.4.0 não tinha.
- A classificação é por frase, não por afirmação.
- Uma só repetição do juiz por frase e condição.

**Definições e limites.**
- Fidelidade: afirmações sustentadas / afirmações, pelo juiz que já corre na resposta (ADR 380),
  no espírito da faithfulness da RAGAS.
- Answer Relevancy à DeepEval: frases relevantes ou ambíguas / frases. Os rodapés do servidor
  (fontes consultadas, frases retiradas, notas de verificação) são cortados antes, pelos textos
  do catálogo, porque não são texto do modelo (ADR 434).
- O juiz é o mesmo modelo que respondeu, e os avaliadores LLM tendem a favorecer as próprias
  respostas (Panickssery et al., 2024).
- Answer Correctness e Context Recall não são reportadas: precisam de respostas de referência,
  que as interpretativas não têm, e o Context Recall repetiria o R@K com ouro anotado.

## Onde está cada número

| Métrica | Ficheiro de resultados | Documento |
|---|---|---|
| R@K, MRR, Hit@3 | `evals/runs/fase7/condicoes/estatistica_H3.json` | `resultados_fase7_H3.md` |
| P@K, NDCG@K | `evals/runs/fase7/condicoes/recuperacao/*.json` (calculadas pelo `evals/metricas_recuperacao.py`) | `resultados_fase7_H3.md` |
| Context Precision, Answer Relevancy | `evals/runs/fase7/metricas_juiz.json` | `resultados_fase7_H3.md`, `resultados_fase7_descritivas.md` |
| Fidelidade, juiz interveio | `estatistica_H3.json`, `estatistica_final.json` | `resultados_fase7_H2.md`, `resultados_fase7_H3.md` |
