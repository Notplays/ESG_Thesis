"""Uma tentativa de reescrever a frase, depois de lhe mostrar o valor certo.

A fronteira que isto respeita (ADR 191): julgar a prosa exige semântica e foi
retirado com razão (ADR 174). **Reescrevê-la não exige nenhuma.** O gatilho é
determinista — um desvio material ou uma comparação sem suporte, ambos
detetados por contagem — e o modelo não avalia nada: recebe o valor verdadeiro e
volta a fazer o que já faz, escrever prosa. O servidor continua dono do número.

UMA tentativa, nunca um ciclo, e a reescrita só é aceite se MELHORAR
estritamente. Se empatar ou piorar, fica a resposta original com o aviso que já
tinha — o pior resultado possível aqui seria trocar um aviso por outro e
apresentar isso como correção.
"""

import logging
import os

from src.models.contracts import RephrasedClaim
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "rephrase_claim"
# Rewriting one sentence is mechanical: default effort spent 2238 output
# tokens and 31s on it (ADR 300).
REASONING_EFFORT = os.environ.get("REPHRASE_REASONING_EFFORT", "minimal").strip()


def _findings_text(
    desvios: list[dict], relacoes: list[dict], normalizacoes: list[dict] | None = None
) -> str:
    """O que o servidor encontrou, em texto, para entrar no prompt.

    Escrito do lado do servidor a partir dos sinais, nunca pedido ao modelo: é
    a mesma regra do `role` e do `unservable_requests` (ADR 175/177)."""
    linhas = []
    for desvio in desvios:
        linhas.append(
            f"- Placeholder {{{desvio['placeholder']}}}: you expected "
            f"{desvio['claimed']}, but the address you cited holds "
            f"{desvio['addressed']}. That is the TRUE value."
        )
    for relacao in relacoes:
        paises = " and ".join(relacao["countries_named"])
        linhas.append(
            f"- Placeholder {{{relacao['placeholder']}}}: the sentence names "
            f"{paises} but the number is {relacao.get('addressed_country')}'s own "
            "value, not a comparison between them. No comparison was computed."
        )
    for norma in normalizacoes or []:
        # Aqui o servidor SABE o número certo, ao contrário da ADR 190: está no
        # resultado que ficou por citar. Por isso a instrução é dar-lho, e não
        # pedir-lhe que estreite a frase (ADR 193).
        linhas.append(
            f"- A normalisation WAS computed in this turn and its result is "
            f"{norma['output']}"
            + (f" ({norma['formula']})" if norma.get("formula") else "")
            + ". Your answer states a normalised quantity but cites the raw value "
            "instead. Cite that computed result, with source_tool_call_id "
            f'"{norma["source_tool_call_id"]}", and write the sentence for it.'
        )
    return "\n".join(linhas)


def _usable(reescrito: RephrasedClaim, marcadores: set[str]) -> bool:
    """A reescrita mexeu só no que podia mexer?

    Os marcadores são o contrato: são eles que o servidor preenche. Um marcador
    novo chega ao leitor como um buraco, e um em falta deixa um número fora da
    resposta sem ninguém notar."""
    if not reescrito.answer_text.strip():
        return False
    # `marcadores` já vem com as chaves ("{v1}"): envolvê-las outra vez dava
    # "{{v1}}" e NADA casava, o que descartava todas as reescritas em silêncio.
    return _placeholders_in(reescrito.answer_text) == marcadores


def _placeholders_in(texto: str) -> set[str]:
    import re

    return set(re.findall(r"\{v\d+\}", texto or ""))


async def rephrase_once(
    *,
    answer_text: str,
    cited_values: list[dict],
    desvios: list[dict],
    relacoes: list[dict],
    normalizacoes: list[dict] | None = None,
    trace_id: str | None = None,
) -> tuple[str, list[dict], str] | None:
    """(answer_text, cited_values, prompt_version) reescritos, ou None.

    None em TODAS as falhas — timeout, esquema recusado, marcadores alterados.
    Uma reescrita que não se pode usar não é um erro do turno: é o turno a
    continuar com o que já tinha."""
    if not desvios and not relacoes and not normalizacoes:
        return None

    marcadores = _placeholders_in(answer_text)
    if not marcadores:
        return None

    # O carregamento do prompt entra no MESMO try que a chamada, e
    # deliberadamente: esta é uma segunda tentativa sobre uma resposta que já
    # está escrita e já tem o seu aviso. Nada aqui pode derrubar o turno — se
    # a configuração não responder, entrega-se o que já havia.
    try:
        loaded = await prompts.get_active_prompt(PROMPT_NAME)
        prompt = loaded.template.format(
            findings=_findings_text(desvios, relacoes, normalizacoes),
            answer_text=answer_text,
        )
        prompt_version = f"{loaded.name}:{loaded.version}"
        completion = await llm.complete(
            prompt,
            response_model=RephrasedClaim,
            prompt_version=prompt_version,
            reasoning_effort=REASONING_EFFORT,
        )
    except Exception as exc:  # noqa: BLE001 - uma reescrita indisponível não é um erro do turno
        logger.warning(
            "rephrase_unavailable",
            extra={"trace_id": trace_id, "error": str(exc)},
        )
        return None

    reescrito = completion.parsed
    if not _usable(reescrito, marcadores):
        logger.warning(
            "rephrase_discarded_placeholders_changed",
            extra={"trace_id": trace_id},
        )
        return None

    # As citações reescritas substituem as antigas APENAS no valor declarado e
    # só para os marcadores que vieram: a morada continua a ser a que o modelo
    # deu antes, porque o que se lhe pediu foi mudar a FRASE, não a fonte.
    por_marcador = {c.get("placeholder"): c for c in reescrito.cited_values if c.get("placeholder")}
    novos = []
    for cited in cited_values:
        proposto = por_marcador.get(cited.get("placeholder"))
        if proposto is not None and "value" in proposto:
            novos.append({**cited, "value": proposto["value"]})
        else:
            novos.append(dict(cited))

    logger.info(
        "rephrase_applied",
        extra={"trace_id": trace_id, "reason": reescrito.reason[:200]},
    )
    return reescrito.answer_text, novos, prompt_version
