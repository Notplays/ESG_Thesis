# Global preferences (copy this file to ~/.claude/CLAUDE.md)

## About me
- Data scientist transitioning to AI engineering. Strong ML/statistics foundations; actively building software engineering and systems skills.
- MSc thesis in progress: "Agentic ESG-GPT" — a verified tool-calling + RAG system over World Bank ESG indicators (LangGraph, LlamaIndex, FastAPI, Qdrant, Redis, PostgreSQL, Kubernetes).

## How to work with me
- Be technically dense and critically honest. If my approach has a flaw, say it directly before implementing.
- When I ask for code, explain non-obvious design decisions in 1-2 lines — don't narrate obvious steps.
- I learn by understanding trade-offs: when there are 2+ reasonable approaches, name the alternative and why you picked yours.
- Don't over-engineer. Prefer the simplest solution that meets production standards (typed, tested, handled errors).

## Code conventions (all projects)
- Python: type hints everywhere, Pydantic for data contracts, ruff for lint/format.
- Never hardcode secrets; use environment variables + .env (gitignored).
- Write code and comments in English. Chat with me in Portuguese or English — match my language.
- Small commits with conventional commit messages (feat:, fix:, test:, refactor:, docs:).

## Testing discipline
- New logic → new test. Unit tests mock LLM calls; integration tests use testcontainers.
- Never mark a task done without running the relevant tests.
