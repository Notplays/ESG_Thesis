"""Large numbers written the way the reader reads them, in the answer language.

In prose mode the model copies digits from the tool result, and a raw float
reached the reader as "92833570213.06 US$" (ADR 456). The server writes the
number instead ("92,83 mil milhões" in pt, "92.83 billion" in en) and the model
copies that; the exact value stays in the state and in the lineage.
"""

from babel import Locale
from babel.numbers import format_compact_decimal

# From here up a number is written in words; below it the digits read fine.
LIMIAR = 1_000_000
CASAS = 2

# The system's Portuguese is European: Babel's "pt" is Brazilian ("bilhões").
_LOCALE_BABEL = {"pt": "pt_PT"}
# Babel's long compact data gives the wrong value here (sw "milioni -25" for
# -2.5 million) or an odd form (bn "92.83শত কো"): English words instead, which
# the model writes in the answer language like any other English it reads.
_SEM_FORMA_FIAVEL = frozenset({"sw", "bn"})


def _divide_por_potencia_de_mil(babel_locale: str, valor: float) -> bool:
    """The scale Babel picks for `valor` is a power of a THOUSAND.

    Read from Babel's own pattern for that magnitude: "00 mil milhões" at 10^10
    has two digits, so it divides by 10^9. 亿 (10^8), 万 (10^4), crore and lakh
    are not powers of a thousand, and the prose check (`src.tools.numeros`)
    explains a written number only through those — anything else would be
    flagged as having no source. No long form at all (mt): False."""
    try:
        formatos = Locale.parse(babel_locale).compact_decimal_formats.get("long")
    except Exception:  # noqa: BLE001 — unknown locale
        return False
    padroes = (formatos or {}).get("other") or {}
    escalas = [int(k) for k in padroes if int(k) <= abs(valor)]
    if not escalas:
        return False
    escala = max(escalas)
    digitos = padroes[str(escala)].pattern.split(";")[0].count("0")
    expoente = len(str(escala)) - digitos
    return expoente > 0 and expoente % 3 == 0


def legivel(valor: float, locale: str | None) -> str:
    """`valor` with a scale word in `locale`; English when Babel has no sound form."""
    lingua = (locale or "en").replace("-", "_").split("_")[0].lower()
    babel_locale = _LOCALE_BABEL.get(lingua, lingua)
    if lingua in _SEM_FORMA_FIAVEL or not _divide_por_potencia_de_mil(babel_locale, valor):
        babel_locale = "en"
    return format_compact_decimal(
        valor, format_type="long", locale=babel_locale, fraction_digits=CASAS
    )


def unidade_do_nome(nome: object) -> str | None:
    """The unit World Bank names carry last, in brackets: "GDP (current US$)".

    There is no unit field in the data; the name is where it lives. A name that
    does not end in brackets ("Population, total") has no unit to add."""
    if not isinstance(nome, str) or not nome.rstrip().endswith(")"):
        return None
    _, _, dentro = nome.rstrip()[:-1].rpartition("(")
    return dentro.strip() or None


def com_numeros_legiveis(
    conteudo: object,
    locale: str | None,
    unidade: str | None = None,
    nomes: dict | None = None,
) -> tuple[object, bool]:
    """Every number of LIMIAR or more inside `conteudo` written by `legivel`,
    with its unit when the indicator name gives one: "92.83 billion (current US$)".

    The unit goes INTO the string because, measured on H09, a number that reads
    complete ("92.83 billion") lost the "US$" the model used to take from the
    name — and a note asking for it did not bring it back (ADR 456).

    Returns the new content and whether anything changed. Booleans are left
    alone (they are ints in Python), and so is every number below LIMIAR —
    years, shares, scores."""
    if isinstance(conteudo, bool):
        return conteudo, False
    if isinstance(conteudo, int | float):
        if abs(conteudo) >= LIMIAR:
            texto = legivel(float(conteudo), locale)
            return (f"{texto} ({unidade})" if unidade else texto), True
        return conteudo, False
    if isinstance(conteudo, dict):
        nomes = (
            conteudo.get("indicator_names")
            if isinstance(conteudo.get("indicator_names"), dict)
            else nomes
        )
        if isinstance(conteudo.get("unit"), str) and conteudo["unit"].strip():
            # A unidade que o servidor escreveu para o cálculo (ADR 369) ganha ao
            # nome: um rácio não tem a unidade do indicador de onde partiu.
            unidade = conteudo["unit"].strip()
        elif "indicator_name" in conteudo:
            unidade = unidade_do_nome(conteudo["indicator_name"])
        elif nomes and conteudo.get("indicator_code") in nomes:
            unidade = unidade_do_nome(nomes[conteudo["indicator_code"]])
        mudou = False
        novo = {}
        for chave, valor in conteudo.items():
            if chave == "indicator_names":
                novo[chave] = valor
                continue
            da_chave = unidade_do_nome(nomes[chave]) if nomes and chave in nomes else unidade
            novo[chave], m = com_numeros_legiveis(valor, locale, da_chave, nomes)
            mudou = mudou or m
        return novo, mudou
    if isinstance(conteudo, list):
        pares = [com_numeros_legiveis(v, locale, unidade, nomes) for v in conteudo]
        return [v for v, _ in pares], any(m for _, m in pares)
    return conteudo, False
