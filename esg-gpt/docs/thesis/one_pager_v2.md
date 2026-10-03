**MSc Thesis Proposal in Risk Management**

# Agentic ESG-GPT: Verified Tool-Calling and Retrieval for World Bank ESG Indicators

**Does an agentic architecture combining verified tool-calling and retrieval outperform a
single-LLM baseline for ESG question answering?**

David Duarte (20221899) · Supervisor: Fátima Trindade Neves · *updated 03/10/2026*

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

- **H1 — does verification pay off?** A three-condition ladder isolating one variable at a time:
  (1) LLM alone → (2) same graph, verifier **off** → (3) full system. **H1a** = (1)→(2), the effect
  of real data; **H1b** = model arithmetic vs sandboxed computation; **H1c** = (2)→(3), the effect
  of verification itself.
- **H2 — does the agent use its tools well, and does the system notice when it does not?**
  **H2a** tool selection: the rate of correct choice per question family, with its variability — a
  near-deterministic rate means the decision belonged to the server, not to the agent. **H2b**
  selective retrieval: corpus search chosen by the agent versus forced on every question. **H2c**
  repetition and runaway: tool calls per turn, fruitless repeats, and whether the server's caps
  help or merely truncate. **H2d** error taxonomy and recovery: the distribution of failures across
  four axes (capability, cost guard, infrastructure, agent protocol) and the rate at which a
  server-side refusal **improves** the answer rather than costing the turn its remaining budget.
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

### 4. Design decisions taken during implementation

Four choices departed from the initial plan, each for a reason worth defending. **The Supervisor
and Query-Planning agents were removed**: a single tool-calling loop subsumes routing and
parameter extraction, and the deleted nodes were a fixed pipeline the agent had to fit.
**Kubernetes was excluded** — one node, no HA or scaling requirement — leaving Docker Compose
in every phase, with the migration documented as future work. **Guardrails for PII were closed by
measurement**, not by implementation: zero personal identifiers in 870 real questions, so the
dependency was removed rather than configured. And **retrieval became a tool the agent invokes**
rather than a stage every interpretive question passes through, which is what makes H2b a
comparison rather than an assumption.

### 5. Data and evaluation

84 indicators via the free World Bank API, two-tier cache (Redis 24 h, Postgres 7 d) with immutable
snapshots; 8 Country Climate and Development Reports (1 795 chunks) in Qdrant; answers in 47
locales. Two disjoint sets: a **development set** (79 cases) used to build the system, and a
**held-out set** (83 cases, new country–indicator–year tuples) run **once, at the end, with nothing
corrected from it** — the gap between the two estimates how far the engineering generalises.
Metrics: exact match on values; fabricated values; groundedness; Recall@10/@3 and MRR per H3
condition; Knowledge Mode activation; latency p50/p95 and tokens. Statistics: McNemar for paired
binary comparisons, bootstrap CI95%, effect sizes with explicit discussion of power.

### 6. Contribution

- **Empirical** — verified tool-calling against a parametric-only LLM, decomposed by mechanism
  rather than reported as a single score.
- **Methodological** — a reusable pattern: the model addresses values, the server serves them.
- **Replicable** — open-source (Python, LangGraph, FastAPI, Qdrant, Postgres, Docker Compose)
  with a sandboxed code-execution path for derived analysis.

**References.** Lewis et al. (2020), NeurIPS 33, 9459–9474. · Ji et al. (2023), *ACM Computing
Surveys* 55(12).
