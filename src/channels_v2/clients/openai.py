"""OpenAI: the pinned grader and the monitors.

Two things this client does that the others do not.

It **prices from token counts**, because OpenAI returns no per-call cost. The
rates come from `config/v2/prices.yaml` with the page and date they were read
from, and a model with no entry raises rather than costing zero.

It **keeps the `system_fingerprint`**. Rule 6 of §2 requires it to be stored per
call for the grader, and it is the only handle on the served build behind a
snapshot id. The two gpt-5 models do not return one at all — for them the
snapshot id is the handle — so an absent fingerprint is recorded as absent
rather than treated as an error.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from channels_v2.budget import CallCost, load_prices, price_openai_call
from channels_v2.clients.base import ApiClient

__all__ = ["OpenAIClient"]


class OpenAIClient(ApiClient):
    """Chat completions against OpenAI directly, as rule 6 requires for the grader."""

    account = "openai"
    api_key_env = "OPENAI_API_KEY"
    base_url = "https://api.openai.com/v1"

    def __init__(
        self,
        *args: Any,
        prices: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.prices = dict(prices) if prices is not None else load_prices()

    def cost_of(self, body: Mapping[str, Any], model: str) -> CallCost:
        """Price from the usage block. The served snapshot is priced, not the alias.

        `gpt-5-nano` resolves to `gpt-5-nano-2025-08-07`, and the table carries
        both, so a run that requested an alias is priced at the rate of the build
        that actually answered.
        """
        served = str(body.get("model") or model)
        usage = body.get("usage") or {}
        try:
            return price_openai_call(served, usage, self.prices)
        except KeyError:
            return price_openai_call(model, usage, self.prices)

    @staticmethod
    def system_fingerprint(body: Mapping[str, Any]) -> str | None:
        """The served build's fingerprint, or None when the model returns none."""
        value = body.get("system_fingerprint")
        return str(value) if value else None

    @staticmethod
    def served_model(body: Mapping[str, Any]) -> str | None:
        """The snapshot that answered, which may be more specific than requested."""
        value = body.get("model")
        return str(value) if value else None
