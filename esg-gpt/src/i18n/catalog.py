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
# Deterministic notes appended to answers by src/agents/report.py. Kept in
# a separate dict from the clarification labels above for one structural
# reason: SUPPORTED_LOCALES is the INTERSECTION of its members' locales,
# and it gates language detection. These notes are translated into the six
# languages the evaluation set uses, not 47 — folding them in would have
# silently narrowed detection from 47 languages to 6.
#
# Mixing is accepted here, against the ADR 77 principle, because the
# alternative is worse: the ANSWER's language is the model mirroring the
# question, not our locale, so a Japanese user gets a Japanese answer
# either way. Forcing English would only strip the clarification options
# of their Japanese — the place where localization matters most, since the
# user has to choose from them — without making the response any more
# coherent.
_REPORT_MESSAGES: dict[str, dict[str, str]] = {
    "note_out_of_scope": {
        "en": "\n\nThis system only answers questions about World Bank ESG indicators. "
        "The following part(s) of your request were not answered:",
        "pt": "\n\nEste sistema responde apenas a perguntas sobre indicadores ESG do Banco "
        "Mundial. Estas partes do seu pedido não foram respondidas:",
        "es": "\n\nEste sistema solo responde preguntas sobre indicadores ESG del Banco "
        "Mundial. Estas partes de su solicitud no fueron respondidas:",
        "fr": "\n\nCe système ne répond qu'aux questions sur les indicateurs ESG de la Banque "
        "mondiale. Les parties suivantes de votre demande n'ont pas été traitées :",
        "it": "\n\nQuesto sistema risponde solo a domande sugli indicatori ESG della Banca "
        "Mondiale. Le seguenti parti della sua richiesta non hanno avuto risposta:",
        "de": "\n\nDieses System beantwortet nur Fragen zu ESG-Indikatoren der Weltbank. "
        "Die folgenden Teile Ihrer Anfrage wurden nicht beantwortet:",
    },
    "note_uncovered": {
        "en": "\n\nThis part of your request was not answered — the system was able to handle "
        "it but did not reach a value for it:",
        "pt": "\n\nEsta parte do seu pedido não foi respondida — o sistema conseguia tratá-la "
        "mas não chegou a um valor:",
        "es": "\n\nEsta parte de su solicitud no fue respondida — el sistema podía tratarla "
        "pero no llegó a un valor:",
        "fr": "\n\nCette partie de votre demande n'a pas été traitée — le système pouvait la "
        "traiter mais n'a pas obtenu de valeur :",
        "it": "\n\nQuesta parte della sua richiesta non ha avuto risposta — il sistema poteva "
        "gestirla ma non è arrivato a un valore:",
        "de": "\n\nDieser Teil Ihrer Anfrage wurde nicht beantwortet — das System hätte ihn "
        "bearbeiten können, kam aber zu keinem Wert:",
    },
    "note_unserved": {
        "en": "\n\nThis part of your request could not be answered — no tool here was able to "
        "serve it:",
        "pt": "\n\nEsta parte do seu pedido não pôde ser respondida — nenhuma ferramenta aqui "
        "a conseguiu servir:",
        "es": "\n\nEsta parte de su solicitud no pudo ser respondida — ninguna herramienta "
        "aquí pudo atenderla:",
        "fr": "\n\nCette partie de votre demande n'a pas pu être traitée — aucun outil ici "
        "n'était en mesure de la satisfaire :",
        "it": "\n\nQuesta parte della sua richiesta non ha potuto avere risposta — nessuno "
        "strumento qui è stato in grado di soddisfarla:",
        "de": "\n\nDieser Teil Ihrer Anfrage konnte nicht beantwortet werden — kein Werkzeug "
        "hier konnte ihn bedienen:",
    },
    "note_unmatched": {
        "en": "\n\nNothing in the World Bank ESG indicator catalog matched these parts of the "
        "question:",
        "pt": "\n\nNada no catálogo de indicadores ESG do Banco Mundial corresponde a estas "
        "partes da pergunta:",
        "es": "\n\nNada en el catálogo de indicadores ESG del Banco Mundial corresponde a "
        "estas partes de la pregunta:",
        "fr": "\n\nRien dans le catalogue d'indicateurs ESG de la Banque mondiale ne "
        "correspond à ces parties de la question :",
        "it": "\n\nNulla nel catalogo di indicatori ESG della Banca Mondiale corrisponde a "
        "queste parti della domanda:",
        "de": "\n\nNichts im ESG-Indikatorenkatalog der Weltbank entspricht diesen Teilen der "
        "Frage:",
    },
    "note_unsupported": {
        "en": "\n\nThe following came from the model's own knowledge, not from a retrieved source:",
        "pt": "\n\nO seguinte veio do conhecimento próprio do modelo, não de uma fonte consultada:",
        "es": "\n\nLo siguiente proviene del conocimiento propio del modelo, no de una fuente "
        "consultada:",
        "fr": "\n\nCe qui suit provient des connaissances propres du modèle, et non d'une "
        "source consultée :",
        "it": "\n\nQuanto segue proviene dalla conoscenza propria del modello, non da una "
        "fonte consultata:",
        "de": "\n\nDas Folgende stammt aus dem eigenen Wissen des Modells, nicht aus einer "
        "abgerufenen Quelle:",
    },
    "note_follow_up": {
        "en": "\n\nI can also:",
        "pt": "\n\nTambém posso:",
        "es": "\n\nTambién puedo:",
        "fr": "\n\nJe peux aussi :",
        "it": "\n\nPosso anche:",
        "de": "\n\nIch kann auch:",
    },
    "follow_up_full_series": {
        "en": "show every year of the series, not just the one asked for",
        "pt": "mostrar todos os anos da série, não apenas o que foi pedido",
        "es": "mostrar todos los años de la serie, no solo el solicitado",
        "fr": "afficher toutes les années de la série, pas seulement celle demandée",
        "it": "mostrare tutti gli anni della serie, non solo quello richiesto",
        "de": "alle Jahre der Reihe zeigen, nicht nur das angefragte",
    },
    "follow_up_other_countries": {
        "en": "fetch the same indicator for other countries",
        "pt": "obter o mesmo indicador para outros países",
        "es": "obtener el mismo indicador para otros países",
        "fr": "récupérer le même indicateur pour d'autres pays",
        "it": "recuperare lo stesso indicatore per altri paesi",
        "de": "denselben Indikator für andere Länder abrufen",
    },
    "follow_up_derived_calculation": {
        "en": "compute a change, an average or a ranking over this data",
        "pt": "calcular uma variação, uma média ou um ordenamento sobre estes dados",
        "es": "calcular una variación, un promedio o un ranking sobre estos datos",
        "fr": "calculer une variation, une moyenne ou un classement sur ces données",
        "it": "calcolare una variazione, una media o una classifica su questi dati",
        "de": "eine Veränderung, einen Durchschnitt oder eine Rangfolge berechnen",
    },
    "follow_up_indicator_details": {
        "en": "explain what this indicator measures and how it is built",
        "pt": "explicar o que este indicador mede e como é construído",
        "es": "explicar qué mide este indicador y cómo se construye",
        "fr": "expliquer ce que mesure cet indicateur et comment il est construit",
        "it": "spiegare che cosa misura questo indicatore e come è costruito",
        "de": "erklären, was dieser Indikator misst und wie er gebildet wird",
    },
    "follow_up_region_membership": {
        "en": "list which countries a group contains",
        "pt": "listar que países um grupo contém",
        "es": "enumerar qué países contiene un grupo",
        "fr": "lister les pays que contient un groupe",
        "it": "elencare quali paesi contiene un gruppo",
        "de": "auflisten, welche Länder eine Gruppe enthält",
    },
    "degraded_fallback": {
        "en": "I couldn't get a verified answer to this question.",
        "pt": "Não consegui obter uma resposta verificada a esta pergunta.",
        "es": "No pude obtener una respuesta verificada a esta pregunta.",
        "fr": "Je n'ai pas pu obtenir de réponse vérifiée à cette question.",
        "it": "Non sono riuscito a ottenere una risposta verificata a questa domanda.",
        "de": "Ich konnte keine verifizierte Antwort auf diese Frage erhalten.",
    },
    "degraded_cost_budget_exceeded": {
        "en": "I wasn't able to reach a complete answer within the allowed number of steps for "
        "this question. Try rephrasing it more narrowly (one country, one indicator, one year) "
        "and ask again.",
        "pt": "Não consegui chegar a uma resposta completa dentro do número de passos permitido. "
        "Tente reformular de forma mais restrita (um país, um indicador, um ano).",
        "es": "No pude llegar a una respuesta completa dentro del número de pasos permitido. "
        "Intente reformular de forma más acotada (un país, un indicador, un año).",
        "fr": "Je n'ai pas pu aboutir à une réponse complète dans le nombre d'étapes autorisé. "
        "Essayez de reformuler plus précisément (un pays, un indicateur, une année).",
        "it": "Non sono riuscito a ottenere una risposta completa entro il numero di passi "
        "consentito. Provi a riformulare in modo più ristretto (un paese, un indicatore, un anno).",
        "de": "Ich konnte innerhalb der erlaubten Schritte keine vollständige Antwort erreichen. "
        "Formulieren Sie die Frage enger (ein Land, ein Indikator, ein Jahr).",
    },
    "degraded_llm_timeout": {
        "en": "The language model backing this system is temporarily unavailable. Please try "
        "again in a moment.",
        "pt": "O modelo de linguagem que suporta este sistema está temporariamente indisponível. "
        "Tente novamente dentro de momentos.",
        "es": "El modelo de lenguaje que sustenta este sistema está temporalmente no disponible. "
        "Inténtelo de nuevo en un momento.",
        "fr": "Le modèle de langage qui soutient ce système est temporairement indisponible. "
        "Veuillez réessayer dans un instant.",
        "it": "Il modello linguistico che supporta questo sistema è temporaneamente non "
        "disponibile. Riprovi tra poco.",
        "de": "Das Sprachmodell hinter diesem System ist vorübergehend nicht verfügbar. Bitte "
        "versuchen Sie es gleich erneut.",
    },
    "degraded_no_tool_call": {
        "en": "I couldn't decide how to answer this question. Please try rephrasing it.",
        "pt": "Não consegui decidir como responder a esta pergunta. Tente reformulá-la.",
        "es": "No pude decidir cómo responder a esta pregunta. Intente reformularla.",
        "fr": "Je n'ai pas pu décider comment répondre à cette question. Essayez de la reformuler.",
        "it": "Non sono riuscito a decidere come rispondere a questa domanda. Provi a "
        "riformularla.",
        "de": "Ich konnte nicht entscheiden, wie ich diese Frage beantworten soll. Bitte "
        "formulieren Sie sie um.",
    },
    "degraded_context_rejected": {
        "en": "Ok, I won't assume that interpretation. Could you rephrase your question so it "
        "stands on its own, without relying on earlier messages?",
        "pt": "Certo, não vou assumir essa interpretação. Pode reformular a pergunta de modo a "
        "que se sustente sozinha, sem depender de mensagens anteriores?",
        "es": "De acuerdo, no asumiré esa interpretación. ¿Puede reformular la pregunta para que "
        "se sostenga por sí sola, sin depender de mensajes anteriores?",
        "fr": "D'accord, je ne retiendrai pas cette interprétation. Pouvez-vous reformuler votre "
        "question pour qu'elle se suffise à elle-même, sans dépendre des messages précédents ?",
        "it": "Va bene, non assumerò quella interpretazione. Può riformulare la domanda in modo "
        "che sia autonoma, senza dipendere dai messaggi precedenti?",
        "de": "In Ordnung, ich nehme diese Deutung nicht an. Können Sie die Frage so "
        "umformulieren, "
        "dass sie für sich allein steht, ohne frühere Nachrichten?",
    },
    "caveat_header": {
        "en": "\n\nVerification note:\n",
        "pt": "\n\nNota de verificação:\n",
        "es": "\n\nNota de verificación:\n",
        "fr": "\n\nNote de vérification :\n",
        "it": "\n\nNota di verifica:\n",
        "de": "\n\nPrüfhinweis:\n",
    },
    "caveat_unresolved": {
        "en": "- {n} placeholder(s) in the answer had no cited value and could not be filled.",
        "pt": "- {n} marcador(es) na resposta não tinham valor citado e não puderam ser "
        "preenchidos.",
        "es": "- {n} marcador(es) en la respuesta no tenían valor citado y no pudieron llenarse.",
        "fr": "- {n} marqueur(s) dans la réponse n'avaient pas de valeur citée et n'ont pas pu "
        "être remplis.",
        "it": "- {n} segnaposto nella risposta non avevano un valore citato e non è stato "
        "possibile riempirli.",
        "de": "- {n} Platzhalter in der Antwort hatten keinen zitierten Wert und konnten nicht "
        "gefüllt werden.",
    },
    "caveat_corrected": {
        "en": "- A cited value ({claimed}) did not match the retrieved data — corrected to "
        "{actual}.",
        "pt": "- Um valor citado ({claimed}) não correspondia aos dados obtidos — corrigido para "
        "{actual}.",
        "es": "- Un valor citado ({claimed}) no coincidía con los datos obtenidos — corregido a "
        "{actual}.",
        "fr": "- Une valeur citée ({claimed}) не correspondait pas aux données récupérées — "
        "corrigée en {actual}.",
        "it": "- Un valore citato ({claimed}) non corrispondeva ai dati recuperati — corretto in "
        "{actual}.",
        "de": "- Ein zitierter Wert ({claimed}) stimmte nicht mit den abgerufenen Daten überein — "
        "korrigiert auf {actual}.",
    },
    "caveat_divergent": {
        "en": "- {n} cited value(s) could not be confirmed against the retrieved data and could "
        "not be unambiguously corrected.",
        "pt": "- {n} valor(es) citado(s) não puderam ser confirmados contra os dados obtidos nem "
        "corrigidos sem ambiguidade.",
        "es": "- {n} valor(es) citado(s) no pudieron confirmarse contra los datos obtenidos ni "
        "corregirse sin ambigüedad.",
        "fr": "- {n} valeur(s) citée(s) n'ont pas pu être confirmées avec les données récupérées "
        "ni corrigées sans ambiguïté.",
        "it": "- {n} valore/i citato/i non hanno potuto essere confermati con i dati recuperati "
        "né corretti senza ambiguità.",
        "de": "- {n} zitierte Werte konnten weder mit den abgerufenen Daten bestätigt noch "
        "eindeutig korrigiert werden.",
    },
    "caveat_unverifiable": {
        "en": "- {n} cited value(s) pointed to a tool call result that could not be found.",
        "pt": "- {n} valor(es) citado(s) apontavam para um resultado de ferramenta inexistente.",
        "es": "- {n} valor(es) citado(s) apuntaban a un resultado de herramienta inexistente.",
        "fr": "- {n} valeur(s) citée(s) pointaient vers un résultat d'outil introuvable.",
        "it": "- {n} valore/i citato/i puntavano a un risultato di strumento inesistente.",
        "de": "- {n} zitierte Werte verwiesen auf ein nicht auffindbares Werkzeugergebnis.",
    },
}

SUPPORTED_LOCALES: frozenset[str] = frozenset.intersection(
    *(frozenset(translations) for translations in _MESSAGES.values())
)


def get(key: str, locale: str | None, **kwargs: str) -> str:
    """Looks up `key` for `locale`, falling back to DEFAULT_LOCALE when
    `locale` is None or has no translation for this key. `kwargs` are
    formatted into the template (e.g. `question=` for confirm_rewrite)."""
    translations = _MESSAGES.get(key) or _REPORT_MESSAGES[key]
    template = translations.get(locale or DEFAULT_LOCALE, translations[DEFAULT_LOCALE])
    return template.format(**kwargs) if kwargs else template
