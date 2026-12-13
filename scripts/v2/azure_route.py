"""The OpenAI GPT-5 models through OpenRouter, pinned to Azure. DEVIATIONS B-35.

On 2026-12-13 OpenAI's own API answered `gpt-5-nano`, `gpt-5-mini` and `gpt-5`
(dated snapshots included) with "has been deprecated ... model_not_found". The
only route still serving them was OpenRouter's Azure endpoint. This client
sends the payload a direct-OpenAI caller builds (bare model name,
`reasoning_effort`, `max_completion_tokens`) to that endpoint:

* the model becomes `openai/<model>`;
* `reasoning_effort` becomes OpenRouter's `reasoning: {effort}`;
* the provider is pinned to Azure with fallbacks disabled, so a call that
  another upstream would have answered fails instead of being silently re-routed.

Every served provider is counted in `served_providers`, so the record can show
that no call was answered by anything but Azure.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Mapping
from typing import Any

from channels_v2.clients.base import CallResult
from channels_v2.clients.openrouter import OpenRouterClient, pin_provider

PROVIDER = "Azure"
ROUTE = {"service": "OpenRouter", "provider": PROVIDER, "allow_fallbacks": False}


class AzureRoutedClient(OpenRouterClient):
    """OpenRouterClient that accepts a direct-OpenAI payload and pins Azure."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.served_providers: Counter[str] = Counter()
        self._served_lock = threading.Lock()

    def call(self, route: str, payload: Mapping[str, Any], **kwargs: Any) -> CallResult:
        body = dict(payload)
        model = str(body["model"])
        if "/" not in model:
            body["model"] = f"openai/{model}"
        effort = body.pop("reasoning_effort", None)
        if effort is not None:
            body["reasoning"] = {"effort": effort}
        kwargs["provider_routing"] = pin_provider(PROVIDER)
        kwargs["provider_requested"] = PROVIDER
        result = super().call(route, body, **kwargs)
        with self._served_lock:
            self.served_providers[str(result.provider_observed)] += 1
        if result.ok and self.provider_mismatch(result):
            result.outcome = "api_error"
            result.detail = f"served by {result.provider_observed}, not {PROVIDER}"
        return result
