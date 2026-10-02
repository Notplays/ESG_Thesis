**MSc Thesis Proposal in Risk Management**

# Agentic ESG-GPT: Verified Tool-Calling and Retrieval for World Bank ESG Indicators

**Does an agentic architecture combining verified tool-calling and retrieval outperform a
single-LLM baseline for ESG question answering?**

David Duarte (20221899) · Supervisor: Fátima Trindade Neves · *updated 02/10/2026*

### 1. Problem

The World Bank's ESG and World Development Indicators databases are rich but hard to query
without technical expertise. LLMs offer a natural interface yet fabricate values or rely on stale
parametric knowledge (Ji et al., 2023). Tool-calling and RAG (Lewis et al., 2020) each address
part of this, but are usually treated separately: combining structured tool-calling for exact data,
retrieval for qualitative context, and **explicit verification** in one architecture remains
underexplored for indicator datasets.

### 2. Research question and hypotheses

Does an agentic architecture with verified tool-calling over a structured ESG API and RAG-based
context produce more accurate and better-grounded answers than a single LLM relying on
parametric knowledge?

- **H1 — does the architecture pay off?** A three-condition ladder isolating one variable at a time:
  (1) LLM alone → (2) same graph, verifier **off** → (3) full system. **H1a** = (1)→(2), the effect of
  real data; **H1b** = model arithmetic vs sandboxed computation; **H1c** = (2)→(3), the effect of
  verification.
- **H2 — selective retrieval.** Corpus search as a *tool the agent invokes by its own decision*:
  is that decision reliable (H2a), and does it pay off against retrieval forced on every question (H2b)?
- **H3 — retrieval pipeline.** Four-condition ablation: dense → + reranker → + hybrid (RRF) → + HyDE.

### 3. System as implemented

FastAPI (API-key auth, rate limiting, trace id) → **Contextualizer** (rewrites follow-ups into
standalone questions; history reaches no other node) → **tool-calling loop** over 14 tools
(indicator/country resolution, World Bank fetches, denominators for normalisation, catalog
metadata, corpus search, sandboxed analysis) → **Verifier** → **Report** with per-number lineage.
Three explicit regimes: *lookup*, *RAG* (grounding below threshold → delivered **with** a warning,
never blocked), *Knowledge Mode* (no corpus coverage → mandatory flag).

**The central mechanism is verification by construction.** The model never writes a number: it
writes a placeholder and an *address* (tool call, country, year, field), and the server reads the
value from its own copy of the tool result. A fabricated value is therefore impossible by design.
What remains possible — a *false claim built on a true number* — is caught by structural checks
that compare counts and addresses, never prose semantics.

### 4. Data

84 indicators via the free World Bank API (no authentication), two-tier cache (Redis 24 h,
Postgres 7 d) with immutable snapshots for reproducibility. Qualitative corpus: 8 World Bank
Country Climate and Development Reports (1 795 chunks) in Qdrant. Answers in 47 locales.

### 5. Evaluation

Two disjoint sets: a **development set** (79 cases) used to build the system, and a **held-out set**
(80 cases, new country–indicator–year tuples) run **once, at the end, with nothing corrected from
it** — the difference between the two estimates how far the engineering generalises.
Metrics: exact match on values; fabricated values; groundedness; Recall@10/@3 and MRR per H3
condition; Knowledge Mode activation rate; latency p50/p95 and tokens.
Statistics: McNemar for paired binary comparisons, bootstrap CI95%, effect sizes with explicit
discussion of power.

### 6. Contribution

- **Empirical** — a measured comparison of verified tool-calling against a parametric-only LLM,
  decomposed by mechanism rather than reported as a single score.
- **Methodological** — a reusable pattern: the model addresses values, the server serves them;
  applicable to any statistical dataset.
- **Replicable** — open-source implementation (Python, LangGraph, FastAPI, Qdrant, Postgres,
  Docker Compose) with a sandboxed code-execution path for derived analysis.

### 7. Feasibility

Free data source, self-hosted stack on a single VPS, Docker Compose in all phases
(Kubernetes excluded with justification: single node, no HA or scaling requirement). Evaluation
on `gpt-5-mini` via Azure AI Foundry credits.

**References.** Lewis et al. (2020), *Retrieval-augmented generation for knowledge-intensive NLP
tasks*, NeurIPS 33. · Ji et al. (2023), *Survey of hallucination in natural language generation*,
ACM Computing Surveys 55(12).
