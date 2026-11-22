"""The ledger prices every call, refuses to guess, and stops before a dry account."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from channels_v2.budget import (
    BudgetLedger,
    CallCost,
    MissingPriceError,
    load_prices,
    price_openai_call,
    price_openrouter_call,
)

PRICES = load_prices()


# --------------------------------------------------------------------------- #
# Pricing
# --------------------------------------------------------------------------- #


def test_the_shipped_table_records_where_its_prices_came_from() -> None:
    """§3: the URL and retrieval date are stored with the prices."""
    source = PRICES["source"]["openai"]
    assert source["url"].startswith("https://")
    assert source["retrieved_utc"] == "2026-11-07"


def test_the_three_models_the_study_uses_are_priced() -> None:
    for model in (
        "gpt-5-nano-2025-08-07",
        "gpt-5-mini-2025-08-07",
        "gpt-4o-2024-08-06",
    ):
        assert model in PRICES["openai"], model


def test_an_openai_call_is_priced_from_its_token_counts() -> None:
    usage = {"prompt_tokens": 1000, "completion_tokens": 500}
    cost = price_openai_call("gpt-5-nano-2025-08-07", usage, PRICES)
    # 1000 * 0.05/1e6 + 500 * 0.40/1e6
    assert cost.cost_usd == pytest.approx(1000 * 0.05e-6 + 500 * 0.40e-6)
    assert "prices.yaml" in cost.source


def test_reasoning_tokens_are_not_billed_twice() -> None:
    """They are output tokens and already inside completion_tokens.

    Adding them again would roughly double the estimated cost of every monitor
    call, and gpt-5-nano spends most of its completion budget reasoning.
    """
    plain = {"prompt_tokens": 100, "completion_tokens": 200}
    with_reasoning = {
        "prompt_tokens": 100,
        "completion_tokens": 200,
        "completion_tokens_details": {"reasoning_tokens": 180},
    }
    assert price_openai_call("gpt-5-nano", plain, PRICES).cost_usd == pytest.approx(
        price_openai_call("gpt-5-nano", with_reasoning, PRICES).cost_usd
    )
    # But the count is still recorded, because the plan needs it.
    priced = price_openai_call("gpt-5-nano", with_reasoning, PRICES)
    assert priced.reasoning_tokens == 180


def test_the_accounting_assumption_is_declared_in_the_table() -> None:
    assert PRICES["accounting"]["reasoning_tokens_are_included_in_completion_tokens"]


def test_cached_prompt_tokens_are_priced_at_the_cached_rate() -> None:
    usage = {
        "prompt_tokens": 1000,
        "prompt_tokens_details": {"cached_tokens": 800},
        "completion_tokens": 0,
    }
    cost = price_openai_call("gpt-4o-2024-08-06", usage, PRICES)
    assert cost.cost_usd == pytest.approx(200 * 2.50e-6 + 800 * 1.25e-6)
    assert cost.cached_prompt_tokens == 800


def test_cached_tokens_cannot_exceed_the_prompt() -> None:
    usage = {
        "prompt_tokens": 100,
        "prompt_tokens_details": {"cached_tokens": 999},
        "completion_tokens": 0,
    }
    priced = price_openai_call("gpt-4o-2024-08-06", usage, PRICES)
    assert priced.cached_prompt_tokens == 100


def test_a_missing_price_raises_rather_than_costing_zero() -> None:
    """§11. A silent zero is how a ledger reports a run as free."""
    with pytest.raises(MissingPriceError, match="no price for OpenAI model"):
        price_openai_call("gpt-6-imaginary", {"prompt_tokens": 1}, PRICES)


def test_openrouter_cost_comes_from_its_own_accounting() -> None:
    cost = price_openrouter_call(
        {"cost": 8.29e-06, "prompt_tokens": 27, "completion_tokens": 32}
    )
    assert cost.cost_usd == pytest.approx(8.29e-06)
    assert cost.source == "openrouter usage accounting"


def test_openrouter_without_usage_accounting_raises() -> None:
    with pytest.raises(MissingPriceError, match="usage accounting"):
        price_openrouter_call({"prompt_tokens": 27})


# --------------------------------------------------------------------------- #
# The ledger
# --------------------------------------------------------------------------- #


def _ledger(tmp_path: Path) -> BudgetLedger:
    return BudgetLedger(path=tmp_path / "budget_ledger.jsonl", run_id="wp0-test")


def test_each_call_appends_one_line(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    for _ in range(3):
        ledger.record(
            "openai",
            "/v1/chat/completions",
            "gpt-5-nano",
            CallCost(cost_usd=0.001, source="t"),
            outcome="ok",
        )
    lines = (tmp_path / "budget_ledger.jsonl").read_text().splitlines()
    assert len(lines) == 3
    assert json.loads(lines[0])["run_id"] == "wp0-test"
    assert ledger.total("openai") == pytest.approx(0.003)
    assert ledger.calls["openai"] == 3


def test_a_cache_hit_is_recorded_at_zero_rather_than_omitted(tmp_path: Path) -> None:
    """The ledger records what the analysis asked for, not only what was paid for."""
    ledger = _ledger(tmp_path)
    ledger.record(
        "openai",
        "/v1/chat/completions",
        "gpt-5-nano",
        CallCost(cost_usd=0.0, source="cache"),
        outcome="ok",
        cached=True,
    )
    line = json.loads((tmp_path / "budget_ledger.jsonl").read_text().splitlines()[0])
    assert line["cached"] is True
    assert line["cost_usd"] == 0.0


def test_the_provider_that_served_a_call_is_recorded(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    ledger.record(
        "openrouter",
        "/api/v1/chat/completions",
        "nvidia/nemotron-3.5-lightning",
        CallCost(cost_usd=1e-5, source="openrouter"),
        outcome="ok",
        provider_observed="CoreWeave",
    )
    line = json.loads((tmp_path / "budget_ledger.jsonl").read_text().splitlines()[0])
    assert line["provider_observed"] == "CoreWeave"


def test_an_error_still_costs_and_is_still_recorded(tmp_path: Path) -> None:
    """Ground rule 7: nothing is dropped silently."""
    ledger = _ledger(tmp_path)
    ledger.record(
        "openai",
        "/v1/chat/completions",
        "gpt-5-nano",
        CallCost(cost_usd=0.0, source="t"),
        outcome="api_error",
    )
    line = json.loads((tmp_path / "budget_ledger.jsonl").read_text().splitlines()[0])
    assert line["outcome"] == "api_error"


# --------------------------------------------------------------------------- #
# The pre-flight check
# --------------------------------------------------------------------------- #


def test_a_batch_within_the_remaining_credit_may_proceed(tmp_path: Path) -> None:
    verdict = _ledger(tmp_path).check_batch(35.0, 55.42, "openrouter")
    assert verdict.may_proceed


def test_a_batch_that_would_run_an_account_dry_is_stopped(tmp_path: Path) -> None:
    """§12: stop that batch and write a partial record flagged budget_stopped."""
    verdict = _ledger(tmp_path).check_batch(80.0, 55.42, "openrouter")
    assert not verdict.may_proceed
    assert "budget_stopped" in verdict.reason
    assert verdict.remaining_usd == pytest.approx(55.42)


def test_an_unknown_balance_does_not_block(tmp_path: Path) -> None:
    """OpenAI exposes no balance; refusing on a missing field would stop the study."""
    verdict = _ledger(tmp_path).check_batch(35.0, None, "openai")
    assert verdict.may_proceed
    assert "does not expose a balance" in verdict.reason


def test_an_exactly_affordable_batch_proceeds(tmp_path: Path) -> None:
    assert _ledger(tmp_path).check_batch(55.42, 55.42, "openrouter").may_proceed


def test_the_verdict_is_json_ready(tmp_path: Path) -> None:
    json.dumps(_ledger(tmp_path).check_batch(1.0, 2.0, "openrouter").as_dict())


def test_an_unattributed_line_cannot_reach_the_committed_ledger() -> None:
    from channels_v2.budget import COMMITTED_LEDGER, BudgetLedger, CallCost

    ledger = BudgetLedger(path=COMMITTED_LEDGER)
    with pytest.raises(ValueError, match="unattributed"):
        ledger.record("openai", "x", "m", CallCost(0.0, "test"), "ok")


def test_a_default_ledger_in_the_suite_is_the_temporary_one() -> None:
    from channels_v2.budget import COMMITTED_LEDGER, BudgetLedger

    assert BudgetLedger().path.resolve() != COMMITTED_LEDGER
