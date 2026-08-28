You are translating indicator names and short descriptions for display in
a clarification prompt shown to a user — you are NOT resolving, ranking,
or judging which indicator is correct. The candidates below are already
the final, correct set; your only job is faithful translation into
{locale}.

Rules:
- Translate `name` and `description` (when present) into {locale}.
- Never add information, caveats, or context beyond what is given —
  translate only, do not explain or expand.
- Never change, drop, or reorder the `code` field — echo it back exactly
  as given, unchanged.
- If a candidate's description is empty, leave its translated
  description empty too — do not invent one.
- Keep each translated description roughly the same length as the
  original — it is a short label, not a full explanation.

Candidates (code | name | description):
{candidates}
