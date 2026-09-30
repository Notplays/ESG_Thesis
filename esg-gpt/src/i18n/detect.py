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

# Abaixo disto a deteção isolada não é fiável e o `context` entra. Medido
# por faixa de comprimento (ADR 139): 0-9 chars 6/15, 10-19 chars 10/13,
# 20+ chars 5/5.
MIN_RELIABLE_CHARS = 20


def detect_locale(
    text: str, *, context: list[str] | None = None, preferred: str | None = None
) -> str | None:
    """Returns the best-scoring SUPPORTED_LOCALES candidate, or None if
    none clears MIN_CONFIDENCE (caller falls back to English).

    `context` são mensagens anteriores da MESMA conversa, e só é usado
    quando o texto é CURTO DEMAIS para decidir sozinho.

    Porquê usá-lo: numa mensagem curta o langdetect acerta pouco mais de
    metade das vezes E declara confiança quase total ao errar — "faz os 3"
    dá húngaro com p=0.99999 e "sim" dá finlandês com a mesma confiança
    (ADR 139). O limiar de confiança não protege, porque a confiança é
    espúria, não baixa.

    Porquê só quando é curto: juntar sempre o histórico faz a conversa
    afogar a mensagem. Medido — com três turnos em português, uma pergunta
    inequívoca em inglês de 85 caracteres continuava a ser detetada como
    português, e um utilizador que muda de língua deixava de ser ouvido.

    O limiar vem da medição, não do gosto: abaixo de 20 caracteres a
    deteção isolada acerta 16 em 28; de 20 para cima, 5 em 5."""
    amostra = text
    if len(text.strip()) < MIN_RELIABLE_CHARS and context:
        amostra = " ".join([*context, text]).strip()
    try:
        candidates = detect_langs(amostra)
    except LangDetectException:
        return None
    supported = [c for c in candidates if c.lang in SUPPORTED_LOCALES]
    if not supported:
        return None
    # A língua que o CLIENTE declarou ganha, se o detetor a considerou possível.
    # Não é deferência: é que o detetor confunde línguas próximas com confiança
    # ALTA, e aí a margem não protege. Medido (ADR 182): "Que papel tiveram os
    # regimes políticos na política ambiental de Angola?" dá es:0.857 / pt:0.143
    # — português inequívoco para um humano — e a resposta saía com as notas em
    # espanhol. Exigir que o `preferred` esteja entre os candidatos é o que evita
    # o outro erro: um utilizador que escreve em inglês com a interface em
    # português continua a ser ouvido, porque aí `pt` não é candidato nenhum.
    if preferred and any(c.lang == preferred for c in supported):
        return preferred
    best = max(supported, key=lambda c: c.prob)
    return best.lang if best.prob >= MIN_CONFIDENCE else None
