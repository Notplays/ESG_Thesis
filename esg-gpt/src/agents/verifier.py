"""Verifier — checks every numeric value the agent cites against the real,
server-side tool result it claims to come from.

Citing a source (submit_final_answer.cited_values) is always required —
that's just a provenance contract. `VERIFY_NUMBERS_ENABLED` (read once,
module-level cache) controls whether that citation is actually CHECKED
against `state["tool_call_results"]`, or passed through unverified.

Compares by VALUE, never by id: neither provider this project uses reliably
echoes back the exact `tool_call_id` when asked to cite a source (confirmed
live — one model wrote a descriptive string instead of a real id). So the
lookup never stops at the cited `source_tool_call_id`: it tries that id
first, then falls back to searching the value across the WHOLE conversation's
tool results — a wrong or invented id should never make a genuine value
look unverifiable just because it lives under a different id.

Auto-correction only applies when the source has one unambiguous primary
value (a scalar `run_analysis.output`, or a bundle with a single non-null
value) — a multi-value series has no single defensible "correction", so it's
marked divergent instead; report.py decides how to phrase that to the user.
Grounding (RAG citation matching) is out of scope — not implemented yet.
"""

import logging
import os
import re

from src.agents import grounding, value_refs
from src.models.contracts import GroundingReport, RankedChunk, VerificationReport
from src.models.state import ESGQueryState

logger = logging.getLogger(__name__)

_NUMERIC_TYPES = (int, float)
_FLOAT_TOLERANCE = 1e-6

_verify_enabled: bool | None = None


def _is_verification_enabled() -> bool:
    global _verify_enabled
    if _verify_enabled is None:
        _verify_enabled = os.environ.get("VERIFY_NUMBERS_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    return _verify_enabled


def _matches(claimed: float, addressed: float) -> bool:
    return abs(claimed - addressed) <= _FLOAT_TOLERANCE


def _is_rounding(claimed: float, addressed: float) -> bool:
    """O valor declarado é um ARREDONDAMENTO do endereçado?

    É a distinção que separa um desvio benigno de um material, e não precisa de
    limiar nenhum calibrado. O modelo escreve `{vN}` e o servidor insere o valor
    endereçado, por isso o número na resposta está sempre certo — o que o desvio
    diz é que o modelo *queria* outro número, e a pergunta é se a frase que ele
    escreveu continua verdadeira com o número que o servidor inseriu.

    Se escreveu 36.2 e a morada dá 36.155, a frase aguenta: o que ele quis dizer
    e o que lá está são a mesma quantidade com precisão diferente. Se escreveu
    57136 e a morada dá 2023, não são a mesma quantidade — e a frase à volta foi
    redigida para a outra (foi este o caso observado ao vivo, ADR 169).

    Um erro de ESCALA (384.9 contra 384935.7, Mt contra kt) não é
    arredondamento, e deliberadamente: a unidade que o modelo escreveu na prosa
    foi escolhida para o número dele.

    LIMITE conhecido: em precisão inteira a regra é permissiva. O valor chega
    como float, onde `12` e `12.0` são indistinguíveis, pelo que 11.6 conta como
    arredondamento de 12 — 3.4% de diferença. Aceitável porque o critério é "a
    frase aguenta?", e "foi 11.6" continua verdadeiro; e a diferença relativa
    fica registada em todos os casos, para o limite poder ser revisto com dados
    em vez de com um limiar escolhido agora.
    """
    if addressed == 0:
        return abs(claimed) <= _FLOAT_TOLERANCE
    # A precisão do próprio valor declarado: quantas casas decimais tem.
    texto = f"{claimed:.10f}".rstrip("0")
    casas = len(texto.split(".")[1]) if "." in texto else 0
    return round(addressed, casas) == round(claimed, casas)


def _relative_difference(claimed: float, addressed: float) -> float:
    """Guardada mesmo quando o desvio é benigno: a contagem sem a magnitude foi
    o que impediu, uma vez, escolher um limiar a partir de dados reais — 820
    turnos, sete desvios, e nenhuma quantidade registada (ADR 169)."""
    if addressed == 0:
        return abs(claimed)
    return abs(claimed - addressed) / abs(addressed)


def _empty_report(*, enabled: bool, checked_count: int = 0) -> VerificationReport:
    return VerificationReport(
        enabled=enabled,
        checked_count=checked_count,
        verified_count=0,
    )


# Campos que o modelo pode citar e que NÃO são números. O valor sai do
# resultado da ferramenta, tal como um número sai — a regra é a mesma, só
# muda o que se lê do ponto de dados (ADR 149).
_TEXT_FIELDS = {"indicator_code": "indicator_code", "indicator_name": "indicator_name"}


def _text_attribute(results: dict, cited: dict, atributo: str) -> tuple[str | None, str | None]:
    """(id do resultado, atributo) para a citação, ou (None, None).

    Procura primeiro pelo `source_tool_call_id`. Se esse id não existir — o
    modelo inventa ids descritivos com frequência conhecida (ADR 116) —
    procura um resultado do MESMO indicador, que é a morada semântica. É o
    mesmo princípio do `resolve_across`: a morada é a chave, o id é uma
    pista."""

    def _ler(resultado) -> str | None:
        if not isinstance(resultado, dict):
            return None
        valor = resultado.get(atributo)
        return valor if isinstance(valor, str) and valor else None

    source_id = cited.get("source_tool_call_id")
    texto = _ler(results.get(source_id)) if source_id else None
    if texto is not None:
        return source_id, texto

    codigo = cited.get("indicator_code")
    if codigo:
        for tool_call_id, resultado in results.items():
            if isinstance(resultado, dict) and resultado.get("indicator_code") == codigo:
                texto = _ler(resultado)
                if texto is not None:
                    return tool_call_id, texto
        return None, None

    # Sem indicador na morada: só se aceita quando o turno inteiro não deixa
    # dúvida — um valor distinto para este atributo entre todos os
    # resultados. Com dois indicadores em jogo é ambíguo, e ambíguo é
    # lacuna, nunca um palpite (ADR 149).
    candidatos = {}
    for tool_call_id, resultado in results.items():
        texto = _ler(resultado)
        if texto is not None:
            candidatos.setdefault(texto, tool_call_id)
    if len(candidatos) == 1:
        texto, tool_call_id = next(iter(candidatos.items()))
        return tool_call_id, texto
    return None, None


def _year_as_number(year) -> float | None:
    """O ano da morada como número, ou None se não houver ano utilizável."""
    if year is None:
        return None
    try:
        return float(str(year).strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# O país que a FRASE nomeia (ADR 170)
# --------------------------------------------------------------------------


def _countries_in_turn(tool_call_results: dict) -> set[str]:
    """Os países que aparecem nos resultados deste turno.

    Poucos, sempre: é o conjunto que se procura na frase, e procurar só estes
    evita ter de extrair entidades de texto livre. O que não está nos
    resultados não pode ser endereçado, logo não interessa aqui."""
    codigos: set[str] = set()
    for resultado in tool_call_results.values():
        if not isinstance(resultado, dict):
            continue
        for bundle in resultado.get("bundles") or []:
            if codigo := bundle.get("country_code"):
                codigos.add(codigo)
        valores = resultado.get("values")
        if isinstance(valores, dict):
            codigos.update(k for k, v in valores.items() if not isinstance(v, dict) and len(k) == 3)
    return codigos


def _sentence_with(answer: str, placeholder: str) -> str:
    """A frase que contém o marcador, ou o texto todo se não houver pontuação.

    A frase e não o parágrafo: num parágrafo com dois países, ambos apareceriam
    e a verificação não decidiria nada."""
    marcador = f"{{{placeholder}}}"
    posicao = (answer or "").find(marcador)
    if posicao < 0:
        return ""
    inicio = max(answer.rfind(fim, 0, posicao) for fim in (".", "!", "?", "\n", ";"))
    fim_frase = min(
        (p for p in (answer.find(c, posicao) for c in (".", "!", "?", "\n", ";")) if p >= 0),
        default=len(answer),
    )
    return answer[inicio + 1 : fim_frase]


def _country_named_in_sentence(
    answer: str, placeholder: str, candidatos: set[str], locale: str | None
) -> str | None:
    """O país que a frase do marcador nomeia, se nomear exactamente um.

    Comparado contra os nomes localizados dos países PRESENTES no turno, o que
    torna a verificação exacta em vez de heurística. Exactamente um: uma frase
    que compare dois países não diz qual pertence a este marcador, e adivinhar
    seria pior do que não verificar."""
    if not placeholder or not candidatos:
        return None
    frase = _sentence_with(answer, placeholder).lower()
    if not frase:
        return None
    from src.tools import resolution

    nomeados = set()
    for codigo in candidatos:
        nomes = {resolution.localized_country_name(codigo, locale).lower()}
        if locale != "en":
            nomes.add(resolution.localized_country_name(codigo, "en").lower())
        if any(nome and nome in frase for nome in nomes):
            nomeados.add(codigo)
    return next(iter(nomeados)) if len(nomeados) == 1 else None


def _suspected_swaps(
    answer: str, cited_values: list[dict], candidatos: set[str], locale: str | None
) -> list[dict]:
    """Marcadores cujo país, pela ORDEM da frase, não é o que a morada aponta.

    A construção protege os VALORES — todos vêm da fonte — mas não protege o
    EMPARELHAMENTO: "Portugal tinha {v1}% e o Brasil {v2}%" com as moradas ao
    contrário dá dois números reais nos lugares trocados, e a verificação de
    país por frase não o apanha, porque a frase nomeia dois países e recusa
    adivinhar (ADR 170).

    Aqui adivinha-se, mas só para AVISAR, nunca para reescrever. A regra é o
    país nomeado mais próximo antes do marcador, e ela tem contra-exemplos
    reais — "Entre Portugal e o Brasil, o primeiro tinha {v1}%" empareja mal.
    Uma correção errada é um erro silencioso; um aviso a mais é só um aviso a
    mais (ADR 171)."""
    from src.tools import resolution

    posicoes: dict[str, list[int]] = {}
    for codigo in candidatos:
        nomes = {resolution.localized_country_name(codigo, locale)}
        if locale != "en":
            nomes.add(resolution.localized_country_name(codigo, "en"))
        for nome in nomes:
            inicio = 0
            while nome and (encontrado := answer.find(nome, inicio)) >= 0:
                posicoes.setdefault(codigo, []).append(encontrado)
                inicio = encontrado + 1

    suspeitas = []
    for cited in cited_values:
        placeholder = cited.get("placeholder")
        endereçado = cited.get("country_code")
        if not placeholder or not endereçado:
            continue
        marcador = f"{{{placeholder}}}"
        local = answer.find(marcador)
        if local < 0:
            continue
        frase_inicio = local - len(_sentence_with(answer, placeholder).split(marcador)[0])
        anteriores = [
            (pos, codigo)
            for codigo, locais in posicoes.items()
            for pos in locais
            if frase_inicio <= pos < local
        ]
        if not anteriores:
            continue
        _, mais_proximo = max(anteriores)
        if mais_proximo != endereçado:
            suspeitas.append(
                {
                    "placeholder": placeholder,
                    "addressed_country": endereçado,
                    "country_before_placeholder": mais_proximo,
                }
            )
    return suspeitas


# --------------------------------------------------------------------------
# Afirmações que os NÚMEROS decidem (ADR 172)
# --------------------------------------------------------------------------

# Uma afirmação de direção — "subiu", "caiu" — não é prosa que se avalia: é o
# SINAL de uma diferença entre dois pontos de dados que o servidor tem. Se é
# conclusível a partir dos números, é verificável a partir dos números.
#
# Vocabulário só para as línguas escritas à mão do catálogo. Para as outras a
# verificação é SALTADA e contada — uma lista de verbos gerada por tradução
# automática decidiria estados a partir de vocabulário que ninguém reviu.
_SUBIU = {
    "pt": ("subiu", "subiram", "aumentou", "aumentaram", "cresceu", "cresceram", "agravou"),
    "en": ("rose", "increased", "grew", "climbed", "went up", "risen", "higher than in"),
    "es": ("subió", "subieron", "aumentó", "aumentaron", "creció", "crecieron"),
    "fr": ("augmenté", "augmentation", "progressé", "monté"),
    "it": ("aumentato", "aumentata", "cresciuto", "salito"),
    "de": ("gestiegen", "zugenommen", "erhöht", "gewachsen"),
}
_DESCEU = {
    "pt": ("desceu", "desceram", "caiu", "caíram", "diminuiu", "diminuíram", "reduziu", "recuou"),
    "en": ("fell", "dropped", "declined", "decreased", "fallen", "went down", "lower than in"),
    "es": ("bajó", "bajaron", "cayó", "cayeron", "disminuyó", "disminuyeron", "descendió"),
    "fr": ("baissé", "diminué", "reculé", "chuté"),
    "it": ("diminuito", "calato", "scesa", "sceso", "ridotto"),
    "de": ("gefallen", "gesunken", "abgenommen", "verringert", "zurückgegangen"),
}
_ANO_NA_FRASE = re.compile(r"\b(?:19|20)\d{2}\b")


def _previous_value(tool_call_results: dict, cited: dict) -> tuple[int, float] | None:
    """O valor do ano anterior DISPONÍVEL na mesma série, se existir.

    Da mesma série e não de outra qualquer: o ponto de comparação de "subiu" é o
    ponto anterior do mesmo indicador e do mesmo país."""
    ano = _year_as_number(cited.get("year"))
    if ano is None:
        return None
    for resultado in tool_call_results.values():
        if not isinstance(resultado, dict):
            continue
        for bundle in resultado.get("bundles") or []:
            if cited.get("country_code") and bundle.get("country_code") != cited["country_code"]:
                continue
            indicador = cited.get("indicator_code")
            if indicador and bundle.get("indicator_code") != indicador:
                continue
            anteriores = [
                (int(a), float(v))
                for a, v in (bundle.get("values") or {}).items()
                if str(a).isdigit() and int(a) < ano and isinstance(v, (int, float))
            ]
            if anteriores:
                return max(anteriores)
    return None


def _false_direction_claims(
    answer: str, cited_values: list[dict], tool_call_results: dict, locale: str | None
) -> tuple[list[dict], int]:
    """(afirmações de direção contrariadas pelos dados, verificações saltadas).

    Saltadas quando: a língua não tem vocabulário revisto, a frase nomeia OUTRO
    ano (o ponto de comparação passa a ser ambíguo — "subiu desde 1990" não é
    uma afirmação sobre o ano anterior), ou a série não tem ponto anterior."""
    idioma = (locale or "en").split("-")[0]
    if idioma not in _SUBIU:
        return [], len([c for c in cited_values if c.get("placeholder")])

    falsas: list[dict] = []
    saltadas = 0
    for cited in cited_values:
        placeholder = cited.get("placeholder")
        if not placeholder or cited.get("unresolved"):
            continue
        frase = _sentence_with(answer, placeholder)
        if not frase:
            continue
        baixo = frase.lower()
        diz_subiu = any(p in baixo for p in _SUBIU[idioma])
        diz_desceu = any(p in baixo for p in _DESCEU[idioma])
        if diz_subiu == diz_desceu:  # nenhuma das duas, ou ambas
            continue
        # Um ano na frase que não seja o da citação torna o ponto de comparação
        # ambíguo: "subiu desde 1990" não é uma afirmação sobre o ano anterior.
        anos = set(_ANO_NA_FRASE.findall(frase)) - {str(cited.get("year"))}
        if anos:
            saltadas += 1
            continue
        anterior = _previous_value(tool_call_results, cited)
        atual = _as_float(cited.get("value"))
        if anterior is None or atual is None:
            saltadas += 1
            continue
        ano_anterior, valor_anterior = anterior
        subiu_de_facto = atual > valor_anterior
        if subiu_de_facto != diz_subiu:
            falsas.append(
                {
                    "placeholder": placeholder,
                    "claim": "increase" if diz_subiu else "decrease",
                    "value": atual,
                    "previous_year": ano_anterior,
                    "previous_value": valor_anterior,
                }
            )
    return falsas, saltadas


# Afirmações de RÁCIO. Também decididas pelos números, e com a mesma
# disciplina: só as relações cujo vocabulário é inequívoco, e uma tolerância
# larga — "quase o dobro" não é "exactamente 2.0", e o que se apanha é a
# afirmação que os dados contrariam, não a imprecisão retórica.
_RACIOS = {
    "pt": (
        (("o dobro", "duas vezes", "duplicou"), 2.0),
        (("metade", "metade do"), 0.5),
        (("o triplo", "três vezes", "triplicou"), 3.0),
    ),
    "en": (
        (("double", "twice", "doubled"), 2.0),
        (("half", "halved"), 0.5),
        (("triple", "three times", "tripled"), 3.0),
    ),
    "es": (
        (("el doble", "dos veces", "duplicó"), 2.0),
        (("la mitad",), 0.5),
        (("el triple", "tres veces"), 3.0),
    ),
    "fr": (
        (("le double", "deux fois", "doublé"), 2.0),
        (("la moitié",), 0.5),
        (("le triple", "trois fois"), 3.0),
    ),
    "it": (
        (("il doppio", "due volte", "raddoppiato"), 2.0),
        (("la metà",), 0.5),
        (("il triplo", "tre volte"), 3.0),
    ),
    "de": (
        (("doppelt", "zweimal", "verdoppelt"), 2.0),
        (("hälfte", "halbiert"), 0.5),
        (("dreifach", "dreimal"), 3.0),
    ),
}
# Uma afirmação de rácio é retórica: "quase o dobro" com 1.8 é honesto e com
# 1.02 não é. A banda é deliberadamente larga — apanhar a imprecisão de um
# escritor gastaria a atenção do leitor no caso em que ele tem razão.
_RACIO_BANDA = (0.6, 1.6)


def _false_ratio_claims(
    answer: str, cited_values: list[dict], tool_call_results: dict, locale: str | None
) -> list[dict]:
    """Afirmações de rácio que os dados contrariam.

    "quase o dobro do ano anterior" é aritmética sobre dois pontos que o
    servidor tem: o valor citado e o ponto anterior da mesma série. Verificável
    porque é conclusível — foi o argumento do utilizador, e está certo."""
    idioma = (locale or "en").split("-")[0]
    if idioma not in _RACIOS:
        return []
    falsas = []
    for cited in cited_values:
        placeholder = cited.get("placeholder")
        if not placeholder or cited.get("unresolved"):
            continue
        frase = _sentence_with(answer, placeholder).lower()
        if not frase:
            continue
        if set(_ANO_NA_FRASE.findall(frase)) - {str(cited.get("year"))}:
            continue
        for termos, esperado in _RACIOS[idioma]:
            if not any(t in frase for t in termos):
                continue
            anterior = _previous_value(tool_call_results, cited)
            atual = _as_float(cited.get("value"))
            if anterior is None or atual is None or not anterior[1]:
                continue
            racio = atual / anterior[1]
            fator = racio / esperado
            if not _RACIO_BANDA[0] <= fator <= _RACIO_BANDA[1]:
                falsas.append(
                    {
                        "placeholder": placeholder,
                        "claimed_ratio": esperado,
                        "actual_ratio": round(racio, 3),
                        "previous_year": anterior[0],
                        "previous_value": anterior[1],
                    }
                )
            break
    return falsas


def _as_float(valor) -> float | None:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


async def run(state: ESGQueryState) -> ESGQueryState:
    """Verificação numérica e, a seguir, fundamentação (4.5).

    Nesta ordem e neste nó porque a fundamentação pontua a prosa DO MODELO:
    o `report` ainda não acrescentou as suas notas determinísticas nem
    preencheu os marcadores, e pontuar texto nosso contra os documentos
    mediria a nossa redação, não a resposta."""
    verificado = await _verify_numbers(state)
    return {**verificado, "grounding": await _score_grounding(verificado)}


async def _score_grounding(state: ESGQueryState) -> GroundingReport | None:
    """Um relatório por resposta, ou None quando não há resposta.

    Corre mesmo quando nada foi citado: uma resposta interpretativa pode não
    ter um único número, e é exactamente essa que esta métrica existe para
    julgar. `score_answer` nunca levanta — sem excertos devolve
    `skipped(no_corpus_coverage)`, que é o ramo do Knowledge Mode (ADR 155)."""
    if state.get("final_answer") is None:
        return None
    chunks = [
        RankedChunk(**{"rerank_score": 0.0, **chunk})
        for chunk in state.get("retrieved_chunks") or []
    ]
    return await grounding.score_answer(state["final_answer"], chunks)


async def _verify_numbers(state: ESGQueryState) -> ESGQueryState:
    enabled = _is_verification_enabled()
    cited_values = state["cited_values"] or []

    if state["final_answer"] is None or not cited_values:
        return {**state, "verification": _empty_report(enabled=enabled)}

    if not enabled:
        report = _empty_report(enabled=False, checked_count=len(cited_values))
        return {**state, "verification": report}

    verified_count = 0
    repaired_source_count = 0
    reference_resolved_count = 0
    reference_mismatch_count = 0
    desvios: list[dict] = []
    reference_unresolved_count = 0
    country_repaired_count = 0
    cited_year_count = 0
    corrected_cited_values: list[dict] = []

    for cited in cited_values:
        # Atributos de TEXTO primeiro (ADR 149): o código ou o nome do
        # indicador não são números, e exigir que a morada resolva um NÚMERO
        # antes de os ler deixava-os por preencher — medido, com o modelo já
        # a declarar field="indicator_code" corretamente.
        #
        # A regra continua a ser a mesma: o valor vem do resultado da
        # ferramenta, nunca do que o modelo escreveu. O que muda é o que se
        # lê do ponto de dados.
        atributo = _TEXT_FIELDS.get(cited.get("field") or "")
        if atributo is not None:
            origem, texto = _text_attribute(state["tool_call_results"], cited, atributo)
            if texto is not None:
                reference_resolved_count += 1
                verified_count += 1
                corrected_cited_values.append(
                    {**cited, "value": texto, "verified": True, "source_tool_call_id": origem}
                )
                continue
            reference_unresolved_count += 1
            logger.warning(
                "verifier_text_attribute_unresolved",
                extra={"trace_id": state["trace_id"], "field": cited.get("field")},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        # Uma regra só (ADR 107): a morada resolve, ou é lacuna. Não há
        # recurso ao valor que o modelo declarou — procurá-lo nos
        # resultados abençoava uma fabricação que por acaso coincidisse com
        # qualquer número do turno, e era isso que o caminho antigo fazia.
        addressed_id, addressed = value_refs.resolve_across(state["tool_call_results"], cited)
        source_id = cited.get("source_tool_call_id")

        if addressed is None:
            reference_unresolved_count += 1
            logger.warning(
                "verifier_reference_unresolved",
                extra={"trace_id": state["trace_id"], "source": source_id},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        # `field: "year"` — o modelo está a citar o RÓTULO do ponto de dados,
        # não o seu valor (ADR 145). O ano vem da própria morada, e a morada
        # já resolveu contra o resultado da ferramenta: é dado verificado,
        # não uma exceção à regra.
        #
        # A alternativa — proibir citar anos — foi tentada duas vezes, no
        # prompt e na descrição da ferramenta, e falhou nas duas. O modelo
        # cita o ano porque o ano É um dado que veio de uma ferramenta; o que
        # faltava era poder dizê-lo.
        #
        # Sem `field`, cai-se na assinatura da ADR 144: o valor declarado ser
        # exatamente o ano da morada. Fica como rede para o modelo que não
        # use o campo novo.
        ano_da_morada = _year_as_number(cited.get("year"))
        quer_o_ano = cited.get("field") == "year" or (
            ano_da_morada is not None and _matches(cited["value"], ano_da_morada)
        )
        if quer_o_ano and ano_da_morada is not None:
            addressed = ano_da_morada
            cited_year_count += 1
            logger.info(
                "verifier_cited_the_year_label",
                extra={
                    "trace_id": state["trace_id"],
                    "year": cited.get("year"),
                    "declared_field": cited.get("field"),
                },
            )

        # O país que a FRASE nomeia manda sobre o que a morada omitiu. Sem
        # isto, uma citação sem `country_code` contra um resultado com um só
        # bundle resolvia para o país desse bundle — e a frase podia nomear
        # outro. O número saía real e a afirmação falsa (ADR 170).
        pais_reparado = False
        pais_da_frase = _country_named_in_sentence(
            state["final_answer"] or "",
            cited.get("placeholder") or "",
            _countries_in_turn(state["tool_call_results"]),
            state.get("locale"),
        )
        if pais_da_frase is not None and pais_da_frase != cited.get("country_code"):
            corrigida = {**cited, "country_code": pais_da_frase}
            outro_id, outro_valor = value_refs.resolve_across(state["tool_call_results"], corrigida)
            if outro_valor is not None and not _matches(outro_valor, addressed):
                # A frase nomeia um país cujo valor existe: é esse que lá deve
                # estar. Reparado, não avisado — a morada estava incompleta e
                # o servidor sabe completá-la.
                country_repaired_count += 1
                pais_reparado = True
                logger.warning(
                    "verifier_repaired_country_from_sentence",
                    extra={
                        "trace_id": state["trace_id"],
                        "addressed_country": cited.get("country_code"),
                        "sentence_country": pais_da_frase,
                    },
                )
                addressed, addressed_id, cited = outro_valor, outro_id, corrigida
            elif outro_valor is None:
                # A frase nomeia um país que o turno não tem. Lacuna, não um
                # número de outro país: aqui o servidor não sabe completar a
                # morada, e um valor real no sítio errado é a pior saída.
                reference_unresolved_count += 1
                logger.warning(
                    "verifier_sentence_country_without_data",
                    extra={"trace_id": state["trace_id"], "country": pais_da_frase},
                )
                corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
                continue

        reference_resolved_count += 1
        verified_count += 1
        # Depois de uma reparação de país, o valor declarado refere-se ao ponto
        # de dados do OUTRO país: é a evidência que motivou a reparação, não
        # prova de que a frase está errada — a frase passou a estar certa.
        # Medido ao construir o exemplo: uma comparação trocada saía reparada E
        # com dois avisos, a avisar sobre o que acabara de ser consertado.
        if not pais_reparado and not _matches(cited["value"], addressed):
            # Apontou para um sítio e escreveu outro número. O leitor nunca
            # vê o que ele escreveu; isto conta-o — e agora também mede quanto.
            reference_mismatch_count += 1
            arredondamento = _is_rounding(cited["value"], addressed)
            desvios.append(
                {
                    "placeholder": cited.get("placeholder"),
                    "claimed": cited["value"],
                    "addressed": addressed,
                    "relative_difference": round(
                        _relative_difference(cited["value"], addressed), 6
                    ),
                    "rounding": arredondamento,
                }
            )
            logger.warning(
                "verifier_reference_mismatch",
                extra={
                    "trace_id": state["trace_id"],
                    "claimed": cited["value"],
                    "addressed": addressed,
                    "rounding": arredondamento,
                },
            )
        repaired = dict(cited)
        if addressed_id is not None and addressed_id != source_id:
            # A morada resolveu noutro resultado: repara-se a citação para
            # a proveniência continuar a resolver (invariante #3).
            repaired_source_count += 1
            repaired["source_tool_call_id"] = addressed_id
            logger.warning(
                "verifier_repaired_source_tool_call_id",
                extra={"trace_id": state["trace_id"], "cited": source_id, "actual": addressed_id},
            )
        corrected_cited_values.append({**repaired, "value": addressed, "verified": True})

    # Só as frases com VÁRIOS marcadores e vários países: com um marcador só, a
    # verificação de país já decidiu, e aplicar a ordem ali só acrescentaria
    # falsos positivos.
    multiplos = len([c for c in corrected_cited_values if c.get("placeholder")]) > 1
    trocas = (
        _suspected_swaps(
            state["final_answer"] or "",
            corrected_cited_values,
            _countries_in_turn(state["tool_call_results"]),
            state.get("locale"),
        )
        if multiplos
        else []
    )
    for troca in trocas:
        desvios.append({**troca, "rounding": False, "reason": "suspected_swap"})
        logger.warning("verifier_suspected_swap", extra={"trace_id": state["trace_id"], **troca})

    # Afirmações de direção que os dados contrariam (ADR 172). Ao contrário da
    # suspeita de troca, isto não é uma adivinha: é o sinal de uma diferença
    # entre dois pontos de dados que o servidor tem.
    falsas, direcao_saltadas = _false_direction_claims(
        state["final_answer"] or "",
        corrected_cited_values,
        state["tool_call_results"],
        state.get("locale"),
    )
    for falsa in falsas:
        desvios.append({**falsa, "rounding": False, "reason": "false_direction_claim"})
        logger.warning(
            "verifier_false_direction_claim", extra={"trace_id": state["trace_id"], **falsa}
        )

    for falsa in _false_ratio_claims(
        state["final_answer"] or "",
        corrected_cited_values,
        state["tool_call_results"],
        state.get("locale"),
    ):
        desvios.append({**falsa, "rounding": False, "reason": "false_ratio_claim"})
        logger.warning("verifier_false_ratio_claim", extra={"trace_id": state["trace_id"], **falsa})

    report = VerificationReport(
        enabled=True,
        checked_count=len(cited_values),
        verified_count=verified_count,
        repaired_source_count=repaired_source_count,
        reference_resolved_count=reference_resolved_count,
        reference_mismatch_count=reference_mismatch_count,
        reference_unresolved_count=reference_unresolved_count,
        reference_mismatches=desvios,
        country_repaired_count=country_repaired_count,
        direction_checks_skipped=direcao_saltadas,
    )
    return {**state, "verification": report, "cited_values": corrected_cited_values}
