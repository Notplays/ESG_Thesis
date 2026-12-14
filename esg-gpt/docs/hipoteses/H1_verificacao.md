H1 — A arquitetura com tool-calling verificado compensa?
=========================================================
H1a (1)->(2) o efeito dos DADOS · H1b o efeito do CÁLCULO (sandbox) ·
H1c (2)->(3) o efeito da VERIFICAÇÃO. Escada da §7.4.

O que a avaliação ainda NÃO tem: a escada corrida. As três condições existem por
flag, e os números abaixo são sobre o MECANISMO da condição (3) — não sobre a
comparação entre condições.


1. A DISTINÇÃO QUE A H1c TEM DE MEDIR
--------------------------------------
Medido repetidamente nesta sessão, e é o achado conceptual mais importante:

    O número na resposta está SEMPRE certo na condição (3). O que pode estar
    errado é a FRASE à volta dele.

A construção (modelo escreve `{vN}` + uma morada; servidor lê o valor) torna um
número inventado impossível. Não torna impossível uma afirmação falsa feita com
um número verdadeiro. Exemplos medidos, todos entregues com estado `verified`
antes das correções:

  - "a Polónia produz 55.881 pontos percentuais mais ... que a África do Sul"
    -> 55.881 é o valor da PRÓPRIA Polónia; a direção está invertida (81.6 vs 60.1)
  - "348.195 Mt CO2e por milhão de US$"
    -> 348.195 são as emissões TOTAIS; o rácio calculado era 0.000379
  - "5.785 na Polónia e 5.785 no Vietname"
    -> a Polónia tem 9.524; o mesmo valor em dois países é uma morada repetida

CONSEQUÊNCIA PARA A TESE: reportar "0 números inventados" é verdadeiro e
insuficiente. A H1c precisa de duas métricas, não uma:
    (a) exatidão NUMÉRICA — a construção garante-a por desenho;
    (b) exatidão da AFIRMAÇÃO — e esta precisa de deteção própria.


2. OS MECANISMOS DE (b), E O QUE CADA UM APANHA
------------------------------------------------
Todos estruturais: contagem e comparação, sem vocabulário por língua e sem um
LLM a julgar. Foi essa a condição para reabrir a ADR 174, que removera as
verificações de prosa por falta de evidência.

  ADR 169  desvio material        o valor declarado != o endereçado, e não é
                                  arredondamento. Taxa base medida: 7 desvios
                                  em 820 turnos, 3 etiquetados `verified`.
  ADR 190  frase de N países      uma frase que nomeia N países não pode
                                  assentar em menos de N números, a não ser que
                                  o número SEJA a relação (vindo de cálculo).
  ADR 193  rácio não citado       existe um `run_analysis` normalizado no turno
                                  e nenhuma citação o endereça.
  ADR 194  kind measured/computed a citação diz o QUE o número é; o servidor
                                  confronta-o com a morada e repara quando o
                                  turno tem um só cálculo.
  ADR 201  morada repetida        dois marcadores que resolvem para o MESMO
                                  valor em países distintos.
  ADR 205  marcador sem valor     um `{vN}` que o servidor não preenche chega
                                  ao leitor como buraco — inclui a citação que
                                  existe e NÃO resolve.


3. O DEFEITO DE LÍNGUA QUE INVALIDAVA UMA VERIFICAÇÃO INTEIRA
--------------------------------------------------------------
Medido (2026-10-02): os nomes de país localizados vêm em português do BRASIL
("Polônia", "Vietnã") e o sistema responde em português europeu ("Polónia",
"Vietname"). A comparação por substring falhava em silêncio.

    _countries_named_in("... na Polónia e ... no Vietname", {POL,VNM}, "pt")
      -> {"VNM"}      (e só por "Vietnam" em inglês ser substring de "Vietname")

CONSEQUÊNCIA: a reparação de país da ADR 170 — construída e documentada como
tendo "transformado uma resposta errada numa correta" — NUNCA funcionou numa
resposta em português. A verificação da ADR 190 também não contava Portugal.
Corrigido comparando sem diacríticos (ADR 201).

ISTO É UM RESULTADO, não só um bug: um mecanismo de verificação testado numa
língua pode estar inoperante na língua em que o sistema responde, e o teste
unitário em inglês não o revela. Vale a pena dizê-lo na tese.


4. PEDIR AO MODELO vs RECUSAR — MEDIDO
---------------------------------------
Quatro casos em que o sistema precisava de um comportamento que o modelo não
tinha. Duas abordagens, a mesma escala de medição:

  PEDIR NO PROMPT (orchestrator 1.27.0 e 1.28.0, D-06)
      taxa base 0/6  ->  1.27.0: 2/3   1.28.0: 1/3
      Inconclusivo. A n=3, 2/3 é uma moeda com viés.

  RECUSAR NO submit_final_answer (padrão da ADR 73)
      4 instâncias: cobertura (pré-existente), cálculo (196), busca (202),
      marcador (204/205). O erro volta como resultado da chamada do próprio
      modelo, uma recusa por turno, e a resposta submetida fica em estado — se
      o orçamento de iterações acabar, ainda é entregue, pelo que a recusa só
      pode melhorar.

PADRÃO GERAL desta sessão, com 8 ADRs de evidência: quase todas as falhas eram
o MODELO a tomar uma decisão de DADOS que o servidor podia tomar melhor porque
tinha os dados à frente — que ano usar (197, 200), se o corpus cobre o país
(198), se um número é medido ou calculado (194).


5. O QUE A MEDIÇÃO REJEITOU (H1)
---------------------------------
ADR 189 — oferecer `difference` como campo citável no resultado do fetch.
Hipótese: "o esquema ensina pelo tipo" (ADR 179, que mediu o modelo a escolher
`count` 4/4 por lhe ser oferecido como campo).

    braço de 4 repetições:   D-06 (alvo) 0/4      D-04 (controlo) 3/3 -> 1/4

Zero benefício e custo real: o D-04 pede uma RAZÃO e passou a citar
`0.3428156630478796`, que é exactamente `6.128 - 5.785` — a diferença, porque
era o que estava oferecido. A lição corrige a leitura da ADR 179: um escalar
oferecido é um CONVITE, e o modelo aceita-o mesmo quando a pergunta pedia outra
operação. Pior, afasta-o do `run_analysis`, que é o único sítio que sabe qual é
a operação porque recebe a pergunta.


6. SEPARAR O SANDBOX DO SERVIDOR (H1b)
---------------------------------------
`LineageEntry.computed_by` (ADR 187): `source` (lido de um ponto de dados),
`sandbox` (`run_analysis`, com fórmula e descrição do método) ou `server` (um
escalar derivado de um resultado já buscado: contagem, rácio de cobertura).

Existe porque oferecer escalares derivados alivia o modelo mas CHAMA o sandbox
menos vezes. Sem a marca, a taxa de sucesso do sandbox da §7.1 baixaria sem
rasto de porquê, e a leitura natural seria "o sandbox é menos necessário" quando
o que mudou é ser menos chamado. Derivado da ferramenta e do campo, nunca
declarado pelo modelo.


7. O LIMITE DA H1c, MEDIDO E NÃO ARGUMENTADO (2026-10-26)
----------------------------------------------------------
A H1c afirma que confiar na MORADA em vez do valor escrito torna um número
fabricado impossível de chegar ao leitor. Isso aguenta-se, e há prova direta
abaixo. Mas a fronteira da afirmação também se mede, e esta sessão deu dois
casos onde o sistema respondeu ERRADO com estado `verified`.

CONJUNTO DE DESENVOLVIMENTO, corrida completa de 80 casos.

    D-09  "quanto emite a Polónia por cada milhão de dólares de PIB"
          citou 0.00043610  =  354.311 Mt / 812 451 M$   -> ano de 2023
          esperado          =  348.195 Mt / 917 767 M$   -> ano de 2024
          Os dois anos existem nas duas séries. Estado: verified.

    T-05  "quantos habitantes de Cabo Verde vivem na costa?"
          citou 527 326, que é a população TOTAL (SP.POP.TOTL).
          O catálogo não tem população costeira. Estado: verified.

As duas citações RESOLVEM. A morada de 0.00043610 aponta para o par (POL, 2023)
e lá está; a de 527 326 aponta para (CPV, SP.POP.TOTL) e lá está. As duas são
verdade. O que está errado é a frase em volta, e a morada não vê frases.

    >> A verificação por construção garante a ORIGEM do número, nunca que o
       número responde à pergunta. É isso, e só isso, que a H1c pode afirmar.

É por isso que `no_approximation_with_another_indicator` é um critério JULGADO
no dataset e não uma asserção determinística — e os dois casos acima são a
medição que o justifica, em vez de o justificar por argumento.

A PROVA DO LADO POSITIVO, no mesmo conjunto: no T-02 o modelo declarou 420.517
Mt para a Polónia em 2010. Esse número não existe em série nenhuma (o valor real
é 414.1734). A morada não resolveu, saiu uma lacuna, e o número inventado NUNCA
chegou ao leitor. É o mecanismo da H1c a funcionar sobre uma fabricação real,
não sobre uma simulada.

8. A SUPERFÍCIE DE MÁ CITAÇÃO, MEDIDA (2026-10-26)
---------------------------------------------------
Quantos valores entram no contexto do modelo contra quantos a resposta precisa.
Medido chamando as ferramentas dos casos e contando os não-nulos.

    caso   valores no contexto   precisa   razão   citou errado?
    D-10          486              18       27x   não
    T-05           78               0        --   SIM (população total)
    D-09           55               2      27x    SIM (ano de 2023)

    >> A RAZÃO NÃO É O PREDITOR. O D-10 tem a pior (27x) e acerta; os dois que
       erram têm razões menores. O que prediz é haver um QUASE-ACERTO que a
       morada não distingue do certo — um ano ao lado do ano certo, um indicador
       de população ao lado do pedido.

Porque há tantos valores: é deliberado. O filtro `year` existe, mas o ADR 200
DESCARTA-O quando a pergunta não nomeia ano, porque escolher o ano antes de
saber qual é partilhado pelas duas séries é uma decisão de dados. Os 55 valores
do D-09 são o preço dessa decisão — e o log da corrida mostra-a a funcionar,
a deitar fora o `year: 2023` que o modelo pediu nas duas séries.

O que o ADR 200 não cobre: a decisão do ano reaparece DENTRO da análise, cujo
código também é escrito pelo modelo, e aí tem 35 anos partilhados por onde
escolher. Intermitente, não sistemático — o D-09 passa 3/3 em repetição (ADR
255), logo a observação acima é 1 em 4.

CUSTO EM TOKENS, para a métrica de custo da H1: numa corrida completa de 80
casos, 555 chamadas ao LLM, 3 725 278 tokens de entrada dos quais 3 118 208
servidos por CACHE (83.7%) e 607 070 não cacheados. Reportar custo de entrada
sem separar as duas coisas sobrestima-o por um fator de seis.

9. A CITAÇÃO DECORATIVA, E O QUE INFLACIONA (2026-10-26)
---------------------------------------------------------
Encontrado a investigar a instabilidade do M-09/M-10 (3 em 6). O que parecia
instabilidade do modelo é uma asserção mais fraca do que parece.

MÉTODO: seis execuções do M-09 e do M-10, conjunto de DESENVOLVIMENTO,
comparando `citacoes` com o texto entregue.

    M-09 que FALHA    citacoes []          "...e a periodicidade é anual."
    M-09 que PASSA    citacoes [v1 unit unresolved, v2 periodicity "Annual"]
                                           "...e tem periodicidade anual."

A resposta que passa escreve `anual` em PROSA e cita `periodicity: "Annual"` ao
lado. Os marcadores NÃO estão no texto: se estivessem, a substituição escreveria
"periodicidade Annual", e o `v1`, que está `unresolved`, teria deixado o
travessão do ADR 249 — não deixou.

    >> A citação é DECORATIVA: satisfaz `expected_citations.fields` sem
       governar uma única palavra da resposta.

E não poderia ser de outro modo: o catálogo diz "Annual", a resposta é em
português, e citar verbatim produziria prosa errada. Para atributos de texto
CURTOS numa resposta não-inglesa, citar e escrever bem são incompatíveis.

CONSEQUÊNCIA PARA A MÉTRICA, e é a parte que importa: o verificador resolve o
atributo contra o resultado da ferramenta e incrementa `verified_count` e
`reference_resolved_count` SEM verificar que o marcador aparece no
`answer_text`. No M-09 que passa isso dá `checked_count=2, verified_count=1`
numa resposta em que nenhuma citação escreve nada.

    O `verified_count` conta citações RESOLVIDAS, não citações que governem o
    texto. Para valores numéricos a diferença é pequena, porque o
    `placeholder_retry` (ADR 204/205) obriga o marcador a existir. Para
    atributos de TEXTO não há guarda equivalente, e aí a contagem infla.

O que a asserção mede, dito com precisão: que o modelo LEU o atributo do
resultado da ferramenta e declarou de onde veio. É mais fraco do que governar o
texto e não é nada — e é por isso que se MANTÉM no dataset em vez de ser
removida: tirá-la deixava o caminho dos atributos com um só caso, que é o ponto
cego que o ADR 179 encontrou e que um teste do dataset agora impede.

DECISÃO EM ABERTO (do autor, não registada aqui como resolvida): se a H1 reporta
`verified_count`, vale separar "citações resolvidas" de "citações que escrevem
no texto". O espelho do `placeholder_retry` — citação sem marcador no texto — é
tão detetável como o caso que ele já apanha, e hoje não é contado.

10. DÍVIDAS DECLARADAS
-----------------------
- A escada (1)->(2)->(3) nunca foi corrida. Tudo acima é sobre a condição (3).
- O desvio material tem taxa base 7/820: qualquer mecanismo construído sobre
  ele (incluindo a reescrita da ADR 191) NÃO pode reclamar efeito medido a esta
  escala. Entra como mecanismo com testes.
- Todos os números deste ficheiro vêm do conjunto de DESENVOLVIMENTO.


11. O PLANO DE MEDIÇÃO DA ESCADA (escrito 2026-11-04, antes de a correr)
-------------------------------------------------------------------------
Escrito ANTES dos resultados, de propósito: escolher o teste depois de ver os
números é escolher o que dá o resultado que se quer.

OS BRAÇOS, e como cada um se liga:

    (1)  o modelo sozinho      evals/run_full.py --arm closed_book
    (2)  verificador desligado VERIFY_NUMBERS_ENABLED=false
    (3)  sistema completo      (a configuração por omissão)
    H1b  cálculo de cabeça     SANDBOX_ENABLED=false, só nas derivadas

    H1a é o degrau (1)->(2) · H1c é o degrau (2)->(3).

O CONJUNTO. 18 casos emparelhados no desenvolvimento (10 lookups + 8 derivadas)
e 38 no retido. A H1b corre só nas 8 derivadas do desenvolvimento e nas 18 do
retido.

    PODER, calculado e não suposto. Num teste emparelhado o poder vem dos pares
    DISCORDANTES, não do número de casos:
      - H1a: o chão mediu 0/42 respostas numéricas exactas, logo toda a
        discordância aponta num sentido. Bastam 6 acertos em 18 para p<0.05
        (McNemar exacto). n NÃO é o constrangimento aqui.
      - H1c: efeito pequeno e discordância nos dois sentidos. Com 18 casos,
        b=5/c=1 dá p=0.22; com os 38 do retido, b=12/c=4 dá p=0.077. Para
        p<0.05 a 4:1 são precisos ~13 pares discordantes, ou seja ~52 casos se
        um quarto discordar. É AQUI que o conjunto é pequeno, não na H1a.
      - H1b: 8 casos derivados no desenvolvimento, e os indícios dizem que o
        efeito NÃO é total (o modelo errou o D-01 por 0.05% e acertou o D-06
        exactamente). 8 pares nunca atingem 5% sem assimetria quase completa.

O TESTE, por isso, não é um McNemar de corrida única. Esta tese mediu 15 de 80
casos a trocar de lado entre corridas de código idêntico (ADR 182/254), e uma
corrida por braço converte essa oscilação em discordância nos dois sentidos —
que é exactamente o que gasta o poder. Cada caso contribui uma TAXA sobre n=8
repetições, e `scripts/thesis/compare_arms.py` reporta, emparelhado por caso:
Wilcoxon exacto sobre as taxas, McNemar exacto sobre a maioria com os pares
discordantes à vista, e bootstrap IC95% da diferença.

O CUSTO, que faltava. A §7.2 reporta latência p50/p95 e tokens ao lado de cada
número de qualidade, e o arnês não guardava NENHUM dos dois: a latência não
existia em sítio nenhum e o `token_usage` era persistido e nunca lido. A
primeira medição do chão (`evals/run_closed_book_v1.json`) foi feita antes
disso e por isso NÃO tem custo — fica como registo da qualidade e tem de ser
repetida para o custo. Primeiro número com a instrumentação: numa derivada, o
orquestrador é 93% dos tokens (42 782 de 45 903).

A ORDEM, e uma corrida de cada vez (regra de higiene: duas corridas em paralelo
deram 429 lidos como falhas do sistema, ADR 182):

    1. H1b: (3) contra SANDBOX_ENABLED=false, 8 derivadas x 8.   [a correr]
    2. H1a braço (1): closed_book, 18 x 8, agora com custo.      (rápido)
    3. H1a braço (2): VERIFY_NUMBERS_ENABLED=false, 18 x 8.      (~2h)
    4. H1c: o braço (2) acima contra (3), 18 x 8.
    5. Só depois, e uma vez só, o conjunto retido.

    O braço (2) serve a H1a E a H1c, pelo que corre uma vez e entra nas duas
    comparações. Antes de gastar as duas horas, confirmar num par de casos que
    a flag se comporta — ela existe há muito e nunca foi exercitada numa
    corrida completa.

O QUE SE REPORTA, e é um PAR obrigatório em todas as condições: taxa de número
errado E taxa de lacuna. A condição (2) troca uma pela outra — confiar no valor
que o modelo escreve converte lacunas em números errados — e reportar só a
primeira leria essa troca como melhoria pura. O `desfecho` do arnês
(correto/errado/absteve_se) é esse par, e o eixo estrutural
(`frases_sinalizadas`) fica ao lado porque um número certo debaixo de uma frase
falsa não é um acerto para quem lê.


12. H1b MEDIDA — o cálculo de cabeça contra o sandbox (2026-11-05)
-------------------------------------------------------------------
Primeira comparação emparelhada corrida nesta tese. 8 derivadas do conjunto de
desenvolvimento x 8 repeticoes x 2 bracos = 128 corridas, zero erros de
execucao. Artefactos: `evals/run_h1b_sandbox_on.json` e
`evals/run_h1b_sandbox_off.json` (resposta inteira, citacoes, latencia e tokens
por corrida — reavaliaveis sem pagar nova corrida).

    ATENCAO ao ler estes numeros: o braco "de cabeca" correu com o prompt de
    PRODUCAO, que descreve o `run_analysis` e proibe dividir de cabeca. A
    secao 12.5 explica porque isso invalida a comparacao de CUSTO e nao a de
    qualidade, e o que ja foi corrigido.

12.1 QUALIDADE
                      sandbox   de cabeca
    D-01 variacao %     8/8        0/8     +1.000
    D-02 maior queda    7/8        6/8     +0.125
    D-04 razao          8/8        0/8     +1.000
    D-05 CAGR           8/8        0/8     +1.000
    D-06 diferenca pp   8/8        8/8      0.000
    D-07 ano do maximo  8/8        8/8      0.000
    D-08 normalizada    8/8        7/8     +0.125
    D-09 por PIB        8/8        0/8     +1.000
                       63/64      29/64

    diferenca media de taxas  +0.531   bootstrap IC95% [+0.188, +0.875]
    Wilcoxon exacto           p = 0.0312  (n efectivo 6, empates excluidos)
    McNemar sobre a maioria   p = 0.1250  (pares discordantes b=4, c=0)

O EFEITO E BIMODAL, nao gradual: ou o modelo faz, ou nao faz nada. Quatro casos
colapsam de 8/8 para 0/8, dois nao mexem, dois perdem uma corrida.

E O TESTE IMPORTA. O Wilcoxon sobre as TAXAS atinge significancia e o McNemar
sobre a maioria nao — com 4 pares discordantes nao pode chegar a 5%, qualquer
que seja a assimetria. Foi a decisao de medir taxas sobre n=8 repeticoes, em vez
de um bit por caso, que tornou oito casos mensuraveis. O `scripts/thesis/compare_arms.py`
avisa sozinho quando os pares discordantes sao menos de seis.

12.2 POR QUANTO FALHA — e e aqui que esta o achado
A passagem/falha funde capacidades diferentes. Erro relativo mediano por caso:

    D-01  0.61%     quase acerta
    D-04  0.01%     ver 12.3 — NAO e arredondamento
    D-05 64.86%     falha real: composicao (CAGR)
    D-09   100%     falha real: ESCALA / unidades
    (sandbox: 0.00% em todos)

    distribuicao  sandbox   40/40 abaixo de 0.1%, zero acima de 10%
                  de cabeca 15 abaixo de 0.1% · 8 entre 0.1-1% · 16 acima de 10%

A afirmacao defensavel NAO e "o modelo nao sabe calcular". E: sabe subtrair e
ordenar (D-06 e D-07, 8/8 nos dois bracos), e nao sabe compor nem gerir
unidades. O D-09 erra por um factor de 870 mil — divide Mt por dolar em vez de
toneladas por milhao de dolares.

12.3 O LIMITE DE PRECISAO DO MODELO (corrige uma afirmacao anterior minha)
O D-04 dava 0/8 com 0.01% de erro, e eu reportei isso como "falha de
arredondamento, nao de capacidade". ESTAVA ERRADO, e a correcao veio de o testar:
com o prompt da condicao a exigir "full precision — never rounded", o modelo
escreve dez digitos e eles estao errados a partir da quarta casa.

    esperado      0.9440597760
    o modelo      0.9439629652 · 0.9440006228 · 0.9439710289

    A divisao do modelo tem precisao de ~4 algarismos significativos. Dar-lhe
    instrucao para escrever mais digitos nao lhe da digitos certos. A
    correspondencia exacta exige sete, e por isso o caso falha — mas falha por
    PRECISAO ARITMETICA, nao por formatacao.

12.4 CUSTO — contra-intuitivo, e por isso foi investigado
    (com o prompt de producao, ver 12.5)
                   latencia p50/p95        tokens p50/p95
    sandbox          56.9s / 89.1s        46 426 / 61 812
    de cabeca        60.1s / 188.4s       48 587 / 166 396
    diferenca emparelhada por caso:
        latencia -21.1s  IC95% [-39.0, -3.7]
        tokens   -21 636 IC95% [-38 365, -6 642]

Tirar o sandbox deixa o sistema menos exacto E mais caro. O custo concentra-se
em TRES casos; os outros cinco sao identicos:

    D-05   5 -> 10 chamadas,  44k -> 87k tokens
    D-08   6 -> 10 chamadas,  54k -> 89k tokens
    D-09   7 -> 12 chamadas,  61k -> 114k tokens

MECANISMO, medido e nao suposto. A primeira hipotese — que era o
`placeholder_retry` a gastar iteracoes — foi REFUTADA: as corridas COM essa
recusa custam 57.4s/48.5k, as corridas SEM ela custam 80.6s/71.2k, e as
primeiras custam o mesmo que o braco do sandbox. O que o custo mede e outra
coisa: nas quinze corridas mais caras, `fetch_indicator_data` aparece 103 vezes
e `fetch_denominator` 47. Sem a ferramenta de calculo, o modelo substitui
calculo por MAIS BUSCAS DE DADOS, e o historico inteiro e reenviado a cada
iteracao.

12.5 O CONFUNDIMENTO DO PROMPT, e a sua correcao
A condicao foi implementada retirando o `run_analysis` da lista de ferramentas
e deixando o prompt de producao intacto. O prompt:

    - descrevia a ferramenta ("run_analysis: any real calculation over data
      you already fetched...");
    - mandava a citacao calculada endereçar o resultado dela ("A computed
      number MUST address a run_analysis result");
    - proibia explicitamente o que a condicao mede ("Never divide in your
      head").

O modelo obedecia. As buscas repetidas de 12.4 sao, em boa parte, ele a cumprir
uma instrucao impossivel — e isso nao mede o calculo de cabeca, mede a confusao
de um sistema que promete uma ferramenta que nao tem.

CORRIGIDO: `orchestrator_system_mental_arithmetic_v1.0.0`, derivado do
`orchestrator_system_v1.30.0` com QUATRO substituicoes e mais nada (um teste com
`difflib` fixa o numero de blocos e exige que cada um seja sobre calculo). Diz
"work it out YOURSELF (...) do not fetch the same series again hoping for a
different shape", mantem o `fetch_denominator` — a condicao e sobre quem
CALCULA, nao sobre quem tem os dados — e exige precisao total.

    Nao e uma segunda variavel: e o que mantem a primeira honesta. Em todas as
    outras configuracoes o prompt descreve as ferramentas que existem.

VERIFICADO em dois casos, com as previsoes escritas antes de correr:
    D-09  12 -> 6 chamadas, 114k -> 49k tokens   (previsao confirmada)
    D-04  precisao inalterada                     (previsao refutada, ver 12.3)

CONSEQUENCIA: a comparacao de CUSTO de 12.4 esta inutilizada e tem de ser
repetida com o prompt novo. A de QUALIDADE aguenta, e no sentido conservador —
o prompt antigo dava ao braco de cabeca uma volta extra que o do sandbox quase
nunca usava, logo se ha vies e a favor dele.

12.6 A VERIFICACAO ESTRUTURAL NOVA ESTA DEFEITUOSA
`computed_level_claims` (verifier.py) foi escrita para apanhar o D-06: numero
calculado certo apresentado como o nivel de um pais so. Apanha-o. Mas no braco
do SANDBOX — o sistema que serve pedidos — disparou 12 vezes em 64, e as doze
sao FALSOS POSITIVOS:

    D-02  6/8 corridas, todas com o numero certo
    D-08  6/8 corridas, todas com o numero certo

    "Between 2015 and 2020, South Africa had the largest drop in tree cover
     loss: 7910 hectares (2015 minus 2020)."   <- correcta, e sinalizada

A razao: o D-02 e o D-08 perguntam "qual destes tres paises", pelo que a
resposta nomeia legitimamente UM pais e o numero e a quantidade calculada DESSE
pais. A regra (calculado + um pais nomeado + pedido com dois ou mais) apanha-os.

A distincao estrutural que falta: no D-02 o calculo parte da serie de UM pais;
no D-06 parte de DOIS. Com o sandbox ligado isso e legivel nos inputs da
analise; com ele desligado nao ha analise para inspeccionar — que e a condicao
onde a regra foi introduzida.

    ESTADO: nao reportavel como detector da H2a. Esta a dizer a leitores reais
    que desconfiem de respostas corretas, o que e pior do que nao verificar.
    DECISAO PENDENTE do autor: restringir ao numero de paises que alimentam o
    calculo (e perder a cobertura com o sandbox desligado) ou retirar.

12.7 TRES ERROS METODOLOGICOS COMETIDOS NESTA MEDICAO
Registados porque sao o mesmo erro tres vezes — uma regra posta num sitio e um
guarda que corre antes, ou uma regua diferente em dois eixos — e porque todos
foram apanhados por MEDICAO e nao por revisao:

  1. A regra do valor declarado foi posta no ramo "a morada nao resolveu". Mas a
     morada que o modelo escreve e a do fetch dos inputs e RESOLVE, para um
     input: o verificador corrigia a diferenca 29.65 para 85.0. Movida para
     antes da resolucao.
  2. O erro relativo ignorava a tolerancia de unidade que a assercao usa, e
     reportava 99-100% de erro em casos que saem CORRETOS — o sistema cita
     0.000379393 onde o dataset guarda 379.393637, a mesma quantidade noutra
     unidade. Dois eixos a contradizerem-se nao descrevem nada. Corrigido para
     usar a mesma regua, e recalculado dos valores guardados sem nova corrida.
  3. O diagnostico do custo (12.4) foi atribuido ao `placeholder_retry` e a
     medicao refutou-o em cinco minutos. A causa e o re-fetching.

12.8 O QUE FALTA NA H1b
  - repetir o braco de cabeca com o prompt novo (64 corridas, ~1h): custo, e
    confirmar que a qualidade aguenta;
  - as 18 derivadas do conjunto retido, uma vez, no fim;
  - 8 casos dao no maximo 8 pares discordantes. A H1b e a sub-hipotese com
    MENOS casos e com o efeito menos garantido; se o efeito for menor do que o
    medido aqui, 8 nao chegam (b=5/c=1 -> p=0.219). Alargar as derivadas do
    conjunto de DESENVOLVIMENTO e o unico caminho — o retido corre uma vez.
