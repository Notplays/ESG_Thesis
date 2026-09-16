"""H1b a sério: construção contra detecção, com derivadas e repetições.

Três perguntas que esta corrida tem de responder:
  1. reference_mismatch_count é mesmo zero, ou a amostra anterior era pequena?
  2. os valores DERIVADOS (run_analysis) resolvem por morada? Nunca foram
     exercitados ao vivo — o caso degradou nos dois braços da corrida anterior.
  3. quantas lacunas produz cada arquitetura? É a métrica que a construção
     pode piorar, e a que a H1b obriga a reportar ao lado do erro.

A ÚNICA variável entre braços é VERIFICATION_MODE: mesma versão de prompt
(1.15.0, a ativa), mesmas perguntas, mesma ordem. Turnos que degradam por
llm_timeout são repetidos uma vez — um timeout do fornecedor não é um dado
sobre a arquitetura, e metade da amostra anterior perdeu-se assim.

As divergências são capturadas por um handler de logging em vez de mudarem
o código de produção: o verificador já regista claimed/addressed no aviso.
"""

import asyncio
import logging
import re
import uuid
from collections import Counter

from langgraph.types import Command

from src.agents import verifier
from src.agents.graph import RECURSION_LIMIT, build_graph
from src.api import chat
from src.tools.checkpointer import get_checkpointer

QUESTIONS = {
    "um_valor": "qual a poluicao do ar no Brasil em 2022?",
    "dois_paises": "compara a poluicao do ar entre Brasil e Portugal em 2022",
    "varios_paises": "qual a poluicao do ar em Espanha, Franca e Italia em 2022?",
    "serie": "mostra a poluicao do ar no Brasil entre 2018 e 2022",
    "derivada_variacao": "quanto variou em percentagem a poluicao do ar no Brasil de 2018 para 2022?",
    "derivada_media": "qual foi a media da poluicao do ar no Brasil entre 2018 e 2022?",
    # Desenhada para induzir morada trocada: dois paises E dois anos, com
    # quatro numeros em jogo e a hipotese de trocar qual pertence a qual.
    "risco_morada": "poluicao do ar no Brasil em 2018 e em Portugal em 2022, qual subiu mais?",
}
REPETICOES = 3
RESUME_CODE = "EN.ATM.PM25.MC.M3"
_PLACEHOLDER = re.compile(r"\{v\d+\}")


class _MismatchCapture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        if record.getMessage() == "verifier_reference_mismatch":
            self.records.append(
                {"claimed": getattr(record, "claimed", None), "addressed": getattr(record, "addressed", None)}
            )


async def one(graph, cp, question):
    tid = f"h1b-{uuid.uuid4().hex[:10]}"
    config = {"configurable": {"thread_id": tid}, "recursion_limit": RECURSION_LIMIT}
    body = chat.ChatRequest(thread_id=tid, message=question, locale="pt")
    payload = await chat._payload_for(body, cp, config, user_sub="u1", trace_id=tid)
    r = await graph.ainvoke(payload, config=config)
    if r.get("__interrupt__"):
        opts = [o.get("value") for o in (r["__interrupt__"][0].value.get("options") or [])]
        if RESUME_CODE not in opts:
            return None
        r = await graph.ainvoke(Command(resume=RESUME_CODE), config=config)
        if r.get("__interrupt__"):
            return None
    return r


async def arm(mode, graph, cp, capture):
    verifier._verification_mode = mode
    counts = Counter()
    print(f"\n########## {mode} ##########", flush=True)
    for name, question in QUESTIONS.items():
        for i in range(REPETICOES):
            r = None
            for _ in range(2):  # uma repeticao por timeout do fornecedor
                r = await one(graph, cp, question)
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
            if v is not None:
                counts["citados"] += v.checked_count
                counts["ref_resolvidas"] += v.reference_resolved_count
                counts["divergentes_ref"] += v.reference_mismatch_count
                counts["ref_por_resolver"] += v.reference_unresolved_count
                counts["verificados"] += v.verified_count
                counts["corrigidos"] += v.corrected_count
                counts["divergentes"] += v.divergent_count
                counts["nao_verificaveis"] += v.unverifiable_source_count
            print(
                f"  [{name}#{i + 1}] {r.get('status')} citados={getattr(v, 'checked_count', 0)} "
                f"ref={getattr(v, 'reference_resolved_count', 0)} "
                f"mism={getattr(v, 'reference_mismatch_count', 0)} "
                f"lacunas={gaps}",
                flush=True,
            )
            print(f"      parcial: {dict(counts)}", flush=True)
    print(f"  TOTAIS {mode}: {dict(counts)}", flush=True)
    return counts


async def main():
    capture = _MismatchCapture()
    logging.getLogger("src.agents.verifier").addHandler(capture)
    cp = await get_checkpointer()
    graph = build_graph(cp)
    try:
        for mode in ("construction", "detection"):
            await arm(mode, graph, cp, capture)
    finally:
        verifier._verification_mode = None
        print(f"\nDIVERGENCIAS CAPTURADAS ({len(capture.records)}):", flush=True)
        for rec in capture.records:
            print(f"  declarado={rec['claimed']} morada={rec['addressed']}", flush=True)


asyncio.run(main())
