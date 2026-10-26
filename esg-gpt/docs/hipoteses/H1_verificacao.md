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
