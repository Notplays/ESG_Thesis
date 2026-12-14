H2 — O servidor consegue corrigir o uso das ferramentas pelo agente?
===================================================================
Reformulada DUAS vezes em 2026-10-02/03 (ADR 208, 214). A primeira versão era "a
recuperação como ferramenta que o agente invoca" — uma pergunta sobre UMA
ferramenta de catorze. A segunda acrescentou "taxa de escolha correcta da
ferramenta", e o utilizador recusou-a com o argumento certo:

    O que é que isso falsifica? Se a resposta depende da ferramenta escolhida, é
    um defeito do nosso desenho a corrigir; se não depende, está bem. Nenhum dos
    dois resultados diz nada sobre arquitecturas agentic — mede se NÓS
    desenhámos bem a superfície, e isso já tem resposta na proposta.

O que sobrevive ao teste tem um fio comum: as três são sobre CONTROLO DO LADO DO
SERVIDOR sobre um ciclo agentic. O agente decide que ferramentas chama e quantas
vezes; o servidor pode constrangê-lo, e a pergunta é se constranger ajuda ou só
trunca.

    H2a  recuperação escolhida pelo agente vs forçada  (a única comparação de
         configuração; era a H2b)
    H2b  ciclos limitados: chamadas por turno, repetições infrutíferas, e se um
         travão salva o turno ou o corta antes de convergir
    H2c  recusa e recuperação: quando o servidor devolve a resposta, quantas
         vezes a tentativa seguinte melhora em vez de gastar o orçamento que a
         própria correção precisa

Instrumentação: JÁ EXISTE. `tools_invoked`, `tool_failures`, `iteration_count` e
`terminal_reason` por pergunta, mais quinze eventos de auditoria.

O que SAIU, e para onde foi: a taxa de escolha de ferramenta deixa de ser
hipótese. A evidência que lhe pertencia — três casos a oscilar entre duas buscas
que davam respostas diferentes — passa a ser o que justifica a ADR 206 (fazer as
duas concordar), que é engenharia e está no lugar certo.


0. O QUE A ESCOLHA DE FERRAMENTA CUSTOU (contexto da ADR 206, já não hipótese)
------------------------------------------------------------------------------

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


9. H2b — O PAR (RESPOSTA REJEITADA, RESULTADO) E COMO SE JULGA
---------------------------------------------------------------
O instrumento (ADR 215) classifica cada recusa em três resultados, por factos:

    rewritten       a resposta final difere da rejeitada — o modelo atendeu
    unchanged       voltou a submeter o mesmo texto
    cost_the_turn   o turno acabou em `degraded`/`terminal_reason`

O campo diz `rewritten` e NÃO "melhorou", deliberadamente: se a reescrita ficou
melhor é o avaliador que o diz, com a asserção do caso. Chamar-lhe melhoria era o
servidor a classificar a qualidade do seu próprio efeito.

DECISÃO DO UTILIZADOR (2026-10-03): a melhoria é julgada CASO A CASO, por
inspeção, com a prova registada — e não por um retrato automático do estado antes
da recusa. Tem precedente: 11 dos 43 casos de comportamento do retido já são
`judged` pela mesma razão (não há campo no servidor que os decida). O custo
declarado: a taxa de melhoria da H2b é uma anotação com prova, não uma medição
automática, e a tese tem de o dizer assim.

PRIMEIRAS TRÊS OBSERVAÇÕES (6 turnos, 3 casos, 2026-10-03):

  I-06   MELHOROU.   tools: submit → search_esg_documents → submit
                     A primeira submissão não tinha busca nenhuma, e o caso
                     exige `expected_documents: [ccdr_vietnam_2022.pdf]`: teria
                     falhado por construção. A recusa converteu uma falha numa
                     passagem.

  F-01   PIOROU.     A recusa disparou numa pergunta numérica cujo pedido é
                     genuinamente inservível. Consumiu as iterações que
                     faltavam e trocou uma resposta honesta por `degraded`
                     (ADR 207).

  D-02   INÚTIL.     Duas recusas (marcador e busca, iterações 5 e 6), as duas
                     atendidas com reescrita, e o caso continuou a falhar pelos
                     mesmos motivos.

A FORMA que o resultado vai ter, já visível: não "as recusas funcionam" nem "não
funcionam", mas uma distribuição por mecanismo. E a leitura que se desenha, a
confirmar ou desmentir no retido:

    uma recusa AJUDA quando remove uma causa      (o I-06 não tinha procurado)
    e PREJUDICA quando só gasta orçamento         (o F-01 não tinha nada a corrigir)


10. A VARIÂNCIA ENTRE CORRIDAS, MEDIDA — E O QUE OBRIGA (2026-10-26)
--------------------------------------------------------------------
A medição mais consequente desta sessão, e não motivou decisão nenhuma no
sistema: é um facto sobre o OBJETO que se está a medir.

MÉTODO: duas corridas completas do conjunto de DESENVOLVIMENTO (80 casos),
MESMO código, mesmas versões de prompt, mesmo modelo. Comparadas caso a caso.

    casos que mudaram de lado entre as duas corridas       15 de 80
    passavam -> falham (sem nada ter mudado)               D-05, I-03, M-10, T-04
    falhavam -> passam (sem terem sido corrigidos)         D-09, F-01, K-02, M-09, T-05
    falham nas DUAS                                        1  (M-08)

Depois, os onze instáveis a n=3 cada (33 execuções, zero não avaliadas):

    3/3   D-05, D-09, I-03, M-08, K-03      nunca estiveram quebrados
    2/3   M-09, T-04, K-02
    1/3   M-10, T-05
    0/3   F-01                              o único defeito sistemático

CONSEQUÊNCIAS, e são para as três hipóteses:

1. UM RESULTADO DE UMA CORRIDA NÃO É UM RESULTADO. Cinco casos "corrigiram-se"
   sozinhos entre as duas corridas. Se os números de H1/H2/H3 vierem de uma
   passagem, um arguente que peça repetição desfaz a afirmação com uma pergunta.
   Isto é o que torna o McNemar EMPARELHADO da §7.3 obrigatório e não uma
   formalidade: a comparação tem de ser do mesmo caso entre condições, nunca de
   taxas agregadas de corridas diferentes.

2. A TAXA POR CASO É QUE SE REPORTA, com o n ao lado. `evals/run_full.py
   --repeat N` já o imprime, e a docstring do parâmetro antecipava este achado.

3. CORRIGIR UMA FALHA DE UMA CORRIDA É AJUSTAR A RUÍDO. Regra adotada
   (ADR 254): uma correção só se declara correção se sobreviver a corridas
   repetidas. Primeiro caso em que a regra poupou trabalho em vez de o criar: eu
   tinha recomendado uma investigação ao ano errado do D-09, e a taxa de 3/3
   cancelou-a.

4. A VARIÂNCIA TEM UMA FONTE CONHECIDA e já estava registada na secção 2 deste
   ficheiro: como o MODELO redige a `query` que passa ao `search_esg_documents`.
   Não é ruído do reranker nem da tradução, os dois já rejeitados.

HIGIENE DE MEDIÇÃO, aprendida à força: duas corridas em PARALELO contra o mesmo
deployment produzem 429 do provedor e uma corrida inteira sem valor — foi o que
gerou um 0/10 que me levou a desconfiar de correções que estavam boas. Uma
corrida de cada vez, e o `nao_avaliado = provider_rate_limit` do ADR 244 é que
distingue "a nossa quota" de "a fonte em baixo".



O PLANO DE MEDIÇÃO DA H2 (decidido 2026-11-05, antes de correr)
================================================================

O SUBCONJUNTO, e porque não é o dataset inteiro. A H1 é sobre NÚMEROS e vive na
metade numérica (20 casos); a H2 é sobre RECUPERAÇÃO, e as perguntas que
exercitam o corpus estão na metade de COMPORTAMENTO. Correr só a metade
numérica — que é o atalho natural depois de a H1 estar montada — deixava a H2a
sem medição e a H2b só com o lado do custo.

Mas não são precisas as 62. Precisas são as 13 interpretativas, que são as
únicas perguntas que o corpus responde, mais factuais que sirvam de contraste e
de controlo numérico. 23 casos:

    --ids I-01,I-02,I-03,I-04,I-05,I-06,I-07,I-08,I-09,I-10,K-01,K-02,K-03,\
          L-01,L-02,L-03,L-04,L-05,L-06,L-07,L-08,L-09,L-10

    13 interpretativas  — groundedness (H2b) e "devia buscar" (H2a)
    10 lookups          — latência e tokens (H2b) e "NÃO devia buscar" (H2a),
                          com exatidão numérica como controlo que não deve
                          degradar em nenhuma configuração (§7.1)

OS DOIS BRAÇOS. `FORCE_RETRIEVAL=false` (seletivo, o que serve pedidos) contra
`FORCE_RETRIEVAL=true` (forçado). Uma variável só — ver ADR 261 para porque não
há nó novo nem campo novo no estado.

A ECONOMIA QUE ISTO TEM, e vale dizê-la: a H2a sai da MESMA corrida do braço
seletivo. A taxa de invocação por tipo de pergunta lê-se da lista `tools` de
cada corrida, que o arnês já guarda (ADR 182) — não é uma medição à parte, é
uma leitura diferente da mesma. Logo a H2 custa duas corridas, não três.

O QUE CADA UMA RESPONDE:

    H2a  a seletividade é fiável?
         taxa de invocação do `search_esg_documents` por tipo, com n
         repetições e variabilidade reportada — a decisão é do modelo e não é
         determinística, pelo que a taxa é um RESULTADO e não um pressuposto.
         Lida do braço seletivo.

    H2b  a seletividade compensa?
         groundedness nas interpretativas (McNemar emparelhado) e latência +
         tokens nas factuais (bootstrap IC95%), pelo `scripts/thesis/compare_arms.py`.
         O custo é a pergunta central: o braço forçado paga recuperação em
         perguntas que não a precisam, e é esse o preço da alternativa.

O QUE FICA DE FORA, declarado: as 39 restantes de comportamento (metadados,
adversariais, multi-turno, fora de âmbito) não entram na H2. Não medem
recuperação — medem o resto do sistema, e é a corrida completa das 82 que as
cobre, quando houver razão para a pagar.
