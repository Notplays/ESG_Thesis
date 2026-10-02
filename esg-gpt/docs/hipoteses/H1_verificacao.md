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


7. DÍVIDAS DECLARADAS
----------------------
- A escada (1)->(2)->(3) nunca foi corrida. Tudo acima é sobre a condição (3).
- O desvio material tem taxa base 7/820: qualquer mecanismo construído sobre
  ele (incluindo a reescrita da ADR 191) NÃO pode reclamar efeito medido a esta
  escala. Entra como mecanismo com testes.
- Todos os números deste ficheiro vêm do conjunto de DESENVOLVIMENTO.
