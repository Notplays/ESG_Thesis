"""Resolving a cited value by REFERENCE instead of by declared number.

The placeholder mechanism (ADR 66) took the digits out of the model's
prose. It left one channel open: the `value` field of `cited_values`. A
number invented there, with an invented source id, could not be corrected
— there was nothing to correct it from — so it reached the user flagged
but intact.

Here the model instead ADDRESSES a number already in a tool result
(`source_tool_call_id` plus the fields that identify it within that
result), and the server reads it. A fabricated number then has no channel
to exist in: the model can point, not assert. A reference that does not
resolve yields nothing, which surfaces as a visible `{vN}` gap rather than
a plausible wrong figure — the failure mode we want.

Every shape below is addressed by fields the result already carries, not
by a synthetic handle, so tool results keep the shape the model has
already been reading (and the recorded cassettes stay valid).
"""

import logging
import math
import re
from typing import Any

logger = logging.getLogger(__name__)

_NUMERIC = (int, float)


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, _NUMERIC):
        return None
    return float(value)


def _only_non_null(values: dict[str, Any]) -> float | None:
    """The single real number in a series, when there is exactly one.

    Lets a reference omit the year for a one-value series without ever
    guessing: two candidates resolve to nothing at all."""
    numbers = [n for v in values.values() if (n := _as_number(v)) is not None]
    return numbers[0] if len(numbers) == 1 else None


# Números que um resultado carrega SOBRE O CONJUNTO, não sobre um ponto de
# dados: quantas regiões, quantos membros, que fração da série tem valores. Não
# se endereçam por país/indicador/ano porque não pertencem a nenhum — o resultado
# é a morada, e o nome do campo diz o que ler (ADR 179).
#
# Lista fechada de propósito: qualquer chave numérica de topo abriria a porta a
# um número escolhido por coincidir com o declarado.
_SCALAR_FIELDS = frozenset({"count", "coverage_ratio", "first_year", "last_year", "difference"})


def _matching_bundle(result: dict, cited: dict) -> dict | None:
    """O único bundle que a morada identifica, ou None se for zero ou vários."""
    country = cited.get("country_code")
    indicator = cited.get("indicator_code")
    matches = [
        bundle
        for bundle in result.get("bundles") or []
        if (country is None or bundle.get("country_code") == country)
        and (indicator is None or bundle.get("indicator_code") == indicator)
    ]
    return matches[0] if len(matches) == 1 else None


def _named_scalar(result: dict, cited: dict) -> float | None:
    """Um escalar que o resultado carrega sobre o CONJUNTO, lido pelo nome.

    Procura primeiro DENTRO do bundle que a morada identifica, e só depois no
    topo. A ordem importa e foi medida (M-14, ADR 180): o `first_year` e o
    `last_year` existem apenas por bundle, e o `coverage_ratio` do topo é o PIOR
    de todos os bundles — devolvê-lo a uma citação que nomeia um país seria dar a
    cobertura de outro país. Sem esta metade, uma resposta sobre as lacunas de
    uma série saía com três marcadores crus."""
    campo = cited.get("field")
    if campo not in _SCALAR_FIELDS:
        return None
    bundle = _matching_bundle(result, cited)
    if bundle is not None and (valor := _as_number(bundle.get(campo))) is not None:
        return valor
    return _as_number(result.get(campo))


# Formas que SÃO pontos de dados: se o resultado tem uma destas, o número que uma
# citação sem `field` quer é um valor da série, não um escalar do conjunto.
_DATA_SHAPES = ("bundles", "values", "output")


def _only_scalar(result: dict, cited: dict) -> float | None:
    """O único número de um resultado que não tem pontos de dados nenhuns.

    Mesma lógica do `_only_non_null` — que resolve uma série de um só valor sem
    precisar do ano — aplicada ao resultado inteiro: quando não há ambiguidade
    possível, não há nada a adivinhar. Um `list_regions` tem exactamente um
    número, a contagem.

    Medido (M-13, ADR 180): mesmo com o prompt a nomear o campo `count`, o modelo
    endereça a contagem como `field: "value"`, e a resposta saía "Consigo analisar
    {v1} grupos". Exigir o nome certo do campo é exigir que ele acerte no nome de
    uma coisa que só pode ser uma."""
    if cited.get("field") not in (None, "", "value"):
        return None
    if any(chave in result for chave in _DATA_SHAPES):
        return None
    numeros = [n for campo in _SCALAR_FIELDS if (n := _as_number(result.get(campo))) is not None]
    return numeros[0] if len(numeros) == 1 else None


def _from_bundles(result: dict, cited: dict) -> float | None:
    """fetch_indicator_data: bundles[(indicator, country)].values[year]."""
    bundle = _matching_bundle(result, cited)
    if bundle is None:
        return None
    values = bundle.get("values") or {}
    year = cited.get("year")
    if year is None:
        return _only_non_null(values)
    return _as_number(values.get(str(year)))


def _from_country_map(result: dict, cited: dict) -> float | None:
    """fetch_indicator_across_countries: one year, values keyed by country.

    O ano do RESULTADO tem de bater com o da citação (ADR 116). Sem isto,
    um resultado entre países de 2022 respondia a uma morada de 2018 — e
    como o bundle correto dava outro valor para a mesma morada, a resolução
    via duas respostas diferentes e desistia por ambiguidade. Medido: três
    dos quatro valores de um turno ficaram por resolver assim."""
    values = result.get("values") or {}
    ano = cited.get("year")
    if ano is not None and str(result.get("year")) != str(ano):
        return None
    country = cited.get("country_code")
    if country is None:
        return _only_non_null(values)
    return _as_number(values.get(country))


def _from_survey(result: dict, cited: dict) -> float | None:
    """fetch_indicator_survey: one country, values keyed by indicator, each
    {"year": ..., "value": ...} — the year travels with the value because
    "latest" differs per indicator."""
    values = result.get("values") or {}
    indicator = cited.get("indicator_code")
    entry = values.get(indicator) if indicator is not None else None
    if not isinstance(entry, dict):
        return None
    year = cited.get("year")
    if year is not None and str(entry.get("year")) != str(year):
        # The reference names a year this indicator does not hold. Refusing
        # is the point: silently returning the latest would answer a
        # question the model did not ask.
        return None
    return _as_number(entry.get("value"))


def _is_analysis(result: object) -> bool:
    """A run_analysis result: the full AnalysisResult shape, not merely
    something with an `output` key. Requiring `code` too keeps other tools
    — and hand-built test fixtures — out of this branch."""
    return isinstance(result, dict) and "output" in result and "code" in result


def resolve(result: dict, cited: dict) -> float | None:
    """The number `cited` points at inside `result`, or None.

    None is always safe: the caller leaves the placeholder unfilled and the
    gap is visible. It never falls back to the model's declared value."""
    if not isinstance(result, dict) or result.get("error"):
        return None
    if (escalar := _named_scalar(result, cited)) is not None:
        return escalar
    if (unico := _only_scalar(result, cited)) is not None:
        return unico
    if "bundles" in result:
        return _from_bundles(result, cited)
    values = result.get("values")
    if isinstance(values, dict):
        # A survey maps indicator -> {"year", "value"}; a cross-country
        # fetch maps country -> number. Told apart by the value type, not
        # by a flag, so nothing has to be added to the tool results.
        if any(isinstance(v, dict) for v in values.values()):
            return _from_survey(result, cited)
        return _from_country_map(result, cited)
    if _is_analysis(result):
        if _e_um_ponto_medido(cited):
            # Um valor MEDIDO com morada completa não se lê de uma análise
            # (ADR 386). Medido no HD-13: "o ano com maior perda" devolveu o ANO
            # (2016) como output, o modelo citou os hectares de 2016 com esse id
            # como fonte, e a resposta dizia "2016 hectares". A morada é a chave
            # e o id uma pista: sem resolver aqui, a morada encontra a série.
            return None
        # A derived value has no country and no year — the calculation IS
        # the address, so the call identifies it on its own.
        return _as_number(result.get("output"))
    return None


def _e_um_ponto_medido(cited: dict) -> bool:
    return (
        cited.get("kind") == "measured"
        and bool(cited.get("country_code"))
        and bool(cited.get("year"))
        and cited.get("field") in (None, "", "value")
    )


def _numeros_em(saida: Any) -> list[float]:
    """Todos os números dentro do output de uma análise, percorrido a fundo.

    Uma análise não devolve só escalares: medido, uma comparação entre dois
    países devolveu `{"changes": {"BRA": 1.61, "PRT": -0.44}, ...}`, e a
    versão anterior — que só lia escalares — não reconhecia nenhum deles,
    deixando as citações por resolver (ADR 116).

    Aceitar um número aninhado NÃO é abençoar uma fabricação: o output foi
    calculado pelo servidor a partir de dados do servidor, pelo que qualquer
    número lá dentro é um valor real. O valor declarado continua a servir só
    para escolher QUAL, nunca a ser o número escrito."""
    if isinstance(saida, bool):
        return []
    if isinstance(saida, _NUMERIC):
        return [float(saida)]
    if isinstance(saida, dict):
        return [n for k, v in saida.items() if not _e_morada(k) for n in _numeros_em(v)]
    if isinstance(saida, list):
        return [n for v in saida for n in _numeros_em(v)]
    return []


def _e_morada(chave: object) -> bool:
    """Uma chave de MORADA dentro do output — o ano, o país —, que não é um valor.

    Medido no HD-13 (ADR 386): "o ano com maior perda" devolveu `{"year": 2016,
    "value": 2422066}`, o modelo declarou 2016 como valor, e a citação casou com
    o ANO — a resposta dizia "2016, com 2016 hectares perdidos". O ano escreve-se
    com `{v1:year}`, que resolve pela série."""
    nome = str(chave).lower()
    return "year" in nome or nome in {"ano", "date", "country_code", "indicator_code"}


def _moradas(entradas: object) -> frozenset[tuple[str, str, str]]:
    """As moradas de um conjunto de inputs, sem os valores: (país, indicador, ano)."""
    if not isinstance(entradas, list):
        return frozenset()
    return frozenset(
        (
            str(e.get("country_code") or ""),
            str(e.get("indicator_code") or ""),
            str(e.get("year") or ""),
        )
        for e in entradas
        if isinstance(e, dict)
    )


def _analise_pelos_inputs(
    tool_call_results: dict[str, dict], cited: dict
) -> tuple[str, float] | None:
    """O cálculo cujos inputs são os MESMOS que a citação declara.

    Isto corrige um número certo atribuído à entidade errada, medido ao vivo no
    D-08: duas citações declararam o MESMO valor (21.627) com inputs de países
    DIFERENTES — Etiópia e Vietname — e as duas foram dadas por verificadas,
    porque o casamento era pelo valor declarado e uma análise do turno tinha
    produzido aquele número. O modelo fez UMA conta e citou-a duas vezes; nunca
    calculou o Vietname. A resposta saiu a dizer que os dois países tinham o
    mesmo índice, com `verificados: 2`.

    A morada é o par (citação, cálculo) e não o número: o `compute` declara em
    `inputs_used` as moradas que leu (ADR 264), e a citação declara as suas
    (ADR 259). Iguais, é o mesmo cálculo; diferentes, não é — por muito que o
    número coincida.

    None quando nenhum cálculo declara aquelas moradas, e aí o chamador deixa o
    marcador por preencher: uma lacuna visível em vez de um número confiante e
    errado."""
    pedidas = _moradas(cited.get("inputs"))
    if not pedidas:
        return None
    mesmas = []
    for rid, resultado in tool_call_results.items():
        if not _is_analysis(resultado):
            continue
        usadas = _moradas(resultado.get("inputs_used"))
        if usadas and usadas == pedidas:
            valor = _as_number(resultado.get("output"))
            if valor is not None:
                mesmas.append((rid, valor))
    if len({valor for _, valor in mesmas}) <= 1:
        return mesmas[0] if mesmas else None
    # VÁRIOS cálculos sobre as mesmas moradas, com valores diferentes (ADR 310):
    # a variação e o índice do mesmo país (ADR 303), ou a diferença e a variação
    # percentual que o servidor completou (ADR 309). Medido no D-02: "fell by
    # {v1} hectares, a {v2} percent change", e as duas saíam −7910 porque isto
    # devolvia o PRIMEIRO. O valor declarado escolhe QUAL, como no resto deste
    # módulo; o número escrito continua a vir do resultado. Nenhum, ou mais de
    # um, e fica lacuna — um número confiante e errado é pior.
    declarado = _as_number(cited.get("value"))
    if declarado is None:
        return None
    escolhidos = [
        (rid, valor)
        for rid, valor in mesmas
        # 1%: o modelo arredonda (−11.27 por −11.2748), e operações diferentes
        # sobre os mesmos pontos não dão valores a 1% um do outro.
        if math.isclose(valor, declarado, rel_tol=1e-2, abs_tol=1e-9)
    ]
    return escolhidos[0] if len({v for _, v in escolhidos}) == 1 else None


def _matching_analysis(tool_call_results: dict[str, dict], cited: dict) -> tuple[str, float] | None:
    """A ÚNICA análise do turno cujo output é o valor declarado, se houver.

    A regra anterior exigia que o turno tivesse exactamente uma análise, e
    isso não sobrevive a uma pergunta derivada real: medido ao vivo, uma
    única pergunta de variação percentual fez QUATRO `run_analysis`, e a
    citação ficou sem morada resolvível — lacuna (ADR 106).

    O valor declarado serve aqui só para escolher QUAL das análises, nunca
    como o número escrito: esse continua a vir do resultado. Duas análises
    com o mesmo output não criam ambiguidade — o número é o mesmo."""
    # Pelas MORADAS primeiro (ADR 284): um cálculo que declara os inputs que a
    # citação declara É o cálculo dela, e o valor coincidir não basta.
    if (pelos_inputs := _analise_pelos_inputs(tool_call_results, cited)) is not None:
        return pelos_inputs
    # E se a citação declara inputs que NENHUM cálculo declara, não se cai no
    # casamento pelo número: era exactamente assim que a citação do Vietname
    # ficava colada ao cálculo da Etiópia. Só os cálculos sem `inputs_used` — o
    # `run_analysis`, que recebe o bloco de dados inteiro e não declara moradas
    # — continuam a ser casados pelo valor.
    if _moradas(cited.get("inputs")) and any(
        _moradas(r.get("inputs_used")) for r in tool_call_results.values() if _is_analysis(r)
    ):
        return None
    declarado = _as_number(cited.get("value"))
    if declarado is None:
        return None
    if str(cited.get("year") or "").strip() == f"{declarado:g}":
        # O valor declarado é o ANO da própria citação: não identifica conta
        # nenhuma, é o ano confundido com o valor (ADR 386, HD-13 — o output da
        # análise era o ano 2016 e a resposta dizia "2016 hectares").
        return None
    encontrados = [
        (rid, valor)
        for rid, resultado in tool_call_results.items()
        if _is_analysis(resultado)
        for valor in _numeros_em(resultado.get("output"))
        if abs(valor - declarado) <= 1e-6
    ]
    if not encontrados:
        return None
    if len({valor for _, valor in encontrados}) > 1:
        return None
    return encontrados[0]


def addresses_analysis(tool_call_results: dict[str, dict], cited: dict) -> bool:
    """Whether this citation addresses a computed value (ADR 103).

    Derived numbers carry none of the address fields, so without this they
    fell back to the old path — the model declaring a number and the server
    hunting for it. That left the fabrication channel open for exactly the
    values that exist nowhere in the source data.

    Naming an analysis result is enough. When the id names nothing (the
    model invents ids), the turn must hold exactly ONE analysis and the
    declared value must match its output: here the declared number is used
    only to DISAMBIGUATE which result was meant, never as the number
    written — that still comes from the result."""
    named = tool_call_results.get(cited.get("source_tool_call_id"))
    if _is_analysis(named):
        return True
    if named is not None:
        return False
    return _matching_analysis(tool_call_results, cited) is not None


def resolve_across(
    tool_call_results: dict[str, dict], cited: dict
) -> tuple[str | None, float | None]:
    """The (result id, value) the address points at, searching every result
    of the turn — not just the one the model named.

    Measured live (ADR 103): the model gets the SEMANTIC address right
    (country, indicator, year copied from the result it just read) and the
    OPAQUE one wrong — it wrote "call_fetch_indicator_data" where the real
    id was "call_jomPioJxBE05TYQYl2oqrxl4". Keying on the id it names
    therefore turned every citation into a gap. The id is a hint; the
    address is the key.

    Two results holding different numbers for the same address resolve to
    nothing: an ambiguous address must never be guessed at.
    """
    named = cited.get("source_tool_call_id")
    preferred = tool_call_results.get(named)
    if preferred is not None and (value := resolve(preferred, cited)) is not None:
        # Um valor NORMALIZADO existe apenas no resultado da análise; a morada
        # que o modelo escreve é a do `fetch` de onde os dados vieram, porque é
        # lá que estão o país, o indicador e o ano. Observado ao vivo (ADR 178):
        # numa pergunta por milhão de habitantes o modelo declarou 15770.3 —
        # exactamente o output da análise — e endereçou o bundle, que resolve
        # para 3290645. A morada resolvia, logo a análise nunca era consultada,
        # e a resposta saía com o total bruto sob a frase normalizada.
        #
        # Isto NÃO é recorrer ao valor declarado: ele escolhe QUAL dos
        # resultados do servidor se lê, como no `_matching_analysis`, e o número
        # escrito continua a vir do resultado. Só dispara quando a morada
        # nomeada dá um número DIFERENTE do output de uma análise do turno — se
        # coincidirem, não há nada a decidir.
        # Uma cópia de PARTE ({v1:start_value}) não declara nada seu — o valor
        # que traz é o do pai, e deixá-lo escolher a análise trocava o ponto de
        # 2010 pela variação. Medido no N-04 (ADR 322): "subiu de 10.98% em 2010
        # para 10.98% em 2023", `verified`. Ela lê da morada, e só.
        if (
            not cited.get("e_parte")
            and not _is_analysis(preferred)
            and (
                (hit := _matching_analysis(tool_call_results, cited)) is not None
                and abs(hit[1] - value) > 1e-6
            )
        ):
            logger.info("value_refs_preferred_the_analysis", extra={"addressed": named})
            return hit
        return named, value

    # Um valor DERIVADO não está em bundle nenhum: o modelo endereça-o pelos
    # inputs do cálculo (país, indicador) e isso nunca resolve. A análise
    # certa identifica-se pelo output, não pela morada (ADR 106).
    #
    # Sem a condição `preferred is None`, que era o buraco (ADR 212): havia TRÊS
    # situações e só duas tratadas. Com a morada nomeada a existir mas a NÃO
    # resolver, nem o ramo acima (que exige que resolva) nem este (que exigia que
    # o id fosse inventado) consultavam a análise — e o ciclo `found` abaixo
    # ignora análises de propósito. Medido no D-02: a citação declara 7910, a
    # queda CALCULADA, e nomeia o resultado do fetch, onde esse número não está.
    # Quatro corridas em quatro com o marcador vazio na resposta.
    #
    # Chegar aqui já significa que a morada nomeada não deu valor: o ramo
    # anterior devolve quando dá.
    if (
        not cited.get("e_parte")
        and (hit := _matching_analysis(tool_call_results, cited)) is not None
    ):
        return hit

    found: list[tuple[str, float]] = []
    for result_id, result in tool_call_results.items():
        if result_id == named:
            continue
        if _is_analysis(result):
            # Só alcançável pelo id nomeado ou por _matching_analysis: o
            # ramo de análise do resolve() devolve o output IGNORANDO o
            # valor declarado, pelo que deixá-lo entrar aqui abençoava um
            # número que não corresponde a análise nenhuma.
            continue
        if (value := resolve(result, cited)) is not None:
            found.append((result_id, value))
    if not found:
        return None, None
    if len({value for _, value in found}) > 1:
        # A morada serve VÁRIOS pontos com valores diferentes — no T-12, "BRA,
        # 2021" sem indicador, num turno que buscou várias séries de emissões.
        # O declarado escolhe QUAL (ADR 320), como no resto deste módulo; o
        # número escrito continua a vir do resultado. Só um a 1%, ou nada.
        declarado = _as_number(cited.get("value"))
        escolhidos = (
            [
                (rid, valor)
                for rid, valor in found
                if math.isclose(valor, declarado, rel_tol=1e-2, abs_tol=1e-9)
            ]
            if declarado is not None
            else []
        )
        if len({valor for _, valor in escolhidos}) == 1:
            return escolhidos[0]
        logger.warning("value_refs_ambiguous_address", extra={"candidates": len(found)})
        return None, None
    return found[0]


# O NOME de um marcador na resposta. Uma definição só, porque havia QUATRO e
# divergiam (ADR 240): o orquestrador detectava órfãos com esta, o verificador e
# o `report` contavam os que sobram com `\{v\d+\}`, e o cliente substituía pelo
# rótulo de lacuna com a mesma estreita. Consequência: um `{v_year}` que o modelo
# escreveu e não citou não era preenchido, não era contado, e chegava LITERAL ao
# ecrã — observado em uso real.
#
# `{l1}` entra por ser a forma das colecções, e o underscore porque o modelo
# escreve `{v1_year}` e `{v_year}` quando quer nomear o ano.
MARCADOR_NA_RESPOSTA = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")
