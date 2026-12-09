# Resultados da Fase 7 — métricas descritivas da resposta

Fora das hipóteses e da correção de Holm. Calculadas depois, sobre as respostas gravadas da
corrida `completo_final` (sistema final, commit `1a5247d`), sem nova corrida do sistema
(ADR 434). Resultados em `evals/runs/fase7/metricas_juiz.json`.

## Answer Relevancy

À DeepEval: um juiz LLM (gpt-5-mini) marca cada frase da resposta como relevante, irrelevante
ou ambígua para a pergunta; relevância = (relevantes + ambíguas) / frases. Os rodapés que o
servidor acrescenta (fontes consultadas, frases retiradas, notas de verificação, ofertas
"Também posso") são cortados antes, pelos textos do catálogo: não são texto do modelo.
Multi-turno: a pergunta `standalone` do último turno.

| Tipo | n | Answer Relevancy |
|---|---|---|
| lookup | 50 | 1,000 |
| derived_analysis | 40 | 1,000 |
| metadata | 6 | 0,993 |
| interpretive | 26 | 0,980 |
| mixed | 2 | 0,833 |
| **todas** | **124** | **0,993** |

As 6 frases julgadas irrelevantes, lidas à mão: 4 são ofertas do modelo ("Se quiser, posso…"),
1 é a recusa do âmbito numa pergunta mista, 1 vai além do que foi perguntado. Leitura: o
sistema quase não se desvia da pergunta; o que perde são ofertas de continuação, e é nas
interpretativas, onde o texto é livre.

Limites: o juiz é da mesma família do modelo que respondeu (pode favorecê-lo); a relevância
não mede a correção, que tem as suas métricas (acerto numérico, fidelidade); n pequeno nas
mistas e nas de metadados.
