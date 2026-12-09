"""What a turn cost, in USD — one formula for the visitor budget and the alert.

The daily cost alert in Grafana (deploy/grafana/provisioning/alerting/esg-gpt.yml)
does this sum in SQL; the visitor budget (ADR 437) does it here. A test keeps
the two prices equal, so the budget and the alert never disagree about what a
question cost.

gpt-5-mini list prices, per million tokens.
"""

PRICE_INPUT_PER_M = 0.25
PRICE_CACHED_INPUT_PER_M = 0.025
PRICE_OUTPUT_PER_M = 2.0


def turn_cost_usd(token_usage: dict | None) -> float:
    """Cost of one turn from its `token_usage` totals (token_meter.summary())."""
    if not token_usage:
        return 0.0
    prompt = int(token_usage.get("prompt_tokens") or 0)
    cached = int(token_usage.get("cached_tokens") or 0)
    completion = int(token_usage.get("completion_tokens") or 0)
    return (
        (prompt - cached) * PRICE_INPUT_PER_M
        + cached * PRICE_CACHED_INPUT_PER_M
        + completion * PRICE_OUTPUT_PER_M
    ) / 1e6
