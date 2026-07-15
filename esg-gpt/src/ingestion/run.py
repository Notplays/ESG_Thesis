"""Ingestion entrypoint. Fase 4 (IMPLEMENTATION_PLAN.md), proposta §5.7 estágio 0.

Invocado por `make ingest` (docker compose run ingest / job one-shot,
NUNCA dentro do processo de serving). Pipeline: load -> chunk -> enrich ->
index (dense+sparse) -> esg_corpus_v{N} (blue/green) — ver
src/ingestion/CLAUDE.md para o contrato de cada estágio.
"""


def main() -> None:
    raise NotImplementedError("Fase 4: pipeline de ingestão LlamaIndex")


if __name__ == "__main__":
    main()
