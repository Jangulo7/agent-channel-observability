"""Scrub secrets out of anything on its way into a record, log or report.

This exists because of a real leak, not a hypothetical one. The first WP-ENV run
stored an OpenAI 401 body verbatim, and OpenAI's 401 body quotes the key back in
its own masked form — `sk-proj-` plus asterisks plus the last four characters.
That is key material, it was about to be committed under `results/v2/`, and ground
rule 8 says no keys in code, logs or records.

The lesson generalises: an error body is provider-authored text, and provider-
authored text is the one input nobody reviewed. So every error body, every
command tail and every header dump passes through `scrub` before it is stored,
rather than being inspected case by case.

Scrubbing is deliberately blunt. It is cheaper to redact a harmless string that
looks like a token than to discover a real one in a published record.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from typing import Any

REDACTED = "<redacted>"

#: Patterns for credentials that announce themselves by shape. Each is replaced
#: whole, including any masked middle, so a provider's own partial echo goes too.
#: Real credentials are long and, in the alphanumeric body, have no underscores.
#: That matters more than it looks: the first version of these patterns used
#: `hf_[A-Za-z0-9_*-]{8,}`, which matches the field name `hf_cache_size_gib` — and
#: because `scrub_payload` scrubs mapping keys too, it silently renamed that key
#: to `<redacted>` in a published record. A blunt scrubber is the right default
#: for VALUES; it must not be blunt enough to eat the schema.
#:
#: So each pattern below requires a distinctive prefix AND a long body drawn from
#: `[A-Za-z0-9]` plus, separately, the asterisk form providers use when they echo
#: a key back in an error.
_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    # OpenAI, including the project and service-account forms.
    re.compile(r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9]{20,}"),
    # OpenRouter.
    re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}"),
    # Hugging Face user and organisation tokens.
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    # Anthropic.
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    # The masked echo: a provider quoting a key back with its middle starred out.
    # This is the shape that caused this module to exist, and it is matched
    # separately because asterisks never appear in a real key.
    re.compile(r"(?:sk|hf)[-_][A-Za-z0-9-]*\*{4,}[A-Za-z0-9]*"),
    # AWS access key ids, and the session form.
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    # `Bearer <token>` in a header dump, whatever the token's shape.
    re.compile(r"(?i)\bbearer\s+\S+"),
    # `key: value` and `key=value` forms. The keyword list deliberately excludes a
    # bare `token`, which would mangle ordinary prose: "reasoning token counts" and
    # "completion tokens: 32" are things this project writes constantly, and a
    # scrubber that redacts them makes the record less readable without making it
    # safer.
    re.compile(
        r"(?i)\b(?:api[_-]?keys?|access[_-]?token|auth[_-]?token|secret[_-]?key"
        r"|client[_-]?secret|password)\s*[:=]\s*\S+"
    ),
)

#: Environment variables whose VALUE must never appear in a record. Scrubbed by
#: exact value as well as by shape, which catches a credential that happens to
#: look like an ordinary string.
SECRET_ENV_NAMES: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "HF_TOKEN",
    "HUGGING_FACE_HUB_TOKEN",
    "ANTHROPIC_API_KEY",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "ALERT_WEBHOOK_URL",
)

#: A value shorter than this is not scrubbed by exact match, because a short
#: secret would otherwise redact every incidental occurrence of a common word.
MIN_SECRET_LENGTH = 12


def live_secrets() -> tuple[str, ...]:
    """Return the values of the secret environment variables that are actually set."""
    values = []
    for name in SECRET_ENV_NAMES:
        value = os.environ.get(name)
        if value and len(value) >= MIN_SECRET_LENGTH:
            values.append(value)
    return tuple(values)


def scrub(text: str | None, extra_secrets: Sequence[str] = ()) -> str | None:
    """Return `text` with credentials replaced by `<redacted>`. None passes through.

    Exact values first, then shapes: a key that does not match any pattern is
    still removed when it is the value of a known secret variable, and a key that
    is not in this process's environment is still removed when it looks like one.
    """
    if text is None:
        return None
    scrubbed = text
    for secret in (*live_secrets(), *extra_secrets):
        if secret and len(secret) >= MIN_SECRET_LENGTH:
            scrubbed = scrubbed.replace(secret, REDACTED)
    for pattern in _TOKEN_PATTERNS:
        scrubbed = pattern.sub(REDACTED, scrubbed)
    return scrubbed


def scrub_payload(value: Any, extra_secrets: Sequence[str] = ()) -> Any:
    """Scrub every string inside a nested structure, preserving its shape.

    Mapping KEYS are scrubbed too. A dict keyed by a credential is unlikely but
    the cost of covering it is one line, and the point of a blunt scrubber is not
    to reason about which positions are safe.
    """
    if isinstance(value, str):
        return scrub(value, extra_secrets)
    if isinstance(value, Mapping):
        return {
            scrub(str(key), extra_secrets): scrub_payload(item, extra_secrets)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        scrubbed = [scrub_payload(item, extra_secrets) for item in value]
        return tuple(scrubbed) if isinstance(value, tuple) else scrubbed
    return value


def trim(text: str | None, limit: int = 300) -> str | None:
    """Scrub `text` and cut it to `limit` characters with an explicit marker.

    Used for error bodies. The marker matters: a silently truncated error has
    misled more than one debugging session into thinking it had the whole message.
    """
    scrubbed = scrub(text)
    if scrubbed is None or len(scrubbed) <= limit:
        return scrubbed
    return scrubbed[:limit] + f"… [{len(scrubbed) - limit} more characters]"


#: Response-header names that must not be published, matched as substrings of
#: the lower-cased name. WP1b (§5) says response headers "are benign and may be
#: committed", and for the reasoning-related ones that is true — but the set an
#: aggregator actually returns includes `set-cookie`, and OpenRouter's is
#: Cloudflare's `__cf_bm` bot-management token. It is not an account credential
#: and it expires, and an opaque session token still has no business in a public
#: repository. A denylist rather than an allowlist, because the risk surface in
#: a RESPONSE header is small and known — cookies and auth echoes — while an
#: allowlist would silently drop the next informative header someone adds.
UNPUBLISHABLE_HEADERS: tuple[str, ...] = (
    "cookie",
    "authorization",
    "proxy-authenticate",
    "www-authenticate",
    "token",
    "secret",
    "signature",
    "api-key",
)


def publishable_headers(
    headers: Mapping[str, str],
) -> tuple[dict[str, str], list[str]]:
    """Split headers into `(publishable, dropped names)`.

    The dropped NAMES are returned rather than discarded: ground rule 7 says
    drop nothing silently, and "we removed two headers and here is what they
    were called" is a different claim from "these were all the headers".
    """
    kept: dict[str, str] = {}
    dropped: list[str] = []
    for name, value in headers.items():
        lowered = str(name).lower()
        if any(marker in lowered for marker in UNPUBLISHABLE_HEADERS):
            dropped.append(lowered)
        else:
            kept[lowered] = scrub(str(value)) or ""
    return kept, sorted(dropped)
