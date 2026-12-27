# Trabalho futuro — notas para o capítulo de conclusões

## Trocar o agente ReAct por um planner (2026-12-14, revisto 2026-12-26)

Hoje o contextualizador é um parser sem planeamento: preenche campos planos por pedido, o servidor corre uma sequência
fixa a partir deles e o agente ReAct trata do resto (Cap. 3.2). A proposta é um parser que também planeia, a partir
dos mesmos campos. Uma versão mínima (só as dependências entre pedidos, com a sequência do servidor para o resto) foi
considerada a 2026-12-25 e posta de lado: o plano completo cobre combinações novas sem código novo.

**A proposta.** O planner escreve o plano inteiro: que ferramentas, com que argumentos,
por que ordem. Trocar o orquestrador por um plan-and-execute em todos os turnos, não só nas mensagens com vários
pedidos (era o que a primeira versão desta nota propunha, a 2026-12-14). Hoje um agente ReAct escolhe uma ferramenta
de cada vez e lê cada resultado antes da escolha seguinte; o servidor já monta as chamadas que consegue determinar.

**O desenho.** Contextualizador igual → resolução determinística (já existe) → planner: um grafo de chamadas com
argumentos e marcadores para os resultados de passos anteriores (ReWOO, Xu et al. 2023; LLMCompiler, Kim et al.
2024) → executor sem idas ao modelo, em paralelo onde não há dependências → verificação de completude pelo SERVIDOR
(cada pedido tem o valor de que precisa?), com um novo plano uma vez se faltar → solver escreve só a partir dos
resultados → verificador e juiz atuais → uma volta de correção → se ainda falhar, entrega com aviso; só um turno sem
nenhum valor com fonte vai ao discovery (`answer_general_question`, ADR 456).

**Primeiro ganho: latência.** As idas ao modelo são a maior parte do tempo de um turno (ADR 297), e um plano faz duas
no caso habitual (planner e solver) em vez de uma por ferramenta. É este ganho que justifica o plano também nos 96 %
das mensagens com um só pedido — em correção, para essas, o desenho atual já serve.

**Segundo ganho: mensagens com vários pedidos.** Em 30 dias (6 729 perguntas com pedidos classificados), 96,0 % das
mensagens têm um só pedido, 1,7 % têm dois e 0,5 % três ou mais (1,8 % ficam fora de âmbito; inclui corridas de
avaliação). Um único agente trata todos os pedidos com um estado partilhado, e as regras do servidor foram desenhadas
para o caso de um pedido. Os defeitos encontrados em uso real vieram quase todos daí: as menções de país a contar como
candidatos de indicador (ADR 443), o reranker a pontuar a mensagem inteira (ADR 444), a busca antecipada só com os
países do primeiro pedido (ADR 444), a regra de uma operação por mensagem (ADR 443) e o modelo a saltar uma conta
quando tinha dados e excertos ao mesmo tempo (ADR 445). Cada um foi corrigido no servidor, pedido a pedido. No plano,
os pedidos independentes passam a ramos separados, cada um com o seu regime (lookup, RAG ou Knowledge Mode) e a sua
verificação, e os dependentes esperam pelo resultado de que precisam (o `depends_on` do LLMCompiler, ou o `Send` do
LangGraph).

Combinações de dois pedidos testadas ao vivo (2026-12-14), cada uma corrida contra a API em produção e lida à mão:

| Combinação | Resultado com o agente único |
|---|---|
| Valor + porquê (um país, com relatório) | Funciona: servidor resolve, busca e calcula; o modelo pesquisa e escreve (2 idas) |
| Dois cálculos com operações diferentes | Funciona depois da ADR 443 (uma operação por pedido) |
| Correlação (sandbox) + pedido de documentos | Funciona depois das ADR 444–445 (1 ida ao modelo) |
| Cálculo do servidor + sandbox | Funciona, mas o servidor aplica a operação declarada também às séries do outro pedido |
| Pedidos com pronomes ("why did they grow?") | Funciona depois da ADR 446 (`text_en` autónomo) |
| **Documentos + Knowledge Mode** (um país com relatório, outro sem) | **Falha**: o regime é do turno, o turno fica em RAG, o conhecimento próprio sai (ADR 373) e a frase "não há relatório" sai como meta (ADR 430) — o pedido sem relatório desaparece sem aviso |

A última linha é a que o desenho atual não resolve sem saber a que pedido pertence cada frase da resposta, e é o que
um ramo por pedido dá. As correções das ADR 443–446 foram todas da mesma família — estado partilhado entre pedidos — e
cada uma tratou uma combinação; corrigir combinação a combinação não compensa.

**Custos a pesar.**
- As regras que o servidor aplica hoje a meio do ciclo (cálculo determinístico, normalização, extremos, referências
  de comparação) passam a ser verificações sobre o plano ou passos do executor. É o trabalho mais pesado.
- Um erro no plano pesa mais: hoje o agente vê cada resultado e recupera a meio. O novo plano depois da verificação de
  completude é a rede para isso, e só uma vez.
- A junção dos ramos precisa de um solver que escreve texto novo, e esse texto tem de passar pelo verificador e pelo
  juiz como hoje — nenhuma frase pode escapar à verificação.

**Onde ficou escrito.** Cap. 6 da tese ("Future research"), README ("What I would do differently") e
`site/architecture.html` ("What I would change").
