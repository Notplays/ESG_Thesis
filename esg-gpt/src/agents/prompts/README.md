# Prompts

One file per agent, versioned semantically: `planning_v1.2.0.md`. The active
version per agent lives in the Postgres `prompt_versions` table (proposal
§5.6), not in code. Never edit a shipped prompt file in place — create a new
version and run `make evals`, including the eval diff in the commit message.

Populated starting Fase 2 (Contextualizador, Supervisor, Planeamento).
