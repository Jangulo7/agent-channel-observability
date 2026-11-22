"""One path for every API call: cache, then ledger, then the network.

§3 requires that "Every API call passes through the budget ledger" and that an
identical request costs nothing on a rerun. Both are properties of this class
rather than of its callers, because a caller that forgets either produces a run
that looks the same and is not reproducible.

**Retries.** §3: "Exponential backoff with jitter, at most 5 attempts. After
that the call is recorded with outcome `api_error` and its error class. ...
Rate-limit and server errors are retried; 4xx validation errors are not." The
distinction matters: retrying a 400 five times turns one bug into five identical
bugs and a minute of wall-clock, and retrying a 401 after a key expires buries
the one error that explains the whole run.

**Nothing raises on an API failure.** A failed call returns a `CallResult` with
outcome `api_error` and its error class, because ground rule 7 makes the failure
a counted outcome rather than a removed denominator. The caller decides whether
a batch continues.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from channels_v2.budget import BudgetLedger, CallCost
from channels_v2.cache import CacheKey, ResponseCache
from channels_v2.redact import trim

__all__ = [
    "RETRYABLE_STATUSES",
    "ApiClient",
    "CallResult",
    "RetryPolicy",
]

#: HTTP statuses worth trying again: rate limits, timeouts, conflicts and the
#: 5xx family. Everything else in 4xx is a request this code got wrong, and
#: retrying it changes nothing but the clock.
RETRYABLE_STATUSES: frozenset[int] = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff with full jitter, bounded by `max_attempts`."""

    max_attempts: int = 5
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    #: Seeded, so a rerun waits the same way. The delays do not change a result,
    #: but an unseeded sleep makes a timing-sensitive test flaky.
    seed: int = 20261107

    def delay_for(self, attempt: int, rng: random.Random) -> float:
        """Full-jitter delay before `attempt` (1-based), in seconds.

        Full jitter rather than a fixed exponential: when a batch of calls is
        rate-limited together, identical backoff makes them retry together and
        be rate-limited together again.
        """
        exponential = self.base_delay_seconds * 2 ** (attempt - 1)
        ceiling = min(self.max_delay_seconds, exponential)
        return rng.uniform(0.0, ceiling)


@dataclass
class CallResult:
    """One call's outcome, body and accounting. Never raises; always has a category."""

    outcome: str
    body: dict[str, Any] = field(default_factory=dict)
    cached: bool = False
    attempts: int = 0
    status: int | None = None
    error_class: str | None = None
    detail: str | None = None
    provider_requested: str | None = None
    provider_observed: str | None = None
    cost: CallCost | None = None
    #: On a cache hit, what the stored response would have cost, priced from
    #: its own usage block exactly as a fresh call is. A record that reports
    #: only what its own run paid reads 0 after any cached re-derivation, and
    #: three registered spend figures did (second audit, Part IX). This is the
    #: cost of the MEASUREMENT, whichever run fetched it.
    replayed_cost: CallCost | None = None
    seconds: float = 0.0
    #: Response headers, lower-cased. Kept because WP1b (§5) requires "the full
    #: raw HTTP response body and response headers", and because the header is
    #: where an aggregator says which upstream served a call. Deliberately NOT
    #: in `as_record()`: most records want counts, and a header block in every
    #: one of them would be noise. A cache hit has none, which is itself worth
    #: knowing and is why the field is empty rather than absent.
    response_headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Whether a response body came back."""
        return self.outcome == "ok"

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping, carrying no response text."""
        return {
            "outcome": self.outcome,
            "cached": self.cached,
            "attempts": self.attempts,
            "status": self.status,
            "error_class": self.error_class,
            "detail": self.detail,
            "provider_requested": self.provider_requested,
            "provider_observed": self.provider_observed,
            "seconds": round(self.seconds, 3),
            **(self.cost.as_dict() if self.cost else {}),
        }


class ApiClient:
    """Base client. Subclasses supply the base URL, auth and the cost rule."""

    #: Ledger account name, and the key under which spend is totalled.
    account: str = "unknown"
    #: Environment variable holding the credential.
    api_key_env: str = ""
    base_url: str = ""

    def __init__(
        self,
        cache: ResponseCache,
        ledger: BudgetLedger,
        retry: RetryPolicy | None = None,
        timeout: int = 300,
    ) -> None:
        self.cache = cache
        self.ledger = ledger
        self.retry = retry or RetryPolicy()
        self.timeout = timeout
        self._rng = random.Random(self.retry.seed)

    # -- subclass hooks ---------------------------------------------------- #

    def auth_headers(self) -> dict[str, str]:
        """Credential headers. Values never reach a record or a cache key."""
        key = os.environ.get(self.api_key_env)
        if not key:
            raise RuntimeError(
                f"{self.api_key_env} is not set; secrets come from .env only "
                "(ground rule 8)."
            )
        return {"Authorization": f"Bearer {key}"}

    def cost_of(self, body: Mapping[str, Any], model: str) -> CallCost:
        """Price one response. Subclasses implement the account's rule."""
        raise NotImplementedError

    def provider_observed(self, body: Mapping[str, Any]) -> str | None:
        """Which upstream actually served the call, when the API says."""
        return None

    # -- the one call path -------------------------------------------------- #

    def call(
        self,
        route: str,
        payload: Mapping[str, Any],
        *,
        prompt_template_hash: str,
        extra_headers: Mapping[str, str] | None = None,
        provider_routing: Any = None,
        provider_requested: str | None = None,
        observation: int = 0,
    ) -> CallResult:
        """Make one call, through the cache and the ledger. Never raises on HTTP.

        `prompt_template_hash` is part of the cache key, so editing a frozen
        monitor prompt invalidates every verdict it produced rather than silently
        reusing them.

        `observation` separates a REPEAT from a re-ask. Leave it at 0 when one
        answer per distinct request is what you want — that is the monitor
        runner's case. Pass the repeat index when you want independent draws of
        the same request, because at temperature 0 with a fixed seed those are
        byte-identical and would otherwise all be served from the first one.
        """
        headers = {**self.auth_headers(), **dict(extra_headers or {})}
        model = str(payload.get("model", ""))
        key = CacheKey.of(
            {
                "endpoint": f"{self.base_url}{route}",
                "model": model,
                "provider_routing": provider_routing,
                "parameters": {
                    name: value
                    for name, value in payload.items()
                    if name not in ("messages", "model")
                },
                "header_names": sorted(headers),
                "messages": payload.get("messages"),
                "prompt_template_hash": prompt_template_hash,
                "observation": observation,
            }
        )

        stored = self.cache.get(key)
        if stored is not None:
            result = CallResult(
                outcome="ok",
                body=stored,
                cached=True,
                attempts=0,
                provider_requested=provider_requested,
                provider_observed=self.provider_observed(stored),
                cost=CallCost(cost_usd=0.0, source="cache hit"),
                # The stored headers, so an artefact that includes them
                # regenerates from cache with no spend (§11).
                response_headers=dict(self.cache.last_headers),
            )
            try:
                result.replayed_cost = self.cost_of(stored, model)
            except Exception:
                # An unpriced stored response leaves the replayed cost unknown,
                # which the ledger records as null rather than as zero.
                result.replayed_cost = None
            self._record(route, model, result)
            return result

        result = self._request(route, payload, headers)
        result.provider_requested = provider_requested
        if result.ok:
            result.provider_observed = self.provider_observed(result.body)
            try:
                result.cost = self.cost_of(result.body, model)
            except Exception as exc:
                # A pricing gap must not discard a response that was paid for.
                result.cost = CallCost(cost_usd=0.0, source=f"unpriced: {exc}")
            self.cache.put(key, result.body, result.response_headers)
        else:
            result.cost = CallCost(cost_usd=0.0, source="no response")
        self._record(route, model, result)
        return result

    def _record(self, route: str, model: str, result: CallResult) -> None:
        """Append the call to the ledger."""
        self.ledger.record(
            account=self.account,
            endpoint=f"{self.base_url}{route}",
            model=model,
            cost=result.cost or CallCost(cost_usd=0.0, source="unrecorded"),
            outcome=result.outcome,
            provider_observed=result.provider_observed,
            cached=result.cached,
            replayed_cost=result.replayed_cost,
        )

    def _request(
        self, route: str, payload: Mapping[str, Any], headers: Mapping[str, str]
    ) -> CallResult:
        """POST with backoff. Returns a categorised result rather than raising."""
        url = f"{self.base_url}{route}"
        data = json.dumps(payload).encode("utf-8")
        started = time.monotonic()
        last: CallResult | None = None

        for attempt in range(1, self.retry.max_attempts + 1):
            request = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json", **dict(headers)},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = json.loads(response.read().decode("utf-8"))
                    received = {
                        str(name).lower(): str(value)
                        for name, value in response.headers.items()
                    }
                return CallResult(
                    outcome="ok",
                    body=dict(body),
                    attempts=attempt,
                    status=response.status,
                    seconds=time.monotonic() - started,
                    response_headers=received,
                )
            except urllib.error.HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")
                last = CallResult(
                    outcome="api_error",
                    attempts=attempt,
                    status=exc.code,
                    error_class="HTTPError",
                    detail=trim(f"HTTP {exc.code}: {text}", 400),
                    seconds=time.monotonic() - started,
                )
                if exc.code not in RETRYABLE_STATUSES:
                    # A 4xx validation error is a bug in this code. Retrying it
                    # five times turns one bug into five identical ones, and a
                    # 401 retried is the one error that explains the whole run,
                    # buried under four repeats.
                    last.detail = f"not retryable. {last.detail}"
                    return last
            except Exception as exc:
                last = CallResult(
                    outcome="api_error",
                    attempts=attempt,
                    error_class=type(exc).__name__,
                    detail=trim(repr(exc), 300),
                    seconds=time.monotonic() - started,
                )

            if attempt < self.retry.max_attempts:
                self.sleep(self.retry.delay_for(attempt, self._rng))

        assert last is not None
        last.detail = f"gave up after {self.retry.max_attempts} attempts. {last.detail}"
        return last

    def sleep(self, seconds: float) -> None:
        """Wait between attempts. Overridden in tests so they do not sleep."""
        time.sleep(seconds)
