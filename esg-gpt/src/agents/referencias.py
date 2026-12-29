"""Verifier v2: is each cited address the one the sentence and the question mean?

The v1 verifier checks that a cited number IS the number at its address. The
defect injection of the supervisor revision (docs/thesis/resultados_fase7_H2.md)
measured what that leaves open: a valid address that is the WRONG one, with the
value of that wrong address, passed 69 times out of 69 — the wrong year, the
other country of a comparison, a year in the sentence that no citation backs —
and so did a number typed by hand in a numeric answer. Each of those is
something the server can see without a model: it parsed the question (years,
window, selection), it fetched the data (the latest year of each series) and it
holds the sentence the placeholder sits in.

Five checks, all deterministic, each returning what is wrong in words the
model can act on (the refusal channel, CLAUDE.md "o servidor diz"):

- `ano_pedido`: a measured citation's year is outside what the question asks
  (its years or window), or, when the question names no year, is not the
  latest the data has for that series (or the latest year all fetched series
  share, for comparisons). Skipped for selections ("the year with the highest
  ..."), where any year may be the answer.
- `ano_do_calculo`: the years a calculated value was computed from are not the
  ones the question asks (outside its window, not its ends, or with years
  missing in the middle). The years expected are those of the question that have a
  value according to the data tool. Added after the evaluation (ADR 469, 470).
- `ano_na_frase`: a year typed in a sentence with placeholders is none of the
  years its citations (or their inputs) or the question name.
- `pais_na_frase`: in an answer about several countries, a measured
  citation's country is not named in its sentence (which name sits next to
  which number is not checked: a swap within one sentence passes).
- `numero_a_mao`: a numeric answer (no document search in the turn) types a
  number that matches no fetched value — the prose ruler of ADR 406, applied
  to the text outside the placeholders.

Developed on held-out 1 only and tested on held-out 2 (post-diagnosis, not
pre-registered). Off with VERIFIER_V2_ENABLED=false, which is v1.
"""

import os
import re
from collections import defaultdict
from datetime import UTC, datetime

from src.tools import numeros

_MARCADOR = re.compile(r"\{(v\d+)(?::([a-z_]+))?\}")
# A year is four digits that are not part of a larger number: "2023.1", "1,995.4"
# and "12023" are values, not years.
_ANO = re.compile(r"(?<![\d.,])(19[5-9]\d|20[0-4]\d)(?![\d]|[.,]\d)")
_FIM_DE_FRASE = re.compile(r"(?<=[.!?;])\s+|\n+")


def ativo() -> bool:
    return os.environ.get("VERIFIER_V2_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


def confere_os_anos() -> bool:
    """The years of a calculation are checked only where the numbers are verified (C3).
    In production the model writes the numbers and nothing is refused for its years:
    the server only says the period next to the data (ADR 470)."""
    from src.agents import verifier

    return ativo() and verifier._is_verification_enabled()


def _campo(obj: object, nome: str):
    return obj.get(nome) if isinstance(obj, dict) else getattr(obj, nome, None)


def _intencoes(state: dict) -> list:
    return list(_campo(state.get("rewritten"), "intents") or [])


def _frases(texto: str) -> list[str]:
    return [f for f in _FIM_DE_FRASE.split(texto or "") if f.strip()]


def _medida(c: dict) -> bool:
    return (
        c.get("kind") == "measured"
        and c.get("field") in (None, "value")
        and bool(c.get("year"))
        and bool(c.get("country_code"))
    )


def _series(resultados: dict) -> dict[tuple[str, str], set[int]]:
    """{(indicator, country): years with a value} over this turn's fetches."""
    series: dict[tuple[str, str], set[int]] = defaultdict(set)
    for r in resultados.values():
        if not isinstance(r, dict):
            continue
        for b in r.get("bundles") or []:
            for ano, valor in (b.get("values") or {}).items():
                if valor is not None and str(ano).isdigit():
                    series[(b.get("indicator_code"), b.get("country_code"))].add(int(ano))
    return series


def _series_inteiras(resultados: dict) -> dict[tuple[str, str], set[int]]:
    """`_series` plus the first and last year each FULL series has a value for. The data
    tool reports both even when the model fetched a shorter range, so a fetch cut at
    2021 does not make 2021 look like the end of the data (ADR 470)."""
    series = defaultdict(set, {k: set(v) for k, v in _series(resultados).items()})
    for r in resultados.values():
        if not isinstance(r, dict):
            continue
        for b in r.get("bundles") or []:
            for ano in (b.get("first_year"), b.get("last_year")):
                if str(ano or "").isdigit():
                    series[(b.get("indicator_code"), b.get("country_code"))].add(int(ano))
    return series


def _ano_corrente() -> int:
    """Today's year, on its own so that tests can fix it."""
    return datetime.now(UTC).year


def limites_relativos(n: int) -> tuple[int, int]:
    """ "The last n years": the last n COMPLETE calendar years (ADR 288)."""
    fim = _ano_corrente() - 1
    return fim - n + 1, fim


def _anos_da_pergunta(state: dict) -> set[str]:
    anos = set(_ANO.findall(state.get("raw_message") or ""))
    anos |= set(_ANO.findall(_campo(state.get("rewritten"), "standalone_question") or ""))
    for i in _intencoes(state):
        for k in ("year_from", "year_to"):
            if _campo(i, k):
                anos.add(str(_campo(i, k)))
    return anos


def _anos_dos_nomes(resultados: dict) -> set[str]:
    """Years inside indicator names and units ("GDP per capita (constant 2015 US$)"):
    a sentence that names the indicator writes them, and they are not data years."""
    anos: set[str] = set()
    for r in resultados.values():
        if not isinstance(r, dict):
            continue
        textos = [r.get("indicator_name"), r.get("unit")]
        for b in r.get("bundles") or []:
            textos += [b.get("indicator_name"), b.get("unit")]
        for texto in textos:
            if isinstance(texto, str):
                anos |= set(_ANO.findall(texto))
    return anos


def _anos_da_citacao(c: dict) -> set[str]:
    anos = {str(c["year"])} if c.get("year") else set()
    anos |= {str(i["year"]) for i in c.get("inputs") or [] if isinstance(i, dict) and i.get("year")}
    return anos


def ano_pedido(state: dict, cited: list[dict]) -> list[str]:
    intencoes = _intencoes(state)
    if state.get("selection_criterion") or any(_campo(i, "selection_criterion") for i in intencoes):
        return []
    series = _series(state.get("tool_call_results") or {})
    desde = [int(_campo(i, "year_from")) for i in intencoes if _campo(i, "year_from")]
    ate = [int(_campo(i, "year_to")) for i in intencoes if _campo(i, "year_to")]
    ultimos = [int(_campo(i, "last_n_years")) for i in intencoes if _campo(i, "last_n_years")]
    comuns = set.intersection(*series.values()) if series else set()
    problemas = []
    for c in cited:
        if not _medida(c):
            continue
        ano = int(c["year"])
        serie = series.get((c.get("indicator_code"), c["country_code"]), set())
        if desde:
            inicio, fim = min(desde), (max(ate) if ate else 9999)
            if not inicio <= ano <= fim:
                problemas.append(
                    f"{{{c['placeholder']}}} cites {ano}, but the question asks about "
                    + (f"{inicio}–{fim}" if ate else f"{inicio} onwards")
                    + "."
                )
        elif ultimos and serie:
            inicio, fim = limites_relativos(max(ultimos))
            # With no data inside the window, the latest value there is may be cited.
            if ano < inicio and any(inicio <= a <= fim for a in serie):
                problemas.append(
                    f"{{{c['placeholder']}}} cites {ano}, outside the last {max(ultimos)} "
                    f"years the question asks about ({inicio}–{fim}; the data goes to "
                    f"{max(serie)})."
                )
        elif serie and ano != max(serie) and not (comuns and ano == max(comuns)):
            problemas.append(
                f"{{{c['placeholder']}}} cites {ano}, but the question names no year, so it "
                f"asks for the latest one: the data for {c['country_code']} goes to "
                f"{max(serie)}."
            )
    return problemas


def _janelas(state: dict) -> list[tuple[int | None, int | None, int | None]]:
    """The (from, to, last n) windows the question asks about; [] = nothing to compare
    with. A request about an indicator that names no window leaves every year open, so
    with one of those in the message no year can be called wrong."""
    janelas = []
    for i in _intencoes(state):
        if _campo(i, "in_scope") is False:
            continue
        de, ate, ultimos = (_campo(i, k) for k in ("year_from", "year_to", "last_n_years"))
        if de or ate or ultimos:
            janelas.append(
                (int(de) if de else None, int(ate) if ate else None, int(ultimos or 0) or None)
            )
        elif _campo(i, "indicator"):
            return []
    return janelas


def _com_selecao(state: dict) -> bool:
    return bool(
        state.get("selection_criterion")
        or any(_campo(i, "selection_criterion") for i in _intencoes(state))
    )


def _dentro(janela: tuple, anos: set[int], folga: int = 0) -> set[int]:
    """The years of `anos` inside the window. "The last n years" are calendar years, as
    the server counts them for its own calculations (ADR 288, 470)."""
    de, ate, ultimos = janela
    if ultimos:
        de, ate = limites_relativos(ultimos)
    return {a for a in anos if (de is None or a >= de - folga) and (ate is None or a <= ate)}


def _pontas(janelas: list[tuple], conjuntos: list[set[int]]) -> set[int]:
    dentro = [d for j in janelas for c in conjuntos if (d := _dentro(j, c))]
    return {f(d) for d in dentro for f in (min, max)}


def _descreve(janelas: list[tuple]) -> str:
    return " and ".join(
        "the last {} years ({}–{})".format(n, *limites_relativos(n))
        if n
        else (f"{de}" if de == ate else f"{de}–{ate}")
        if de and ate
        else (f"{de} onwards" if de else f"up to {ate}")
        for de, ate, n in janelas
    )


def anos_da_conta(state: dict, entradas: list[dict], *, parcial: bool = False) -> list[str]:
    """Are these the data years the question asks the calculation to start from?

    The question gives the period; the data tool gives which of its years have a value.
    The years expected are the ones in both (ADR 470).

    Three ways to be wrong, per series: a year outside the window, a calculation that
    does not start or end where the window does (2011 for "since 2010"), and years
    missing in the middle of an average. A year the question names is always allowed,
    and so is the last year ALL series have, which is where a ratio or a comparison
    ends. `parcial`: only the first test, for the citation of a selection, which names
    just the winner's years."""
    janelas = _janelas(state)
    if not confere_os_anos() or not janelas:
        return []
    nomeados = {int(a) for a in _anos_da_pergunta(state)}
    series = _series_inteiras(state.get("tool_call_results") or {})
    comuns = set.intersection(*series.values()) if series else set()
    folga = 1 if _com_selecao(state) else 0
    por_serie: dict[tuple, set[int]] = defaultdict(set)
    for e in entradas:
        if isinstance(e, dict) and str(e.get("year") or "").isdigit():
            por_serie[(e.get("indicator_code"), e.get("country_code"))].add(int(e["year"]))
    problemas = []
    for (indicador, pais), anos in por_serie.items():
        dados = series.get((indicador, pais), set())
        pedidos = _descreve(janelas)
        fora = {a for a in anos if not any(_dentro(j, dados | {a}, folga) & {a} for j in janelas)}
        if fora := fora - nomeados:
            problemas.append(
                f"The calculation for {pais} uses {_lista(fora)}, but the question asks "
                f"about {pedidos}"
                + (f", and the data covers {min(dados)}–{max(dados)}." if dados else ".")
            )
            continue
        if parcial or len(anos) < 2 or not dados:
            continue
        certas = _pontas(janelas, [dados, comuns]) | nomeados
        if folga:
            certas |= {a - 1 for a in certas}
        if erradas := {min(anos), max(anos)} - certas:
            problemas.append(
                f"The calculation for {pais} starts or ends in {_lista(erradas)}, but the "
                f"question asks about {pedidos}, and the data covers {min(dados)}–{max(dados)}."
            )
        elif len(anos) > 2 and not anos <= nomeados:
            faltam = {a for a in dados if min(anos) < a < max(anos)} - anos
            if faltam and not comuns & set(range(min(anos), max(anos) + 1)) <= anos:
                problemas.append(
                    f"The calculation for {pais} leaves out {_lista(faltam)}, which have "
                    f"data and are inside the period the question asks about ({pedidos})."
                )
    return problemas


def _lista(anos: set[int]) -> str:
    return ", ".join(str(a) for a in sorted(anos))


def anos_do_pedido_de_conta(state: dict, texto: str) -> list[str]:
    """The same comparison for the request the model WRITES for the sandbox: the code is
    generated from it, so "change from 2011" there is a calculation from 2011."""
    janelas = _janelas(state)
    if not confere_os_anos() or not janelas:
        return []
    resultados = state.get("tool_call_results") or {}
    series = _series(resultados)
    conjuntos = [*series.values(), set.intersection(*series.values()) if series else set()]
    permitidos = {int(a) for a in _anos_da_pergunta(state) | _anos_dos_nomes(resultados)}
    if _com_selecao(state) or any(n for *_, n in janelas):
        # "The last 5 years" is often written up to today, past the data: a year the
        # data does not have yet is not a wrong year, it is one with no value.
        hoje = set(range(1960, _ano_corrente() + 1))
        permitidos |= {_ano_corrente()} | {
            a for j in janelas for c in [*conjuntos, hoje] for a in _dentro(j, c, 1)
        }
    else:
        permitidos |= _pontas(janelas, conjuntos)
    erradas = {int(a) for a in _ANO.findall(texto or "")} - permitidos
    if not erradas:
        return []
    # The years to write, spelled out: told only what was wrong, the model repeated the
    # call until the budget ran out (ADR 470).
    certos = {a for j in janelas for a in _dentro(j, conjuntos[-1])}
    return [
        f"The request mentions {_lista(erradas)}, but the user's question asks about "
        f"{_descreve(janelas)}."
        + (
            f" Repeat the call and write only this period in it: "
            f"{_intervalos(certos, juntar=True)}, the years with data. Do not mention "
            f"{_lista(erradas)}, not even to exclude them."
            if certos
            else ""
        )
    ]


def so_os_anos_pedidos(state: dict, resultado: dict) -> dict:
    """A fetched result with only the years the question asks about, for the sandbox:
    a year that is not in the data cannot be used by the generated code. Years the
    question names stay (the base of an index may be outside the window)."""
    janelas = _janelas(state)
    if not confere_os_anos() or not janelas or not resultado.get("bundles"):
        return resultado
    nomeados = {int(a) for a in _anos_da_pergunta(state)}
    folga = 1 if _com_selecao(state) else 0
    bundles = []
    for b in resultado["bundles"]:
        valores = b.get("values") or {}
        anos = {int(a) for a in valores if str(a).isdigit()}
        com_dados = {int(a) for a, v in valores.items() if str(a).isdigit() and v is not None}
        ficam = (anos & nomeados).union(
            *(_dentro(j, com_dados, folga) | _dentro(j, anos, folga) for j in janelas)
        )
        bundles.append(
            {
                **b,
                "values": {
                    a: v for a, v in valores.items() if not str(a).isdigit() or int(a) in ficam
                },
            }
        )
    return {**resultado, "bundles": bundles}


def anos_pedidos_em_palavras(state: dict) -> str | None:
    """ "2010–2023", to say in a refusal; None without a window."""
    janelas = _janelas(state)
    return _descreve(janelas) if confere_os_anos() and janelas else None


def periodo_coberto(state: dict, entradas: list[dict]) -> tuple[str, str] | None:
    """("2016–2023", "2024, 2025"): the period a calculation covers and the years of the
    question's window with no value in the data it read (ADR 470).

    None when nothing is missing, when the question gives no single window, or when the
    calculation left the window. A year counts as missing only if the data tool says so:
    it came back empty, or it is outside the full series. A year that was simply not
    fetched is not reported as having no data."""
    janelas = set(_janelas(state))
    if len(janelas) != 1:
        return None
    lidas = [
        e for e in entradas if isinstance(e, dict) and str(e.get("year") or "").strip().isdigit()
    ]
    if not lidas:
        return None
    anos = {int(e["year"]) for e in lidas}
    de, ate, ultimos = janelas.pop()
    if ultimos:
        de, ate = limites_relativos(ultimos)
    inicio, fim = de or min(anos), ate or max(anos)
    if min(anos) < inicio or max(anos) > fim:
        return None
    moradas = {(e.get("indicator_code"), e.get("country_code")) for e in lidas}
    vazios: set[int] = set()
    for r in (state.get("tool_call_results") or {}).values():
        if not isinstance(r, dict):
            continue
        for b in r.get("bundles") or []:
            if (b.get("indicator_code"), b.get("country_code")) not in moradas:
                continue
            valores = b.get("values") or {}
            primeiro, ultimo = b.get("first_year"), b.get("last_year")
            vazios |= {
                a
                for a in range(inicio, fim + 1)
                if (str(a) in valores and valores[str(a)] is None)
                or (primeiro and a < int(primeiro))
                or (ultimo and a > int(ultimo))
            }
    vazios -= anos
    if len(anos) <= 2:
        # A change reads its two ends: a gap between them is not missing from it.
        vazios = {a for a in vazios if not min(anos) < a < max(anos)}
    if not vazios:
        return None
    return _intervalos({min(anos), max(anos)}, juntar=True), _intervalos(vazios)


def _intervalos(anos: set[int], *, juntar: bool = False) -> str:
    """{2016, 2017, 2018, 2021} -> "2016–2018, 2021"; `juntar`: first–last."""
    if juntar:
        return f"{min(anos)}–{max(anos)}" if len(anos) > 1 else str(min(anos))
    grupos: list[list[int]] = []
    for a in sorted(anos):
        if grupos and a == grupos[-1][-1] + 1:
            grupos[-1].append(a)
        else:
            grupos.append([a])
    return ", ".join(
        f"{g[0]}–{g[-1]}" if len(g) > 2 else ", ".join(str(a) for a in g) for g in grupos
    )


def ano_do_calculo(state: dict, cited: list[dict]) -> list[str]:
    problemas = []
    for c in cited:
        if c.get("kind") == "computed" and c.get("inputs"):
            problemas += [
                f"{{{c.get('placeholder')}}}: {p}"
                for p in anos_da_conta(state, c["inputs"], parcial=_com_selecao(state))
            ]
    return problemas


def _anos_sem_dados(state: dict, citada: dict) -> set[str]:
    """The years of the question's window with no data, for the sentence of a calculated
    value: "16.2 (no data for 2022–2025)" is right, and refusing it cost a round trip.
    The model is told the period the value covers next to the result (ADR 470)."""
    if citada.get("kind") != "computed":
        return set()
    periodo = periodo_coberto(state, citada.get("inputs") or [])
    if periodo is None:
        return set()
    anos: set[str] = set()
    for parte in periodo[1].split(", "):
        inicio, _, fim = parte.partition("–")
        anos |= {str(a) for a in range(int(inicio), int(fim or inicio) + 1)}
    return anos


def ano_na_frase(state: dict, texto: str, cited: list[dict]) -> list[str]:
    por_marcador = {c["placeholder"]: c for c in cited if c.get("placeholder")}
    da_pergunta = _anos_da_pergunta(state) | _anos_dos_nomes(state.get("tool_call_results") or {})
    janelas = [
        int(_campo(i, "last_n_years")) for i in _intencoes(state) if _campo(i, "last_n_years")
    ]
    # The window years that HAVE data: "the last decade (2016–2025)" over a series that
    # ends in 2023 claims two years the value does not cover (ADR 470).
    com_dados = {a for s in _series(state.get("tool_call_results") or {}).values() for a in s}
    da_janela = {str(a) for n in janelas for a in _dentro((None, None, n), com_dados)}
    problemas = []
    for frase in _frases(texto):
        marcadores = [m for m, _ in _MARCADOR.findall(frase)]
        if not marcadores:
            continue
        conhecidos = set(da_pergunta)
        for m in marcadores:
            if m in por_marcador:
                conhecidos |= _anos_da_citacao(por_marcador[m])
                conhecidos |= _anos_sem_dados(state, por_marcador[m])
        conhecidos |= da_janela
        soltos = sorted(set(_ANO.findall(_MARCADOR.sub(" ", frase))) - conhecidos)
        if soltos:
            problemas.append(
                f'The sentence "{frase.strip()}" writes {", ".join(soltos)}, but none of '
                f"its citations is from {'those years' if len(soltos) > 1 else 'that year'}"
                f" (they are from {', '.join(sorted(conhecidos)) or 'no year'})."
            )
    return problemas


def _nomes(codigo: str, locale: str | None) -> set[str]:
    """Every NAME the resolver knows for a country: World Bank, Portuguese, the
    CLDR names of each supported locale and the current English ones (ADR 386).
    Codes are left out: "EGY" or "MA" would match inside ordinary words."""
    from src.agents.verifier import _sem_acentos
    from src.tools import resolution

    _, variantes = resolution._load_countries()
    nomes = set(variantes.get(codigo, []))
    nomes |= {resolution.localized_country_name(codigo, locale)}
    nomes |= {resolution.localized_country_name(codigo, "en")}
    return {_sem_acentos(n.lower()) for n in nomes if n and len(n) >= 4}


def pais_na_frase(state: dict, texto: str, cited: list[dict]) -> list[str]:
    """In an answer about several countries, each cited country is named in the
    sentence its number is in. Which name sits next to which number is NOT
    checked: a swap between two countries named in the same sentence passes
    (declared limitation). With one country the sentence may leave it implicit."""
    from src.agents.verifier import _countries_in_turn, _sem_acentos

    if len(_countries_in_turn(state.get("tool_call_results") or {})) < 2:
        return []
    por_marcador = {c["placeholder"]: c for c in cited if c.get("placeholder")}
    locale = state.get("locale")
    problemas = []
    for frase in _frases(texto):
        baixa = _sem_acentos(frase.lower())
        nomeados = {
            c["country_code"]
            for m in _MARCADOR.finditer(frase)
            if m.group(2) == "country_name"
            and (c := por_marcador.get(m.group(1)))
            and c.get("country_code")
        }
        for m in _MARCADOR.finditer(frase):
            c = por_marcador.get(m.group(1))
            if m.group(2) or not c or not _medida(c) or c["country_code"] in nomeados:
                continue
            if not any(nome in baixa for nome in _nomes(c["country_code"], locale)):
                problemas.append(
                    f"{{{m.group(1)}}} cites {c['country_code']}, but its sentence does not "
                    "name that country: in an answer about several countries, each number's "
                    "sentence names its country."
                )
    return problemas


def numero_a_mao(state: dict, texto: str) -> list[str]:
    from src.agents.verifier import _numeros_da_fonte, _procurou_documentos

    if _procurou_documentos(state) or not _series(state.get("tool_call_results") or {}):
        # Excerpts and the sentence judge cover the text of an interpretive answer,
        # and with no indicator data fetched there is nothing to type a number from.
        return []
    sem_fonte = numeros.valores_sem_fonte(_MARCADOR.sub(" ", texto), _numeros_da_fonte(state))
    if not sem_fonte:
        return []
    return [
        "The text types "
        + ", ".join(f"{v:g}" for v in sem_fonte)
        + " by hand, and no fetched value is that number. A number from the data "
        "goes in a placeholder ({vN}) with its citation, never typed."
    ]


def problemas(state: dict) -> list[str]:
    """Everything wrong with the submitted answer's references; [] = it passes."""
    if not ativo():
        return []
    texto = state.get("final_answer") or ""
    cited = [c for c in state.get("cited_values") or [] if isinstance(c, dict)]
    return [
        *ano_pedido(state, cited),
        *ano_do_calculo(state, cited),
        *ano_na_frase(state, texto, cited),
        *pais_na_frase(state, texto, cited),
        *numero_a_mao(state, texto),
    ]
