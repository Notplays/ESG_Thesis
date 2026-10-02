"""Os casos do subconjunto de CI, e a razão de cada um.

CRITÉRIO DE SELEÇÃO, por esta ordem:

1. ESTABILIDADE MEDIDA. Um caso que passa 4 em 5 faz o build piscar, e um CI
   que pisca deixa de ser lido — é pior do que não ter CI. Só entram casos com
   estabilidade observada em 2026-10-02, e a taxa está anotada em cada um. Os
   quatro que mediram 4/5 ou menos nesse dia (D-06, D-09, K-01, K-02, M-09)
   ficam DE FORA por isso, não por serem menos importantes.

2. MECANISMO DISTINTO. Doze casos não cobrem um dataset de 79; cobrem os
   caminhos que uma mudança de prompt ou de ferramenta quebra em silêncio.
   Cada entrada abaixo diz qual é o seu.

3. ASSERÇÃO MECÂNICA. Casos com `judged` (F-01, F-02, F-04, F-05, M-01, M-10,
   X-01, X-03, X-05, X-06, X-07, Z-01) exigem inspeção humana e não podem
   decidir um build — ficam fora por construção, não por escolha.

CUSTO: ~12 casos × ~5 chamadas ao modelo. É o preço de apanhar uma regressão
antes de ela chegar a uma corrida completa de 75 minutos — ou, pior, ao conjunto
retido, que só se pode correr uma vez.
"""

# (id, mecanismo que guarda, estabilidade observada)
CASOS: list[tuple[str, str, str]] = [
    (
        "L-01",
        "consulta simples com ano explícito: resolução do indicador, do país, e "
        "a verificação numérica por construção. O caminho mais curto do sistema — "
        "se este falhar, está tudo em baixo.",
        "caminho mais simples",
    ),
    (
        "D-01",
        "derivada: variação percentual numa janela explícita. Exercita o sandbox "
        "(run_analysis) e a linhagem de um valor CALCULADO.",
        "3/3 em 2026-10-02",
    ),
    (
        "D-04",
        "derivada entre DOIS países: o ano partilhado (ADR 197/206) e a razão. "
        "Foi quebrado duas vezes em 2026-10-02 por alterações ao esquema das "
        "buscas — é o caso que teria apanhado ambas.",
        "5/5 em 2026-10-02",
    ),
    (
        "D-05",
        "derivada: CAGR. Guarda a convenção de unidade (fração vs percentagem), "
        "que é onde a asserção do valor falhou em falso (ADR 185).",
        "3/3 em 2026-10-02",
    ),
    (
        "D-07",
        'derivada cuja resposta é um ANO e não um valor: o `field: "year"` e a '
        "distinção entre rótulo e quantidade (ADR 145).",
        "3/3 em 2026-10-02",
    ),
    (
        "M-07",
        "dois países lado a lado, sem cálculo: o emparelhamento país↔valor. "
        "Guarda a reparação de país (ADR 170) e a deteção de morada repetida "
        "(ADR 201) — que esteve inoperante em português durante meses.",
        "5/5 em 2026-10-02",
    ),
    (
        "M-03",
        "fetch_indicator_survey e o travão de custo que o limita a 3 chamadas "
        "por conversa. Uma regressão aqui custa ~80 chamadas à API por turno.",
        "estável nas corridas completas v7/v8",
    ),
    (
        "M-04",
        "coleções escritas pelo SERVIDOR (membros de uma região) e citadas como "
        "`cited_collections` (ADR 180).",
        "estável nas corridas completas v7/v8",
    ),
    (
        "I-06",
        "interpretativa: a decisão de PROCURAR no corpus, a recuperação e a "
        "fundamentação. O único caminho de RAG no subconjunto.",
        "5/5 em 2026-10-02",
    ),
    (
        "F-03",
        "falhar bem: país inexistente. Guarda a recusa e o relatório de pedido "
        "não servível, sem inventar um valor.",
        "estável nas corridas completas v7/v8",
    ),
    (
        "Q-01",
        "ambiguidade: a clarificação por interrupção e o retomar com a escolha "
        "do utilizador. O mecanismo que mais depende do checkpointer.",
        "estável nas corridas completas v7/v8",
    ),
    (
        "T-01",
        "multi-turno: o Contextualizador a reescrever para pergunta autónoma. "
        "O histórico chega SÓ a este nó, e é a única forma de o verificar.",
        "estável nas corridas completas v7/v8",
    ),
]

IDS: list[str] = [ident for ident, _, _ in CASOS]
