H2 — A recuperação como FERRAMENTA que o agente invoca
=======================================================
H2a: a seletividade é fiável? (taxa de invocação por tipo de pergunta)
H2b: a seletividade compensa? (escolhida pelo agente vs forçada em todas)

Estado: H2b nunca foi corrida (exige as duas configurações do mesmo grafo). Os
números abaixo são sobre H2a — a FIABILIDADE da decisão de procurar — e saíram
todos do conjunto de DESENVOLVIMENTO.


1. A DECISÃO DE PROCURAR NÃO É FIÁVEL, E ISSO É O RESULTADO DA H2a
-------------------------------------------------------------------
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
