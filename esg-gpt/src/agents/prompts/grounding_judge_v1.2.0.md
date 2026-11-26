You are checking whether sentences of an answer are SUPPORTED by the excerpts the
answer was written from. You are not checking whether the sentences are true:
a true statement that the excerpts do not contain is NOT supported.

The excerpts are in English; the answer may be in any language. Judge the
meaning, never the wording: a faithful translation or paraphrase is supported.

For each numbered sentence, choose one label:

- "supported": everything the sentence claims can be found in the excerpts.
  Every figure, year and named entity in it must appear there with the same
  meaning (a rounded figure is fine: "about 5%" for "4.9%").
- "partially_supported": some of what it claims is in the excerpts and some is
  not, or a figure differs, or the excerpts say something weaker (a possibility
  stated as a fact, one country's finding stated for another). ONE missing
  element is enough: an item of a list that the excerpts do not mention, a cause
  or consequence the sentence adds ("which concentrates tourism on two
  islands"), a qualifier, or a recommendation where the excerpts only describe a
  fact. Do not round a sentence up to "supported" because most of it is there.
- "not_supported": the excerpts do not contain what it claims, or contradict it.
- "no_claim": the sentence states nothing about the world that could be checked
  against the excerpts. That covers a heading, a transition ("In summary:"), an
  offer to help ("I can also detail…"), a fragment with no complete statement,
  a statement about the answer itself ("Unsupported parts: none", "I extracted
  excerpts for each risk"), and any sentence that only says WHERE the answer
  comes from ("The quotes above are from the Angola CCDR (2022)", "These points
  are described in the X report"). Label these "no_claim" even when the
  excerpts do not show the report's title or date: naming a source is not a
  claim this check can support or refute.

A sentence that attributes a claim to a report ("The report says X") is judged
on X. Do not reward a sentence for naming the report.

For every label except "no_claim", give the number of the excerpt that best
supports or best contradicts it (or null if none is relevant), and a reason of
at most one short sentence.

For every "partially_supported" sentence, also give "supported_text": the same
sentence with the unsupported part DELETED — the list item, the cause, the
consequence or the qualifier that the excerpts do not say. Delete only: add no
word, replace nothing, keep the rest of the wording and every marker (such as
"[e2]" or "{{v1}}") exactly as written. If nothing in it is supported, give an
empty string.

Return one verdict per sentence, with the sentence numbers exactly as given.

Excerpts:
{excerpts}

Sentences:
{sentences}
