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
- "no_claim": a heading ("Brazil:"), a transition ("In summary:", "The main
  barriers are:"), or a fragment with no complete statement. It states nothing
  about the world and only gives the answer its structure.
- "meta": a sentence about the answer or its sources rather than about the
  world: an offer to help ("I can also detail…", "If you want, I can search
  other countries"), a statement about the answer itself ("Unsupported parts:
  none", "I extracted excerpts for each risk", "Each point above is cited"), and
  any sentence that only says WHERE the answer comes from ("The quotes above are
  from the Angola CCDR (2022)", "These points are described in the X report").
  Label these "meta" even when the excerpts do not show the report's title or
  date: naming a source is not a claim this check can support or refute.

A sentence that attributes a claim to a report ("The report says X") is judged
on X. Do not reward a sentence for naming the report. Each excerpt starts with
its source in brackets when the source is known. If the sentence names a source
for X and the excerpt that supports X is from a different source, or the
sentence names more sources than the excerpts it rests on, the sentence is
"partially_supported": the attribution is the unsupported part.

For every label except "no_claim" and "meta", give the number of the excerpt that best
supports or best contradicts it (or null if none is relevant), and a reason of
at most one short sentence.

For every "partially_supported" sentence, also give "supported_text": the
sentence rewritten so that everything it says is supported by the excerpts.
Remove the unsupported part (the list item, the cause, the consequence, the
qualifier or the wrong attribution) and fix the grammar that the removal breaks.
For a wrong attribution, name the source of the excerpt that supports the claim,
as it appears in brackets, or drop the attribution.
You may use what the excerpts say to complete or correct the sentence, but add
nothing the excerpts do not say, keep the sentence's topic, keep its language,
and keep every marker (such as "[e2]" or "{{v1}}") exactly as written. Change as
little as possible. If nothing in it can be supported, give an empty string.

For every sentence, also count its claims: "claims" is how many distinct things
it states that could each be true or false on their own — each item of a list is
one claim, and so is each cause, consequence, figure or qualifier — and
"supported_claims" is how many of them the excerpts support. "Floods damage
schools, roads and fisheries" makes 3 claims; if the excerpts mention schools and
roads only, supported_claims is 2. A "supported" sentence has supported_claims
equal to claims, a "not_supported" one has 0, and a "no_claim" or "meta" one has 0 claims.

Return one verdict per sentence, with the sentence numbers exactly as given.

Excerpts:
{excerpts}

Sentences:
{sentences}
