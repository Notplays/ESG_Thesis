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
import re
import sys

from src.agents import context_rag
from src.api.logging_config import configure_logging

# As perguntas da secção C de docs/evals_golden_dataset_proposta.txt, tal como
# aprovadas: nenhuma menciona relatórios ou documentos, porque dizer "o
# relatório diz" é instruir o agente a pesquisar — e a H2 é sobre ele escolher.
# (id, língua, pergunta, consultas). `consultas` é o que se manda à recuperação:
# normalmente a própria pergunta, mas uma pergunta sobre DOIS países precisa de
# duas — medido, uma consulta combinada cai na vizinhança de um país e nunca
# chega ao outro (ADR 161). O agente decompõe; a folha tem de decompor também,
# ou anotar-se-iam chunks-ouro de um só lado.
PERGUNTAS: list[tuple[str, str, str, list[str] | None]] = [
    ("I-01", "pt", "Quais são os riscos climáticos mais graves para Cabo Verde?", None),
    ("I-02", "en", "What is holding back Ethiopia's energy transition?", None),
    ("I-03", "pt", "Como é que a desflorestação está ligada à economia da Amazónia?", None),
    ("I-04", "pt", "O que torna difícil à Polónia abandonar o carvão?", None),
    ("I-05", "en", "What are the employment effects of a just transition in South Africa?", None),
    ("I-06", "pt", "Que medidas de adaptação fazem sentido para o delta do Mekong?", None),
    ("I-07", "pt", "Como é que a seca afeta a segurança hídrica em Angola?", None),
    ("I-08", "en", "What does inaction on climate cost developing economies?", None),
    (
        "I-09",
        "pt",
        "Que papel tem o setor privado no financiamento climático dos países em desenvolvimento?",
        None,
    ),
    (
        "I-10",
        "pt",
        "Que medidas têm o Brasil e o Vietname para travar a perda de floresta?",
        [
            "Que medidas o Brasil tem para travar a perda de floresta?",
            "Que medidas o Vietname tem para travar a perda de floresta?",
        ],
    ),
]

EXCERPT_CHARS = 700


_MARCA = re.compile(r"^### \[([ xX])\] (I-\d+)\.\d+  `([0-9a-f-]+)`", re.M)


def marcas_existentes(caminho: pathlib.Path) -> set[tuple[str, str]]:
    """Os chunk_id já marcados na folha, se ela existir.

    Escrito depois de esta ferramenta ter apagado 18 anotações à mão: gerava a
    folha por cima, e uma corrida para trocar UMA pergunta levava com ela o
    trabalho feito nas outras nove. Recuperadas do histórico local do editor;
    a partir daqui, uma marca sobrevive a qualquer regeneração — o que se
    regenera são os candidatos, não o juízo humano sobre eles."""
    if not caminho.exists():
        return set()
    # A chave é (pergunta, excerto) e não só o excerto: o mesmo excerto pode ser
    # candidato em duas perguntas, e responder a uma não é responder à outra.
    # Medido ao regenerar: uma marca herdada assim inflacionou o conjunto-ouro
    # de 18 para 19.
    return {
        (ident, chunk_id)
        for estado, ident, chunk_id in _MARCA.findall(caminho.read_text())
        if estado in ("x", "X")
    }


async def main() -> None:
    configure_logging()
    saida = pathlib.Path("evals/gold_chunks_candidates.md")
    marcados = marcas_existentes(saida)
    if marcados:
        print(f"preservando {len(marcados)} marcas existentes", flush=True)
    condicao = context_rag.condition()
    linhas = [
        "# Chunks-ouro — candidatos para anotação",
        "",
        "Gerado por `scripts/thesis/propose_gold_chunks.py`. **Não é o conjunto-ouro:**",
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

    for ident, lingua, pergunta, consultas in PERGUNTAS:
        excertos: list[tuple[str, object]] = []
        vistos: set[str] = set()
        low_context = True
        for consulta in consultas or [pergunta]:
            # A janela inteira do estágio 1, não os três que chegam ao modelo:
            # é sobre os dez que a §7.1 reporta Recall@10, e um excerto que
            # responde e ficou em quarto lugar tem de poder ser anotado.
            parciais, fraco = await context_rag.retrieve(
                consulta, final_top_k=context_rag.STAGE1_TOP_K_WITH_RERANK
            )
            # Uma consulta com contexto suficiente basta para o conjunto não ser
            # fraco — é a leitura que o agente faria ao decompor a pergunta.
            low_context = low_context and fraco
            for excerto in parciais:
                if excerto.chunk_id in vistos:
                    continue
                vistos.add(excerto.chunk_id)
                excertos.append((consulta, excerto))
        excertos.sort(key=lambda par: par[1].rerank_score, reverse=True)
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
        if consultas:
            linhas += [
                "Pesquisado com UMA consulta por país: uma consulta combinada cai na "
                "vizinhança de um deles e nunca chega ao outro (ADR 161). É também o que "
                "o agente tem de fazer, e o que este caso mede.",
                "",
            ]
        for posicao, (consulta, excerto) in enumerate(excertos, start=1):
            meta = excerto.metadata
            texto = " ".join(excerto.text.split())[:EXCERPT_CHARS]
            linhas += [
                f"### [{'X' if (ident, excerto.chunk_id) in marcados else ' '}] "
                f"{ident}.{posicao}  `{excerto.chunk_id}`",
                "",
                f"- documento: **{meta.get('title')}** (`{meta.get('source_file')}`)",
                f"- onde: {' '.join((meta.get('context') or '').split())[:200]}",
                f"- stage1: {excerto.score:.4f} | rerank: {excerto.rerank_score:.4f}",
                *([f"- consulta: _{consulta}_"] if consultas else []),
                "",
                f"> {texto}",
                "",
            ]
        print(f"{ident}: {len(excertos)} candidatos, low_context={low_context}", flush=True)

    saida.write_text("\n".join(linhas))
    print(f"\nescrito em {saida}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
