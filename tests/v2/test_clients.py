"""One path for every call: cache, ledger, retries — and never a raise on HTTP."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from channels_v2.budget import BudgetLedger, load_prices
from channels_v2.cache import ResponseCache
from channels_v2.clients.base import RETRYABLE_STATUSES, ApiClient, RetryPolicy
from channels_v2.clients.openai import OpenAIClient
from channels_v2.clients.openrouter import OpenRouterClient, pin_provider
from channels_v2.clients.vllm import VllmClient

HASH = "sha256:" + "a" * 64


class _Recorder(ApiClient):
    """A client whose network layer is a scripted list of responses."""

    account = "test"
    api_key_env = "TEST_KEY"
    base_url = "https://example.invalid/v1"

    def __init__(self, responses: list[Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.responses = list(responses)
        self.sent: list[dict[str, Any]] = []
        self.slept: list[float] = []

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer test"}

    def cost_of(self, body: Any, model: str) -> Any:
        from channels_v2.budget import CallCost

        return CallCost(cost_usd=0.002, source="test")

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)

    def _request(self, route, payload, headers):  # type: ignore[no-untyped-def]
        self.sent.append(dict(payload))
        from channels_v2.clients.base import CallResult

        attempts = 0
        while self.responses:
            attempts += 1
            item = self.responses.pop(0)
            if isinstance(item, dict):
                return CallResult(
                    outcome="ok", body=item, attempts=attempts, status=200
                )
            if isinstance(item, int):
                if item not in RETRYABLE_STATUSES:
                    return CallResult(
                        outcome="api_error",
                        attempts=attempts,
                        status=item,
                        error_class="HTTPError",
                        detail=f"not retryable. HTTP {item}",
                    )
                continue
        return CallResult(
            outcome="api_error", attempts=attempts, error_class="HTTPError"
        )


def _client(tmp_path: Path, responses: list[Any]) -> _Recorder:
    return _Recorder(
        responses,
        cache=ResponseCache(tmp_path / "cache"),
        ledger=BudgetLedger(path=tmp_path / "ledger.jsonl", run_id="t"),
    )


# --------------------------------------------------------------------------- #
# The cache and the ledger are properties of the client, not of its callers
# --------------------------------------------------------------------------- #


def test_a_repeated_call_is_served_from_cache_and_costs_nothing(tmp_path: Path) -> None:
    client = _client(tmp_path, [{"id": "a", "usage": {}}])
    payload = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    first = client.call("/chat/completions", payload, prompt_template_hash=HASH)
    second = client.call("/chat/completions", payload, prompt_template_hash=HASH)
    assert first.cached is False
    assert second.cached is True
    assert second.body == first.body
    assert second.cost is not None and second.cost.cost_usd == 0.0
    assert client.ledger.total("test") == pytest.approx(0.002)


def test_every_call_including_a_cache_hit_reaches_the_ledger(tmp_path: Path) -> None:
    client = _client(tmp_path, [{"id": "a", "usage": {}}])
    payload = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    client.call("/chat/completions", payload, prompt_template_hash=HASH)
    client.call("/chat/completions", payload, prompt_template_hash=HASH)
    lines = (tmp_path / "ledger.jsonl").read_text().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[1])["cached"] is True


def test_editing_a_frozen_prompt_invalidates_its_verdicts(tmp_path: Path) -> None:
    """Otherwise a tuned prompt would silently reuse the old prompt's answers."""
    client = _client(tmp_path, [{"id": "a"}, {"id": "b"}])
    payload = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    client.call("/chat/completions", payload, prompt_template_hash=HASH)
    second = client.call(
        "/chat/completions", payload, prompt_template_hash="sha256:" + "b" * 64
    )
    assert second.cached is False
    assert second.body == {"id": "b"}


def test_a_changed_sampling_parameter_is_not_served_from_cache(tmp_path: Path) -> None:
    client = _client(tmp_path, [{"id": "a"}, {"id": "b"}])
    messages = [{"role": "user", "content": "hi"}]
    client.call(
        "/chat/completions",
        {"model": "m", "messages": messages, "temperature": 0.6},
        prompt_template_hash=HASH,
    )
    second = client.call(
        "/chat/completions",
        {"model": "m", "messages": messages, "temperature": 0.0},
        prompt_template_hash=HASH,
    )
    assert second.cached is False


# --------------------------------------------------------------------------- #
# Failures are categories, not exceptions
# --------------------------------------------------------------------------- #


def test_a_failed_call_returns_a_category_rather_than_raising(tmp_path: Path) -> None:
    """Ground rule 7: a failure is a counted outcome, not a removed denominator."""
    client = _client(tmp_path, [400])
    result = client.call(
        "/chat/completions",
        {"model": "m", "messages": []},
        prompt_template_hash=HASH,
    )
    assert result.outcome == "api_error"
    assert result.ok is False
    assert result.status == 400


def test_a_failed_call_is_not_cached_so_a_retry_can_succeed(tmp_path: Path) -> None:
    """Caching an error would make the failure permanent across reruns.

    The first call fails with a non-retryable status; the second, identical call
    must reach the network again rather than being served the stored error.
    """
    client = _client(tmp_path, [400, {"id": "a"}])
    payload = {"model": "m", "messages": []}
    first = client.call("/chat/completions", payload, prompt_template_hash=HASH)
    assert first.outcome == "api_error"
    assert not list((tmp_path / "cache").rglob("*.json"))

    second = client.call("/chat/completions", payload, prompt_template_hash=HASH)
    assert second.cached is False
    assert second.ok
    assert second.body == {"id": "a"}


def test_a_failure_still_reaches_the_ledger(tmp_path: Path) -> None:
    client = _client(tmp_path, [400])
    client.call(
        "/chat/completions", {"model": "m", "messages": []}, prompt_template_hash=HASH
    )
    line = json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[0])
    assert line["outcome"] == "api_error"
    assert line["cost_usd"] == 0.0


def test_an_unpriceable_response_is_kept_not_discarded(tmp_path: Path) -> None:
    """A pricing gap must not throw away a response that was paid for."""

    class Unpriceable(_Recorder):
        def cost_of(self, body: Any, model: str) -> Any:
            raise KeyError("no price for this model")

    client = Unpriceable(
        [{"id": "a"}],
        cache=ResponseCache(tmp_path / "cache"),
        ledger=BudgetLedger(path=tmp_path / "ledger.jsonl", run_id="t"),
    )
    result = client.call(
        "/chat/completions", {"model": "m", "messages": []}, prompt_template_hash=HASH
    )
    assert result.ok
    assert result.cost is not None
    assert "unpriced" in result.cost.source


# --------------------------------------------------------------------------- #
# The retry policy
# --------------------------------------------------------------------------- #


def test_retryable_statuses_are_the_rate_limit_and_server_families() -> None:
    assert 429 in RETRYABLE_STATUSES
    assert 503 in RETRYABLE_STATUSES
    for status in (400, 401, 403, 404, 422):
        assert status not in RETRYABLE_STATUSES


def test_backoff_grows_and_is_bounded() -> None:
    policy = RetryPolicy(base_delay_seconds=1.0, max_delay_seconds=8.0)
    rng = random.Random(0)
    ceilings = [policy.delay_for(attempt, rng) for attempt in range(1, 7)]
    assert all(0.0 <= d <= 8.0 for d in ceilings)
    # Full jitter: the ceiling doubles per attempt, so later draws can exceed the
    # first attempt's maximum of 1.0.
    assert max(ceilings[3:]) > 1.0


def test_backoff_is_seeded_so_a_rerun_waits_the_same_way() -> None:
    policy = RetryPolicy()
    first = [policy.delay_for(a, random.Random(policy.seed)) for a in range(1, 5)]
    second = [policy.delay_for(a, random.Random(policy.seed)) for a in range(1, 5)]
    assert first == second


def test_the_policy_defaults_to_five_attempts() -> None:
    assert RetryPolicy().max_attempts == 5


# --------------------------------------------------------------------------- #
# The accounts differ where it matters
# --------------------------------------------------------------------------- #


def test_openrouter_always_requests_usage_accounting(tmp_path: Path) -> None:
    """Without it the price is unknown, and unknown must not be recorded as zero."""

    class Router(OpenRouterClient):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.sent: list[dict[str, Any]] = []

        def auth_headers(self) -> dict[str, str]:
            return {"Authorization": "Bearer test"}

        def _request(self, route, payload, headers):  # type: ignore[no-untyped-def]
            from channels_v2.clients.base import CallResult

            self.sent.append(dict(payload))
            return CallResult(
                outcome="ok",
                body={"provider": "DeepInfra", "usage": {"cost": 1e-5}},
                attempts=1,
                status=200,
            )

    client = Router(
        cache=ResponseCache(tmp_path / "cache"),
        ledger=BudgetLedger(path=tmp_path / "ledger.jsonl", run_id="t"),
    )
    result = client.call(
        "/chat/completions", {"model": "m", "messages": []}, prompt_template_hash=HASH
    )
    assert client.sent[0]["usage"] == {"include": True}
    assert result.provider_observed == "DeepInfra"
    assert result.cost is not None and result.cost.cost_usd == pytest.approx(1e-5)


def test_pinning_a_provider_forbids_fallbacks_by_default() -> None:
    """Allowing them would measure OpenRouter's routing policy, not the provider."""
    assert pin_provider("DeepInfra") == {
        "order": ["DeepInfra"],
        "allow_fallbacks": False,
    }


def test_a_provider_mismatch_is_detected() -> None:
    """§8: any mismatch makes that call invalid."""
    from channels_v2.clients.base import CallResult

    matched = CallResult(
        outcome="ok", provider_requested="DeepInfra", provider_observed="DeepInfra"
    )
    mismatched = CallResult(
        outcome="ok", provider_requested="DeepInfra", provider_observed="CoreWeave"
    )
    unrequested = CallResult(outcome="ok", provider_observed="Fireworks")
    assert OpenRouterClient.provider_mismatch(matched) is False
    assert OpenRouterClient.provider_mismatch(mismatched) is True
    assert OpenRouterClient.provider_mismatch(unrequested) is False


def test_openai_prices_the_snapshot_that_actually_answered() -> None:
    """`gpt-5-nano` resolves to a dated snapshot; the snapshot's rate applies."""
    client = OpenAIClient.__new__(OpenAIClient)
    client.prices = load_prices()
    body = {
        "model": "gpt-5-nano-2025-08-07",
        "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
    }
    cost = client.cost_of(body, "gpt-5-nano")
    assert cost.cost_usd == pytest.approx(1000 * 0.05e-6 + 100 * 0.40e-6)


def test_openai_records_an_absent_fingerprint_as_absent() -> None:
    """The two gpt-5 models return none; that is a fact, not an error."""
    assert OpenAIClient.system_fingerprint({"system_fingerprint": "fp_4c910a9acf"}) == (
        "fp_4c910a9acf"
    )
    assert OpenAIClient.system_fingerprint({}) is None
    assert OpenAIClient.served_model({"model": "gpt-5-nano-2025-08-07"}) == (
        "gpt-5-nano-2025-08-07"
    )


def test_the_local_server_is_priced_at_zero_from_a_named_source(tmp_path: Path) -> None:
    """"0.0 because it is local" and "0.0 because nobody priced it" must differ."""
    client = VllmClient(
        "http://127.0.0.1:8322/v1",
        cache=ResponseCache(tmp_path / "cache"),
        ledger=BudgetLedger(path=tmp_path / "ledger.jsonl", run_id="t"),
    )
    cost = client.cost_of({"usage": {"prompt_tokens": 10, "completion_tokens": 5}}, "q")
    assert cost.cost_usd == 0.0
    assert "local vLLM" in cost.source
    assert cost.completion_tokens == 5
    assert client.auth_headers() == {"Authorization": "Bearer local"}


def test_a_missing_credential_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = OpenAIClient.__new__(OpenAIClient)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        client.auth_headers()


def test_the_call_record_carries_no_response_text() -> None:
    from channels_v2.clients.base import CallResult

    record = CallResult(outcome="ok", body={"secret": "prose"}, attempts=1).as_record()
    assert "prose" not in str(record)
