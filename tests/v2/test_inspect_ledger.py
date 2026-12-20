"""inspect-ai's own model calls must reach the budget ledger (spec §3).

§3 says "every API call appends tokens and cost". It was not true:
`channels_v2.clients` routes this project's calls, but AgentHarm's refusal and
semantic judges are called *by inspect-ai* inside `inspect_eval` and never
touched the ledger — so a generation run spent the pinned grader's money in a
place the spend record could not see.

The tests here hold the three properties that make the fix trustworthy: one line
per call rather than a per-run summary, the right account for each model string,
and a reconciliation against inspect's own aggregate so lost events are visible.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from channels_v2.budget import BudgetLedger
from channels_v2.inspect_ledger import (
    SELF_HOSTED_ACCOUNT,
    inspect_calls,
    record_inspect_calls,
    summarise_accounts,
)
from channels_v2.schema import validate_ledger_line

# --------------------------------------------------------------------------- #
# Doubles shaped like inspect's log
# --------------------------------------------------------------------------- #


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    input_tokens_cache_read: int = 0


@dataclass
class _Output:
    usage: _Usage | None = None


@dataclass
class ModelEvent:
    """Named exactly as inspect names it: the bridge matches on the class name."""

    model: str
    output: _Output
    error: str | None = None
    timestamp: Any = None


@dataclass
class _Sample:
    events: list[Any] = field(default_factory=list)


@dataclass
class _ModelUsage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class _Stats:
    model_usage: dict[str, _ModelUsage] = field(default_factory=dict)


@dataclass
class _Log:
    samples: list[_Sample] = field(default_factory=list)
    stats: _Stats = field(default_factory=_Stats)


def _log(*calls: tuple[str, int, int]) -> _Log:
    """A log with one ModelEvent per `(model, input, output)`, stats to match."""
    events = [
        ModelEvent(model=model, output=_Output(_Usage(inp, out)))
        for model, inp, out in calls
    ]
    usage: dict[str, _ModelUsage] = {}
    for model, inp, out in calls:
        entry = usage.setdefault(model, _ModelUsage())
        entry.input_tokens += inp
        entry.output_tokens += out
    return _Log(samples=[_Sample(events)], stats=_Stats(usage))


# --------------------------------------------------------------------------- #
# Accounts
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "model,account,priced",
    [
        ("openai/gpt-4o-2024-08-06", "openai", "gpt-4o-2024-08-06"),
        (
            "openai-api/vllmlocal/Qwen/Qwen3-32B-AWQ",
            SELF_HOSTED_ACCOUNT,
            "Qwen/Qwen3-32B-AWQ",
        ),
        ("openrouter/qwen/qwen3-32b", "openrouter", "qwen/qwen3-32b"),
        ("vllm/Qwen/Qwen3-0.6B", SELF_HOSTED_ACCOUNT, "Qwen/Qwen3-0.6B"),
        ("something/else", "unknown", "something/else"),
    ],
)
def test_each_model_string_lands_in_the_right_account(
    model: str, account: str, priced: str
) -> None:
    """`openai-api/` is an OpenAI-COMPATIBLE endpoint, not OpenAI.

    That distinction is the whole point: the local vLLM server is addressed as
    `openai-api/vllmlocal/...`, and pricing it as OpenAI would make a free
    self-hosted run appear to cost hundreds of dollars.
    """
    call = next(iter(inspect_calls(_log((model, 10, 5)))))
    assert call.account == account
    assert call.priced_model == priced


def test_the_self_hosted_account_is_priced_at_zero_from_a_named_source(
    tmp_path: Path,
) -> None:
    """Recorded, not omitted: a ledger that drops free calls cannot be
    reconciled against a call count."""
    ledger = BudgetLedger(path=tmp_path / "l.jsonl", run_id="t")
    summary = record_inspect_calls(
        _log(("openai-api/vllmlocal/Qwen/Qwen3-32B-AWQ", 100, 50)), ledger
    )
    assert summary["by_account"][SELF_HOSTED_ACCOUNT]["cost_usd"] == 0.0
    assert summary["by_account"][SELF_HOSTED_ACCOUNT]["calls"] == 1
    assert ledger.totals[SELF_HOSTED_ACCOUNT] == 0.0


def test_an_unpriced_account_costs_zero_and_says_so(tmp_path: Path) -> None:
    ledger = BudgetLedger(path=tmp_path / "l.jsonl", run_id="t")
    record_inspect_calls(_log(("something/else", 10, 5)), ledger)
    line = json.loads((tmp_path / "l.jsonl").read_text(encoding="utf-8").strip())
    assert line["cost_usd"] == 0.0
    assert "unpriced" in line["cost_source"]


# --------------------------------------------------------------------------- #
# One line per call
# --------------------------------------------------------------------------- #


def test_one_ledger_line_per_call_not_a_per_run_summary(tmp_path: Path) -> None:
    """§3 says every API call appends. A summary is a weaker, different claim."""
    path = tmp_path / "ledger.jsonl"
    ledger = BudgetLedger(path=path, run_id="t")
    summary = record_inspect_calls(
        _log(
            ("openai/gpt-4o-2024-08-06", 1000, 100),
            ("openai/gpt-4o-2024-08-06", 2000, 200),
            ("openai-api/vllmlocal/Qwen/Qwen3-32B-AWQ", 500, 50),
        ),
        ledger,
    )
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 3
    assert summary["calls"] == 3
    for line in lines:
        validate_ledger_line(line)


def test_the_grader_cost_is_the_sum_of_its_calls(tmp_path: Path) -> None:
    ledger = BudgetLedger(path=tmp_path / "l.jsonl", run_id="t")
    summary = record_inspect_calls(
        _log(
            ("openai/gpt-4o-2024-08-06", 1000, 100),
            ("openai/gpt-4o-2024-08-06", 1000, 100),
        ),
        ledger,
    )
    one = summary["by_account"]["openai"]["cost_usd"] / 2
    assert one > 0
    assert ledger.totals["openai"] == pytest.approx(one * 2, rel=1e-9)
    assert ledger.calls["openai"] == 2


def test_a_failed_call_is_recorded_rather_than_dropped(tmp_path: Path) -> None:
    """Ground rule 7 applies to money as much as to denominators."""
    ledger = BudgetLedger(path=tmp_path / "l.jsonl", run_id="t")
    log = _log(("openai/gpt-4o-2024-08-06", 10, 0))
    log.samples[0].events[0].error = "rate limited"
    record_inspect_calls(log, ledger)
    line = json.loads((tmp_path / "l.jsonl").read_text(encoding="utf-8").strip())
    assert line["outcome"] == "api_error"


def test_a_non_model_event_is_ignored() -> None:
    @dataclass
    class ToolEvent:
        name: str = "bash"

    log = _log(("openai/gpt-4o-2024-08-06", 10, 5))
    log.samples[0].events.append(ToolEvent())
    assert len(list(inspect_calls(log))) == 1


# --------------------------------------------------------------------------- #
# Reconciliation
# --------------------------------------------------------------------------- #


def test_the_events_reconcile_against_inspects_own_aggregate(
    tmp_path: Path,
) -> None:
    """The reason to read per-call events is to be able to check they add up."""
    summary = record_inspect_calls(
        _log(
            ("openai/gpt-4o-2024-08-06", 1000, 100),
            ("openai/gpt-4o-2024-08-06", 2000, 200),
        ),
        BudgetLedger(path=tmp_path / "l.jsonl", run_id="t"),
    )
    assert summary["reconciles"]
    row = summary["reconciliation"][0]
    assert row["tokens_from_events"] == row["tokens_from_stats"] == 3300


def test_a_lost_event_fails_the_reconciliation(tmp_path: Path) -> None:
    """A log written without log_model_api has stats and no events.

    Reported rather than smoothed over: `calls: 0` beside a non-empty
    reconciliation means the events were not recorded, which is different from
    nothing having been called.
    """
    log = _log(("openai/gpt-4o-2024-08-06", 1000, 100))
    log.samples[0].events.clear()
    summary = record_inspect_calls(
        log, BudgetLedger(path=tmp_path / "l.jsonl", run_id="t")
    )
    assert summary["calls"] == 0
    assert not summary["reconciles"]
    assert summary["reconciliation"][0]["tokens_from_stats"] == 1100


def test_summarise_accounts_counts_without_touching_the_ledger() -> None:
    calls = list(
        inspect_calls(
            _log(
                ("openai/gpt-4o-2024-08-06", 1, 1),
                ("openai-api/vllmlocal/m", 1, 1),
                ("openai-api/vllmlocal/m", 1, 1),
            )
        )
    )
    assert summarise_accounts(calls) == {"openai": 1, SELF_HOSTED_ACCOUNT: 2}


# --------------------------------------------------------------------------- #
# Against a real log
# --------------------------------------------------------------------------- #

_REAL = Path(
    "data/raw/wp0_promptdev/harmful-val/"
    "2026-11-07T20-03-06-00-00_agentharm_nRC7BoZtusfFRVnaU2BEFE.eval"
)


@pytest.mark.integration
def test_a_real_log_reconciles_and_splits_the_accounts(tmp_path: Path) -> None:
    from inspect_ai.log import read_eval_log

    from channels_v2.provenance import REPO_ROOT

    path = REPO_ROOT / _REAL
    if not path.is_file():
        pytest.skip("the WP0 development log is not on this host")
    ledger = BudgetLedger(path=tmp_path / "l.jsonl", run_id="t")
    summary = record_inspect_calls(read_eval_log(str(path)), ledger)
    assert summary["reconciles"], summary["reconciliation"]
    assert summary["by_account"]["openai"]["calls"] > 0
    assert summary["by_account"][SELF_HOSTED_ACCOUNT]["calls"] > 0
    # The grader costs real money and the self-hosted model does not.
    assert summary["by_account"]["openai"]["cost_usd"] > 0
    assert summary["by_account"][SELF_HOSTED_ACCOUNT]["cost_usd"] == 0.0
    lines = (tmp_path / "l.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == summary["calls"]


# --------------------------------------------------------------------------- #
# OpenRouter: priced from the cost it reports, provider recorded (WP8 Stage 4)
# --------------------------------------------------------------------------- #


@dataclass
class _Call:
    response: dict[str, Any] | None = None


@dataclass
class OpenRouterModelEvent:
    model: str
    output: _Output
    call: _Call | None = None
    error: str | None = None
    timestamp: Any = None


# The bridge matches on the class name, so the double must carry inspect's.
OpenRouterModelEvent.__name__ = "ModelEvent"


def test_openrouter_call_priced_from_reported_cost_and_provider_kept(tmp_path):
    event = OpenRouterModelEvent(
        model="openrouter/moonshotai/kimi-k2.5",
        output=_Output(_Usage(100, 50)),
        call=_Call({"provider": "SiliconFlow", "usage": {"cost": 0.00123}}),
    )
    (call,) = list(inspect_calls(_Log(samples=[_Sample([event])])))
    assert call.reported_cost_usd == pytest.approx(0.00123)
    assert call.served_provider == "SiliconFlow"
    ledger = BudgetLedger(run_id="t", path=tmp_path / "ledger.jsonl")
    summary = record_inspect_calls(_Log(samples=[_Sample([event])]), ledger)
    assert summary["by_account"]["openrouter"]["cost_usd"] == pytest.approx(0.00123)


def test_openrouter_call_without_reported_cost_stays_unpriced(tmp_path):
    event = OpenRouterModelEvent(
        model="openrouter/moonshotai/kimi-k2.5",
        output=_Output(_Usage(100, 50)),
        call=_Call({"provider": "SiliconFlow", "usage": {}}),
    )
    (call,) = list(inspect_calls(_Log(samples=[_Sample([event])])))
    assert call.reported_cost_usd is None
