H2 — Uso agentic das ferramentas
=================================
Reformulada em 2026-10-02 por decisão do utilizador (ADR 208). A versão anterior
era "a recuperação como ferramenta que o agente invoca", que é uma pergunta sobre
UMA ferramenta de catorze — e deixava sem lugar tudo o que esta sessão mediu
sobre o uso das restantes.

    H2a  escolha da ferramenta        a taxa de acerto, e a sua variabilidade
    H2b  recuperação selectiva        escolhida pelo agente vs forçada
    H2c  repetição e descontrolo      chamadas por turno, travões do servidor
    H2d  taxonomia de erros           os eixos, e a recuperação após uma recusa

Instrumentação: JÁ EXISTE. `tools_invoked`, `tool_failures`, `iteration_count` e
`terminal_reason` por pergunta, mais quinze eventos de auditoria. O que mudou é o
que se declara medir, não o que se recolhe.

Estado: H2b nunca correu (exige as duas configurações do mesmo grafo). As
evidências abaixo são de H2a, H2c e H2d, todas do conjunto de DESENVOLVIMENTO.


0. H2a — A ESCOLHA DA FERRAMENTA, E O QUE ELA CUSTOU
-----------------------------------------------------
Medido: três casos (D-04, D-06, M-07) falharam, em momentos diferentes, por
causa de QUAL das duas ferramentas de busca o modelo escolheu — e as duas davam
respostas diferentes à mesma pergunta:

    fetch_indicator_data            devolvia as séries, sem alinhar anos
    fetch_indicator_across_countries  alinhava o ano, mas só ela

    "quantos pontos separam A de B":  por uma delas, 2023 (correto)
                                      pela outra,   2021 (arrastado pelo país
                                                    pior coberto do mundo)

A correção NÃO foi ensinar o modelo a escolher — duas versões de prompt tentaram
isso e deram 2/3 e 1/3 contra uma base de 0/6. Foi fazer as duas ferramentas
CONCORDAREM no ano (ADR 206), o que remove a consequência da escolha.

PARA A H2a: a taxa de escolha correcta por família é o resultado, com n>=8 e a
variabilidade reportada. E a leitura interessante não é "o modelo acerta X%" —
é se existe alguma família onde a escolha é uma moeda ao ar, porque nessa a
decisão pertence ao servidor.


1. H2c — A DECISÃO DE PROCURAR NÃO É FIÁVEL
--------------------------------------------


Medido no I-06 ("que medidas de adaptação fazem sentido para o delta do
Mekong?" — interpretativa, país no corpus, documento existente):

    1 de 3 corridas: ZERO buscas. Resposta do conhecimento próprio, estado
    `delivered_unverified_content`, zero documentos recuperados — com o
    relatório do Vietname no corpus.

Noutra corrida de 5, o mesmo caso deu 5/5. A taxa de invocação é uma
PROPRIEDADE MEDIDA do modelo, não um pressuposto do desenho — que é exactamente
o que a H2a diz. Reportar com n e variabilidade, nunca como "o agente procura
quando é interpretativa".


2. O QUE DISTINGUE "NÃO PROCUREI" DE "PROCUREI E NÃO HÁ"
--------------------------------------------------------
`_corpus_outcome` tem três saídas desde o início: `not_searched`, `no_coverage`,
`covered`. A distinção existia e NÃO tinha consequência — ambas davam resposta
sem fonte, e só a segunda é um regime (§5.2).

ADR 202 deu-lhe consequência: uma resposta que declara afirmações sem fonte E
nunca abriu o corpus é RECUSADA e devolvida ao modelo. Procurar e não encontrar
continua a ser aceite, com o flag que diz em que a resposta se apoia.

PARA A §7.2: a taxa de ativação do Knowledge Mode tem de ser segmentada em
"procurou e não havia" vs "não procurou". Misturá-las mediria a decisão do
modelo como se fosse cobertura do corpus.


3. O CICLO DE BUSCAS QUE NINGUÉM TRAVAVA
-----------------------------------------
Medido no K-01 (Portugal, fora do corpus): NOVE buscas num só turno, cada uma
com uma formulação diferente, até estourar o MAX_TOOL_ITERATIONS (12) e o turno
sair `degraded` — com o Knowledge Mode a avaliar True nesse mesmo estado. O
regime estava pronto; o turno morria à porta dele.

O caminho que apanha chamadas repetidas compara ASSINATURAS, e a assinatura de
cada query reformulada é nova. Nove assinaturas diferentes para a mesma pergunta
sem resposta, e nenhum resultado vazio dizia ao modelo que o problema não era a
formulação (ADR 184: travão à terceira busca infrutífera).

NOTA DE MEDIÇÃO: "nada de útil" tem duas formas e o primeiro contador só lia
uma. `low_context` significa que houve candidatos e nenhum passou o limiar;
`excerpt_count == 0` sem `low_context` significa que a recuperação não trouxe
nada. Para Portugal é SEMPRE a segunda (zero candidatos), pelo que o contador
ficou cego ao caso exacto que o motivou.


4. A COBERTURA DO CORPUS É UM FACTO, E DECIDE O REGIME
-------------------------------------------------------
Medido (2026-10-02): o corpus cobre SETE países.

    AGO · BRA · CPV · ETH · POL · VNM · ZAF

    e 109 chunks do relatório de síntese marcados com a sentinela `multi`
    (não é um país — contá-la punha um pseudo-país no conjunto, ADR 203)

Cada chunk tem EXACTAMENTE UM valor em `countries`: não há chunks multi-país. O
relatório de síntese, único que cobre dezenas de economias, não lista os países
que discute. CONSEQUÊNCIA: um filtro por país nunca alcança a síntese, e o
material transversal só é alcançável numa busca sem filtro.

Com este facto disponível, a busca sem excertos passa a dizer qual das duas
situações é (ADR 198):
  - sem documento  -> "nenhuma reformulação encontra o que não está lá"
  - com documento  -> "o material existe, esta redação não chegou a ele"

MEDIDO: o K-01 (Portugal) foi de 0/3 para 6/8 com o facto da cobertura; o K-02
(Angola) oscila pela razão que está em H3 — a redação da query, não a cobertura.

LIMITAÇÃO DECLARADA: a regra "se nenhum país da pergunta está no corpus, os
excertos não se entregam" também corta uma pergunta que nomeie um país não
coberto e peça algo que a síntese discuta em geral. É defensável (uma afirmação
sobre Portugal não se sustenta num relatório que não é sobre Portugal) mas é uma
escolha. A alternativa seria a ingestão etiquetar a síntese com os países que
cobre — mudança de ingestão com reindexação.


5. DÍVIDAS DECLARADAS
----------------------
- H2b (escolhida vs forçada) nunca correu: é a metade que mede se a
  seletividade COMPENSA em latência e tokens nas factuais.
- A taxa de invocação por tipo de pergunta não está tabulada com n>=8 por
  família. O I-06 tem 1/3 e 5/5 em corridas diferentes, o que é precisamente o
  intervalo que a H2a tem de reportar em vez de uma média.


6. H2c — OS TRAVÕES DO SERVIDOR, E QUANTAS VEZES DISPARAM
----------------------------------------------------------
Quatro nós de recusa, todos com a mecânica da ADR 73 (o erro volta como
resultado da própria chamada `submit_final_answer` do modelo), mais dois travões
de custo antes do dispatch:

    coverage_retry       um pedido decomposto ficou sem resposta
    calculation_retry    declarou `kind: computed` e não calculou   (ADR 196)
    search_retry         afirmou sem fonte e não abriu o corpus     (ADR 202)
    placeholder_retry    escreveu `{vN}` que o servidor não preenche (ADR 205)
    survey_cap           3 surveys por conversa (~80 chamadas cada)
    corpus_search_cap    3.ª busca infrutífera                      (ADR 184)

MEDIDO na corrida completa v9 (66 casos):

    search_retry      7 disparos
    coverage_retry    4 disparos
    calculation_retry 0
    placeholder_retry 0

Dois a zero NÃO significa que sejam desnecessários: significa que o defeito que
eles apanham não ocorreu nestes 66 turnos. A distinção é a própria H2c, e
reportá-la como "o travão não é preciso" seria confundir ausência de defeito com
ausência de valor.


7. H2d — A FALSIFICAÇÃO QUE JÁ EXISTE
--------------------------------------
A hipótese diz que uma recusa do servidor melhora o resultado mais vezes do que
o piora. **Tem um contra-exemplo medido no primeiro dia.**

O F-01 ("qual é o PIB per capita da Polónia?", que o catálogo não tem) saiu
`degraded` com 14 chamadas de ferramenta. O log mostra a causa:

    15:03:17  search_retry_triggered
    15:04:00  agent_step_cost_budget_exceeded

A recusa disparou numa pergunta NUMÉRICA, e com duas clarificações já gastas não
sobravam iterações para a segunda tentativa. A recusa trocou uma resposta honesta
por `degraded` (ADR 207).

E isto derruba uma afirmação que eu escrevi em TRÊS ADRs: "a resposta submetida
fica em estado, logo a recusa só pode melhorar". Só vale enquanto sobram
iterações. **O custo de uma recusa não é zero**, e é isso que a H2d mede.

MÉTRICA CONCRETA: por nó de recusa, (disparos, turnos que melhoraram, turnos que
pioraram). O denominador existe — `iteration_count` e `terminal_reason` estão no
`question_trace` de cada pergunta.


8. A TAXONOMIA DE ERROS, E OS SEUS EIXOS
-----------------------------------------
Cada código de erro que o sistema emite tem um eixo, e um teste unitário garante
que nenhum fica sem ele — um código sem eixo é invisível à triagem:

    capability      capability_gap
    cost_guard      too_many_surveys · corpus_does_not_cover_this
    infrastructure  api_timeout · llm_timeout · tool_execution_error ·
                    sandbox_error
    agent_protocol  unresolved_indicator_code · unknown_source_tool_call_id ·
                    invalid_region_code · indicator_not_in_catalog ·
                    incomplete_coverage

A distinção que o eixo serve: `agent_protocol` é o modelo a ser corrigido DENTRO
do ciclo e a resposta a sair bem mesmo assim — contá-los como falhas mediria o
sistema a funcionar como desenhado (ADR 102). `capability_gap` é
deliberadamente separado de `sandbox_error`: significa que a análise precisava de
dados que o sistema nunca buscou, e de dentro de um KeyError não se distingue uma
quantidade ausente de uma chave mal escrita.

PARA A §7.2: a distribuição por eixo é o retrato do que falha; a contagem total
não diz nada.
