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
documento. O `scripts/measure_document_diversity.py` fica no repositório — a
medição vale como resultado negativo da H3.


5. O QUE AINDA NÃO ESTÁ MEDIDO
-------------------------------
- As 4 condições (C0..C3) nunca correram. É a H3 propriamente dita.
- Recall@10 / Recall@3 / MRR por condição: só existem para a configuração
  corrente.
- Os chunks-ouro estão anotados apenas no conjunto de DESENVOLVIMENTO, e as
  interpretativas do retido não os levam por desenho (anotá-los obrigaria a
  olhar para o que a nossa recuperação devolve, o que contaminaria o retido).
  Limitação já declarada nas ADR 159/165.
