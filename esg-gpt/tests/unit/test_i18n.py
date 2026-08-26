"""Unit tests for src/i18n/ — the static message catalog (ADR 57) and its
locale-detection gate. No I/O, no mocks needed except where noted."""

from src.i18n import catalog
from src.i18n.detect import MIN_CONFIDENCE, detect_locale

# --- catalog -------------------------------------------------------------


def test_get_returns_the_translation_for_a_known_locale():
    assert catalog.get("none_of_these", "pt") == "Nenhuma destas opções — quero refinar a pergunta"


def test_get_falls_back_to_english_when_locale_is_none():
    assert catalog.get("none_of_these", None) == catalog.get("none_of_these", "en")


def test_get_falls_back_to_english_when_locale_has_no_translation():
    assert catalog.get("none_of_these", "xx") == catalog.get("none_of_these", "en")


def test_get_formats_template_kwargs():
    result = catalog.get("confirm_rewrite", "en", question="what is the GDP of France?")
    assert result == "Yes, you mean: what is the GDP of France?"


def test_supported_locales_includes_every_key_of_the_catalog():
    for key, translations in catalog._MESSAGES.items():
        assert set(translations) >= catalog.SUPPORTED_LOCALES, key


def test_supported_locales_includes_en_and_pt():
    assert {"en", "pt"} <= catalog.SUPPORTED_LOCALES


# --- detect_locale ---------------------------------------------------------


def test_detect_locale_returns_none_for_non_alphabetic_text():
    # langdetect raises LangDetectException ("no features") for text with
    # no language-bearing characters at all — reliably caught. Latin-letter
    # keyboard mash ("asdkj qpwoe...") is NOT reliably rejected once many
    # locales are supported (langdetect's short-text n-gram model can land
    # confidently on a real language by coincidence) — a known, accepted
    # residual risk, not something this test can assert against.
    assert detect_locale("1234567890 !!!???...") is None


def test_detect_locale_detects_confident_portuguese():
    text = "Qual é a população total de Portugal no último ano disponível?"
    assert detect_locale(text) == "pt"


def test_detect_locale_detects_confident_english():
    text = "What is the total population of Portugal in the most recent year available?"
    assert detect_locale(text) == "en"


def test_detect_locale_ignores_a_confident_unsupported_language(monkeypatch):
    class _Fake:
        lang = "xx"  # not in the catalog
        prob = 0.99

    monkeypatch.setattr("src.i18n.detect.detect_langs", lambda _text: [_Fake()])
    assert detect_locale("some text") is None


def test_detect_locale_picks_the_best_supported_candidate_over_a_worse_one(monkeypatch):
    class _Unsupported:
        lang = "xx"  # not in the catalog
        prob = 0.99

    class _Pt:
        lang = "pt"
        prob = 0.7

    monkeypatch.setattr("src.i18n.detect.detect_langs", lambda _text: [_Unsupported(), _Pt()])
    assert detect_locale("texto qualquer") == "pt"


def test_detect_locale_rejects_low_confidence_guess(monkeypatch):
    class _Fake:
        lang = "pt"
        prob = MIN_CONFIDENCE - 0.1

    monkeypatch.setattr("src.i18n.detect.detect_langs", lambda _text: [_Fake()])
    assert detect_locale("texto ambíguo") is None
