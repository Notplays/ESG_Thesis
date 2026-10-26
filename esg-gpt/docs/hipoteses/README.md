PASTA DAS HIPÓTESES — onde vive a evidência, por hipótese
==========================================================

PARA QUE SERVE
--------------
As ADRs em `docs/decisions.md` são ordenadas por DECISÃO: contam o que se mudou
no sistema e porquê, por ordem cronológica. Isso serve para a engenharia e é
péssimo para escrever a tese — a evidência de uma hipótese fica espalhada por
quinze ADRs de datas diferentes, e algumas das medições mais úteis não motivaram
decisão nenhuma, pelo que não têm ADR.

Esta pasta é a vista ORTOGONAL: um ficheiro por hipótese, onde se acumula a
evidência medida que lhe pertence, com o número, a data e como foi obtido.

    H1_verificacao.md              a arquitetura/verificação compensa? (H1a/b/c)
    H2_seletividade_recuperacao.md a recuperação como ferramenta escolhida
    H3_pipeline_recuperacao.md     a ablação das 4 condições de recuperação

REGRAS
------
1. Só entra aqui o que foi MEDIDO, com o n e o método ao lado. Uma intuição
   bem argumentada pertence a uma ADR, não a este ficheiro.

2. Cada entrada diz de que conjunto veio: DESENVOLVIMENTO (os 79 casos, sobre
   os quais se iterou) ou RETIDO (os 80, corridos uma vez no fim). Sem isso o
   número não é interpretável.

3. Resultados NEGATIVOS entram com o mesmo destaque. Duas das medições mais
   fortes desta sessão foram rejeições: a diversificação de documentos (H3) e o
   campo `difference` oferecido ao modelo (H1).

4. Nada aqui substitui `docs/decisions.md`. Uma entrada que motivou uma decisão
   remete para a ADR; a ADR explica o porquê da mudança, a entrada guarda o
   número.

5. Um número medido a n=3 anota-se como indicativo e nunca como resultado. A
   regra adotada em 2026-10-02: afirmações sobre efeito levam n>=8 ou não são
   afirmadas.

6. Um resultado de UMA corrida não é um resultado, e isto foi medido em
   2026-10-26: entre duas corridas completas do mesmo código, 15 dos 80 casos
   trocaram de lado e só um falhou nas duas. O que se reporta é a TAXA por
   caso, com o n ao lado (`--repeat N`). A medição e as suas consequências
   estão na secção 10 do H2, e valem para as três hipóteses.

7. Uma correção só se declara correção depois de sobreviver a corridas
   repetidas (ADR 254). Cinco casos "corrigiram-se" sozinhos entre duas
   corridas; declarar mérito por isso seria ajustar a ruído.
