"""Unit tests for src/i18n/ — the static message catalog (ADR 57) and its
locale-detection gate. No I/O, no mocks needed except where noted."""

import src.i18n.detect as detect_locale_module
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


def test_a_short_follow_up_is_detected_from_the_conversation():
    """Medido (ADR 139): sozinho, "faz os 3" dá húngaro com p=0.99999, e
    "sim" dá finlandês com a mesma confiança. Em 15 seguimentos curtos em
    português, a deteção isolada acertou 8; com o histórico, 15."""
    anterior = "diz-me qual é o indicador de desflorestação com dados mais recentes de Portugal"

    assert detect_locale("faz os 3") != "pt"
    assert detect_locale("faz os 3", context=[anterior]) == "pt"
    assert detect_locale("sim", context=[anterior]) == "pt"


def test_the_conversation_language_wins_without_overriding_a_clear_message():
    """O histórico é contexto, não decisão: uma mensagem longa e inequívoca
    continua a decidir por si."""
    ingles = "tell me which deforestation indicator has the most recent data for Portugal"

    assert detect_locale("do all three", context=[ingles]) == "en"
    assert (
        detect_locale(
            "qual foi a taxa de desemprego em Espanha no ano de 2020 segundo o Banco Mundial",
            context=[ingles],
        )
        == "pt"
    )


def test_detection_without_history_still_works():
    """Primeira mensagem de uma conversa: não há contexto e o comportamento
    é o de sempre."""
    assert detect_locale("Qual foi a taxa de desemprego em Portugal em 2020?") == "pt"
    assert detect_locale("What was the unemployment rate in Portugal in 2020?") == "en"


def test_a_long_message_is_never_overridden_by_the_conversation():
    """Juntar sempre o histórico fazia a conversa afogar a mensagem: com
    três turnos em português, uma pergunta inequívoca em inglês de 85
    caracteres saía como português, e quem muda de língua deixava de ser
    ouvido (ADR 139)."""
    historico = [
        "qual foi a taxa de desemprego em Espanha em 2020 segundo o Banco Mundial",
        "e qual foi a taxa de emissões de CO2 per capita em Portugal no mesmo ano",
        "mostra-me também a série completa desde 2010 até 2022 por favor",
    ]

    longa_en = "tell me which deforestation indicator has the most recent data for Portugal"
    assert detect_locale(longa_en, context=historico) == "en"


def test_the_threshold_is_the_one_the_measurement_supports():
    """20 caracteres não é gosto: abaixo disso a deteção isolada acertou 16
    em 28; de 20 para cima, 5 em 5."""
    assert detect_locale_module.MIN_RELIABLE_CHARS == 20


def test_a_declared_locale_wins_over_a_confident_but_wrong_detection():
    """Medido (ADR 182): "Que papel tiveram os regimes políticos na política
    ambiental de Angola?" dá es:0.857 / pt:0.143 — português inequívoco para um
    humano — e as notas da resposta saíam em espanhol."""
    frase = "Que papel tiveram os regimes políticos na política ambiental de Angola?"

    assert detect_locale(frase) == "es"
    assert detect_locale(frase, preferred="pt") == "pt"


def test_a_declared_locale_the_detector_does_not_consider_is_ignored():
    """O outro erro, que esta regra não pode cometer: um utilizador que escreve
    em inglês com a interface em português continua a ser ouvido."""
    frase = "What are the most severe climate risks for Cabo Verde and why?"

    assert detect_locale(frase, preferred="pt") == "en"


def test_the_declared_locale_never_invents_an_unsupported_language():
    frase = "Qual a área florestal do Brasil?"

    assert detect_locale(frase, preferred="xx") == "pt"


def test_a_declared_locale_wins_over_a_language_the_detector_does_not_offer():
    """O defeito que isto fecha (ADR 248): "De onde veio esse valor?" dá
    nl:0.99999 — `pt` não é candidato nenhum — e as notas de verificação saíam
    em holandês numa conversa inteiramente em português."""
    frase = "De onde veio esse valor?"

    assert detect_locale(frase) == "nl"
    assert detect_locale(frase, preferred="pt") == "pt"


def test_a_long_message_still_overrides_the_declared_locale():
    """O contra-caso tem de continuar a valer: com texto suficiente, quem muda
    de língua é ouvido mesmo que o cliente declare outra."""
    frase = "What are the most severe climate risks for Cabo Verde and why?"

    assert len(frase) >= detect_locale_module.MIN_CHARS_PARA_CONTRARIAR_O_CLIENTE
    assert detect_locale(frase, preferred="pt") == "en"


def test_the_declared_locale_wins_when_the_detector_has_no_supported_opinion():
    """ "E da Etiópia?" não dá candidato nenhum que o catálogo saiba escrever.
    Cair para inglês ali é descartar a única prova que existe."""
    frase = "E da Etiópia?"

    assert detect_locale(frase) is None
    assert detect_locale(frase, preferred="pt") == "pt"


def test_the_client_override_threshold_is_the_one_the_measurement_supports():
    """30 caracteres não é gosto: um corte a 60 silenciaria 11 das 22 mensagens
    estrangeiras do dataset, um corte a 30 silencia uma."""
    assert detect_locale_module.MIN_CHARS_PARA_CONTRARIAR_O_CLIENTE == 30
