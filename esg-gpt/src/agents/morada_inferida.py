"""Inferred address: the reference check for numbers the model writes in prose.

When the model writes a number itself (ADR 406, the prose mode), there is no cited
address to check, only the number. The prose rule (`numeros.valores_sem_fonte`)
asks whether the number exists anywhere in the sources; a valid value of the wrong
year or country does, so it passes. This check asks where the number comes from:
the data points of this turn whose value, rounded to the decimals written, is that
number. That set is the number's inferred address. If the sentence names years
(or, in an answer about several countries, countries) and no inferred address is
consistent with them, the sentence attributes the number to a point it is not.

    "Angola 47.0% in 2022"  ->  47.0 is only AGO/2021  ->  flagged.

A calculated value has an address too: the points the `compute` tool read, which
its result lists in `inputs_used` (ADR 452). Its sentence must not name a year that
has data in the series it read but that it did not read.

    "rose 30.6% between 2013 and 2024"  ->  the calculation read 2014 and 2024  ->  flagged.

Deterministic, no model, no citation tokens. A number with no inferred address
(free code in `run_analysis`, a number from the passages) is left to the prose
rule. Limits: a number that coincides with a point consistent with the sentence
passes, and a sentence that names no year and no country gives nothing to compare.

Post-diagnosis (ADR 450): developed on held-out 1, tested on held-out 2; the
extension to calculated values (ADR 452) came from the misses on held-out 2. Not
wired into the verifier; production does not change.
"""

from src.agents import referencias as ref
from src.tools import numeros


def _pontos(resultados: dict) -> list[tuple[str, str, str, float]]:
    """Every (indicator, country, year, value) this turn's fetches returned."""
    saida = []
    for r in resultados.values():
        if not isinstance(r, dict):
            continue
        for b in r.get("bundles") or []:
            for ano, valor in (b.get("values") or {}).items():
                if isinstance(valor, int | float) and not isinstance(valor, bool):
                    saida.append(
                        (b.get("indicator_code"), b.get("country_code"), str(ano), float(valor))
                    )
    return saida


def _contas(resultados: dict) -> list[tuple[float, set[str], set[str], set[tuple]]]:
    """Every (value, years read, countries read, series read) a `compute` call returned."""
    saida = []
    for r in resultados.values():
        if not isinstance(r, dict) or not isinstance(r.get("inputs_used"), list):
            continue
        valor = r.get("output")
        if not isinstance(valor, int | float) or isinstance(valor, bool):
            continue
        entradas = [e for e in r["inputs_used"] if isinstance(e, dict)]
        anos = {str(e.get("year")) for e in entradas if str(e.get("year") or "").isdigit()}
        paises = {e.get("country_code") for e in entradas if e.get("country_code")}
        series = {(e.get("indicator_code"), e.get("country_code")) for e in entradas}
        if anos:
            saida.append((float(valor), anos, paises, series))
    return saida


def _conta_bate(anos_da_conta: set[str], com_dados: set[str], anos: set[str]) -> bool:
    """The sentence names no year that has data in the series read but that the
    calculation did not read ("the last decade, 2015-2024" over a series that starts
    in 2016 is fine; over one with 2015 data, it is not)."""
    return not ((anos - anos_da_conta) & com_dados)


def _dos_nomes(resultados: dict) -> set[float]:
    """Numbers inside indicator names and units ("ages 15-64", "constant 2015 US$",
    "PM2.5"): a sentence that names the indicator writes them, and they are not values."""
    saida: set[float] = set()
    for r in resultados.values():
        if not isinstance(r, dict):
            continue
        textos = [r.get("indicator_name"), r.get("unit")]
        for b in r.get("bundles") or []:
            textos += [b.get("indicator_name"), b.get("unit")]
        for texto in textos:
            if isinstance(texto, str):
                saida |= set(numeros.numeros_em(texto))
    return saida


def _tokens(frase: str, dos_nomes: set[float]) -> list[tuple[str, list[tuple[float, int, int]]]]:
    """Each stated quantity of the sentence with its readings (value, decimals,
    significant digits); years, enumerations, unit constants and numbers of the
    indicator's name left out."""
    texto = numeros._ENUMERACAO.sub(" ", frase)
    saida = []
    for m in numeros._TOKEN.finditer(texto):
        token = m.group(0)
        leituras = numeros._leituras(token)
        if not leituras or any(numeros.parece_um_ano(x) or x in dos_nomes for x in leituras):
            continue
        if any(numeros._potencia_de_dez(x) for x in leituras) and not (
            numeros._potencia_como_valor(token, texto[m.end() : m.end() + 2])
        ):
            continue
        saida.append((token, numeros.numeros_com_casas(token)))
    return saida


def _paises_nomeados(frase: str, paises: set[str], locale: str | None) -> set[str]:
    from src.agents.verifier import _sem_acentos

    baixa = _sem_acentos(frase.lower())
    return {p for p in paises if any(n in baixa for n in ref._nomes(p, locale))}


def _do_ano_pedido(state: dict, morada: tuple[str, str, str]) -> bool:
    """R3: with no year in the sentence, the year must be the one the question asks
    for, or the latest with data when it names none. The v2 rule (`ano_pedido`,
    ADR 447), applied to an inferred address instead of a cited one."""
    indicador, pais, ano = morada
    c = {
        "kind": "measured",
        "placeholder": "n",
        "indicator_code": indicador,
        "country_code": pais,
        "year": ano,
    }
    return not ref.ano_pedido(state, [c])


def problemas(state: dict, texto: str | None = None) -> list[str]:
    """Each number whose inferred addresses all disagree with its sentence: the
    years or countries it names (R2) or, with no year, the year the question asks
    for (R3); [] = it passes."""
    texto = state.get("final_answer") if texto is None else texto
    resultados = state.get("tool_call_results") or {}
    pontos = _pontos(resultados)
    contas = _contas(resultados)
    dos_nomes = _dos_nomes(resultados)
    if not (pontos or contas) or not texto:
        return []
    paises = {p for _, p, _, _ in pontos if p} | {p for _, _, ps, _ in contas for p in ps}
    varios = len(paises) >= 2
    locale = state.get("locale")
    saida = []
    for frase in ref._frases(texto):
        anos = set(ref._ANO.findall(frase))
        nomeados = _paises_nomeados(frase, paises, locale) if varios else set()
        for token, leituras in _tokens(frase, dos_nomes):
            moradas = [(i, p, a) for i, p, a, v in pontos if numeros.bate_arredondado(v, leituras)]
            das_contas = [
                (a, ps, {ano for i, p, ano, _ in pontos if (i, p) in se})
                for v, a, ps, se in contas
                if numeros.bate_arredondado(v, leituras)
            ]
            if not moradas and not das_contas:
                continue
            if any(
                (a in anos if anos else _do_ano_pedido(state, (i, p, a)))
                and (not nomeados or p in nomeados)
                for i, p, a in moradas
            ) or any(
                _conta_bate(a, com, anos) and (not nomeados or ps & nomeados)
                for a, ps, com in das_contas
            ):
                continue
            de = ", ".join(
                sorted(
                    {f"{p}/{a}" for _, p, a in moradas}
                    | {
                        f"a calculation over {min(a, key=int)}-{max(a, key=int)}"
                        for a, _, _ in das_contas
                    }
                )[:3]
            )
            diz = ", ".join(sorted(anos | nomeados)) or "no year, so the year asked for"
            saida.append(
                f'"{token}" is the value of {de}, but its sentence says {diz}: "{frase.strip()}"'
            )
    return saida
