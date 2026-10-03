**MSc Thesis Proposal in Risk Management**

# ESG-GPT

Does an agentic architecture combining verified tool-calling and retrieval outperform a single-LLM
baseline for ESG question answering — and which part does the work: fetching real data, computing
in a sandbox, or verifying each number against its source?

Student name: David Duarte · Student number: 20221899
Supervisor: Fátima Trindade Neves · Date: 03/10/2026

### 1. Tentative Title

Evaluating Agentic Architectures for ESG Question Answering: The Role of Tool-Calling,
Retrieval, Computation, and Verification

### 2. Background and Motivation

The World Bank's Sovereign ESG and World Development Indicators databases are rich but hard to
query without technical expertise. LLMs offer a natural interface yet fabricate values or rely on
stale parametric knowledge (Ji et al., 2023). Tool-augmented models and Retrieval-Augmented
Generation (Lewis et al., 2020) each address part of this, but are treated separately: combining
exact tool-calling, retrieval for qualitative context, and **explicit verification** in a single
architecture remains underexplored for ESG indicators.

### 3. Research Question and Objectives

**H1 — does the architecture pay off, and which part of it?** A three-condition ladder isolating
one variable at a time:
(1) LLM alone → (2) the same graph with the verifier **off** → (3) the full system. **H1a** = (1)→(2),
the effect of real data; **H1b** = model arithmetic versus sandboxed computation; **H1c** = (2)→(3),
the effect of verification itself.

**H2 — do server-side constraints improve agent tool use?** Two symmetric costs, with evidence
pointing both ways. **H2a** the cost of delegating: when the corpus holds material on the country
asked about, how often does the agent not look for it? Letting it decide saves the retrieval it
does not need and risks the one it does. **H2b** the cost of constraining: when the server caps a
loop or rejects an answer and hands it back, does the turn end better or worse? A cap can rescue a
runaway or truncate a turn that was converging; a rejection can improve an answer or consume the
iterations the correction itself needs. Failures are reported across four axes — capability, cost
guard, infrastructure, agent protocol — and by TYPE, because one percentage hides very different
problems: a right number under a wrong sentence, a right number for the wrong year, and a citation
the server cannot fill each need a different fix.

**H3 — retrieval pipeline.** Four-condition comparison: dense → + reranker → + hybrid (RRF) → + HyDE.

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
Docker Compose in every phase. 
evaluation on `gpt-5-mini` via Azure AI Foundry credits and observability are the remaining work,
followed by writing.
