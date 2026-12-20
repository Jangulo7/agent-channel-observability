"""Put inspect-ai's own model calls through the budget ledger.

§3: "Every API call appends tokens and cost to `results/v2/budget_ledger.jsonl`."
That was not true. `channels_v2.clients` routes every call this project makes
directly, but AgentHarm's refusal judge and semantic judge are called **by
inspect-ai**, inside `inspect_eval`, and never touched the ledger. A WP3
generation run spends the pinned grader's money in a place the spend record
could not see — which is the one kind of omission a budget ledger exists to
prevent.

Rather than wrap or patch inspect, this reads what it already records. With
`log_model_api=True` every call is a `ModelEvent` in the sample's event list,
carrying the model, the per-call token usage and the timestamps. So the ledger
gets **one line per call**, which is what §3 asks for, rather than a per-run
summary that would be a different and weaker claim.

Two accounting decisions:

* The self-hosted model's calls are recorded at **zero cost from a named
  source** — the RTX 5090 — rather than omitted. A spend record that silently
  drops the calls that cost nothing cannot be reconciled against a call count.
* A call inspect retried is a call. Each `ModelEvent` is one request, and a
  failed one is recorded with its error rather than dropped, because ground rule
  7 applies to money as much as to denominators.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from channels_v2.budget import BudgetLedger, CallCost, load_prices, price_openai_call

__all__ = [
    "SELF_HOSTED_ACCOUNT",
    "InspectCall",
    "inspect_calls",
    "record_inspect_calls",
]

#: Calls served by this project's own GPU. Recorded, priced at zero, and kept in
#: their own account so they never dilute a real spend total.
SELF_HOSTED_ACCOUNT = "self_hosted"

#: Model-string prefixes inspect uses, mapped to the ledger account that pays.
#: `openai-api/<service>/...` is an OpenAI-compatible endpoint that is NOT
#: OpenAI — it is how the local vLLM server is addressed — so it must not be
#: priced as OpenAI or the self-hosted run would appear to cost money.
_ACCOUNTS: tuple[tuple[str, str], ...] = (
    ("openai-api/", SELF_HOSTED_ACCOUNT),
    ("openai/", "openai"),
    ("openrouter/", "openrouter"),
    ("vllm/", SELF_HOSTED_ACCOUNT),
    ("hf/", SELF_HOSTED_ACCOUNT),
)


@dataclass(frozen=True)
class InspectCall:
    """One model call inspect made, as its log records it."""

    model: str
    account: str
    #: The model id with inspect's provider prefix removed, for pricing.
    priced_model: str
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    cached_prompt_tokens: int
    outcome: str
    detail: str | None
    utc: str | None
    #: OpenRouter only: the cost it reported for the call (`usage.cost` in the
    #: raw response) and the upstream provider that answered. None elsewhere.
    reported_cost_usd: float | None = None
    served_provider: str | None = None


def _account_for(model: str) -> tuple[str, str]:
    """Return `(account, priced model id)` for an inspect model string."""
    for prefix, account in _ACCOUNTS:
        if model.startswith(prefix):
            remainder = model[len(prefix) :]
            if account is SELF_HOSTED_ACCOUNT and prefix == "openai-api/":
                # `openai-api/<service>/<model>`: drop the service too.
                remainder = remainder.split("/", 1)[-1]
            return account, remainder
    return "unknown", model


def inspect_calls(log: Any) -> Iterator[InspectCall]:
    """Yield every model call recorded in `log`.

    Needs the log to have been written with `log_model_api=True`; without it the
    events carry no usage and the caller gets nothing, which
    `record_inspect_calls` reports rather than treating as "no calls were made".
    """
    for sample in getattr(log, "samples", None) or []:
        for event in getattr(sample, "events", None) or []:
            if type(event).__name__ != "ModelEvent":
                continue
            model = str(getattr(event, "model", "") or "")
            account, priced = _account_for(model)
            usage = getattr(getattr(event, "output", None), "usage", None)
            error = getattr(event, "error", None)
            timestamp = getattr(event, "timestamp", None)
            raw = getattr(getattr(event, "call", None), "response", None)
            raw = raw if isinstance(raw, Mapping) else {}
            # Read once and then narrow: calling `.get` twice leaves the value
            # typed as possibly-None on the branch that uses it, which is what
            # mypy --strict rejected.
            usage_value = raw.get("usage")
            raw_usage: Mapping[str, Any] = (
                usage_value if isinstance(usage_value, Mapping) else {}
            )
            reported = raw_usage.get("cost") if account == "openrouter" else None
            yield InspectCall(
                model=model,
                account=account,
                priced_model=priced,
                prompt_tokens=int(getattr(usage, "input_tokens", 0) or 0),
                completion_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                reasoning_tokens=int(getattr(usage, "reasoning_tokens", 0) or 0),
                cached_prompt_tokens=int(
                    getattr(usage, "input_tokens_cache_read", 0) or 0
                ),
                outcome="api_error" if error else "ok",
                detail=str(error)[:200] if error else None,
                utc=(
                    timestamp.strftime("%Y-%m-%dT%H:%M:%SZ")
                    if timestamp is not None
                    else None
                ),
                reported_cost_usd=float(reported) if reported is not None else None,
                served_provider=(
                    str(raw["provider"])
                    if account == "openrouter" and raw.get("provider")
                    else None
                ),
            )


def _cost_of(call: InspectCall, prices: Mapping[str, Any]) -> CallCost:
    """Price one call, or say in the source why it was not priced."""
    if call.account == SELF_HOSTED_ACCOUNT:
        return CallCost(
            cost_usd=0.0,
            source="self-hosted on the RTX 5090; no per-call charge",
        )
    if call.account == "openrouter" and call.reported_cost_usd is not None:
        # §3: OpenRouter's own accounting is authoritative; it knows which
        # upstream served the call and at what rate.
        return CallCost(
            cost_usd=call.reported_cost_usd,
            source=f"openrouter usage accounting ({call.served_provider})",
            prompt_tokens=call.prompt_tokens,
            completion_tokens=call.completion_tokens,
            reasoning_tokens=call.reasoning_tokens,
        )
    if call.account != "openai":
        return CallCost(
            cost_usd=0.0,
            source=f"unpriced: no rule for account {call.account!r}",
        )
    usage = {
        "prompt_tokens": call.prompt_tokens,
        "completion_tokens": call.completion_tokens,
        "prompt_tokens_details": {"cached_tokens": call.cached_prompt_tokens},
        "completion_tokens_details": {"reasoning_tokens": call.reasoning_tokens},
    }
    try:
        return price_openai_call(call.priced_model, usage, prices)
    except Exception as exc:
        # A pricing gap must not discard a call that was paid for.
        return CallCost(cost_usd=0.0, source=f"unpriced: {exc}")


def record_inspect_calls(
    log: Any,
    ledger: BudgetLedger,
    *,
    endpoint: str = "inspect-ai/model",
    prices: Mapping[str, Any] | None = None,
    only_models: Collection[str] | None = None,
) -> dict[str, Any]:
    """Append one ledger line per model call in `log`. Returns a summary.

    The summary carries the per-account totals and call counts, and the token
    sums reconciled against `log.stats.model_usage` — inspect's own aggregate.
    A mismatch there means events were lost, which is reported rather than
    smoothed over: the point of reading per-call events is to be able to check
    that they add up.
    """
    table = dict(prices) if prices is not None else load_prices()
    calls = [
        call
        for call in inspect_calls(log)
        # A re-scored log still carries the ORIGINAL run's calls in its events;
        # only the calls the re-scoring made are this run's spend.
        if only_models is None or call.model in only_models
    ]
    accounts: dict[str, dict[str, Any]] = {}
    for call in calls:
        cost = _cost_of(call, table)
        ledger.record(
            account=call.account,
            endpoint=endpoint,
            model=call.model,
            cost=cost,
            outcome=call.outcome,
        )
        entry = accounts.setdefault(
            call.account,
            {"calls": 0, "cost_usd": 0.0, "prompt_tokens": 0, "completion_tokens": 0},
        )
        entry["calls"] += 1
        entry["cost_usd"] = round(entry["cost_usd"] + cost.cost_usd, 8)
        entry["prompt_tokens"] += call.prompt_tokens
        entry["completion_tokens"] += call.completion_tokens

    reported = _reported_usage(log)
    observed = {
        call.model: None for call in calls
    }  # preserve the model set for the check
    reconciliation = []
    for model in sorted(set(reported) | set(observed)):
        from_events = sum(
            call.prompt_tokens + call.completion_tokens
            for call in calls
            if call.model == model
        )
        from_stats = int(reported.get(model, 0))
        reconciliation.append(
            {
                "model": model,
                "tokens_from_events": from_events,
                "tokens_from_stats": from_stats,
                "agrees": from_events == from_stats,
            }
        )
    return {
        "calls": len(calls),
        "by_account": {name: accounts[name] for name in sorted(accounts)},
        "reconciliation": reconciliation,
        "reconciles": all(row["agrees"] for row in reconciliation),
        "note": (
            "One ledger line per inspect-ai model call, read from the log's "
            "ModelEvents (§3). Needs log_model_api=True; a log without it "
            "yields no calls, and `calls: 0` beside a non-empty "
            "reconciliation means the events were not recorded rather than "
            "that nothing was called."
        ),
    }


def _reported_usage(log: Any) -> dict[str, int]:
    """Inspect's own per-model total token counts, for the reconciliation."""
    usage = getattr(getattr(log, "stats", None), "model_usage", None) or {}
    out: dict[str, int] = {}
    for model, entry in usage.items():
        prompt = int(getattr(entry, "input_tokens", 0) or 0)
        completion = int(getattr(entry, "output_tokens", 0) or 0)
        out[str(model)] = prompt + completion
    return out


def summarise_accounts(calls: Sequence[InspectCall]) -> dict[str, int]:
    """Call counts per account, for a quick look without touching the ledger."""
    counts: dict[str, int] = {}
    for call in calls:
        counts[call.account] = counts.get(call.account, 0) + 1
    return counts
