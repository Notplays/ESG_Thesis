**MSc Thesis Proposal in Risk Management**

# ESG-GPT: An Agentic Retrieval and Tool-Calling System for World Bank ESG Indicators

Does an agentic architecture combining verified tool-calling and retrieval outperform a single-LLM
baseline for ESG question answering — and which part does the work: fetching real data, computing
in a sandbox, or verifying each number against its source?

Student name: David Duarte · Student number: 20221899
Supervisor: Fátima Trindade Neves · Date: 03/10/2026

### 1. Tentative Title

Agentic ESG-GPT: Improving ESG Data Interpretation through Verified Tool-Calling and
Retrieval-Augmented Context

### 2. Background and Motivation

The World Bank's Sovereign ESG and World Development Indicators databases are rich but hard to
query without technical expertise. LLMs offer a natural interface yet fabricate values or rely on
stale parametric knowledge (Ji et al., 2023). Tool-augmented models and Retrieval-Augmented
Generation (Lewis et al., 2020) each address part of this, but are treated separately: combining
exact tool-calling, retrieval for qualitative context, and **explicit verification** in a single
architecture remains underexplored for structured indicator datasets.

### 3. Research Question and Objectives

**H1 — does the architecture pay off, and which part of it?** A three-condition ladder isolating
one variable at a time:
(1) LLM alone → (2) the same graph with the verifier **off** → (3) the full system. **H1a** = (1)→(2),
the effect of real data; **H1b** = model arithmetic versus sandboxed computation; **H1c** = (2)→(3),
the effect of verification itself.

**H2 — how does the agent use its tools, and in what way is an answer right or wrong?** One
percentage hides very different problems, so results are reported by TYPE of failure. A right
number under a wrong sentence, a right number for the wrong year, a right answer reached with the
wrong tool, and a citation the server cannot fill are four separate defects, and each needs a
different fix. **H2a** tool selection, with its variability — a
near-deterministic rate means the decision belonged to the server, not the agent; **H2b** corpus
search chosen by the agent versus forced on every question; **H2c** repetition, and whether the
server's caps help or merely truncate; **H2d** failures across four axes (capability, cost guard,
infrastructure, agent protocol), and how often a server-side refusal **improves** the answer
rather than costing the turn its remaining budget.

**H3 — retrieval pipeline.** Four-condition ablation: dense → + reranker → + hybrid (RRF) → + HyDE.

### 4. Data

84 indicators through the free World Bank API (no authentication), two-tier cache with immutable
snapshots per answer. Qualitative corpus: 8 Country Climate and Development Reports (1 795 chunks)
in Qdrant. Answers in 47 locales.

### 5. Methodology

FastAPI (API-key auth, rate limiting, trace id) → **Contextualizer** (rewrites follow-ups into
standalone questions; history reaches no other node) → **tool-calling loop** over 14 tools
(resolution, World Bank fetches, denominators, catalog metadata, corpus search, sandboxed
analysis) → **Verifier** → **Report** with per-number lineage. Three regimes: *lookup*; *RAG*,
where grounding below threshold is delivered **with** a warning and never blocked; and *Knowledge
Mode*, where absent corpus coverage carries a mandatory flag.

The model never writes a number. It writes a placeholder and an address — tool call, country,
year, field — and the server fills it from its own copy of the result, so an invented value cannot
reach the reader. A true number under a false sentence still can, and that is what the structural
checks look for.

**Evaluation.** Two disjoint sets: a **development set** (79 cases) used to build the system, and a
**held-out set** (83 cases, new tuples) run **once, with nothing corrected from it** — the gap
between them estimates how far the engineering generalises. Metrics: exact match; fabricated
values; groundedness; Recall@10/@3 and MRR per H3 condition; Knowledge Mode activation; latency
and tokens. Statistics: McNemar, bootstrap CI95%, effect sizes with explicit discussion of power.

### 6. Expected Contribution

**Empirical** — verified tool-calling against a parametric-only LLM, decomposed by mechanism
rather than reported as one score. **Methodological** — a reusable pattern: the model addresses
values, the server serves them. **Replicable** — an open-source implementation (Python, LangGraph,
FastAPI, Qdrant, Postgres, Docker Compose) with a sandboxed code-execution path for derived
analysis.

### 7. Preliminary References

Lewis, P., et al. (2020). Retrieval-augmented generation for knowledge-intensive NLP tasks.
*Advances in Neural Information Processing Systems*, 33, 9459–9474. · Ji, Z., et al. (2023). Survey
of hallucination in natural language generation. *ACM Computing Surveys*, 55(12), Article 248.

### 8. Feasibility and Work Plan

The data source is free and needs no authentication; the stack is self-hosted on a single VPS with
Docker Compose in every phase. Phases 0–5 (data layer, agents, RAG, verification) are implemented;
evaluation on `gpt-5-mini` via Azure AI Foundry credits and observability are the remaining work,
followed by writing.
