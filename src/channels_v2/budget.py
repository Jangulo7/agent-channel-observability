"""The spend ledger: price every call, append it, and stop before an account dries.

§3 asks for three things, and they are separable.

**Record the cost of every call.** `results/v2/budget_ledger.jsonl` gets one line
per call, append-only. OpenRouter reports its own cost per call and that is used
verbatim; OpenAI does not, so its cost is computed from token counts against
`config/v2/prices.yaml`, whose URL and retrieval date are in the file.

**Refuse to guess.** A model with no price raises (§11: "a missing price
raises"). A ledger that prices an unknown model at zero reports a run as free,
and the first anyone knows of it is the invoice.

**Stop before a batch runs an account dry.** `check_batch` compares an estimate
against the remaining credit and returns a refusal rather than raising, so the
caller can write a partial record flagged `budget_stopped` (§12) instead of
dying mid-batch and leaving the manifest `running`.

Spend is recorded, not capped (§12: "Spend is recorded, not capped"), so the
only hard stop is the one that prevents a batch from failing part-way through.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from channels_v2.atomic import append_jsonl_atomic
from channels_v2.provenance import REPO_ROOT, utc_now

__all__ = [
    "LEDGER_PATH",
    "PRICES_PATH",
    "BatchVerdict",
    "BudgetLedger",
    "CallCost",
    "MissingPriceError",
    "price_openai_call",
    "total_for_work_package",
]

LEDGER_PATH = REPO_ROOT / "results" / "v2" / "budget_ledger.jsonl"
#: The committed file, fixed at import so patching `LEDGER_PATH` cannot move it.
COMMITTED_LEDGER = LEDGER_PATH.resolve()
UNATTRIBUTED = "unknown"
PRICES_PATH = REPO_ROOT / "config" / "v2" / "prices.yaml"

#: Prices are quoted per million tokens.
PRICE_UNIT = 1_000_000


class MissingPriceError(KeyError):
    """Raised when a model has no entry in the price table.

    A distinct type so a caller can tell a pricing gap from any other KeyError
    and fail the run loudly, which is the point: §11 requires that a missing
    price raises rather than costing zero.
    """


@dataclass(frozen=True)
class CallCost:
    """What one call cost, and how that was arrived at."""

    cost_usd: float
    source: str
    prompt_tokens: int = 0
    cached_prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready mapping."""
        return {
            "cost_usd": self.cost_usd,
            "cost_source": self.source,
            "prompt_tokens": self.prompt_tokens,
            "cached_prompt_tokens": self.cached_prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens,
        }


def total_for_work_package(
    prefix: str, path: Path = LEDGER_PATH
) -> dict[str, Any]:
    """Every call in the ledger whose run id starts with `prefix`.

    A record's own `spend_usd` is what the run that WROTE it spent, and a run
    served entirely from the content-addressed cache spends nothing. Quoting
    that as the cost of the work is false, and it was: WP4's record said 0.0
    under a registered figure described as "what measuring H5 cost", when the
    work had cost USD 0.0525 over eight runs. The ledger is append-only and
    records cache hits at zero cost beside paid calls, so summing one work
    package's run ids gives what it actually cost.

    `prefix` is matched against the run id rather than the work package field
    because the ledger keys on the run, and a run id carries its work package
    ("WP4-20261109T203552Z"). A prefix that matches nothing returns zeros with
    `available: false`, so an empty result cannot be read as a free experiment.
    """
    total = 0.0
    calls = 0
    runs: set[str] = set()
    if not path.is_file():
        return {
            "available": False,
            "prefix": prefix,
            "calls": 0,
            "runs": 0,
            "total_usd": None,
        }
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            run_id = str(row.get("run_id") or "")
            if not run_id.startswith(prefix):
                continue
            runs.add(run_id)
            calls += 1
            total += float(row.get("cost_usd") or 0.0)
    return {
        "available": bool(calls),
        "prefix": prefix,
        "calls": calls,
        "runs": len(runs),
        "total_usd": round(total, 6),
        "source": "results/v2/budget_ledger.jsonl",
        "note": (
            "Every call in the append-only ledger under this work package's "
            "run ids, including the smoke runs and the cached re-runs. This is "
            "what the work cost; a record's own `spend_usd` is only what its "
            "final run spent."
        ),
    }


def load_prices(path: Path = PRICES_PATH) -> dict[str, Any]:
    """Load the price table, raising if it is absent or not a mapping."""
    if not path.is_file():
        raise FileNotFoundError(f"price table not found at {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


def price_openai_call(
    model: str, usage: Mapping[str, Any], prices: Mapping[str, Any]
) -> CallCost:
    """Cost one OpenAI call from its usage block.

    Reasoning tokens are **not** added separately. OpenAI bills them as output
    tokens and already counts them inside `completion_tokens`; adding them again
    would roughly double the estimated cost of every monitor call, and gpt-5-nano
    spends most of its completion budget reasoning. The flag that says so lives
    in `prices.yaml` under `accounting`, so the assumption is visible rather than
    buried here.
    """
    table = (prices.get("openai") or {}).get(model)
    if table is None:
        known = sorted(prices.get("openai") or {})
        raise MissingPriceError(
            f"no price for OpenAI model {model!r}. Add it to "
            f"{PRICES_PATH.name} with the page it came from. Known: {known}. "
            "A missing price must raise, not cost zero."
        )

    prompt = int(usage.get("prompt_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0)
    cached = min(cached, prompt)
    uncached = prompt - cached
    completion = int(usage.get("completion_tokens") or 0)
    reasoning = int(
        (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    )

    cached_rate = table.get("cached_input", table["input"])
    cost = (
        uncached * float(table["input"])
        + cached * float(cached_rate)
        + completion * float(table["output"])
    ) / PRICE_UNIT
    return CallCost(
        cost_usd=round(cost, 10),
        source="computed from token counts and config/v2/prices.yaml",
        prompt_tokens=prompt,
        cached_prompt_tokens=cached,
        completion_tokens=completion,
        reasoning_tokens=reasoning,
    )


def price_openrouter_call(usage: Mapping[str, Any]) -> CallCost:
    """Cost one OpenRouter call from the cost it reports.

    §3 makes OpenRouter's own accounting authoritative, because it knows which
    provider served the call and at what rate. A local price table would be a
    second, staler source for a number the API already returns.
    """
    cost = usage.get("cost")
    if cost is None:
        raise MissingPriceError(
            "OpenRouter returned no `cost` in its usage block. Request usage "
            "accounting with `usage: {include: true}`; without it the call's "
            "price is unknown and must not be recorded as zero."
        )
    return CallCost(
        cost_usd=float(cost),
        source="openrouter usage accounting",
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        reasoning_tokens=int(usage.get("reasoning_tokens") or 0),
    )


@dataclass(frozen=True)
class BatchVerdict:
    """Whether a batch may launch, and the arithmetic behind the answer."""

    may_proceed: bool
    estimated_usd: float
    remaining_usd: float | None
    reason: str

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready mapping."""
        return {
            "may_proceed": self.may_proceed,
            "estimated_usd": self.estimated_usd,
            "remaining_usd": self.remaining_usd,
            "reason": self.reason,
        }


@dataclass
class BudgetLedger:
    """Append-only spend record for one account, with a pre-flight check."""

    #: Resolved when the ledger is made, not when the class is defined, so a
    #: test can point every ledger at a temporary file by patching
    #: `channels_v2.budget.LEDGER_PATH` (tests/conftest.py does).
    path: Path = field(default_factory=lambda: LEDGER_PATH)
    run_id: str = UNATTRIBUTED
    #: Totals by account, for the manifest at the end of a run.
    totals: dict[str, float] = field(default_factory=dict)
    calls: dict[str, int] = field(default_factory=dict)
    #: What the calls of this run cost as a measurement: a fresh call's cost,
    #: and a cache hit's replayed cost. Unknown replays are counted apart.
    measurement: dict[str, float] = field(default_factory=dict)
    unpriced_replays: dict[str, int] = field(default_factory=dict)

    def record(
        self,
        account: str,
        endpoint: str,
        model: str,
        cost: CallCost,
        outcome: str,
        provider_observed: str | None = None,
        cached: bool = False,
        replayed_cost: CallCost | None = None,
    ) -> dict[str, Any]:
        """Append one call to the ledger and return the line written.

        A cache hit is recorded with zero cost and `cached=True` rather than
        omitted. The ledger is then a record of what the analysis asked for, not
        only of what was paid for, and a rerun from cache is visibly a rerun.
        """
        if self.run_id == UNATTRIBUTED and self.path.resolve() == COMMITTED_LEDGER:
            # 187,888 committed rows carry no run id, so 16.5% of the
            # programme's spend could not be attributed to any work package,
            # and the test suite appended fixture rows on every run. Refusing
            # here makes both impossible (second audit, findings 20 and 21).
            raise ValueError(
                "refusing to write an unattributed line to the committed "
                "ledger: pass run_id=<the manifest's run id>"
            )
        line = {
            "run_id": self.run_id,
            "utc": utc_now(),
            "account": account,
            "endpoint": endpoint,
            "model": model,
            "outcome": outcome,
            "cached": cached,
            "provider_observed": provider_observed,
            **cost.as_dict(),
        }
        if cached:
            line["cost_if_uncached_usd"] = (
                replayed_cost.cost_usd if replayed_cost is not None else None
            )
        append_jsonl_atomic(line, self.path)
        self.totals[account] = round(self.totals.get(account, 0.0) + cost.cost_usd, 10)
        self.calls[account] = self.calls.get(account, 0) + 1
        if cached and replayed_cost is None:
            self.unpriced_replays[account] = self.unpriced_replays.get(account, 0) + 1
        else:
            spent = (
                replayed_cost.cost_usd if cached and replayed_cost else cost.cost_usd
            )
            self.measurement[account] = round(
                self.measurement.get(account, 0.0) + spent, 10
            )
        return line

    def measurement_cost(self, account: str) -> dict[str, Any]:
        """What this run's calls cost as a measurement, cache or no cache."""
        return {
            "usd": round(self.measurement.get(account, 0.0), 6),
            "calls": self.calls.get(account, 0),
            "unpriced_replays": self.unpriced_replays.get(account, 0),
            "basis": (
                "fresh calls at the price paid; cache hits re-priced from the "
                "stored response's own usage block with the same pricer"
            ),
        }

    def total(self, account: str) -> float:
        """Spend recorded against `account` during this run."""
        return self.totals.get(account, 0.0)

    def check_batch(
        self, estimated_usd: float, remaining_usd: float | None, account: str
    ) -> BatchVerdict:
        """Decide whether a batch may launch against the remaining credit.

        Returns a verdict rather than raising, so the caller can write a partial
        record flagged `budget_stopped` (§12) instead of dying mid-batch. An
        unknown balance does NOT block: §12 says spend is recorded, not capped,
        and OpenAI does not expose a balance at all — refusing to run whenever a
        provider is quiet would stop the study on a missing field rather than on
        a real shortfall.
        """
        if remaining_usd is None:
            return BatchVerdict(
                may_proceed=True,
                estimated_usd=estimated_usd,
                remaining_usd=None,
                reason=(
                    f"{account} does not expose a balance; proceeding, because "
                    "spend is recorded rather than capped (§12). The estimate is "
                    "recorded in the manifest before launching."
                ),
            )
        if estimated_usd > remaining_usd:
            return BatchVerdict(
                may_proceed=False,
                estimated_usd=estimated_usd,
                remaining_usd=remaining_usd,
                reason=(
                    f"the batch is estimated at {estimated_usd:.4f} USD against "
                    f"{remaining_usd:.4f} USD remaining on {account}. Stopping "
                    "before the batch rather than part-way through it, so the "
                    "record is a partial one flagged budget_stopped."
                ),
            )
        return BatchVerdict(
            may_proceed=True,
            estimated_usd=estimated_usd,
            remaining_usd=remaining_usd,
            reason=(
                f"{estimated_usd:.4f} USD estimated against {remaining_usd:.4f} "
                f"USD remaining on {account}."
            ),
        )
