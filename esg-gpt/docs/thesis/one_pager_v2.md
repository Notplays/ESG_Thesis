**MSc Thesis Proposal in Risk Management**

# Agentic ESG-GPT: Verified Tool-Calling and Retrieval for World Bank ESG Indicators

**Does an agentic architecture combining verified tool-calling and retrieval outperform a
single-LLM baseline for ESG question answering — and which part does the work: fetching real
data, computing in a sandbox, or verifying each number against its source?**

David Duarte (20221899) · Supervisor: Fátima Trindade Neves · *updated 03/10/2026*

### 1. Problem

The World Bank's ESG and World Development Indicators databases are rich but hard to query
without technical expertise. LLMs offer a natural interface yet fabricate values or rely on stale
parametric knowledge (Ji et al., 2023). Tool-calling and RAG (Lewis et al., 2020) each address
part of this, but are treated separately: combining exact tool-calling, retrieval for qualitative
context, and **explicit verification** in one architecture remains underexplored for indicator
datasets.

### 2. Hypotheses

- **H1 — does verification pay off?** A three-condition ladder isolating one variable at a time:
  (1) LLM alone → (2) same graph, verifier **off** → (3) full system. **H1a** = (1)→(2), the effect
  of real data; **H1b** = model arithmetic vs sandboxed computation; **H1c** = (2)→(3), the effect
  of verification itself.
- **H2 — how does the agent use its tools, and in what way is an answer right or wrong?**
  The unit of reporting is the *kind* of outcome, not a single pass rate, because the kinds are
  not interchangeable: a right value under a false claim, a right value for the wrong year, a
  right answer reached by the wrong tool, and a right citation the server cannot fill are four
  different defects that one percentage hides. **H2a** tool selection: rate of correct choice per
  question family, with its variability — a near-deterministic rate means the decision belonged to
  the server, not the agent. **H2b** selective retrieval: corpus search chosen by the agent versus
  forced on every question. **H2c** repetition: tool calls per turn, fruitless repeats, and whether
  the server's caps help or merely truncate. **H2d** errors and recovery: failures across four axes
  (capability, cost guard, infrastructure, agent protocol), and how often a server-side refusal
  **improves** the answer rather than costing the turn its remaining budget.
- **H3 — retrieval pipeline.** Four-condition ablation: dense → + reranker → + hybrid (RRF) → + HyDE.

### 3. System as implemented

FastAPI (API-key auth, rate limiting, trace id) → **Contextualizer** (rewrites follow-ups into
standalone questions; history reaches no other node) → **tool-calling loop** over 14 tools
(resolution, World Bank fetches, denominators, catalog metadata, corpus search, sandboxed
analysis) → **Verifier** → **Report** with per-number lineage. Three regimes: *lookup*; *RAG*,
where grounding below threshold is delivered **with** a warning and never blocked; and
*Knowledge Mode*, where no corpus coverage carries a mandatory flag.

**The central mechanism is verification by construction.** The model never writes a number: it
writes a placeholder and an *address* (tool call, country, year, field), and the server reads the
value from its own copy of the result — so a fabricated value is impossible by design. What
remains possible, a *false claim built on a true number*, is caught by structural checks over
counts and addresses, never prose semantics.

### 4. Design decisions taken during implementation

**The Supervisor and Query-Planning agents were removed**: one tool-calling loop subsumes routing
and parameter extraction, and the deleted nodes were a fixed pipeline the agent had to fit.
**Kubernetes was excluded** — one node, no HA or scaling need — leaving Compose in every phase.
**PII guardrails were closed by measurement**: zero personal identifiers in 870 real questions, so
the dependency was removed rather than configured. And **retrieval became a tool the agent
invokes** instead of a stage every interpretive question passes through — which is what makes H2b
a comparison rather than an assumption.

### 5. Data and evaluation

84 indicators via the free World Bank API, two-tier cache with immutable snapshots; 8 Country
Climate and Development Reports (1 795 chunks) in Qdrant; 47 locales. Two disjoint sets: a **development set** (79 cases) used to build the system, and a
**held-out set** (83 cases, new tuples) run **once, with nothing corrected from it** — the gap
between them estimates how far the engineering generalises.
Metrics: exact match; fabricated values; groundedness; Recall@10/@3 and MRR per H3 condition;
Knowledge Mode activation; latency and tokens. Statistics: McNemar, bootstrap CI95%, and effect
sizes with explicit discussion of power.

### 6. Contribution

- **Empirical** — verified tool-calling against a parametric-only LLM, decomposed by mechanism
  rather than reported as one score.
- **Methodological** — a reusable pattern: the model addresses values, the server serves them.
- **Replicable** — open-source (Python, LangGraph, FastAPI, Qdrant, Postgres, Compose) with a
  sandboxed path for derived analysis.

**References.** Lewis et al. (2020), NeurIPS 33, 9459–9474. · Ji et al. (2023), *ACM Computing
Surveys* 55(12).
