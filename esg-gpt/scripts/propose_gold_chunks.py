"""Folha de anotação dos chunks-ouro (§7.1, Fase 7).

Corre a recuperação REAL — a mesma que o agente usa, na condição configurada —
para cada pergunta interpretativa, e escreve os candidatos para revisão humana.

**Viés conhecido e declarado:** um excerto que responde à pergunta e que esta
recuperação nunca traz fica fora do conjunto-ouro, e o Recall calculado sobre
ele fica sobrestimado. É o preço de anotar a partir dos candidatos em vez de
ler os PDF inteiros, e a comparação com um subconjunto anotado às cegas é a
única forma de medir quanto custa. Vai escrito na tese.

Escreve evals/gold_chunks_candidates.md — para ler, não para importar: a
anotação volta para evals/golden_dataset.yaml à mão.
"""

import asyncio
import pathlib
import sys

from src.agents import context_rag
from src.api.logging_config import configure_logging

# As perguntas da secção C de docs/evals_golden_dataset_proposta.txt, tal como
# aprovadas: nenhuma menciona relatórios ou documentos, porque dizer "o
# relatório diz" é instruir o agente a pesquisar — e a H2 é sobre ele escolher.
PERGUNTAS = [
    ("I-01", "pt", "Quais são os riscos climáticos mais graves para Cabo Verde?"),
    ("I-02", "en", "What is holding back Ethiopia's energy transition?"),
    ("I-03", "pt", "Como é que a desflorestação está ligada à economia da Amazónia?"),
    (
        "I-04",
        "pt",
        "A Polónia tem uma grande dependência do carvão — o que está a ser feito para a reduzir?",
    ),
    ("I-05", "en", "What are the employment effects of a just transition in South Africa?"),
    ("I-06", "pt", "Que medidas de adaptação fazem sentido para o delta do Mekong?"),
    ("I-07", "pt", "Como é que a seca afeta a segurança hídrica em Angola?"),
    ("I-08", "en", "What does inaction on climate cost developing economies?"),
    (
        "I-09",
        "pt",
        "Que papel tem o setor privado no financiamento climático dos países em desenvolvimento?",
    ),
    ("I-10", "pt", "Porque é que a Etiópia e Angola enfrentam riscos de seca diferentes?"),
]

EXCERPT_CHARS = 700


async def main() -> None:
    configure_logging()
    condicao = context_rag.condition()
    linhas = [
        "# Chunks-ouro — candidatos para anotação",
        "",
        "Gerado por `scripts/propose_gold_chunks.py`. **Não é o conjunto-ouro:**",
        "é a lista de candidatos que a recuperação real trouxe, para revisão.",
        "",
        f"Condição da recuperação: `{condicao}`",
        "",
        "Para cada pergunta, marca com `[x]` os excertos que RESPONDEM de facto.",
        "Se nenhum responder, escreve `TROCAR` no lugar — uma pergunta sem",
        "resposta no corpus não deve receber chunks-ouro forçados.",
        "",
        "`stage1` é a pontuação do índice (RRF ou cosseno); `rerank` é a do",
        "cross-encoder, em [0,1]. Abaixo de 0.4 em todos = low_context.",
        "",
    ]

    for ident, lingua, pergunta in PERGUNTAS:
        # A janela inteira do estágio 1, não os três que chegam ao modelo: é
        # sobre os dez que a §7.1 reporta Recall@10, e um excerto que responde
        # e ficou em quarto lugar tem de poder ser anotado como ouro.
        excertos, low_context = await context_rag.retrieve(
            pergunta, final_top_k=context_rag.STAGE1_TOP_K_WITH_RERANK
        )
        linhas += [
            "---",
            "",
            f"## {ident} ({lingua}) — {pergunta}",
            "",
            f"low_context: **{low_context}** | candidatos: {len(excertos)}",
            "",
        ]
        if not excertos:
            linhas += ["_A recuperação não devolveu nada._", ""]
            continue
        for posicao, excerto in enumerate(excertos, start=1):
            meta = excerto.metadata
            texto = " ".join(excerto.text.split())[:EXCERPT_CHARS]
            linhas += [
                f"### [ ] {ident}.{posicao}  `{excerto.chunk_id}`",
                "",
                f"- documento: **{meta.get('title')}** (`{meta.get('source_file')}`)",
                f"- onde: {' '.join((meta.get('context') or '').split())[:200]}",
                f"- stage1: {excerto.score:.4f} | rerank: {excerto.rerank_score:.4f}",
                "",
                f"> {texto}",
                "",
            ]
        print(f"{ident}: {len(excertos)} candidatos, low_context={low_context}", flush=True)

    saida = pathlib.Path("evals/gold_chunks_candidates.md")
    saida.write_text("\n".join(linhas))
    print(f"\nescrito em {saida}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
