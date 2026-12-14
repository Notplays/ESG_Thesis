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

CORRIGIDO EM 2026-10-12, NO MESMO DIA. Estas seis línguas foram escolhidas à mão,
e a conclusão que daqui tirei — "a ponte semântica funciona" — não sobreviveu a
ser medida a sério. Ver a secção 6: com 3 indicadores × 47 línguas, resolvem
76/141 (54%), com nove línguas a zero em três. Não é preciso traduzir o catálogo,
isso mantém-se; mas a ponte não se aguenta sozinha fora de um punhado de línguas.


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
`scripts/thesis/multilingual_resolution_eval_results.json` (en/es/fr/it/pt — ja e ar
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

NÃO PERMITE: afirmar taxas de sucesso por língua numa PERGUNTA REAL. As 141
medições são sobre a RESOLUÇÃO DO INDICADOR com três frases curtas, não sobre
responder a uma pergunta — não dizem nada sobre o resto do turno (a escolha de
país, o cálculo, a prosa da resposta). Três indicadores também não são o
catálogo: o melhor dos três resolve 36/47 e o pior 19/47 sem tratamento, pelo que
a escolha de outros três daria outros números. "47 línguas suportadas" é uma afirmação sobre
as MENSAGENS do sistema estarem traduzidas e a deteção as reconhecer — não sobre
a qualidade das respostas nessas línguas.


6. A MEDIÇÃO A SÉRIO: 3 INDICADORES × 47 LÍNGUAS
--------------------------------------------------
As secções 1 a 4 usaram línguas escolhidas à mão e um conjunto de 80 casos em
cinco línguas latinas. Isto alarga a todas as línguas suportadas.

MÉTODO: três indicadores com nomes muito diferentes entre si — `forest area`,
`access to electricity`, `greenhouse gas emissions per capita` — com a frase
traduzida para cada uma das 47 línguas por uma passagem de LLM, e o top-1 do
patamar semântico comparado com o código esperado. 141 medições.
Script: `scripts/thesis/eval_semantic_bridge.py`. Data: 2026-10-12.

RESSALVA: as frases são traduzidas por `gpt-5-mini`, não por falantes nativos.
Não é circular — quem traduz e quem resolve (`text-embedding-3-small`) são
modelos diferentes — mas uma tradução má conta como falha de resolução, o que
SOBRESTIMA o erro em vez de o esconder.

SEM TRATAMENTO NENHUM:

    76/141 (54%) resolvem para o indicador certo
    10 línguas 3/3    bs de en es hr ja no pt sr zh
     9 línguas 0/3    bn el ga hi is mr ta te ur
    escrita latina    54/87 (62%)
    escrita não-latina 22/54 (41%)
    pontuação média dos CERTOS  0.410   <- ABAIXO do limiar de 0.45
    pontuação média dos ERRADOS 0.234

O número que mais diz é a média dos certos ficar abaixo do limiar: mesmo quando o
sistema acerta, não tem confiança para o servir. Só 30 das 141 passavam sem
clarificação.

E depende do indicador, não só da língua: `access to electricity` resolve 36/47,
`greenhouse gas emissions per capita` 21/47, `forest area` 19/47.


7. DUAS CAMADAS, E QUAL APANHA MAIS — MEDIDO
----------------------------------------------
A correção (ADR 228) tem duas camadas que custam coisas diferentes.

CAMADA 1 — o esquema pede a menção EM INGLÊS. Quem escreve a menção é o modelo
do orquestrador, que já leu a pergunta e é multilingue: pedir-lhe a frase em
inglês custa ZERO chamadas. Medido em doze línguas, com e sem a instrução:

    SEM instrução   4/11 em inglês
    COM instrução  11/11 — e todas exactamente "forest area"

Inclui japonês, árabe, chinês, grego, hindi, tâmil, islandês e urdu.

CAMADA 2 — a rede. Se o top-1 não clarear o limiar, traduz-se a menção para
inglês e procura-se outra vez, ficando com o melhor dos dois. O gatilho é a
PONTUAÇÃO e não a língua: o detetor erra numa frase de duas palavras — "forest
area", já inglês, é detetado como ROMENO — e traduzir por palpite pagaria uma
chamada em quase todas as resoluções.

O EFEITO, sobre as mesmas 141 menções LOCALIZADAS (o pior caso: em produção a
camada 1 faz chegarem já em inglês):

    |                     | acertos    | servidos sem perguntar | ERRADOS servidos |
    | sem tratamento      | 76 (54%)   |   30                   |        3         |
    | traduzir SEMPRE     | 136 (96%)  |  141                   |        5         |
    | as duas camadas     | 131 (93%)  |  132                   |        4         |

QUAL APANHA MAIS, dada uma menção localizada:

    resolve sem traduzir (camada 1 basta)   27
    só com a tradução (camada 2 salva)     101
    nenhuma das duas                        13

A tradução faz quase todo o trabalho QUANDO a menção chega localizada. Em
produção isso quase não acontece, porque a camada 1 mede 11/11 — as duas
medições dizem coisas diferentes e as duas são verdadeiras: a camada 1 é a que
mais apanha em uso normal e não custa nada; a camada 2 é a que mais apanha
quando a primeira falha, e é por isso que vale mantê-la.

CUSTO DECLARADO: três casos que acertavam passaram a errar (`ro`, `sl`, `sq`), e
os errados servidos subiram de 3 para 4 em 141. Ficar com o melhor dos dois
resultados limita o dano mas não o elimina — uma tradução má é uma resolução má.
