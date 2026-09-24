"""Locale detection for ESGQueryState["locale"] (ADR 57).

Runs fresh on every message — deliberately NOT persisted/locked across
turns. A wrong guess only affects the labels shown for that one message,
never the whole conversation, which is what makes a first-message guess
on gibberish harmless here (unlike an earlier design that locked the
first confident-enough guess in for the whole thread).

Only scores languages the catalog can actually render
(src.i18n.catalog.SUPPORTED_LOCALES) — a confident guess for an
unsupported language would silently fall back to English anyway, so it's
excluded from the comparison instead of winning it by accident and
starving out a genuinely supported runner-up.

Known residual risk, accepted rather than solved (confirmed empirically
against 47 supported locales): restricting to a larger supported set
mechanically raises the odds that Latin-letter keyboard mash coincidentally
scores confidently for one of them — langdetect's short-text n-gram model
isn't reliably rejecting nonsense the way it rejects genuinely
non-alphabetic input (that case raises LangDetectException and is always
caught). Acceptable here specifically because nothing is persisted: the
worst case is one turn's clarification labels showing in an unexpected
supported language, self-correcting on the next message.

Esse risco foi observado em uso real, e era maior do que o texto acima
assumia: não afeta só teclado aleatório, afeta SEGUIMENTOS CURTOS normais
("faz os 3" -> húngaro, p=0.99999). Mitigado passando o histórico da
conversa como `context` — ver a docstring de detect_locale (ADR 139).
"""

import logging

from langdetect import DetectorFactory, detect_langs
from langdetect.lang_detect_exception import LangDetectException

from src.i18n.catalog import SUPPORTED_LOCALES

DetectorFactory.seed = 0  # deterministic across runs/processes

logger = logging.getLogger(__name__)

# Provisional, same status as every other confidence threshold in this
# project — chosen by judgment, not a labeled validation set (ADR 56).
MIN_CONFIDENCE = 0.65


def detect_locale(text: str, *, context: list[str] | None = None) -> str | None:
    """Returns the best-scoring SUPPORTED_LOCALES candidate, or None if
    none clears MIN_CONFIDENCE (caller falls back to English).

    `context` são mensagens anteriores da MESMA conversa, juntadas ao texto
    antes de detetar. Não é um extra: numa mensagem curta o modelo de
    n-gramas do langdetect acerta pouco mais de metade das vezes E declara
    confiança quase total ao errar — medido em 15 seguimentos curtos em
    português, 8 acertos, com "faz os 3" a dar húngaro com p=0.99999 e
    "sim" a dar finlandês com p=0.99999 (ADR 139). O limiar de confiança
    não protege contra isso, porque a confiança é espúria.

    Com o histórico da conversa juntado, os mesmos 15 casos acertam todos.
    Uma conversa não muda de língua a cada mensagem, e essa informação já
    existia no estado — só não estava a ser usada."""
    amostra = " ".join([*(context or []), text]).strip()
    try:
        candidates = detect_langs(amostra)
    except LangDetectException:
        return None
    supported = [c for c in candidates if c.lang in SUPPORTED_LOCALES]
    if not supported:
        return None
    best = max(supported, key=lambda c: c.prob)
    return best.lang if best.prob >= MIN_CONFIDENCE else None
