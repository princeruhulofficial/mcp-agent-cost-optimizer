"""
MCP Agent Cost Optimizer
Pure computation MCP server for exact LLM / AI agent economics.
Type A — no external APIs, high-precision decimal math.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

mcp = FastMCP(
    "mcp-agent-cost-optimizer",
    description="Exact cost, ROI and optimization tools for AI agents and LLMs"
)

# Public pricing snapshot (USD per 1M tokens). Update quarterly.
# Source: public pricing pages as of mid-2026 (approximate, user can override)
MODEL_PRICING: dict[str, dict[str, Decimal]] = {
    "gpt-4o": {"input": Decimal("2.50"), "output": Decimal("10.00")},
    "gpt-4o-mini": {"input": Decimal("0.15"), "output": Decimal("0.60")},
    "claude-4-sonnet": {"input": Decimal("3.00"), "output": Decimal("15.00")},
    "claude-4-haiku": {"input": Decimal("0.25"), "output": Decimal("1.25")},
    "gemini-2.5-pro": {"input": Decimal("1.25"), "output": Decimal("5.00")},
    "gemini-2.5-flash": {"input": Decimal("0.075"), "output": Decimal("0.30")},
    "llama-4-70b": {"input": Decimal("0.40"), "output": Decimal("0.40")},  # example open
    "custom": {"input": Decimal("1.00"), "output": Decimal("3.00")},
}


def money(value: Decimal) -> str:
    """Format as USD string with 6 decimal places for precision."""
    return f"${value.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)}"


class TokenCostInput(BaseModel):
    model: str = Field(..., description="Model name e.g. gpt-4o, claude-4-sonnet")
    input_tokens: int = Field(..., ge=0)
    output_tokens: int = Field(..., ge=0)
    input_price_per_m: Optional[float] = Field(None, description="Override input $/1M")
    output_price_per_m: Optional[float] = Field(None, description="Override output $/1M")


@mcp.tool()
def calculate_token_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    input_price_per_m: Optional[float] = None,
    output_price_per_m: Optional[float] = None,
) -> dict[str, Any]:
    """
    Calculate exact cost for a given number of input and output tokens on a model.
    Uses high-precision decimal math. You can override prices.
    """
    if input_tokens < 0 or output_tokens < 0:
        return {"error": "Tokens cannot be negative", "status": "error"}

    key = model.lower().strip()
    if key not in MODEL_PRICING and input_price_per_m is None:
        supported = list(MODEL_PRICING.keys())
        return {
            "error": f"Unknown model '{model}'. Supported: {supported}. Or pass custom prices.",
            "status": "error",
            "supported_models": supported,
        }

    if input_price_per_m is not None:
        in_price = Decimal(str(input_price_per_m))
    else:
        in_price = MODEL_PRICING[key]["input"]

    if output_price_per_m is not None:
        out_price = Decimal(str(output_price_per_m))
    else:
        out_price = MODEL_PRICING[key]["output"]

    input_cost = (Decimal(input_tokens) / Decimal(1_000_000)) * in_price
    output_cost = (Decimal(output_tokens) / Decimal(1_000_000)) * out_price
    total = input_cost + output_cost

    return {
        "status": "success",
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "input_cost_usd": money(input_cost),
        "output_cost_usd": money(output_cost),
        "total_cost_usd": money(total),
        "formula": "cost = (tokens / 1_000_000) * price_per_million",
        "prices_used": {
            "input_per_1m": str(in_price),
            "output_per_1m": str(out_price),
        },
        "notes": ["Prices are public snapshot. Override for live accuracy."],
    }


@mcp.tool()
def estimate_agent_run_cost(
    model: str,
    steps: list[dict],
    retry_rate: float = 0.1,
    extra_tool_tokens: int = 200,
) -> dict[str, Any]:
    """
    Estimate full cost of one agent run given a list of steps.
    Each step: {name, avg_input_tokens, avg_output_tokens, tool_calls}.
    Applies average retry overhead.
    """
    if not 0 <= retry_rate <= 1:
        return {"error": "retry_rate must be between 0 and 1", "status": "error"}

    total_input = 0
    total_output = 0
    step_details = []

    for s in steps:
        name = s.get("name", "step")
        inp = int(s.get("avg_input_tokens", 0))
        out = int(s.get("avg_output_tokens", 0))
        tools = int(s.get("tool_calls", 0))
        # approximate extra tokens from tool results
        tool_extra = tools * extra_tool_tokens
        total_input += inp + tool_extra
        total_output += out
        step_details.append({"name": name, "input": inp + tool_extra, "output": out})

    # apply retry overhead (simple model: extra fraction of total)
    multiplier = Decimal("1") + Decimal(str(retry_rate))
    adj_input = int(Decimal(total_input) * multiplier)
    adj_output = int(Decimal(total_output) * multiplier)

    base = calculate_token_cost(model, adj_input, adj_output)
    if base.get("status") == "error":
        return base

    return {
        "status": "success",
        "model": model,
        "steps_count": len(steps),
        "retry_rate_applied": retry_rate,
        "adjusted_input_tokens": adj_input,
        "adjusted_output_tokens": adj_output,
        "step_breakdown": step_details,
        "estimated_cost_usd": base["total_cost_usd"],
        "raw_calculation": base,
        "notes": [
            "Retry overhead is a simple multiplier. Real agents vary.",
            "Tool results add approximate tokens.",
        ],
    }


@mcp.tool()
def compare_models(
    input_tokens: int,
    output_tokens: int,
    models: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Compare cost of the same token workload across multiple models.
    Returns ranked list cheapest first + savings vs most expensive.
    """
    if models is None:
        models = list(MODEL_PRICING.keys())

    results = []
    for m in models:
        r = calculate_token_cost(m, input_tokens, output_tokens)
        if r.get("status") == "success":
            # parse back to Decimal for sorting
            total_str = r["total_cost_usd"].replace("$", "")
            results.append({
                "model": m,
                "total_cost_usd": r["total_cost_usd"],
                "total_raw": Decimal(total_str),
            })

    if not results:
        return {"error": "No valid models", "status": "error"}

    results.sort(key=lambda x: x["total_raw"])
    cheapest = results[0]["total_raw"]
    most_expensive = results[-1]["total_raw"]

    ranked = []
    for r in results:
        savings = most_expensive - r["total_raw"] if most_expensive > 0 else Decimal(0)
        pct = (savings / most_expensive * 100) if most_expensive > 0 else Decimal(0)
        ranked.append({
            "model": r["model"],
            "total_cost_usd": r["total_cost_usd"],
            "savings_vs_most_expensive": money(savings),
            "savings_percent": f"{pct.quantize(Decimal('0.1'))}%",
        })

    return {
        "status": "success",
        "workload": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        "ranked_cheapest_first": ranked,
        "cheapest_model": ranked[0]["model"] if ranked else None,
        "notes": ["Override individual prices via calculate_token_cost if needed."],
    }


@mcp.tool()
def calculate_agent_roi(
    agent_cost_per_run_usd: float,
    human_hourly_rate_usd: float,
    human_hours_per_task: float,
    runs_per_month: int,
) -> dict[str, Any]:
    """
    Calculate ROI of using an agent instead of a human for a repeated task.
    Returns monthly savings, annual, payback period, ROI %.
    """
    if agent_cost_per_run_usd < 0 or human_hourly_rate_usd < 0 or human_hours_per_task < 0 or runs_per_month < 0:
        return {"error": "All values must be non-negative", "status": "error"}

    agent = Decimal(str(agent_cost_per_run_usd))
    hourly = Decimal(str(human_hourly_rate_usd))
    hours = Decimal(str(human_hours_per_task))
    runs = Decimal(runs_per_month)

    human_cost_per_task = hourly * hours
    savings_per_run = human_cost_per_task - agent
    monthly_savings = savings_per_run * runs
    annual_savings = monthly_savings * 12

    # simple payback if there is fixed setup cost assumption of $0 (pure variable)
    # ROI = (savings - cost) / cost * 100, here cost is agent spend
    agent_monthly_spend = agent * runs
    if agent_monthly_spend > 0:
        roi_pct = (monthly_savings / agent_monthly_spend) * 100
    else:
        roi_pct = Decimal("999999")  # infinite

    return {
        "status": "success",
        "agent_cost_per_run_usd": money(agent),
        "human_cost_per_task_usd": money(human_cost_per_task),
        "savings_per_run_usd": money(savings_per_run),
        "runs_per_month": runs_per_month,
        "monthly_agent_spend_usd": money(agent_monthly_spend),
        "monthly_savings_usd": money(monthly_savings),
        "annual_savings_usd": money(annual_savings),
        "roi_percent": f"{roi_pct.quantize(Decimal('0.1'))}%",
        "formula": "savings = (human_hourly * hours - agent_cost) * runs",
        "notes": [
            "Assumes agent replaces the human time fully.",
            "Does not include agent development / monitoring costs.",
        ],
    }


@mcp.tool()
def list_supported_models() -> dict[str, Any]:
    """Return the list of models with built-in pricing and how to override."""
    models = []
    for name, prices in MODEL_PRICING.items():
        models.append({
            "model": name,
            "input_per_1m_usd": str(prices["input"]),
            "output_per_1m_usd": str(prices["output"]),
        })
    return {
        "status": "success",
        "models": models,
        "note": "Pass input_price_per_m and output_price_per_m to any tool to override.",
    }


def main():
    mcp.run()


if __name__ == "__main__":
    main()
