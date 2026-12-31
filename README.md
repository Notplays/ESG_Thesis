# ESG-GPT — verified answers on World Bank ESG data

An agentic system that answers natural-language questions about the World Bank's
environmental, social and governance indicators, where **every number in an answer is
checked against the source before it is shown**. Built as an MSc thesis and running in
production at **[esg-gpt.me](https://esg-gpt.me)** (the assistant is called Ártemis).

> *"How did Brazil's forest area change between 2018 and 2023, and why?"*
> → Brazil's forest area fell from 60.73% to 58.94% of land area (−1.80 points). The
> World Bank's Brazil CCDR (2023) attributes this to weakened enforcement of the Forest
> Code, illegal logging, agricultural expansion… — with the source listed and every
> number traced to the API call it came from.

## Why it is built this way

Language models answer questions about public statistics fluently and get the numbers
wrong in ways a reader cannot see. ESG-GPT is built around one rule: **the model writes
the sentences, the server owns the facts.**

- **Numbers come from the World Bank API, never from the model.** Every value in the
  answer is matched against a tool result; a calculation the model did in its head is
  re-derived from the source values; anything that cannot be traced is removed or flagged.
- **The server decides what it can determine.** Resolving the indicator and the country,
  choosing the time window and the operation, fetching the data and running simple
  calculations are done deterministically, without asking the model — fewer model calls,
  less latency, fewer places to go wrong. The model is left with what needs language:
  choosing tools for open questions and writing the answer.
- **Four explicit regimes, one per request.** A factual request is answered from data
  (*lookup*). A "why" request is answered from a curated corpus of eleven World Bank
  climate and development reports and one OECD review (*RAG*), with every sentence checked against the
  excerpts. When the corpus has nothing relevant, the answer comes from the model's own
  knowledge and **says so** (*knowledge mode*). A request about the system, an
  indicator's definition or a clarification cites no values (*descriptive*). One message
  can combine regimes, and any number, in whichever regime, must come from a tool result.
  Nothing is blocked; everything is audited.
- **Ambiguity is asked, not guessed.** An ambiguous indicator or country opens a
  clarification with the candidates, which the conversation resumes from.

## The central idea: the model does not write the numbers

In the strictest configuration evaluated, the model never types a number into the answer. It writes a
placeholder and the *address* of the value in a tool result, and the server fills it in:

```
model writes:   "Brazil's forest area was {v1}% of land area in {v1:year}."
address:        {placeholder: "v1", source_tool_call_id: "call_abc",
                 country_code: "BRA", year: "2023", field: "value"}
reader sees:    "Brazil's forest area was 58.94% of land area in 2023."
```

A made-up number has nowhere to enter: if an address does not resolve, the placeholder
stays visibly empty instead of becoming a plausible wrong value. What this does not
guarantee is that the address is the right one for the question (a 2022 value cited for
2020 still passes); the thesis measures how often that happens. In production the model
writes the numbers itself and a deterministic check confirms that each one appears in the
tool results (ADR 406), because that configuration made the fewest errors in evaluation.

A longer walk-through of each component, the path of a request and the verifier, in
Portuguese, is in [`esg-gpt/docs/arquitetura.md`](esg-gpt/docs/arquitetura.md).

## Architecture

```mermaid
flowchart LR
    U[User · 47 languages] --> API[FastAPI<br/>API key · rate limit · trace id]
    API --> C[Contextualizer<br/>standalone question in English<br/>requests · indicator · countries · window · operation]
    C --> A{ReAct agent<br/>LangGraph}
    A -->|server-built calls| T[Tools]
    T --> R[Resolution<br/>fuzzy → semantic over the catalogue]
    T --> W[World Bank API<br/>Redis 24h · Postgres snapshots]
    T --> K[Calculations<br/>deterministic library · sandboxed pandas]
    T --> D[Document search<br/>hybrid dense + BM25 · RRF · country filter<br/>cross-encoder reranker]
    A --> V[Verifier<br/>numbers vs source · per-sentence judge]
    V --> REP[Report<br/>lineage per number · sources · notes]
```

- **Contextualizer** — one LLM call that rewrites the message into a standalone question,
  splits it into requests and reads, for each, the indicator, countries, time window,
  operation and the attributes asked about. Everything downstream reads these fields
  instead of re-interpreting text, which is what lets the server act without word lists
  in 47 languages.
- **Agent** — a LangGraph ReAct loop with 17 tools (table below). A chain of server rules builds the
  calls it can (resolutions, fetches, calculations, the document search of a mixed
  question) and skips the model for them; a mixed question like *"correlation between
  forest area and agricultural land in five countries, and what is Brazil doing about
  deforestation?"* runs with **one** model call.
  <details><summary>The 17 tools: scope and whether a model is involved</summary>

  | Group | Tool | Scope | Model involved |
  |---|---|---|---|
  | Data | `resolve_indicators_in_question` | Matches the indicators mentioned in the question to catalogue codes and names | Fuzzy matching; if the match is weak, an embedding search of the English indicator name, written by the Contextualizer, against the catalogue |
  | Data | `resolve_countries_in_question` | Matches country and region names to codes | None |
  | Data | `list_regions` | Lists the regions and groups the system knows | None |
  | Data | `fetch_indicator_data` | Fetches an indicator's values for countries and years from the World Bank API | None |
  | Data | `fetch_indicator_survey` | Fetches the latest value of several indicators of one theme for one country | None |
  | Data | `fetch_denominator` | Fetches population or GDP to normalise a value | None |
  | Data | `fetch_region_membership` | Lists the member countries of a region | None |
  | Indicator catalogue | `explain_indicator` | Reads an indicator's definition, source and notes from the catalogue | None |
  | Indicator catalogue | `compare_indicator_coverage` | Compares the years and countries several indicators cover | None |
  | Indicator catalogue | `list_catalog_indicators` | Lists the indicators the system has, by theme | None |
  | Computation | `run_analysis` | Calculations outside the server's library | An LLM writes the code; a sandbox runs it |
  | Document search | `search_esg_documents` | Searches the country reports with the English question | Embeddings and a reranker; no text generated |
  | Conversation | `answer_system_question` | Small talk and questions about the system | LLM, from a fixed description |
  | Conversation | `answer_general_question` | Concepts and requests no data tool covers; suggests answerable questions | LLM, with no figures |
  | Conversation | `explain_previous_answer` | Explains how a previous answer was obtained | LLM, from that answer's recorded facts |
  | Conversation | `ask_user_to_clarify` | Ends the turn with a choice for the user | None |
  | Conversation | `submit_final_answer` | Carries the answer the agent wrote to the verifier and ends the loop | None |

  Most involve no model.
  </details>

- **RAG** — the corpus is ingested by a separate LlamaIndex pipeline. Retrieval uses the
  Contextualizer's literal English translation of the question; a multilingual
  cross-encoder re-scores the candidates against it and drops everything below a
  calibrated threshold (0.547), which is what switches to knowledge mode. HyDE was
  measured and is off.
- **Verification** — numbers are checked deterministically; prose is checked by an LLM
  judge sentence by sentence against the excerpts and tool results, and unsupported
  sentences are removed or rewritten down to what the sources say.
- **Report** — the answer carries a lineage entry for every number (indicator, country,
  year, snapshot id) and a status: verified, with caveats, or from model knowledge.

## Results (thesis evaluation, gpt-5-mini)

| What was measured | Result |
|---|---|
| Calculation questions (40), server does the calculation | 116 of 120 answers correct (97%) |
| Same questions, model alone / model with the data doing its own arithmetic | 26 of 120 (22%) / 58 of 120 (48%) |
| Lookup questions (20) | 60 of 60 answers correct |
| Median latency on calculation questions | 8.0 s |
| Retrieval (60 interpretive questions, search filtered by country) | relevant passage in the top 3 for 57 of 60 (Hit@3); Recall@3 0.69, the same as dense search alone |
| Faithfulness of RAG answers (15 questions; judge, per claim) | 0.87 |
| Context precision (14 questions; judge) | 0.98 |
| Answer relevancy (85 questions; judge, per sentence) | 0.99 |

All questions were unseen and asked three times each, except that the retrieval ranking was
measured once per question.

The evaluation is organised by hypothesis (verification, tool use, retrieval
pipeline) and reports intervals and the cases that failed; see `esg-gpt/docs/thesis/`
and `esg-gpt/docs/hipoteses/`. The version under test was fixed before each run: commit
`8a1d1e7` for lookups and retrieval, `94ced32` for calculations.

## Stack

Python 3.12 · uv · FastAPI · LangGraph · LlamaIndex (ingestion) · Pydantic contracts
between every step · Azure AI Foundry (gpt-5-mini, text-embedding-3-small) · Qdrant ·
PostgreSQL · Redis · Docker Compose on a single VPS with nginx/TLS · sandboxed code
execution · LangSmith traces · Prometheus/Grafana · GitHub Actions (ruff, 2,100+ unit
tests, pip-audit, TruffleHog, Dependabot).

## Repository

```
esg-gpt/
  src/
    api/           FastAPI app, auth, rate limiting, streaming progress
    agents/        Contextualizer, agent loop, tools, verifier, report, prompts
    tools/         World Bank client, resolution, calculations, sandbox, retrieval
    ingestion/     LlamaIndex pipeline for the document corpus
    models/        the Pydantic contracts shared by every step
    i18n/          the fixed notes and labels, in 47 languages
  tests/           unit (mocked LLM) and integration (testcontainers)
  evals/           golden and held-out datasets, the evaluation runner and its arms
  scripts/         operations: seeding the catalogue and prompts, cleanup jobs, drift checks
    thesis/        one-off measurements and dataset builders behind the thesis results
  migrations/      database schema (Alembic)
  deploy/          production compose, nginx/TLS, backups, Grafana, sandbox image
  site/            the public site and chat widget
  data/            the document corpus manifest
  docs/
    decisions.md   ~440 architecture decision records, with the measurement behind each
    hipoteses/     the hypotheses and their metrics
    thesis/        results and analyses per hypothesis
```

## Using it

ESG-GPT is deployed at **[esg-gpt.me](https://esg-gpt.me)**. To try it, request access on
the site; once the request is approved, you sign in with a link sent by email and ask
questions in the chat.

## What I would do differently

Replace the ReAct agent with a planner. Today the Contextualizer is a parser without
planning: it fills in flat fields per request and the server runs a fixed sequence from
them. A parser that also plans would write the whole plan from those fields.

```mermaid
flowchart LR
    C[1 · Contextualizer<br/>fields for recurring tools · common out-of-scope cases<br/>→ deterministic resolution, fewer model calls] --> P[2 · Planner<br/>whole plan of tool calls + arguments<br/>checker: every tool gets what it needs]
    P --> T[3 · Tools<br/>deterministic data and calculations<br/>knowledge mode · with or without RAG<br/>exploration · guides to answerable questions]
    T --> A[4 · Answer<br/>writes from tool results<br/>joins the requests of a multi-request message]
    A --> J{5 · Judge<br/>answers the question?<br/>grounded in tool results?}
    J -->|yes| U[User]
    J -->|no · error message| P
```

Replace the orchestrator with plan-and-execute, for every turn, in the spirit of
[ReWOO](https://arxiv.org/abs/2305.18323) and [LLMCompiler](https://arxiv.org/abs/2312.04511).
Today a ReAct agent picks one tool at a time and reads each result before choosing the
next, while the server builds the calls it can determine. With a planner, after the
Contextualizer and the deterministic resolution, the model would write the whole plan
once: a graph of tool calls with their arguments, where later calls point at the outputs
of earlier ones. An executor runs it with no further model calls, in parallel where steps
are independent. The server checks that every request got the value it needs and asks
once for a revised plan if one is missing. A final call writes the answer from the tool
results alone, and the existing verifier and judge check it. An answer that still fails
after one correction is delivered with its warning; only a turn left with no sourced
value goes to a guidance step that says what the system does not cover and suggests
questions it can answer.

Two things would improve. The first is latency: model calls take most of a turn's time,
and a plan needs two in the usual case instead of one per tool. The second is messages
that ask for more than one thing (about 2% of real use). A single agent shares state
across those requests, and most production bugs found after the thesis came from that
(`esg-gpt/docs/thesis/trabalho_futuro.md`); in a plan, independent requests become
separate branches, each with its own regime and verification, joined deterministically.
The cost is turning the rules the server applies inside today's loop into checks on the
plan.
