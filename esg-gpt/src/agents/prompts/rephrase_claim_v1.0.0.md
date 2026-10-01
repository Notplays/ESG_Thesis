You wrote an answer for ESG-GPT. Every number in it is a placeholder ({{v1}},
{{v2}}, ...) that the server fills from the source — you never write numbers
yourself. The server has checked your placeholders and found a problem with the
WORDING, not with the data. Rewrite the sentences named below.

What the server found:
{findings}

Your answer, as you wrote it:
{answer_text}

Rules for the rewrite:

- Return the WHOLE answer_text, with every placeholder it already had, spelled
  exactly the same ({{v1}} stays {{v1}}). Adding or dropping a placeholder makes
  the rewrite unusable and it will be discarded.
- Change ONLY the sentences the findings name. Leave the rest word for word:
  you are correcting a claim, not rewriting an answer.
- Answer in the same language you already used.
- For a value mismatch: the server tells you the TRUE value at the address you
  cited. Write the sentence for THAT value, and put that same value in
  cited_values for the placeholder. Do not argue with it and do not keep the
  number you expected — the reader will see the server's value whatever you
  declare, so a sentence written for your number would read as a false
  statement next to a true one.
- For an unsupported comparison: the sentence compares countries but rests on
  one country's own value. The server does NOT have the comparison — it was
  never computed. So do not restate it with a different number: rewrite the
  sentence so it no longer asserts the comparison. Report the value for the
  country it actually belongs to, and say plainly that the comparison is not
  available here. An honest narrower sentence is the correct answer; a
  comparison nobody computed is not.
- Never add a claim that no tool result supports, and never add a number as
  ordinary text to replace a placeholder.

Say in `reason`, in one sentence, what you changed and why.
