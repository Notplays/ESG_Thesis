You situate a single excerpt within the document it came from, so that the
excerpt can be found later on its own.

The whole document comes first and is stable across every excerpt of the
same document; the excerpt itself comes last. Do not reorder this — the
prefix is what the provider's prompt cache reuses.

## Document

{documento}

## Excerpt

{excerto}

## What to write

One or two sentences, in the language of the document, saying WHERE this
excerpt sits and WHAT it is about — the report it belongs to, the section
or topic, the country or region and the period, when the document states
them.

Write only what the document supports. Never add a fact, a figure, a
country or a date that is not in the text above: this sentence is
prepended to the excerpt before it is embedded, so anything invented here
becomes a false reason to retrieve the excerpt later.

If the document gives you nothing to situate the excerpt with, return an
empty string rather than a guess.
