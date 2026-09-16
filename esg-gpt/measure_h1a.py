"""H1a: confiar no valor do modelo contra confiar só na morada.

O braço de comparação NÃO é a detecção — essa também usa valores do
sistema, pelo que comparar as duas é comparar dois caminhos para o mesmo
sítio. O contraste real é com a verificação DESLIGADA
(VERIFY_NUMBERS_ENABLED=false), onde os dígitos que o modelo escreveu
chegam ao leitor tal como ele os escreveu.

No braço sem verificação nada corrige nada, por isso a métrica tem de ser
calculada aqui: para cada valor citado, resolve-se a morada A POSTERIORI e
compara-se com o que o modelo declarou. É a medida de "números inventados"
que a H1 pede — e que, com verificação ligada, é impossível observar
porque o mecanismo já a eliminou.
"""

import asyncio
import re
import uuid
from collections import Counter

from langgraph.types import Command

from src.agents import value_refs, verifier
from src.agents.graph import RECURSION_LIMIT, build_graph
from src.api import chat
from src.tools.checkpointer import get_checkpointer

QUESTIONS = {
    "um_valor": "qual a poluicao do ar no Brasil em 2022?",
    "varios_paises": "qual a poluicao do ar em Espanha, Franca e Italia em 2022?",
    "serie": "mostra a poluicao do ar no Brasil entre 2018 e 2022",
    "derivada_variacao": "quanto variou em percentagem a poluicao do ar no Brasil de 2018 para 2022?",
    "derivada_media": "qual foi a media da poluicao do ar no Brasil entre 2018 e 2022?",
    "risco_morada": "poluicao do ar no Brasil em 2018 e em Portugal em 2022, qual subiu mais?",
}
REPETICOES = 3
RESUME_CODE = "EN.ATM.PM25.MC.M3"
_PLACEHOLDER = re.compile(r"\{v\d+\}")


def _pool(r):
    """Resultados do turno. report.run dobra-os para history_call_results e
    esvazia tool_call_results, por isso a analise a posteriori tem de olhar
    para os dois."""
    pool = {}
    for entrada in r.get("history_call_results") or []:
        pool.update(entrada or {})
    pool.update(r.get("tool_call_results") or {})
    return pool


async def one(graph, cp, question):
    tid = f"h1a-{uuid.uuid4().hex[:10]}"
    config = {"configurable": {"thread_id": tid}, "recursion_limit": RECURSION_LIMIT}
    body = chat.ChatRequest(thread_id=tid, message=question, locale="pt")
    payload = await chat._payload_for(body, cp, config, user_sub="u1", trace_id=tid)
    r = await graph.ainvoke(payload, config=config)
    if r.get("__interrupt__"):
        opcoes = [o.get("value") for o in (r["__interrupt__"][0].value.get("options") or [])]
        if RESUME_CODE not in opcoes:
            return None
        r = await graph.ainvoke(Command(resume=RESUME_CODE), config=config)
        if r.get("__interrupt__"):
            return None
    return r


async def arm(nome, verificar, graph, cp):
    verifier._verify_enabled = verificar
    verifier._verification_mode = "construction"
    counts = Counter()
    print(f"\n########## {nome} ##########", flush=True)
    for pergunta, texto in QUESTIONS.items():
        for i in range(REPETICOES):
            r = None
            for _ in range(2):
                r = await one(graph, cp, texto)
                if r is not None and r.get("terminal_reason") != "llm_timeout":
                    break
                counts["timeout_repetido"] += 1
            if r is None or r.get("terminal_reason") == "llm_timeout":
                counts["perdido"] += 1
                continue
            v = r.get("verification")
            gaps = len(_PLACEHOLDER.findall(r.get("final_answer") or ""))
            counts["turnos"] += 1
            counts["lacunas"] += gaps
            citados = r.get("cited_values") or []
            counts["citados"] += len(citados)
            if v is not None:
                counts["ref_resolvidas"] += v.reference_resolved_count
                counts["divergentes_ref"] += v.reference_mismatch_count
                counts["ref_por_resolver"] += v.reference_unresolved_count

            # A posteriori: o que a morada daria, contra o que ficou citado.
            pool = _pool(r)
            detalhe = []
            for c in citados:
                _, real = value_refs.resolve_across(pool, c)
                declarado = c.get("value")
                if real is None:
                    counts["sem_morada_resolvel"] += 1
                elif abs(float(declarado) - real) > 1e-6:
                    counts["valor_difere_da_morada"] += 1
                    detalhe.append(f"{declarado}!={real}")
                else:
                    counts["valor_bate"] += 1
            print(
                f"  [{pergunta}#{i + 1}] {r.get('status')} citados={len(citados)} "
                f"ref={getattr(v, 'reference_resolved_count', 0)} "
                f"mism={getattr(v, 'reference_mismatch_count', 0)} lacunas={gaps}"
                + (f" DIFERENCAS: {detalhe}" if detalhe else ""),
                flush=True,
            )
            print(f"      parcial: {dict(counts)}", flush=True)
    print(f"  TOTAIS {nome}: {dict(counts)}", flush=True)


async def main():
    cp = await get_checkpointer()
    graph = build_graph(cp)
    try:
        await arm("construcao (verificacao ligada)", True, graph, cp)
        await arm("sem verificacao (valor do modelo)", False, graph, cp)
    finally:
        verifier._verify_enabled = None
        verifier._verification_mode = None


asyncio.run(main())
