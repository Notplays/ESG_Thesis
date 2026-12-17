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

Four checks, all deterministic, each returning what is wrong in words the
model can act on (the refusal channel, CLAUDE.md "o servidor diz"):

- `ano_pedido`: a measured citation's year is outside what the question asks
  (its years or window), or, when the question names no year, is not the
  latest the data has for that series (or the latest year all fetched series
  share, for comparisons). Skipped for selections ("the year with the highest
  ..."), where any year may be the answer.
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

from src.tools import numeros

_MARCADOR = re.compile(r"\{(v\d+)(?::([a-z_]+))?\}")
# A year is four digits that are not part of a larger number: "2023.1", "1,995.4"
# and "12023" are values, not years.
_ANO = re.compile(r"(?<![\d.,])(19[5-9]\d|20[0-4]\d)(?![\d]|[.,]\d)")
_FIM_DE_FRASE = re.compile(r"(?<=[.!?;])\s+|\n+")


def ativo() -> bool:
    return os.environ.get("VERIFIER_V2_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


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
            if ano < max(serie) - max(ultimos) + 1:
                problemas.append(
                    f"{{{c['placeholder']}}} cites {ano}, outside the last {max(ultimos)} "
                    f"years the question asks about (the data goes to {max(serie)})."
                )
        elif serie and ano != max(serie) and not (comuns and ano == max(comuns)):
            problemas.append(
                f"{{{c['placeholder']}}} cites {ano}, but the question names no year, so it "
                f"asks for the latest one: the data for {c['country_code']} goes to "
                f"{max(serie)}."
            )
    return problemas


def ano_na_frase(state: dict, texto: str, cited: list[dict]) -> list[str]:
    por_marcador = {c["placeholder"]: c for c in cited if c.get("placeholder")}
    da_pergunta = _anos_da_pergunta(state) | _anos_dos_nomes(state.get("tool_call_results") or {})
    janelas = [
        int(_campo(i, "last_n_years")) for i in _intencoes(state) if _campo(i, "last_n_years")
    ]
    problemas = []
    for frase in _frases(texto):
        marcadores = [m for m, _ in _MARCADOR.findall(frase)]
        if not marcadores:
            continue
        conhecidos = set(da_pergunta)
        for m in marcadores:
            if m in por_marcador:
                conhecidos |= _anos_da_citacao(por_marcador[m])
        if janelas and conhecidos:
            # "the last decade" is the window ending at the latest year cited
            fim = max(int(a) for a in conhecidos)
            conhecidos |= {str(a) for a in range(fim - max(janelas) + 1, fim + 1)}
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
        *ano_na_frase(state, texto, cited),
        *pais_na_frase(state, texto, cited),
        *numero_a_mao(state, texto),
    ]
