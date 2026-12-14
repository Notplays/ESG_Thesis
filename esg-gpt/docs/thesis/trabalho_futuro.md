# Trabalho futuro — notas para o capítulo de conclusões

## Pedidos múltiplos: plan-and-execute em vez de um agente único (2026-12-14)

**O que se mediu.** Em 30 dias (6 729 perguntas com pedidos classificados), 96,0 % das mensagens têm um só pedido,
1,7 % têm dois e 0,5 % três ou mais (1,8 % ficam fora de âmbito). Inclui corridas de avaliação.

**O problema.** Um único agente ReAct trata todos os pedidos da mensagem com um estado partilhado, e as regras do
servidor foram desenhadas para o caso de um pedido. Os defeitos encontrados em uso real vieram quase todos daí: as
menções de país a contar como candidatos de indicador (ADR 443), o reranker a pontuar a mensagem inteira (ADR 444), a
busca antecipada só com os países do primeiro pedido (ADR 444), a regra de uma operação por mensagem (ADR 443) e o
modelo a saltar uma conta quando tinha dados e excertos ao mesmo tempo (ADR 445). Cada um foi corrigido no servidor,
pedido a pedido.

**O que se faria diferente.** Manter o desenho atual para uma intenção — é 96 % do uso e não ganharia nada. Para duas
ou mais, um plan-and-execute: o Contextualizador produz os pedidos e as dependências entre eles (`depends_on`), os
independentes correm em paralelo, cada um num subgrafo com o seu estado (resolver → buscar → calcular ou pesquisar →
verificar), e os dependentes esperam pelo resultado de que precisam (o padrão do LLMCompiler, ou do `Send` do
LangGraph). A junção é determinística — as respostas verificadas de cada pedido, por ordem —, para que nenhum texto
novo escape ao verificador e ao juiz.

**Custos a pesar.** Um erro de decomposição passa a ser fatal (hoje o agente vê a mensagem inteira e recupera); a
junção ou fica com forma de lista ou precisa de uma síntese que tem de voltar a ser verificada; e cada subgrafo leva
o prompt do orquestrador inteiro (~4 000 tokens). Por isso só para o caso de vários pedidos, e não como arquitetura
geral.

**Combinações testadas ao vivo (2026-12-14).** Perguntas com dois pedidos, cada uma corrida contra a API em produção
e lida à mão:

| Combinação | Resultado com o agente único |
|---|---|
| Valor + porquê (um país, com relatório) | Funciona: servidor resolve, busca e calcula; o modelo pesquisa e escreve (2 idas) |
| Dois cálculos com operações diferentes | Funciona depois da ADR 443 (uma operação por pedido) |
| Correlação (sandbox) + pedido de documentos | Funciona depois das ADR 444–445 (1 ida ao modelo) |
| Cálculo do servidor + sandbox | Funciona, mas o servidor aplica a operação declarada também às séries do outro pedido |
| Pedidos com pronomes ("why did they grow?") | Funciona depois da ADR 446 (`text_en` autónomo) |
| **Documentos + Knowledge Mode** (um país com relatório, outro sem) | **Falha**: o regime é do turno, o turno fica em RAG, o conhecimento próprio sai (ADR 373) e a frase "não há relatório" sai como meta (ADR 430) — o pedido sem relatório desaparece sem aviso |

A última linha é a que o desenho atual não resolve sem saber a que pedido pertence cada frase da resposta, e é
exatamente o que um subgrafo por pedido dá: cada um com o seu regime (lookup, RAG ou Knowledge Mode) e a sua
verificação, juntados no fim. As correções das ADR 443–446 foram todas da mesma família — estado partilhado entre
pedidos — e cada uma tratou uma combinação; com cerca de 2 % das mensagens com vários pedidos, corrigir combinação a
combinação não compensa, e a correção estrutural fica para trabalho futuro.
