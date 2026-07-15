"""Full evaluation run. Fase 7 (IMPLEMENTATION_PLAN.md), proposta §7.

baselines x ablation H3 (4 condições) x H4 -> McNemar + bootstrap IC95%.
Corre exclusivamente contra gpt-5-mini via Azure Foundry (CACHE_ENABLED=false,
rate limiting ON) — nunca reporta números do Groq.
"""


def main() -> None:
    raise NotImplementedError("Fase 7: avaliação completa das 4 hipóteses")


if __name__ == "__main__":
    main()
