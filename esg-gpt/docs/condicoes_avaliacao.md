# As condições de avaliação que vivem no grafo

Movido do `src/agents/CLAUDE.md` (2026-12-10): só interessa quando se mexe nestes interruptores.

Uma condição é uma combinação de interruptores, nunca um fork de código. Além
das quatro da H3 (`RETRIEVAL_MODE`/`RERANK_ENABLED`/`HYDE_ENABLED`):
`VERIFY_NUMBERS_ENABLED=false` é a condição (2) da escada da H1 — o mesmo grafo
sem o verificador inteiro: nem as conferências que devolvem a resposta ao modelo
(`orchestrator.recusa_da_submissao`, chamadas pelo `verifier.run`, ADR 396) nem o
serviço dos valores pelas moradas; e o modelo escreve os números na frase, arredondados
a duas casas (`orchestrator_system_prose_numbers`, ADR 397). `FORCE_RETRIEVAL=true` é a condição forçada da
H2a: o `agent_step` monta ele próprio a primeira chamada ao
`search_esg_documents`, com os países resolvidos no servidor, e salta o LLM
nessa iteração. Passa pelo `execute_tool` como qualquer outra chamada — nenhum
nó novo, nenhum campo novo no estado — porque a única diferença entre as duas
condições tem de ser quem decidiu a chamada. `PRERESOLVE_ENABLED` NÃO é uma condição de avaliação e está LIGADO por
omissão (ADR 269): o `agent_step` monta ele próprio as duas chamadas de
resolução — que abrem 9 de 9 casos derivados com as frases que o
Contextualizador já pôs no `intents` — e salta o LLM nessas iterações, 6 idas
para 4. O indicador só é antecipado em perguntas em inglês, porque o
Contextualizador traduz os países por contrato e deixa a frase do indicador na
língua original (ADR 257). O interruptor existe para a medição correr os dois
lados. `SANDBOX_ENABLED=false` é a
condição da H1b: o `run_analysis` sai da lista e uma citação `kind: "computed"`
guarda o valor DECLARADO pelo modelo em vez de ser resolvida — antes da
resolução, de propósito, porque a morada que o modelo escreve é a do fetch dos
inputs e resolve para um deles (medido no D-06: declara a diferença 29.6,
endereça a África do Sul, e o servidor escrevia 85.0). Fica
`declared_unverified`, que o `report` lê para o turno nunca sair `verified`. Um
valor MEDIDO nunca passa por aí — tem morada, e o invariante #1 continua
inteiro. A condição (1) da escada NÃO vive aqui: corre fora do grafo, em
`evals/arms/closed_book.py`.
