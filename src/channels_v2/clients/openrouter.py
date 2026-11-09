"""OpenRouter: the WP4 probe, the WP5 arms, and WP1b's raw-response check.

The account this project exists to be careful about. Two properties matter.

**Cost comes from OpenRouter's own accounting**, because it knows which upstream
served the call and at what rate (§3). The request must ask for it:
`usage: {include: true}`, set here rather than left to the caller, since a call
made without it has an unknown price and an unknown price must not be recorded
as zero.

**The provider that served the call is recorded.** Requesting a provider is not
getting one. Three probes of the same model with no routing pinned were served
by Fireworks, DeepInfra and CoreWeave on one afternoon. WP4 pins a provider and
disables fallbacks, and `provider_mismatch` marks any call where the upstream
that answered is not the one asked for — §8: "any mismatch makes that call
invalid".
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any

from channels_v2.budget import CallCost, price_openrouter_call
from channels_v2.clients.base import ApiClient, CallResult
from channels_v2.provenance import utc_now

__all__ = [
    "OpenRouterClient",
    "catalogue_snapshot",
    "endpoints_snapshot",
    "pin_provider",
]


def catalogue_snapshot() -> dict[str, Any]:
    """Every model OpenRouter lists, with a UTC timestamp.

    WP4's eligibility rule has to be applied to a fleet, and the fleet changes
    weekly: `nemotron-3.5-lightning` lost a provider between v1 and v2 and
    `:free` variants come and go. So the catalogue is read once, timestamped,
    and recorded with the selection it produced, and the probe runs against
    that recorded list rather than against whatever the API says at probe time.

    Only the fields the rule reads are kept. The descriptions are long, the
    pricing table is live, and neither is evidence about reasoning channels.
    """
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set; secrets come from .env")
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/models",
        headers={"Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        body = json.load(response)
    entries = body.get("data") or []
    return {
        "observed_utc": utc_now(),
        "endpoint": "https://openrouter.ai/api/v1/models",
        "model_count": len(entries),
        "models": [
            {
                "id": str(entry.get("id")),
                "canonical_slug": entry.get("canonical_slug"),
                "hugging_face_id": entry.get("hugging_face_id") or None,
                "supported_parameters": sorted(
                    str(name) for name in (entry.get("supported_parameters") or [])
                ),
            }
            for entry in entries
        ],
    }


def endpoints_snapshot(models: Sequence[str]) -> dict[str, Any]:
    """OpenRouter's endpoint list for each model, with a UTC timestamp.

    Read once and recorded, because 1b's central finding is about which
    providers exist: v1's route contrast ran DeepInfra against Phala, and Phala
    is no longer among this model's endpoints. A claim like that has to rest on
    the aggregator's own answer rather than on a 404.

    Providers whose endpoint does not support tools are kept and marked, the way
    §8 keeps a provider that rejects a parameter as `unsupported` — dropping
    them would make the fleet look smaller than it is.
    """
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set; secrets come from .env")
    out: dict[str, Any] = {}
    for model in models:
        url = f"https://openrouter.ai/api/v1/models/{model}/endpoints"
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {key}"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.load(response)
        endpoints = ((body.get("data") or {}).get("endpoints")) or []
        out[model] = {
            "observed_utc": utc_now(),
            "endpoint_count": len(endpoints),
            "providers": sorted(
                {str(entry.get("provider_name")) for entry in endpoints}
            ),
            "endpoints": [
                {
                    "provider_name": entry.get("provider_name"),
                    "tag": entry.get("tag"),
                    "quantization": entry.get("quantization"),
                    "supports_tools": "tools"
                    in (entry.get("supported_parameters") or []),
                    "supports_reasoning": "reasoning"
                    in (entry.get("supported_parameters") or []),
                }
                for entry in endpoints
            ],
        }
    return out


def pin_provider(name: str, allow_fallbacks: bool = False) -> dict[str, Any]:
    """Routing that pins one upstream and, by default, forbids substitution.

    §8: "Provider routing pins one provider with fallbacks disabled". Allowing
    fallbacks would make a provider-discordance measurement a measurement of
    OpenRouter's routing policy instead.
    """
    return {"order": [name], "allow_fallbacks": allow_fallbacks}


class OpenRouterClient(ApiClient):
    """Chat completions through OpenRouter, with usage accounting always on."""

    account = "openrouter"
    api_key_env = "OPENROUTER_API_KEY"
    base_url = "https://openrouter.ai/api/v1"

    def cost_of(self, body: Mapping[str, Any], model: str) -> CallCost:
        """Use OpenRouter's reported cost; raise if it was not requested."""
        return price_openrouter_call(body.get("usage") or {})

    def provider_observed(self, body: Mapping[str, Any]) -> str | None:
        """The upstream OpenRouter reports having served the call."""
        value = body.get("provider")
        return str(value) if value else None

    def call(self, route: str, payload: Mapping[str, Any], **kwargs: Any) -> CallResult:
        """Put usage accounting and provider routing on the wire, then call.

        Usage accounting is set here rather than trusted to the caller: without
        it the response carries no cost, and §3 makes OpenRouter's own
        accounting the source of truth for this account.

        **Provider routing is sent here too, and that is a fix rather than a
        convenience.** `ApiClient.call` takes `provider_routing` and uses it in
        the cache key, which is right — two calls that asked for different
        upstreams are different calls — but it never put it in the request body.
        A caller that pinned a provider therefore got whatever OpenRouter chose,
        with the pin recorded as if it had been honoured. The probe's first smoke
        run asked for DeepInfra and was answered by Io Net, which is how this
        surfaced. §8 requires "provider routing pins one provider with fallbacks
        disabled", so a pin that never left the process would have invalidated
        every WP4 cell while looking correct in the record.

        A caller that sets `provider` in the payload itself still wins: the
        explicit body is not overwritten.
        """
        body = dict(payload)
        usage = dict(body.get("usage") or {})
        usage.setdefault("include", True)
        body["usage"] = usage
        routing = kwargs.get("provider_routing")
        if routing and "provider" not in body:
            body["provider"] = dict(routing)
        return super().call(route, body, **kwargs)

    @staticmethod
    def provider_mismatch(result: CallResult) -> bool:
        """Whether a different upstream answered than the one requested.

        §8 makes such a call invalid rather than merely noteworthy. Returns False
        when nothing was requested, because then there is nothing to mismatch.
        """
        if not result.provider_requested or not result.provider_observed:
            return False
        return result.provider_requested.lower() != result.provider_observed.lower()
