"""Só sai o que os excertos sustentam (ADR 373, decisão do David).

O tema da tese é informação verificada. Os números já não saem sem fonte (o
verificador numérico); a PROSA de uma resposta RAG saía, com um aviso de baixa
confiança que disparava em 100 % das respostas e por isso não informava nada. No
piloto com citações (ADR 372): 80 % das frases sustentadas, ~20 % parciais —
quase sempre uma lista certa com um item a mais, vindo do conhecimento do modelo.

O que este passo faz, numa resposta que recebeu excertos, ANTES da fundamentação:

1. julga cada frase com o juiz validado (`grounding_judge`, κ = 0,74);
2. as PARCIAIS ficam na versão que o próprio juiz dá, só com o que os excertos
   sustentam e com a gramática corrigida (na MESMA chamada, ADRs 377, 378), desde
   que não fique mais de 50 % mais longa; senão, saem;
3. as NÃO SUSTENTADAS saem;
4. as que o próprio modelo declarou como conhecimento próprio (`unsupported_parts`)
   saem — numa resposta com fontes, o que não tem fonte não sai. EXCEPTO se o juiz
   as der como sustentadas: aí ficam e a declaração cai (ADR 386, decisão do David).

Ficam as sustentadas, as sem afirmação (transições, ofertas, atribuições) e as que
levam números da API (`{vN}`: têm o seu verificador). Em Knowledge Mode não corre:
aí não há excertos, e a resposta sai do conhecimento do modelo com o aviso
obrigatório (§5.2).

LIMITE DECLARADO: o juiz erra (κ = 0,74). Uma frase boa pode sair e uma parcial
pode ficar. Por isso, depois deste passo, o juiz NÃO serve para medir a
fundamentação das respostas finais — seria medir o filtro com o próprio filtro.

Cada reescrita fica na auditoria com o seu desfecho (`corrected`/`removed`): é o
par "o servidor deteta, o modelo corrige" que a H2c mede nas recusas (ADR 215),
aqui com uma correção dirigida em vez do agente a corrigir-se.
"""

import logging
import os
import re
from collections import Counter

from langsmith import traceable

from src.agents import grounding, grounding_judge

logger = logging.getLogger(__name__)

_sentence_check_enabled: bool | None = None


def sentence_check_enabled() -> bool:
    global _sentence_check_enabled
    if _sentence_check_enabled is None:
        _sentence_check_enabled = os.environ.get(
            # LIGADO por omissão (decisão do David, ADR 377): o objetivo é que
            # todas as respostas do chat estejam certas e verificadas. Esteve
            # desligado pelo custo (ADR 373); o juiz numa só chamada corta-o.
            "SENTENCE_CHECK_ENABLED",
            "true",
        ).strip().lower() in {"1", "true", "yes"}
    return _sentence_check_enabled


def _normalizado(texto: str) -> str:
    # As aspas à volta saem (ADR 385): o modelo declara a frase "entre aspas", e
    # com elas a declaração nunca casava com a frase que o texto tem.
    return " ".join(texto.split()).strip(" .!?;:\"'“”«»‘’").lower()


def _declaradas(frases: list[str], partes: list[str]) -> set[int]:
    """Os índices das frases que contêm uma parte declarada como conhecimento próprio."""
    alvos = [_normalizado(p) for p in partes if isinstance(p, str) and len(p.strip()) >= 12]
    return {
        i
        for i, f in enumerate(frases)
        if any(a and a in _normalizado(grounding.sem_citacoes(f)) for a in alvos)
    }


_MARCADOR_DE_LISTA = re.compile(r"(?:[-•*]|\d+[.)])\s+")


def _com_o_marcador(antes: str, depois: str) -> str:
    """A versão do juiz com o marcador de lista da frase original (ADR 464).

    O juiz devolve só o texto, e o ponto da lista saía sem o "- "."""
    m = _MARCADOR_DE_LISTA.match(antes)
    return m.group() + depois if m and not _MARCADOR_DE_LISTA.match(depois) else depois


def _sem_as_frases(texto: str, trocas: dict[str, str]) -> str:
    """O texto com cada frase trocada (ou apagada, com "") — a primeira ocorrência.

    Depois apaga as linhas que ficaram vazias ou só com o marcador de lista, e os
    espaços duplicados, para a resposta não ficar com buracos."""
    for antiga, nova in trocas.items():
        texto = texto.replace(antiga, nova, 1)
    linhas = [ln for ln in texto.split("\n") if ln.strip() not in ("", "-", "•", "*")]
    texto = "\n".join(linhas)
    return re.sub(r"[ \t]{2,}", " ", texto).strip()


def reescrita_aceitavel(antes: str, depois: str) -> bool:
    """Se a versão do juiz pode substituir a frase (ADR 378, decisão do David).

    O juiz pode corrigir a gramática e usar o que os excertos dizem — é ELE quem
    confirma que está nos excertos: o servidor não o consegue palavra a palavra,
    porque as respostas vêm noutra língua que não a dos excertos. A única guarda é
    o tamanho: uma versão mais de 50 % mais longa do que a frase já não é a frase
    corrigida, é outra. (A guarda anterior, "só eliminação", ADR 377, deixava frases
    gramaticalmente partidas.)"""
    return bool(depois.strip()) and len(depois) <= 1.5 * len(antes)


# Um passo com nome no trace (ADR 428): sem ele, o que o juiz tirou ou reescreveu
# só se via a comparar o `final_answer` do estado inteiro antes e depois do nó
# `verify`. Os excertos não entram, que já estão no passo da pesquisa.
@traceable(
    name="sentence_check",
    run_type="chain",
    process_inputs=lambda entrada: {"answer": entrada.get("answer")},
    process_outputs=lambda saida: {
        "final_answer": saida[0],
        **{
            k: saida[1].get(k)
            for k in ("removed", "rewritten", "meta_removed", "labels")
            if saida[1].get(k)
        },
    },
)
async def verificar(
    answer: str,
    excertos: list[str],
    declaradas_pelo_modelo: list[str],
    *,
    so_as_declaradas: bool = False,
    so_estas: list[str] | None = None,
) -> tuple[str, dict]:
    """A resposta só com o que tem suporte, e o relatório do que mudou.

    `so_as_declaradas` (ADR 407): fora do RAG, o juiz só julga as frases que o
    modelo declarou como conhecimento próprio, contra os resultados das
    ferramentas; as outras ficam como estão (os números têm a sua régua).

    `so_estas` (ADR 435): o juiz só julga estas frases, sem as tratar como
    declaradas: as frases com números que a régua da prosa não encontrou na fonte.

    Nunca levanta: uma falha do juiz devolve a resposta como estava, com
    `ran: False`, e o sistema volta ao comportamento de antes."""
    frases = grounding._qualitative_sentences(answer)
    relatorio = {"ran": False, "removed": [], "rewritten": [], "outcomes": []}
    if so_as_declaradas:
        indices = _declaradas(frases, declaradas_pelo_modelo)
        frases = [f for i, f in enumerate(frases) if i in indices]
    if so_estas is not None:
        indices = _declaradas(frases, so_estas)
        frases = [f for i, f in enumerate(frases) if i in indices]
    if not frases or not excertos:
        return answer, relatorio
    try:
        limpas = [grounding.sem_citacoes(f) for f in frases]
        veredictos = await grounding_judge.julgar(limpas, excertos)
        # A taxa de intervenção do juiz é a métrica de fundamentação (ADR 379): os
        # rótulos de TODAS as frases, antes do corte, ficam no relatório.
        relatorio["labels"] = dict(Counter(v["label"] or "sem_veredicto" for v in veredictos))
        # Fidelidade (ADR 380): afirmações sustentadas sobre afirmações, antes do corte.
        relatorio["claims"] = sum(v.get("claims") or 0 for v in veredictos)
        relatorio["supported_claims"] = sum(v.get("supported_claims") or 0 for v in veredictos)
        declaradas = _declaradas(frases, declaradas_pelo_modelo)
        trocas: dict[str, str] = {}
        parciais = []
        # De onde vem cada frase que FICA, pelo número do excerto que o juiz deu
        # (ADR 430): é daqui que sai a lista de fontes quando o juiz correu.
        fontes: list[dict] = []
        for i, (frase, v) in enumerate(zip(frases, veredictos, strict=True)):
            if v["label"] == "supported":
                fontes.append({"sentence": frase, "excerpt": v.get("excerpt")})
            # Uma frase que acaba em ":" abre o que vem a seguir ("Os riscos, segundo
            # o relatório X, incluem:"): é estrutura, mesmo a citar a fonte. Medido
            # no ADR 430: sem ela a resposta começava a meio de uma lista.
            if v["label"] == "meta" and frase.rstrip().endswith(":"):
                continue
            if v["label"] == "meta":
                # Sobre a resposta ou as fontes, não sobre o mundo (ADR 430): uma
                # oferta, "estes pontos vêm do relatório X". O leitor já recebe a
                # lista de fontes do servidor, e uma oferta aqui não é uma das que o
                # sistema sabe cumprir (`suggested_follow_ups`). Sai, e não conta
                # como afirmação sem suporte na nota ao leitor.
                trocas[frase] = ""
                relatorio.setdefault("meta_removed", []).append(frase)
            elif i in declaradas and v["label"] == "supported":
                # Declarada como conhecimento próprio, mas o JUIZ — que leu os
                # excertos — dá-a como sustentada: fica, e a declaração cai
                # (decisão do David, 2026-12-01; afina a ADR 373). Medido no
                # HI2-07: o modelo declarou a frase principal, o juiz sustentou-a,
                # e a regra antiga tirava-a da resposta.
                relatorio.setdefault("declared_but_supported", []).append(frase)
            elif i in declaradas or v["label"] == "not_supported":
                trocas[frase] = ""
                relatorio["removed"].append(
                    {"sentence": frase, "why": "declared" if i in declaradas else "not_supported"}
                )
            elif v["label"] == "partially_supported":
                parciais.append(
                    {
                        "sentence": frase,
                        "reason": v["reason"],
                        "supported_text": v.get("supported_text"),
                        "excerpt": v.get("excerpt"),
                    }
                )
        for p in parciais:
            nova = p["supported_text"]
            if nova and reescrita_aceitavel(p["sentence"], nova):
                nova = _com_o_marcador(p["sentence"], nova)
                trocas[p["sentence"]] = nova
                fontes.append({"sentence": nova, "excerpt": p.get("excerpt")})
                relatorio["rewritten"].append({"before": p["sentence"], "after": nova})
                relatorio["outcomes"].append({"reason": p["reason"], "outcome": "corrected"})
            else:
                trocas[p["sentence"]] = ""
                relatorio["removed"].append({"sentence": p["sentence"], "why": "partial"})
                relatorio["outcomes"].append(
                    {
                        "reason": p["reason"],
                        "outcome": "removed" if not nova else "removed_too_long",
                    }
                )
    except Exception:  # noqa: BLE001 — a verificação nunca custa a resposta
        logger.exception("sentence_check_failed")
        return answer, {**relatorio, "ran": False, "error": True}
    relatorio["ran"] = True
    relatorio["sentences"] = len(frases)
    relatorio["sources"] = fontes
    return (_sem_as_frases(answer, trocas) if trocas else answer), relatorio
