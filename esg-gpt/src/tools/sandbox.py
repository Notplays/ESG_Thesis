"""Code execution sandbox. Fase 3 (IMPLEMENTATION_PLAN.md), proposta §5.13.

Interface única: run_in_sandbox(code, data, timeout). Implementação:
container efémero `docker run --rm --network none --memory 512m --cpus 1`,
timeout 30s, utilizador sem privilégios, filesystem read-only exceto /tmp.
Código gerado guardado no audit log com trace_id; falha → fallback textual
do Supervisor (nunca sandbox propriamente dito re-tentado silenciosamente).
"""


async def run_in_sandbox(code: str, data: dict, timeout: float = 30.0) -> dict:
    raise NotImplementedError("Fase 3: driver Docker do sandbox")
