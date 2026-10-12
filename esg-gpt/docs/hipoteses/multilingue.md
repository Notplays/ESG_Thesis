Multilingue — o que o sistema realmente faz fora do inglês
===========================================================

Estado: NÃO é uma hipótese. A H4 foi retirada da proposta, pelo que nada aqui é
testado contra uma previsão. É uma PROPRIEDADE medida do sistema, guardada aqui
porque a arquitetura a afirma (47 línguas suportadas) e os números dizem uma
coisa mais estreita do que essa afirmação sugere.

Tudo abaixo vem do conjunto de DESENVOLVIMENTO.


1. A PONTE SEMÂNTICA ENTRE LÍNGUAS FUNCIONA — MEDIDO
-----------------------------------------------------
O catálogo de indicadores está inteiramente em INGLÊS e não é traduzido. A
pergunta é embebida com o mesmo modelo (`text-embedding-3-small`) e procurada
contra ele.

MÉTODO: a mesma pergunta — "área florestal" — em seis línguas, contra a coleção
`indicator_metadata`. Mede-se o top-1 do patamar semântico da cascata.
Data: 2026-10-12. n=1 por língua (é uma propriedade determinística do modelo de
embedding, não uma amostra de comportamento).

    0.660   "forest area"            en    AG.LND.FRST.ZS   correcto
    0.547   "área florestal"         pt    AG.LND.FRST.ZS   correcto
    0.518   "森林面積"                 ja    AG.LND.FRST.ZS   correcto
    0.447   "Waldfläche"             de    AG.LND.FRST.ZS   correcto
    0.336   "مساحة الغابات"           ar    AG.LND.FRST.ZS   correcto
    0.533   "superficie forestale"   it    AG.LND.PFLS.HA   quase (perda de floresta primária)

O indicador está CERTO em cinco das seis línguas, incluindo japonês e árabe,
contra um catálogo que não tem uma palavra nessas línguas. O que varia não é o
acerto — é a CONFIANÇA, e varia por língua de forma sistemática.

Este é o resultado positivo da secção, e é forte: não é preciso traduzir o
catálogo.


2. O PATAMAR LEXICAL É INÚTIL FORA DO INGLÊS — MEDIDO
------------------------------------------------------
A cascata tem dois patamares: lexical (fuzzy) primeiro, semântico a seguir.

MÉTODO: as mesmas frases, contra o patamar lexical. Mesma data.

    0.909   "forest area"            en    AG.LND.FRST.ZS   correcto
    0.643   "área florestal"         pt    NV.AGR.TOTL.ZS   ERRADO (agricultura, % do PIB)
    0.564   "superficie forestale"   it    EN.MAM.THRD.NO   ERRADO (mamíferos ameaçados)
    0.500   "Waldfläche"             de    EG.FEC.RNEW.ZS   ERRADO (energia renovável)
    0.000   "森林面積"                 ja    —                nada

Fora do inglês, o patamar lexical acerta em zero de quatro e devolve indicadores
sem relação nenhuma com a pergunta. Não é neutro: pontua 0.564 num indicador de
mamíferos ameaçados para uma pergunta sobre florestas.

A cascata só funciona noutras línguas porque o patamar semântico a apanha a
seguir. É uma propriedade a declarar, não um defeito a esconder.


3. O LIMIAR ESTAVA CALIBRADO PARA INGLÊS — MEDIDO, E CORRIGIDO
---------------------------------------------------------------
Consequência directa de (1): se o mesmo acerto vale 0.66 em inglês e 0.45 em
alemão, um limiar único calibrado em inglês rejeita respostas certas noutras
línguas.

MÉTODO: varrimento do `SEMANTIC_FLOOR_THRESHOLD` sobre os 80 casos de
`scripts/multilingual_resolution_eval_results.json` (en/es/fr/it/pt — ja e ar
não estão neste conjunto). Para cada limiar conta-se o que o sistema resolve
sozinho, quantos desses estão ERRADOS, e quantos acertos vão a clarificação sem
necessidade.

    limiar   resolve   ERRADOS servidos   certos que perguntam à toa
     0.55         9           0                      52
     0.50        32           0                      29
     0.45        44           0                      17
     0.40        57           1                       5

Com o limiar de 0.55, 52 dos 80 casos resolviam-se correctamente e o sistema
perguntava na mesma. Adotado 0.45 (ADR 227): é o último ponto com ZERO
indicadores errados servidos em silêncio.

O 0.40 não foi adotado apesar de deixar só 5 perguntas desnecessárias: serve um
indicador errado sem perguntar, e é isso que o resto do desenho existe para
impedir.


4. O EFEITO NO COMPORTAMENTO DO TURNO — MEDIDO, n=1 POR LÍNGUA
---------------------------------------------------------------
MÉTODO: oito perguntas de lookup simples, uma por língua, pelo arnês de
avaliação. ANTES da correcção do limiar. Indicativo, não resultado — n=1.

    pt, fr    verified
    en        delivered_low_confidence
    es, de    answered_without_values     (não resolveu o indicador)
    it, ja    degraded                    (esgotou as 16 iterações)

O mecanismo do `degraded` ficou visível no traço do caso italiano: o
`resolve_indicators_in_question` foi chamado TRÊS vezes, houve uma clarificação,
uma busca no corpus, e onze iterações gastas. Uma resolução que não clareia o
limiar não falha de uma vez — faz o modelo tentar outra vez, e o custo aparece
como esgotamento do orçamento.

DEPOIS da correcção, seis perguntas pela API: as seis responderam inteiramente
numa só língua (prosa, moldura da clarificação, opções, dica e rodapé). O
japonês passou a resolver sozinho (`verified`, 68.353%); o árabe passou a
oferecer o indicador certo como PRIMEIRA opção, onde antes não era sequer
candidato (0.336 < 0.40, o limiar de candidatura).


5. DUAS CAUSAS DE RESPOSTA BILINGUE — MEDIDAS E CORRIGIDAS
------------------------------------------------------------
Observadas em uso real a 2026-10-12, ambas em ADR 226.

(a) CICLO DE REALIMENTAÇÃO NA DETEÇÃO. O detetor junta a janela de histórico
quando a mensagem tem menos de 20 caracteres, e a janela levava os turnos do
ASSISTENTE. Medido:

    "o segundo"  sem contexto                        -> pt
    "o segundo"  com duas opções NOSSAS em italiano  -> it

Uma deteção errada escrevia as opções nessa língua, elas entravam no histórico, e
a mensagem curta seguinte era detetada a partir do nosso próprio output.
Corrigido: só os turnos do utilizador contam como prova.

(b) A MOLDURA DA CLARIFICAÇÃO NUNCA FOI TRADUZIDA. O cliente caía num texto fixo
em português — sempre, em qualquer língua — porque o contrato não tinha campo
para ela. Duas chaves novas nas 47 línguas, enviadas pelo servidor.


O QUE ISTO PERMITE AFIRMAR, E O QUE NÃO PERMITE
------------------------------------------------
PERMITE: que a resolução de indicadores atravessa línguas sem traduzir o
catálogo, com o acerto a manter-se e a confiança a cair de forma sistemática; e
que o limiar único era a causa da degradação fora do inglês, com a calibração
medida sobre 80 casos.

NÃO PERMITE: afirmar taxas de sucesso por língua. O conjunto de 80 cobre cinco
línguas latinas; o japonês e o árabe têm n=1 cada, e as outras 40 línguas
suportadas não têm medição nenhuma. "47 línguas suportadas" é uma afirmação sobre
as MENSAGENS do sistema estarem traduzidas e a deteção as reconhecer — não sobre
a qualidade das respostas nessas línguas.
