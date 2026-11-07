"""The local vLLM server: WP3's generation and its A-live validation.

Free, so every call is priced at zero from a named source rather than left
unpriced — "0.0 because it is local" and "0.0 because nobody priced it" must not
look the same in the ledger.

No credential: the server is on localhost and takes any bearer token. The base
URL is a constructor argument rather than a class attribute, because WP3 serves
on a port the battery chose.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from channels_v2.budget import CallCost
from channels_v2.clients.base import ApiClient

__all__ = ["VllmClient"]


class VllmClient(ApiClient):
    """OpenAI-compatible chat completions against a local vLLM server."""

    account = "local-vllm"
    api_key_env = ""

    def __init__(self, base_url: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.base_url = base_url.rstrip("/")

    def auth_headers(self) -> dict[str, str]:
        """A literal token: the server accepts any, and none is a secret."""
        return {"Authorization": "Bearer local"}

    def cost_of(self, body: Mapping[str, Any], model: str) -> CallCost:
        """Zero, from a named source. GPU time is recorded in the manifest."""
        usage = body.get("usage") or {}
        return CallCost(
            cost_usd=0.0,
            source="local vLLM server; no API cost. GPU time is in the manifest.",
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )
