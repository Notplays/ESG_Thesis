"""Só sai o que os excertos sustentam (ADR 373, decisão do David).

O tema da tese é informação verificada. Os números já não saem sem fonte (o
verificador numérico); a PROSA de uma resposta RAG saía, com um aviso de baixa
confiança que disparava em 100 % das respostas e por isso não informava nada. No
piloto com citações (ADR 372): 80 % das frases sustentadas, ~20 % parciais —
quase sempre uma lista certa com um item a mais, vindo do conhecimento do modelo.

O que este passo faz, numa resposta que recebeu excertos, ANTES da fundamentação:

1. julga cada frase com o juiz validado (`grounding_judge`, κ = 0,74);
2. as PARCIAIS são reescritas uma vez, sem o elemento que o juiz apontou, e
   julgadas outra vez: ficam se passarem a sustentadas, saem se não;
3. as NÃO SUSTENTADAS saem;
4. as que o próprio modelo declarou como conhecimento próprio (`unsupported_parts`)
   saem — numa resposta com fontes, o que não tem fonte não sai.

Ficam as sustentadas, as sem afirmação (transições, ofertas, atribuições) e as que
levam números da API (`{vN}`: têm o seu verificador). Em Knowledge Mode não corre:
aí não há excertos, e a resposta sai do conhecimento do modelo com o aviso
obrigatório (§5.2).

LIMITE DECLARADO: o juiz erra (κ = 0,74). Uma frase boa pode sair e uma parcial
pode ficar. Por isso, depois deste passo, o juiz NÃO serve para medir a
fundamentação das respostas finais — seria medir o filtro com o próprio filtro.

Cada reescrita fica na auditoria com o seu desfecho (`corrected`/`removed`): é o
par "o servidor deteta, o modelo corrige" que a H2b mede nas recusas (ADR 215),
aqui com uma correção dirigida em vez do agente a corrigir-se.
"""

import logging
import os
import re

from src.agents import grounding, grounding_judge

logger = logging.getLogger(__name__)

_sentence_check_enabled: bool | None = None


def sentence_check_enabled() -> bool:
    global _sentence_check_enabled
    if _sentence_check_enabled is None:
        _sentence_check_enabled = os.environ.get(
            # DESLIGADO por omissão (decisão do David, ADR 373): o juiz no caminho
            # da resposta custa +7 a 10 s nas respostas RAG, medido. Fica como
            # condição avaliada; o juiz corre em testes e na análise de amostras.
            "SENTENCE_CHECK_ENABLED",
            "false",
        ).strip().lower() in {"1", "true", "yes"}
    return _sentence_check_enabled


def _normalizado(texto: str) -> str:
    return " ".join(texto.split()).rstrip(" .!?;:").lower()


def _declaradas(frases: list[str], partes: list[str]) -> set[int]:
    """Os índices das frases que contêm uma parte declarada como conhecimento próprio."""
    alvos = [_normalizado(p) for p in partes if isinstance(p, str) and len(p.strip()) >= 12]
    return {
        i
        for i, f in enumerate(frases)
        if any(a and a in _normalizado(grounding.sem_citacoes(f)) for a in alvos)
    }


def _sem_as_frases(texto: str, trocas: dict[str, str]) -> str:
    """O texto com cada frase trocada (ou apagada, com "") — a primeira ocorrência.

    Depois apaga as linhas que ficaram vazias ou só com o marcador de lista, e os
    espaços duplicados, para a resposta não ficar com buracos."""
    for antiga, nova in trocas.items():
        texto = texto.replace(antiga, nova, 1)
    linhas = [ln for ln in texto.split("\n") if ln.strip() not in ("", "-", "•", "*")]
    texto = "\n".join(linhas)
    return re.sub(r"[ \t]{2,}", " ", texto).strip()


async def verificar(
    answer: str, excertos: list[str], declaradas_pelo_modelo: list[str]
) -> tuple[str, dict]:
    """A resposta só com o que tem suporte, e o relatório do que mudou.

    Nunca levanta: uma falha do juiz devolve a resposta como estava, com
    `ran: False`, e o sistema volta ao comportamento de antes."""
    frases = grounding._qualitative_sentences(answer)
    relatorio = {"ran": False, "removed": [], "rewritten": [], "outcomes": []}
    if not frases or not excertos:
        return answer, relatorio
    try:
        limpas = [grounding.sem_citacoes(f) for f in frases]
        veredictos = await grounding_judge.julgar(limpas, excertos)
        declaradas = _declaradas(frases, declaradas_pelo_modelo)
        trocas: dict[str, str] = {}
        parciais = []
        for i, (frase, v) in enumerate(zip(frases, veredictos, strict=True)):
            if i in declaradas or v["label"] == "not_supported":
                trocas[frase] = ""
                relatorio["removed"].append(
                    {"sentence": frase, "why": "declared" if i in declaradas else "not_supported"}
                )
            elif v["label"] == "partially_supported":
                parciais.append({"sentence": frase, "reason": v["reason"]})
        if parciais:
            novas = await grounding_judge.reescrever(parciais, excertos)
            candidatas = [(p, n) for p, n in zip(parciais, novas, strict=True) if n]
            rejulgadas = (
                await grounding_judge.julgar(
                    [grounding.sem_citacoes(n) for _, n in candidatas], excertos
                )
                if candidatas
                else []
            )
            aprovadas = {
                p["sentence"]: n
                for (p, n), v in zip(candidatas, rejulgadas, strict=True)
                if v["label"] == "supported"
            }
            for p in parciais:
                if p["sentence"] in aprovadas:
                    trocas[p["sentence"]] = aprovadas[p["sentence"]]
                    relatorio["rewritten"].append(
                        {"before": p["sentence"], "after": aprovadas[p["sentence"]]}
                    )
                    relatorio["outcomes"].append({"reason": p["reason"], "outcome": "corrected"})
                else:
                    trocas[p["sentence"]] = ""
                    relatorio["removed"].append({"sentence": p["sentence"], "why": "partial"})
                    relatorio["outcomes"].append({"reason": p["reason"], "outcome": "removed"})
    except Exception:  # noqa: BLE001 — a verificação nunca custa a resposta
        logger.exception("sentence_check_failed")
        return answer, {**relatorio, "ran": False, "error": True}
    relatorio["ran"] = True
    relatorio["sentences"] = len(frases)
    return (_sem_as_frases(answer, trocas) if trocas else answer), relatorio
