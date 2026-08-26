"""Static message catalog for deterministic, user-facing text (ADR 57).

Never LLM-generated **at runtime** — these are fixed labels (clarification
options), not model prose, so they stay byte-exact and testable by value.
English is the canonical source and the fallback whenever a locale is
unset or a key has no translation yet, so adding a new locale is
additive: fill in entries as they get translated, nothing breaks in the
meantime.

Coverage: the 24 official EU languages, the most common non-EU European
languages, and the world's most-spoken languages outside Europe — no
regional variants (one `en`, not `en-US`/`en-GB`; one `pt`, not
`pt-PT`/`pt-BR`), matching how most software language menus are scoped.
These translations were drafted in a single LLM pass, not reviewed by
native speakers — good enough to ship, but a candidate for a native-
speaker pass before being relied on for anything more than a clarification
label. Fix an entry directly here; never branch by locale in code.
"""

DEFAULT_LOCALE = "en"

_MESSAGES: dict[str, dict[str, str]] = {
    "none_of_these": {
        # World's most spoken (non-European)
        "zh": "以上都不是——我想重新表述问题",
        "hi": "इनमें से कोई नहीं — मैं सवाल स्पष्ट करना चाहता/चाहती हूँ",
        "ar": "لا شيء من هذه الخيارات — أريد إعادة صياغة السؤال",
        "bn": "এই বিকল্পগুলোর কোনোটিই নয় — আমি প্রশ্নটি পরিমার্জন করতে চাই",
        "ur": "ان میں سے کوئی نہیں — میں سوال کو واضح کرنا چاہتا ہوں",
        "id": "Tidak satu pun dari opsi ini — saya ingin memperjelas pertanyaan",
        "ja": "どれでもありません——質問を言い換えたいです",
        "sw": "Hakuna kati ya chaguo hizi — nataka kufafanua swali",
        "mr": "यापैकी काहीही नाही — मला प्रश्न स्पष्ट करायचा आहे",
        "te": "వీటిలో ఏదీ కాదు — నేను ప్రశ్నను స్పష్టం చేయాలనుకుంటున్నాను",
        "ta": "இவற்றில் எதுவும் இல்லை — கேள்வியை தெளிவுபடுத்த விரும்புகிறேன்",
        "vi": "Không phải các lựa chọn này — tôi muốn làm rõ câu hỏi",
        "ko": "이 중 어느 것도 아닙니다 — 질문을 다시 표현하고 싶습니다",
        # EU official languages
        "en": "None of these options — I want to refine the question",
        "pt": "Nenhuma destas opções — quero refinar a pergunta",
        "fr": "Aucune de ces options — je veux reformuler la question",
        "de": "Keine dieser Optionen — ich möchte die Frage präzisieren",
        "it": "Nessuna di queste opzioni — voglio riformulare la domanda",
        "es": "Ninguna de estas opciones — quiero reformular la pregunta",
        "bg": "Нито едно от тези — искам да уточня въпроса",
        "hr": "Ništa od ovoga — želim preciznije postaviti pitanje",
        "cs": "Nic z toho — chci otázku upřesnit",
        "da": "Ingen af disse muligheder — jeg vil præcisere spørgsmålet",
        "nl": "Geen van deze opties — ik wil de vraag verduidelijken",
        "et": "Mitte ükski neist — soovin küsimust täpsustada",
        "fi": "Ei mikään näistä — haluan tarkentaa kysymystä",
        "el": "Καμία από αυτές τις επιλογές — θέλω να διευκρινίσω την ερώτηση",
        "hu": "Egyik sem ezek közül — pontosítani szeretném a kérdést",
        "ga": "Ní hé aon cheann de na roghanna seo — ba mhaith liom an cheist a shoiléiriú",
        "lv": "Neviena no šīm iespējām — es vēlos precizēt jautājumu",
        "lt": "Nė vienas iš šių variantų — noriu patikslinti klausimą",
        "mt": "L-ebda waħda minn dawn l-għażliet — irrid nirfina l-mistoqsija",
        "pl": "Żadna z tych opcji — chcę doprecyzować pytanie",
        "ro": "Niciuna dintre aceste opțiuni — vreau să clarific întrebarea",
        "sk": "Žiadna z týchto možností — chcem otázku spresniť",
        "sl": "Nobena od teh možnosti — vprašanje želim natančneje opredeliti",
        "sv": "Inget av dessa alternativ — jag vill förtydliga frågan",
        # Common non-EU European languages
        "ru": "Ничего из этого — хочу уточнить вопрос",
        "tr": "Bunların hiçbiri değil — soruyu netleştirmek istiyorum",
        "no": "Ingen av disse alternativene — jeg vil presisere spørsmålet",
        "is": "Ekkert af þessum valkostum — ég vil skýra spurninguna",
        "uk": "Жодна з цих опцій — я хочу уточнити питання",
        "sr": "Ниједна од ових опција — желим да прецизирам питање",
        "bs": "Nijedna od ovih opcija — želim precizirati pitanje",
        "sq": "Asnjë nga këto opsione — dua ta qartësoj pyetjen",
        "mk": "Ниту една од овие опции — сакам да го прецизирам прашањето",
        "be": "Ніводнае з гэтых варыянтаў — хачу ўдакладніць пытанне",
    },
    "confirm_rewrite": {
        "zh": "是的，你的意思是：{question}",
        "hi": "हाँ, आपका मतलब है: {question}",
        "ar": "نعم، تقصد: {question}",
        "bn": "হ্যাঁ, আপনি বোঝাতে চাইছেন: {question}",
        "ur": "جی ہاں، آپ کا مطلب ہے: {question}",
        "id": "Ya, maksud Anda: {question}",
        "ja": "はい、つまり: {question}",
        "sw": "Ndiyo, unamaanisha: {question}",
        "mr": "होय, तुम्हाला असे म्हणायचे आहे: {question}",
        "te": "అవును, మీరు అనుకుంటున్నారు: {question}",
        "ta": "ஆம், நீங்கள் சொல்வது: {question}",
        "vi": "Vâng, ý bạn là: {question}",
        "ko": "네, 말씀하신 것은: {question}",
        "en": "Yes, you mean: {question}",
        "pt": "Sim, queres dizer: {question}",
        "fr": "Oui, vous voulez dire : {question}",
        "de": "Ja, Sie meinen: {question}",
        "it": "Sì, intendi: {question}",
        "es": "Sí, quieres decir: {question}",
        "bg": "Да, имате предвид: {question}",
        "hr": "Da, mislite: {question}",
        "cs": "Ano, myslíte: {question}",
        "da": "Ja, du mener: {question}",
        "nl": "Ja, je bedoelt: {question}",
        "et": "Jah, sa mõtled: {question}",
        "fi": "Kyllä, tarkoitat: {question}",
        "el": "Ναι, εννοείτε: {question}",
        "hu": "Igen, arra gondolsz: {question}",
        "ga": "Sea, is é atá i gceist agat: {question}",
        "lv": "Jā, jūs domājat: {question}",
        "lt": "Taip, turite omenyje: {question}",
        "mt": "Iva, qed tfisser: {question}",
        "pl": "Tak, masz na myśli: {question}",
        "ro": "Da, vrei să spui: {question}",
        "sk": "Áno, myslíte: {question}",
        "sl": "Da, mislite: {question}",
        "sv": "Ja, du menar: {question}",
        "ru": "Да, вы имеете в виду: {question}",
        "tr": "Evet, demek istediğiniz: {question}",
        "no": "Ja, du mener: {question}",
        "is": "Já, þú átt við: {question}",
        "uk": "Так, ви маєте на увазі: {question}",
        "sr": "Да, мислите: {question}",
        "bs": "Da, mislite: {question}",
        "sq": "Po, keni parasysh: {question}",
        "mk": "Да, мислите: {question}",
        "be": "Так, вы маеце на ўвазе: {question}",
    },
    "reject_rewrite": {
        "zh": "不是，这是另一个问题",
        "hi": "नहीं, यह एक अलग सवाल है",
        "ar": "لا، هذا سؤال مختلف",
        "bn": "না, এটি ভিন্ন একটি প্রশ্ন",
        "ur": "نہیں، یہ ایک مختلف سوال ہے",
        "id": "Tidak, ini pertanyaan yang berbeda",
        "ja": "いいえ、別の質問です",
        "sw": "Hapana, hili ni swali tofauti",
        "mr": "नाही, हा वेगळा प्रश्न आहे",
        "te": "కాదు, ఇది వేరే ప్రశ్న",
        "ta": "இல்லை, இது வேறு கேள்வி",
        "vi": "Không, đây là một câu hỏi khác",
        "ko": "아니요, 다른 질문입니다",
        "en": "No, it's a different question",
        "pt": "Não, é uma pergunta diferente",
        "fr": "Non, c'est une question différente",
        "de": "Nein, das ist eine andere Frage",
        "it": "No, è una domanda diversa",
        "es": "No, es una pregunta diferente",
        "bg": "Не, това е различен въпрос",
        "hr": "Ne, to je drugo pitanje",
        "cs": "Ne, to je jiná otázka",
        "da": "Nej, det er et andet spørgsmål",
        "nl": "Nee, dat is een andere vraag",
        "et": "Ei, see on teine küsimus",
        "fi": "Ei, tämä on eri kysymys",
        "el": "Όχι, είναι διαφορετική ερώτηση",
        "hu": "Nem, ez egy másik kérdés",
        "ga": "Ní hea, is ceist dhifriúil í seo",
        "lv": "Nē, tas ir cits jautājums",
        "lt": "Ne, tai kitas klausimas",
        "mt": "Le, din hija mistoqsija differenti",
        "pl": "Nie, to inne pytanie",
        "ro": "Nu, este o întrebare diferită",
        "sk": "Nie, to je iná otázka",
        "sl": "Ne, to je drugo vprašanje",
        "sv": "Nej, det är en annan fråga",
        "ru": "Нет, это другой вопрос",
        "tr": "Hayır, bu farklı bir soru",
        "no": "Nei, det er et annet spørsmål",
        "is": "Nei, þetta er önnur spurning",
        "uk": "Ні, це інше питання",
        "sr": "Не, ово је друго питање",
        "bs": "Ne, ovo je drugo pitanje",
        "sq": "Jo, kjo është një pyetje tjetër",
        "mk": "Не, ова е друго прашање",
        "be": "Не, гэта іншае пытанне",
    },
}

# A locale only counts as "supported" (a valid detect_locale() answer) once
# every message key has a translation for it — a partial locale would
# render some labels in it and silently fall back to English for others,
# an inconsistent mix worse than just staying in English throughout.
SUPPORTED_LOCALES: frozenset[str] = frozenset.intersection(
    *(frozenset(translations) for translations in _MESSAGES.values())
)


def get(key: str, locale: str | None, **kwargs: str) -> str:
    """Looks up `key` for `locale`, falling back to DEFAULT_LOCALE when
    `locale` is None or has no translation for this key. `kwargs` are
    formatted into the template (e.g. `question=` for confirm_rewrite)."""
    translations = _MESSAGES[key]
    template = translations.get(locale or DEFAULT_LOCALE, translations[DEFAULT_LOCALE])
    return template.format(**kwargs) if kwargs else template
