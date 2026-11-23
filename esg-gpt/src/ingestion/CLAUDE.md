# src/ingestion/ — LlamaIndex ingestion pipeline conventions

## Scope boundary (important)
This pipeline BUILDS the Qdrant index. It runs as a Kubernetes Job / `make ingest`,
completely decoupled from the serving path. Nothing in `src/agents/` may import
from here; the only shared artifact is the Qdrant collection + its schema.

## Pipeline stages (keep as separate, composable functions)
1. **Load** — PDF loaders for World Bank publications (`data/corpus/*.pdf`).
   Use LlamaIndex readers; tables get extracted separately from prose.
2. **Chunk** — ADR 52 (docs/decisions.md): small-to-big via
   `HierarchicalNodeParser` + `AutoMergingRetriever` (LlamaIndex), not a
   fixed-size flat split — the corpus mixes articles, books, and technical
   reports, each with a different natural structure, so a single-level
   chunk size does not adapt well across all of them. `SentenceWindowNodeParser`
   was considered and rejected as the primary mechanism for the same reason
   (see ADR 52 for the full comparison). Leaf sizing has three rules, all
   measured against a real World Bank report (ADR 125), and none of them
   loses content silently: `MAX_LEAF_TOKENS` is a regression guard (the
   deepest hierarchy level caps leaves below it, so a long paragraph is
   SPLIT, never rejected); `MIN_LEAF_TOKENS` triggers a MERGE with a
   neighbour in the same section, backwards or forwards, never across the
   section boundary and never past the maximum; `MIN_LEAF_WORDS` is the only
   rejection rule, because length cannot tell a short real sentence from
   table debris — prose can. A short sentence alone in its section is
   indexed short. Token counts use the splitter's own tokenizer: a chars/4
   heuristic overestimates PDF text by ~20% and discarded real content.
   Rejects go to `ingestion_report.json` with a reason, merges are counted
   separately so the loss count stays a loss count.

3. **Contextualize** — ADR 52: before embedding, each chunk gets a short
   LLM-generated situating context (contextual retrieval) prepended to its
   text — one call per chunk, `gpt-5-mini` via Azure AI Foundry.
   `descrever(header, section, chunk)` receives THREE things: the manifest
   header (title, countries, themes), the chunk's own SECTION reconstructed
   from its leaves in reading order, and the chunk. The SECTION replaced the
   whole document here (ADR 129) and this file described the superseded
   design until 2026-10-12: against the deployment's measured 50k
   tokens/minute quota, sending the document per chunk cost 47x the tokens
   and made large reports literally impossible to ingest — the Poland report
   is 126k tokens in a single prompt. The header is what carries the country
   a bare paragraph lacks; it is not the document that does.
   Chunks are still processed GROUPED BY DOCUMENT, back-to-back: the header
   is the stable prefix the prompt cache can reuse, and that cache clears
   after 5–10 min of inactivity and never survives past 1h, so interleaving
   documents defeats it. Pilot on 1 document and inspect
   `usage.prompt_tokens_details.cached_tokens` before running the full corpus.
4. **Enrich** — metadata per chunk: `{countries, themes, pillars,
   publication_date, title, source_url, source_file, position, parent_id,
   section_position}`. `countries` and `themes` are LISTS annotated per
   document, not per chunk (ADR 124) — a report covers several of each, and
   Qdrant matches a list field on any element, which gives "documents about
   Brazil" with no second table. `pillars` is derived from `themes`, never
   declared. `["multi"]` is the explicit escape for a cross-cutting
   publication, valid for both fields. Every manifest field is required: a
   missing one rejects the document into the report instead of vanishing. `parent_id` +
   `section_position` locate the leaf inside its section and are what makes
   neighbour expansion safe (ADR 122) — `qdrant.fetch_section_neighbours`
   filters on `source_file` AND `parent_id` internally, so crossing a document
   or section boundary is not something a caller can opt into. `page` is NOT
   produced yet: it depends on PDF extraction that has not been calibrated
   against the 8 CCDRs in `data/corpus/` (the corpus EXISTS — this file said
   "no real corpus" until 2026-10-12, which was wrong). `section_title` IS
   produced since 2026-11-23 (ADR 345), reversing the earlier "not coming": the
   answer now carries a server-written sources note, and it needs the section's
   NAME, which the situating sentence describes but does not give. It is read
   from the NUMBERED headings in the body text ("4.1. Curbing illegal
   deforestation…"), not from the PDF outline (usable in 4 of 12 documents) nor
   the table of contents (one format per document); measured 95–99% of leaves
   titled per document, with some noise (list items, truncated headings).
   Country/theme come from a controlled
   vocabulary in `src/ingestion/vocab.py` — never free-text metadata.
5. **Index** — upsert to Qdrant collection `esg_corpus_v{N}` with BOTH vectors
   per chunk: dense (semantic embedding) and sparse (BM25-style via fastembed) —
   the sparse vectors are what enable hybrid search with server-side RRF fusion
   at query time (proposal v4, H3 ablation condition C2). Version the
   collection name; the serving config points at the active version. This
   makes re-ingestion a blue/green switch, never an in-place mutation.

## Invariants
- Idempotent: re-running on the same corpus produces the same index
  (deterministic chunk IDs = hash of source + position).
- **Embedding model (v10.1 FINAL):** `text-embedding-3-small` (1536 dims)
  via Azure AI Foundry, from Phase 1 in ALL phases (same model dev→eval =
  no re-indexing). Multilingual by construction (H4 was dropped from the proposal; this is no longer a stated requirement).
- **Symmetric model — NO prefixes, NO task_type:** OpenAI-family embeddings
  are symmetric. A dedicated test confirms the ABSENCE of query/passage
  prefixes (the E5 prefix rule from earlier versions is obsolete — do not
  reintroduce it). Dimension check (1536) in the embeddings integration test.
- **Same embedding model for BOTH Qdrant collections** (qualitative corpus
  and indicator metadata) — mixing models makes vectors incomparable.
- Every run writes `ingestion_report.json`: docs processed, chunks created,
  rejects with reasons, dense AND sparse embedding models + versions used.
- Both embedding models (dense and sparse) are pinned in config and recorded
  in the report — a change to either requires a new collection version.

## Testing
- Unit-test chunking and metadata extraction on the fixture PDFs in
  `tests/fixtures/corpus_sample/` (2 small real World Bank PDFs).
- Integration: testcontainers Qdrant, ingest fixtures, assert chunk counts
  and metadata filters return expected chunks.
