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

# Abaixo disto o detetor não tem autoridade para CONTRARIAR uma língua que o
# cliente declarou — mesmo quando nem a considera possível. Não é o mesmo
# limiar que o de cima e não vem do mesmo sítio: MIN_RELIABLE_CHARS mede
# quando vale a pena juntar o histórico, isto mede quando a opinião do
# detetor vale mais do que uma declaração.
#
# Medido sobre as 92 mensagens do dataset (ADR 248): "De onde veio esse
# valor?" dá nl:0.99999 e "De onde vieram esses valores?" dá nl:0.714, ambas
# português inequívoco, ambas acima dos 20 caracteres — por isso o histórico
# nunca era consultado e a nota de verificação saía em holandês. Com `pt`
# declarado a ganhar abaixo dos 30 caracteres, a deteção passa de 87/92 para
# 90/92.
#
# Porque 30 e não 60: o corte rouba a voz a quem muda de língua numa mensagem
# curta. Das 22 mensagens estrangeiras do dataset, um corte a 60 silenciaria
# 11; a 30 silencia uma ("What is Poland's coal share?", 28 caracteres). Esse
# é o custo aceite, e é pequeno porque o `locale` só governa etiquetas, opções
# e notas — a prosa da resposta sai na língua da pergunta — e nada é
# persistido: a mensagem seguinte corrige-se a si mesma (ADR 57).
MIN_CHARS_PARA_CONTRARIAR_O_CLIENTE = 30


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
    # A língua que o CLIENTE declarou ganha, se o detetor a considerou possível.
    # Não é deferência: é que o detetor confunde línguas próximas com confiança
    # ALTA, e aí a margem não protege. Medido (ADR 182): "Que papel tiveram os
    # regimes políticos na política ambiental de Angola?" dá es:0.857 / pt:0.143
    # — português inequívoco para um humano — e a resposta saía com as notas em
    # espanhol.
    #
    # Estar entre os candidatos já não é a única via — ver abaixo. Continua a
    # ser a via que não precisa de limiar nenhum: se o detetor considerou a
    # língua declarada possível, não há discordância para arbitrar.
    if preferred and any(c.lang == preferred for c in supported):
        return preferred
    # E ganha também quando o detetor NÃO a considera possível, se não houver
    # texto que sustente a discordância — ou se o detetor não tiver opinião
    # nenhuma que o catálogo saiba escrever, caso em que a declaração é a única
    # prova que existe. Ver MIN_CHARS_PARA_CONTRARIAR_O_CLIENTE.
    sem_texto_para_discordar = (
        not supported or len(text.strip()) < MIN_CHARS_PARA_CONTRARIAR_O_CLIENTE
    )
    if preferred in SUPPORTED_LOCALES and sem_texto_para_discordar:
        return preferred
    if not supported:
        return None
    best = max(supported, key=lambda c: c.prob)
    return best.lang if best.prob >= MIN_CONFIDENCE else None
