"""Basic unit tests for the cost calculation logic."""

from decimal import Decimal
import sys
sys.path.insert(0, "src")

from server import calculate_token_cost, calculate_agent_roi, MODEL_PRICING


def test_calculate_token_cost_basic():
    result = calculate_token_cost("gpt-4o", 1_000_000, 0)
    assert result["status"] == "success"
    assert "2.50" in result["total_cost_usd"] or "2.5" in result["total_cost_usd"]


def test_calculate_token_cost_unknown_model():
    result = calculate_token_cost("unknown-model-xyz", 100, 100)
    assert result["status"] == "error"
    assert "supported_models" in result


def test_roi_positive():
    result = calculate_agent_roi(
        agent_cost_per_run_usd=0.05,
        human_hourly_rate_usd=50.0,
        human_hours_per_task=0.5,
        runs_per_month=100,
    )
    assert result["status"] == "success"
    # human cost 25, agent 0.05 → big savings
    assert "monthly_savings_usd" in result


def test_pricing_table_exists():
    assert "gpt-4o" in MODEL_PRICING
    assert MODEL_PRICING["gpt-4o"]["input"] > 0
