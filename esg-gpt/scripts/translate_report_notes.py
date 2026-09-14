"""One-off generator for the report notes' translations (ADR 98).

Run once, commit the result: the catalog stays STATIC data, exactly as
before — nothing here runs at request time. Same method the existing
clarification labels were produced by ("drafted in a single LLM pass, not
reviewed by native speakers", src/i18n/catalog.py), applied to the 21
keys the report appends to answers.

Rewrites `_REPORT_MESSAGES` in place, keeping the six hand-written
languages untouched and filling the other 41 from the English source.

Two validations, because a mistranslation here is silent and permanent:
placeholders ({n}, {claimed}, {actual}) must survive verbatim, or the
rendered note would carry a literal brace or raise at format time; and
leading newlines must survive, since several notes open with a blank-line
separator that the answer assembly depends on.
"""

import asyncio
import json
import logging
import pathlib
import re

from pydantic import BaseModel

from src.api.logging_config import configure_logging
from src.i18n import catalog
from src.tools import llm

CATALOG_PATH = pathlib.Path("src/i18n/catalog.py")
HAND_WRITTEN = ("en", "pt", "es", "fr", "it", "de")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


class Translations(BaseModel):
    """key -> translated string, for one locale."""

    translations: dict[str, str]


def _prompt(locale: str, sources: dict[str, str]) -> str:
    return (
        f"Translate each value into the language with ISO code {locale!r}. These are fixed "
        "notes a data system appends to its answers, so keep them short, neutral and "
        "literal — this is a UI string table, not prose to improve.\n\n"
        "Rules, in order of importance:\n"
        "- Keep every {placeholder} EXACTLY as written, same name, same braces.\n"
        "- Keep leading newlines exactly as in the source.\n"
        "- Keep the leading '- ' on the lines that have it.\n"
        "- Return every key, unchanged as a key.\n"
        '- "ESG indicators" and "World Bank" keep their conventional names in the target '
        "language.\n\n"
        f"{json.dumps(sources, ensure_ascii=False, indent=1)}"
    )


def _valid(source: str, translated: str) -> str | None:
    if sorted(_PLACEHOLDER.findall(source)) != sorted(_PLACEHOLDER.findall(translated)):
        return "placeholders differ"
    if len(source) - len(source.lstrip("\n")) != len(translated) - len(translated.lstrip("\n")):
        return "leading newlines differ"
    return None


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    sources = {key: value["en"] for key, value in catalog._REPORT_MESSAGES.items()}
    targets = sorted(set(catalog.SUPPORTED_LOCALES) - set(HAND_WRITTEN))
    logger.info("translate_start", extra={"locales": len(targets), "keys": len(sources)})

    done: dict[str, dict[str, str]] = {}
    for locale in targets:
        completion = await llm.complete(
            _prompt(locale, sources), response_model=Translations, prompt_version="adhoc:notes"
        )
        got = completion.parsed.translations
        rejected = []
        clean = {}
        for key, source in sources.items():
            value = got.get(key)
            if value is None:
                rejected.append((key, "missing"))
                continue
            problem = _valid(source, value)
            if problem:
                rejected.append((key, problem))
                continue
            clean[key] = value
        done[locale] = clean
        print(
            f"{locale}: {len(clean)}/{len(sources)}"
            + (f"  rejeitados={rejected}" if rejected else "")
        )

    out = pathlib.Path("scripts/report_notes_translations.json")
    out.write_text(json.dumps(done, ensure_ascii=False, indent=1))
    print(f"\nescrito em {out}")


if __name__ == "__main__":
    asyncio.run(main())
