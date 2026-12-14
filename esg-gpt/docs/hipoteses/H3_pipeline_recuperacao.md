H3 — Ablação do pipeline de recuperação (4 condições)
======================================================
    C0  baseline       RETRIEVAL_MODE=dense   RERANK_ENABLED=false
    C1  + reranker     RETRIEVAL_MODE=dense   RERANK_ENABLED=true
    C2  + híbrido RRF  RETRIEVAL_MODE=hybrid  RERANK_ENABLED=true
    C3  + HyDE         RETRIEVAL_MODE=hybrid  RERANK_ENABLED=true  HYDE_ENABLED=true

Estado: a ablação das 4 condições NUNCA foi corrida. Os números abaixo são sobre
o COMPORTAMENTO do reranker em C1+ e saíram do conjunto de DESENVOLVIMENTO.


1. O RERANKER PENALIZA A PERGUNTA EM PROSA — MEDIDO
----------------------------------------------------
O achado mais forte desta sessão para a H3, e é uma propriedade do pipeline, não
uma instabilidade.

MÉTODO: a mesma pergunta do caso K-02 ("Que papel tiveram os regimes políticos
na política ambiental de Angola?"), filtrada a AGO, em quatro formulações.
Mede-se o top-1 do cross-encoder (`mmarco-mMiniLMv2-L12-H384-v1`).
LOW_CONTEXT_THRESHOLD = 0.55.

    0.3779   "Que papel tiveram os regimes políticos na política ambiental..."   pt
    0.5354   "What role did political regimes play in Angola's environmental..."  en
    0.9891   "Angola política ambiental governação instituições regimes"          termos
    0.9998   "Angola climate environment governance institutions policy history"  termos

NAS QUATRO, o documento recuperado é o MESMO e é o certo: `ccdr_angola_2022.pdf`.
A recuperação não falha. O que muda é a pontuação do par (query, excerto).

    A pergunta em prosa pontua 0.38; a mesma pergunta em palavras-chave, 0.99.
    O limiar está no MEIO dessa diferença.

A formulação inglesa falha por 0.015 — a distância entre `grounded` e
`knowledge_mode` nesse caso é um centésimo e meio.


2. A TRADUÇÃO NÃO É A FONTE DA VARIAÇÃO
----------------------------------------
Hipótese inicial: `RERANK_TRANSLATE` traduz a query antes de pontuar (ADR 168) e
é uma chamada ao LLM, logo não determinística. MEDIDO com a mesma pergunta, 5x:

    tradução:  4x "...in the environmental policy of Angola?"
               1x "...in Angola's environmental policy?"
    score:     4x 0.3779      1x 0.3384       (low_context=True nas CINCO)

A tradução varia uma vez em cinco e move o score 0.04 — irrelevante, porque
ambos reprovam. HIPÓTESE REJEITADA.

A variação entre corridas do sistema vem de UMA só fonte: como o MODELO decide
redigir a query que passa à ferramenta. Não é ruído do reranker nem da tradução.


3. CONSEQUÊNCIA PARA O DESENHO (e o que NÃO se fez)
----------------------------------------------------
Não se mexeu no limiar de 0.55, e deliberadamente: nenhum valor separa 0.38 de
0.99 para a mesma pergunta e o mesmo documento. O problema não é onde a barra
está — é que a barra mede a redação da query, não a cobertura do tema.

Também não se mexeu na regra da ADR 158 (não entregar excertos fracos com um
aviso de que são fracos). A correção foi pelo lado do FACTO: dizer ao modelo que
o corpus TEM um relatório daquele país e que a redação não chegou a ele (ADR
198), o que o empurra para a forma que pontua 0.99.

PARA A TESE: isto é um resultado de C1 (a condição com reranker). O par
"Recall@10 do estágio 1" vs "Recall@3 pós-rerank" tem de ser lido com a nota de
que a segunda depende da redação da query, e a redação é decidida pelo modelo —
não pelo pipeline.


4. O QUE A MEDIÇÃO REJEITOU (H3)
---------------------------------
DIVERSIFICAÇÃO DE DOCUMENTOS (2026-09-30): forçar os excertos finais a vir de
documentos distintos, para uma pergunta não ficar refém de um relatório.

    Recall@3   0.708  ->  0.658

Rejeitada: a diversificação troca um excerto bom por um pior de outro
documento. O `scripts/thesis/measure_document_diversity.py` fica no repositório — a
medição vale como resultado negativo da H3.


5. O ESTÁGIO 1 PESQUISAVA NA LÍNGUA DA PERGUNTA — MEDIDO (2026-10-26)
----------------------------------------------------------------------
Isto REFINA a secção 1, que concluiu "a recuperação não falha". Essa conclusão
foi verificada ao nível do DOCUMENTO e está certa aí. Ao nível do CHUNK falha.

MÉTODO: caso T-04, "Porque é que a taxa de desemprego da Polónia é tão baixa?",
filtrada a POL, estágio 1 com top_k=10. Compara-se a língua da consulta do
ESTÁGIO 1 (a pontuação do reranker é sempre feita em inglês, ADR 168).
Conjunto de DESENVOLVIMENTO. LOW_CONTEXT_THRESHOLD = 0.55.

    consulta pt   estágio 1 HÍBRIDO   rerank 0.091   excerto que responde AUSENTE
    consulta pt   estágio 1 DENSO     rerank 0.816   excerto que responde POSIÇÃO 1
    consulta en   estágio 1 HÍBRIDO   rerank 0.816   presente
    consulta en   estágio 1 DENSO     rerank 0.816   presente

O documento é o mesmo nas quatro (`ccdr_poland_2024.pdf`), como na secção 1. O
CHUNK não: o que responde — "Labor shortage is measured as the share of managers
reporting that a shortage of labor limits production" — não entra no top-10 do
estágio 1 quando a consulta vai em português E o modo é híbrido.

MECANISMO, isolado pela linha 2 da tabela:

    o índice DENSO é multilingue (text-embedding-3-small): encontra o excerto
    com a pergunta em português, à primeira posição;

    o ramo ESPARSO não pode ser: BM25 com termos portugueses contra um corpus
    inglês devolve lixo — mas devolve-o com posição 1, 2, 3...;

    o RRF funde POSIÇÕES, não pontuações. Os 40 irrelevantes do ramo esparso
    empurram o acerto denso para fora do top-10, e o reranker só vê o top-10.

    >> O MODO HÍBRIDO É PIOR DO QUE O DENSO SOZINHO NUMA PERGUNTA NÃO-INGLESA.
       0.091 contra 0.816, mesma pergunta, mesmo filtro, mesma janela.

Determinístico: 4 repetições deram 0.091, 0.091, 0.091, 0.094. Não é a variância
da tradução (já rejeitada na secção 2) nem do HyDE, que está desligado.

CORREÇÃO (ADR 257): traduzir a consulta do estágio 1, sob o mesmo interruptor
`RERANK_TRANSLATE` que a pontuação — para que desligá-lo devolva as duas pontas
ao estado anterior de uma vez, e a condição de ablação continue a existir. A
tradução já era paga na mesma função; faltava usá-la onde os candidatos são
ESCOLHIDOS e não só onde são pontuados.

Efeito, sobre as perguntas em bruto do conjunto de DESENVOLVIMENTO:

    T-04 (pt)   0.095 knowledge  ->  0.815 grounded
    K-02 (pt)   0.378 knowledge  ->  0.602 grounded
    I-03 (en)   0.624 grounded   ->  inalterado
    K-03 (en)   0.508 knowledge  ->  inalterado

Os dois ingleses como CONTROLO: não se movem, e não podiam, porque traduzir uma
pergunta inglesa devolve-a tal como está. É isso que mostra que o efeito é da
língua e não de ter mexido no pipeline.

CONFIRMADO em corrida repetida (2026-10-26), 4 casos x 3 execuções = 12, zero
não avaliadas:

    I-03   3/3    grounded, grounded, grounded
    K-02   3/3    grounded, grounded, grounded      (era 2/3)
    K-03   3/3    grounded, grounded, grounded
    T-04   2/3    grounded, grounded, numeric

    >> ZERO resultados `knowledge_mode` em 12 execuções. Antes da correção, o
       T-04 e o K-02 caíam lá. n=12 para esta afirmação, acima do n>=8 da
       regra 5 do README.

A falha que resta no T-04 MUDOU DE CAUSA: já não é o portão, é o
`search_esg_documents` não ter sido chamado — o agente respondeu `numeric` sem
procurar. Isso é H2a (a fiabilidade da seletividade), não H3, e tem secção
própria no H2.

PARA A TESE: isto não é só um defeito corrigido, é um RESULTADO da H3. `hybrid`
é a única variável entre C1 e C2, e a C2 degrada em perguntas não-inglesas por
um mecanismo agora conhecido — a fusão por posições com um ramo lexical cego à
língua. Duas consequências de desenho:

    (a) a ablação C0..C3 tem de ser corrida DEPOIS desta correção, ou mede um
        defeito em vez da técnica;
    (b) a C2 merece ser reportada nas duas variantes (consulta na língua vs
        traduzida), porque a diferença é o resultado.

6. O LIMIAR NÃO É O QUE A DOCUMENTAÇÃO DIZ, E OS SEUS PONTOS DE CALIBRAÇÃO SÃO CASOS DO DATASET
------------------------------------------------------------------------------------------------
Duas correções de facto, encontradas a investigar a secção 6 (2026-10-26).

O `CLAUDE.md` e a proposta descrevem o portão do Knowledge Mode como
"reranker < 0.4 E risco de recall alto". O implementado é
`LOW_CONTEXT_THRESHOLD = 0.55`. A documentação está velha; o número certo tem
calibração registada no ADR 168.

E o limiar não deixa cair excertos: o `retrieve` devolve-os sempre com uma flag,
e é o `search_esg_documents` que os descarta quando ela está levantada —
deliberadamente (ADR 158). Zero excertos é o que leva ao Knowledge Mode, logo o
portão É o limiar de 0.55, a operar por esvaziamento.

CIRCULARIDADE A DECLARAR: medidos hoje, o I-03 dá 0.624 e o K-03 dá 0.508 —
exactamente os dois números com que o ADR 168 calibrou o 0.55 ("a pior pergunta
COM resposta dá 0.624 e a melhor SEM resposta dá 0.508"). Usar esses dois casos
para testar o limiar que eles próprios definem não mede nada. Qualquer
afirmação sobre o limiar tem de vir de casos fora do par de calibração.

7. O QUE AINDA NÃO ESTÁ MEDIDO
-------------------------------
- As 4 condições (C0..C3) nunca correram. É a H3 propriamente dita.
- Recall@10 / Recall@3 / MRR por condição: só existem para a configuração
  corrente.
- Os chunks-ouro estão anotados apenas no conjunto de DESENVOLVIMENTO, e as
  interpretativas do retido não os levam por desenho (anotá-los obrigaria a
  olhar para o que a nossa recuperação devolve, o que contaminaria o retido).
  Limitação já declarada nas ADR 159/165.
