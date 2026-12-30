# Quem faz o quê — ficha para escrever sobre o sistema

Ler ANTES de escrever qualquer frase sobre a arquitetura (tese, README, site). Cada linha tem o sítio no código;
se uma frase nova não cabe numa linha daqui, confirmar no código antes de a escrever. Estado: produção a 2026-12-26.
`docs/arquitetura.md` é mais longo e em parte anterior ao modo prosa (ADR 406); em caso de conflito, vale esta ficha
e o código.

## Duas configurações

| | Produção (por omissão) | Configuração da tese (`1a5247d`, C3) |
|---|---|---|
| Números | o modelo escreve-os na prosa | o modelo escreve `{v1}` + morada; o servidor insere o valor |
| Flag | `VERIFY_NUMBERS_ENABLED=false` | `VERIFY_NUMBERS_ENABLED=true` |
| Prompt | `orchestrator_system_prose_numbers` | `orchestrator_system` |

Uma frase sobre "o servidor insere os números" só é verdade na configuração da tese.

## O caminho de um turno, por ordem

1. **Contextualizador (LLM)** — `src/agents/contextualizer.py`. Reescreve o seguimento como pergunta autónoma,
   traduz para inglês, divide em pedidos e preenche por pedido: `text_en`, `in_scope`, indicador e países em
   inglês, janela temporal, operação, critério, `concept_question`, `asks_about`, valor afirmado.
   Desde a ADR 466 (por implantar) também `per_unit`, `per_quantity` e `mass_unit`: por que se divide, por quantos e
   em que unidade de massa. Só lê o pedido; a divisão e a conversão são do servidor (`_razao_do_servidor`).
   Pode pedir confirmação. **Não chama ferramentas.**
2. **Servidor: sequência fixa em código** — `orchestrator.agent_step`, a cadeia `_recuperacao_forcada or
   _resolucao_antecipada or antecipado or … or _pesquisa_do_pedido_interpretativo` (~linha 2975). Uma chamada por
   iteração, sem ir ao modelo; ids com `-pre-`. Normalmente 2–3 chamadas: resolver, buscar, e calcular /
   normalizar / explicar o indicador. Saltada inteira quando `_so_conceitos` (conceito que não é indicador do
   catálogo). O contextualizador é um parser SEM planeamento (campos planos, sem plano nem dependências); a sequência é código fixo.
3. **Orquestrador (LLM, ReAct)** — mesmo `agent_step`, quando a cadeia não devolve nada. Escolhe uma ferramenta de
   cada vez depois de ler a anterior (17 ferramentas, 16 no primeiro turno: sem `explain_previous_answer`; `_ferramentas_para`) e termina com `submit_final_answer`.
   No caminho habitual depois da ADR 460 faz só o submit.
4. **Verificador** — `src/agents/verifier.py:run`.
   - Números: conferências determinísticas contra os resultados das ferramentas. Em produção, um número que
     nenhuma ferramenta explica manda a resposta de volta ao modelo (ADR 458). Só vê números.
   - **Juiz (LLM)** — `_check_sentences`: julga frases contra fontes e retira ou reescreve as sem suporte.
     Corre quando houve excertos do corpus (RAG, ADR 373/377) ou um `explain_indicator` (ADR 441). Não em
     Knowledge Mode. Fora disso só com `TOOL_RESULTS_JUDGE_ENABLED` (desligado).
     Se confirma menos de metade das afirmações, o servidor retira as passagens e o modelo responde outra vez em
     Knowledge Mode (`uncovered_retry`, ADR 471, todos os modos). Não vê uma resposta sustentada que não responde.
   - A ferramenta de conversa (`answer_general_question`) pesquisa os documentos; sem cobertura, sai em Knowledge Mode.
   - Fundamentação por embeddings só quando o juiz não correu.
5. **Report** — `src/agents/report.py`, ~linha 2415. Junta à resposta do modelo **frases escritas pelo servidor**,
   na língua da resposta: notas de veredicto, do que ficou por responder, Knowledge Mode, fora de âmbito,
   `_undocumented_note` (o catálogo não documenta o atributo pedido, lido do `asks_about`, ADR 340), fontes,
   sugestões de seguimento. Estas frases não passam pelo juiz.
   Exemplo dos dois canais para o mesmo facto: o `explain_indicator` põe `asked_but_undocumented` no resultado
   (contexto para o agente, `tools_registry.py` ~1749) E o report acrescenta a frase por baixo da resposta
   (`_undocumented_note`). O segundo existe porque o primeiro sozinho falhava (ADR 340: 2 em 4).

## O que o sistema NÃO faz (erros já cometidos a escrever)

- O servidor **não verifica se a resposta cobre o pedido**. Usa o pedido para chamar ferramentas e para escrever
  notas suas (ex.: `_undocumented_note`); a verificação é só números (verificador) e frases contra fontes (juiz).
- O verificador **não julga prosa**; o juiz **não confere números** contra a API.
- O servidor **não é um planner** (ReWOO/LLMCompiler): sequência fixa, sem plano escrito por modelo, sem
  dependências entre pedidos.
- O agente **também chama ferramentas** — não "só escreve" em todos os turnos.
- O contextualizador **não chama ferramentas** nem lê dados.
- As contas habituais (diferença, rácio, variação, média, CAGR, índice) **não correm na sandbox**: são a biblioteca
  fixa `src/tools/operations.py`, no próprio servidor. A sandbox só corre código escrito por um LLM (`run_analysis`).
- Contexto para o LLM ≠ o servidor fazer: quando o servidor só põe uma nota no resultado da ferramenta, quem age é
  o modelo. Dizer qual dos dois em cada frase.
- O verificador **não vê uma unidade ou um "por X" errado na frase** quando o número existe nos dados: no primeiro
  teste, "23 197,82 por milhão" (o total) saiu verificado.
- Anos de uma conta (ADR 469 e 470, **posteriores aos testes da tese, por implantar**): **só na C3**, com a verificação dos números ligada; em
  produção nada é recusado pelos anos. Os anos esperados são os da janela que o contextualizador leu **que têm valor segundo a ferramenta de dados**. "Última década" é a do calendário.
  No `compute` e no `run_analysis` o servidor recusa outros anos; à sandbox só chegam os pedidos; na C3 confere também os
  `inputs` citados. Se faltarem dados, o servidor **diz ao modelo** o período coberto e os anos sem dados, e é o
  modelo que o escreve na resposta. (Em produção este aviso só existe para janelas relativas, ADR 462.)
  A versão avaliada (`8a1d1e7`, `94ced32`) **não** tinha isto. **Não vê** que ano o código gerado escolheu dentro da janela, nem nada quando a pergunta não diz anos.
- Em produção **não** há marcadores `{v1}` nem inserção de valores (ver tabela acima).
- O `asks_about` é preenchido pelo contextualizador, não pelo orquestrador (ADR 459 tentou e foi revertida).
