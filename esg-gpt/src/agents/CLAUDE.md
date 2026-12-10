# src/agents/ — LangGraph agent layer conventions

## Structure
One module per agent: `contextualizer.py`, `supervisor.py`, `query_planning.py`,
`structured_retrieval.py`, `analysis.py`, `context_rag.py`, `verifier.py`,
`report.py`. Plus two terminal, off_topic-shaped nodes outside the original
proposal (ADR 41): `system.py` (small talk / "what can you help me with")
and `explain_previous.py` (provenance of an answer already given — never
generates new substance, only rephrases facts read from state). Graph
assembled in `graph.py` (recursion_limit set; Postgres checkpointer).
Shared state in `src/models/state.py` (ESGQueryState).

## Three regimes (proposal §5.2 — read before touching verifier/report)
The regime table is in the root CLAUDE.md. What it does not say:

The threshold is 0.547 (ADR 347; 0.775 on v2 without the country filter, ADR 342; 0.55 when the reranker read only the excerpt), not the 0.4 the proposal planned (§6.9 declares all
thresholds provisional and changes as ADRs; calibrated against the gold set
with the reranker scoring context + excerpt, the same text stage 1 embeds:
with the production country filter on the 12-document v4: worst question WITH an answer 0.694–0.783 depending on translation (K-02), best WITHOUT 0.418 (K-06), five unanswerable questions — ADRs 347, 356).
Since ADR 351 the reranker scores the user's question (the Contextualizer's
literal English translation), never the agent's query; the agent's query is
only a second stage-1 attempt inside the same call when nothing clears it.
And it does not deliver "top-1 + flag": handing over weak excerpts with a
warning not to trust them was the alternative design and is worse, so
search_esg_documents drops them and zero excerpts is what states the case
(ADR 158). Stage 1 searches in ENGLISH, like the scoring — a non-English query
through the hybrid sparse branch never surfaced the answering chunk (ADR 257).

## Contextualizer (proposal §5.18)
Runs before Supervisor when thread has history. Input: token-capped window
(~2000) — history reaches ONLY this node (unit test enforces). Output:
RewrittenQuestion{standalone_question, used_history, confidence,
interpretation_note}. used_history=True → interpretation shown in the answer.
confidence < 0.75 → confirmation via the resumable-clarification interrupt.

## Agent module contract (every agent follows this)
```python
async def run(state: ESGQueryState) -> ESGQueryState:
    """Pure-ish node: reads state, returns updated state. No side effects
    except through injected tools. Never mutate state in place."""
```
- Input/output of every agent step is a Pydantic model defined in `src/models/`.
- Tools are injected (constructor or dependency), never imported globally —
  this is what makes unit testing with mocked LLM possible.
- Every agent records into state: `prompt_versions[agent_name]`,
  `token_usage[agent_name]`, and its confidence signal.

## Confidence signals & fallbacks (thesis §6.8–6.9 — keep in sync)
| Agent | Signal | Threshold* | Below-threshold action |
|---|---|---|---|
| query_planning | resolution score (hybrid cascade §5.16) | 0.85 auto / 0.10 margin | interrupt() → ClarificationRequest |
| structured_retrieval | coverage_ratio | 1.0 / 0.5 / 0.0 bands | partial_data flag / warn via clarification / immediate "no data" |
| structured_retrieval | cache freshness | 30 days | flag stale_data |
| analysis | sandbox success | — | supervisor falls back to textual |
| context_rag (stage 1) | top-1 retrieval score pre-rerank | low | flag estimated_recall_risk |
| context_rag (stage 2) | reranker top-1 | **0.547** (ADR 347) | excerpts DROPPED → empty retrieval → Knowledge Mode (ADR 158) |
| verifier (numeric) | exact match | 100% | auto-correct from source |
| verifier (grounding) | citation score | 0.75 | deliver + low-confidence warning + analysis_queue |

*All thresholds are PROVISIONAL — calibrate in Phase 2, record changes as ADRs.

## As condições de avaliação que vivem no grafo
Uma condição é uma combinação de interruptores, nunca um fork de código
(`VERIFY_NUMBERS_ENABLED`, `FORCE_RETRIEVAL`, `PRERESOLVE_ENABLED`,
`SANDBOX_ENABLED`, os três da H3). O que cada uma faz e porquê:
`docs/condicoes_avaliacao.md` — ler antes de mexer em qualquer um.

## Resumable clarification (proposal §6.10)
- Planning node calls `interrupt()`; Postgres checkpointer persists state
  under thread_id (session TTL 30 min; expired threads cleaned by job).
- The user's reply is validated against the ORIGINALLY OFFERED options —
  anything outside that set is a NEW question, not a resume.
- Clarification types: indicator_ambiguous | country_ambiguous | topic_broad |
  low_coverage | incompatible (only if the Phase-2 Type-A scan enables it).
- Every clarification event (offered/chosen/expired) → audit log with the
  original trace_id.

## Prompts
- Live in `src/agents/prompts/`, one file per agent, versioned
  (`planning_v1.2.0.md`). Active version set in DB config table.
- NEVER edit a prompt file in place after it has shipped — create a new version.
- Changing a prompt requires running `make evals` and including the eval
  diff in the commit message.

## Failure taxonomy (use these exact enum values in audit logs)
`api_timeout | unresolvable_indicator | low_confidence_routing |
reranker_below_threshold | llm_timeout | llm_api_error | schema_refused |
sandbox_error | injection_suspected | cost_budget_exceeded |
capability_gap`

`llm_api_error` e `schema_refused` separam-se do `llm_timeout` por uma razão de
MEDIÇÃO (ADR 269). O avaliador exclui do denominador o que não é uma resposta
do sistema — um timeout, um 429 esgotado (ADR 182) — e enquanto os três
partilhavam o mesmo motivo, um 400 causado pelo NOSSO código era reportado como
`provider_rate_limit` e saía da medição em silêncio. Foi o que aconteceu: um id
de tool_call com 71 caracteres contra o tecto de 64 da API degradou quatro
casos. `llm_api_error` é um pedido que o provider RECUSOU, quase sempre defeito
nosso; `schema_refused` é o modelo a responder fora do contrato depois dos
re-asks. Os dois contam como falha. Para quem LÊ a resposta os três dão a mesma
frase — ver `_MESMA_FRASE_QUE` no `report`.

`capability_gap` (ADR 46a) is deliberately NOT `sandbox_error`: it means
the analysis needed data the system never fetched, established before any
code ran. A sandbox failure is never promoted to it — from inside, a
KeyError cannot tell an absent quantity from a mistyped key.

## Runaway guards (proposal §5.5)
- LangGraph `recursion_limit` set on the graph — hard iteration cap.
- Per-question token budget: exceeding it aborts to "não sei" with
  `cost_budget_exceeded`. Daily aggregate cap alerts in Grafana.

## Testing
- Unit: mock the LLM via `tests/fixtures/llm_mock.py`; test routing decisions,
  fallback transitions, lineage construction as pure logic.
- Never test agents by string-matching LLM prose — assert on the Pydantic
  fields and state transitions.
