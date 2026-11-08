"""Content-addressed request/response cache.

§3: "Key = SHA-256 of canonical JSON of (endpoint, model, provider routing, all
parameters, headers, messages, prompt-template hash). A hit returns the stored
response and costs nothing. ... Rerunning any analysis from cache must reproduce
every record byte-for-byte."

Two properties do the work.

**The key covers everything that could change the answer.** If a parameter is
left out of the key, a rerun with a different value silently returns the old
response, and the record then describes a configuration that never produced it.
So the key is built from a mapping the caller passes whole, and `CacheKey.of`
refuses a mapping that omits any of the required fields rather than hashing a
partial one.

**Header NAMES are keyed, header VALUES are not.** The interleaved-thinking
header is the independent variable of two v1 arms, so whether it was sent must
change the key; its value can carry a credential, so it must never be stored
(ground rule 8). An `Authorization` header changes nothing about the answer and
is excluded by name.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from channels_v2.provenance import REPO_ROOT, utc_now
from channels_v2.redact import publishable_headers, scrub_payload

__all__ = ["CACHE_ROOT", "CacheKey", "CacheStats", "ResponseCache"]

#: §3: "Cache files live in `data/raw/cache/` and are never committed."
CACHE_ROOT = REPO_ROOT / "data" / "raw" / "cache"

#: Fields the key must cover. Listed rather than inferred so that adding a new
#: request dimension is a deliberate change to this tuple and to the schema,
#: not something a caller can forget.
REQUIRED_KEY_FIELDS: tuple[str, ...] = (
    "endpoint",
    "model",
    "provider_routing",
    "parameters",
    "header_names",
    "messages",
    "prompt_template_hash",
    "observation",
)

#: `observation` distinguishes a REPEAT from a re-ask of the same question, and
#: it exists because of a bug it would have hidden. §8 asks for "five repeats per
#: cell at a fixed temperature and seed" — and at temperature 0 with a fixed
#: seed, five repeats are five byte-identical requests. Without this field the
#: last four are cache hits, so a cell reports five observations and holds one.
#: WP4's whole "discordant" test is a share "across the 5 repeats", which would
#: then be 0 or 1 by construction. A caller wanting one observation passes 0; a
#: caller wanting repeats passes the repeat index.

#: Headers whose presence says nothing about what the model will answer. Excluded
#: from the key so that rotating a credential does not invalidate the whole cache.
IGNORED_HEADER_NAMES: frozenset[str] = frozenset(
    {"authorization", "content-type", "accept", "user-agent", "content-length"}
)


@dataclass(frozen=True)
class CacheKey:
    """A request's content address, and the payload it was derived from."""

    digest: str
    payload: dict[str, Any]

    @property
    def path_parts(self) -> tuple[str, str]:
        """Two-level fan-out, so one directory never holds every entry."""
        bare = self.digest.removeprefix("sha256:")
        return bare[:2], bare

    @classmethod
    def of(cls, request: Mapping[str, Any]) -> CacheKey:
        """Build a key from a complete request description.

        Raises when a required field is absent. A key built from a partial
        description is worse than no cache: it returns a stored response for a
        request that differs in the omitted dimension.
        """
        missing = [field for field in REQUIRED_KEY_FIELDS if field not in request]
        if missing:
            raise ValueError(
                f"a cache key must cover {list(REQUIRED_KEY_FIELDS)}; missing "
                f"{missing}. A key built from a partial description returns a "
                "stored response for a request that differs in the omitted field."
            )
        payload = {field: request[field] for field in REQUIRED_KEY_FIELDS}
        payload["header_names"] = normalise_header_names(payload["header_names"])
        canonical = json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return cls(digest=f"sha256:{digest}", payload=payload)


def normalise_header_names(names: Iterable[str]) -> list[str]:
    """Lower-case, de-duplicate and sort header names, dropping the irrelevant ones.

    Sorted because header order is not meaningful and two callers that send the
    same headers in a different order must hit the same entry. Lower-cased
    because HTTP header names are case-insensitive and `Anthropic-Beta` and
    `anthropic-beta` are the same header.
    """
    return sorted(
        {
            str(name).lower()
            for name in names
            if str(name).lower() not in IGNORED_HEADER_NAMES
        }
    )


@dataclass
class CacheStats:
    """Hits and misses for one run, for the manifest."""

    hits: int = 0
    misses: int = 0
    writes: int = 0

    @property
    def lookups(self) -> int:
        """Total lookups. Always equals hits + misses."""
        return self.hits + self.misses

    def as_dict(self) -> dict[str, int]:
        """JSON-ready mapping."""
        return {
            "hits": self.hits,
            "misses": self.misses,
            "writes": self.writes,
            "lookups": self.lookups,
        }


class ResponseCache:
    """A content-addressed store of API responses under `data/raw/cache/`.

    Entries are never committed, and the record stores only counts and hashes
    (ground rule 10), so this class is free to keep whole response bodies.
    """

    def __init__(self, root: Path = CACHE_ROOT, enabled: bool = True) -> None:
        self.root = root
        self.enabled = enabled
        self.stats = CacheStats()
        #: Headers of the most recent cache HIT, so a cached rerun can rebuild
        #: an artefact that includes them. Reset on every `get`, so a stale set
        #: cannot be attributed to a later call.
        self.last_headers: dict[str, str] = {}
        self.last_headers_dropped: list[str] = []

    def path_for(self, key: CacheKey) -> Path:
        """Where `key`'s entry lives."""
        prefix, name = key.path_parts
        return self.root / prefix / f"{name}.json"

    def get(self, key: CacheKey) -> dict[str, Any] | None:
        """Return the stored response for `key`, or None. Counts the lookup.

        A corrupt entry counts as a miss and is left on disk rather than deleted:
        it is evidence about a bug, and the next write replaces it anyway.
        """
        self.last_headers = {}
        self.last_headers_dropped = []
        if not self.enabled:
            self.stats.misses += 1
            return None
        path = self.path_for(key)
        if not path.is_file():
            self.stats.misses += 1
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.stats.misses += 1
            return None
        self.stats.hits += 1
        response = entry.get("response")
        if not isinstance(response, dict):
            return None
        stored = entry.get("response_headers")
        self.last_headers = dict(stored) if isinstance(stored, dict) else {}
        self.last_headers_dropped = list(entry.get("response_headers_dropped") or [])
        return dict(response)

    def put(
        self,
        key: CacheKey,
        response: Mapping[str, Any],
        headers: Mapping[str, str] | None = None,
    ) -> Path:
        """Store `response` under `key`, atomically. Returns the path written.

        The entry keeps the key payload beside the response, so an entry can be
        audited on its own: a cache whose keys cannot be inspected cannot be
        shown to have keyed on the right things.

        Response headers are stored when given, and only the publishable ones:
        WP1b's artefact is the raw body AND headers, and §11 requires every
        record to regenerate from cache with no spend. Without them a cached
        rerun would write an empty header block, which reads as "the provider
        sent no headers" rather than "this run did not ask the network".
        """
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        publishable, dropped = publishable_headers(headers or {})
        entry = {
            "key": key.digest,
            "request": scrub_payload(key.payload),
            "response": scrub_payload(dict(response)),
            "response_headers": publishable,
            "response_headers_dropped": dropped,
            "stored_utc": utc_now(),
        }
        text = json.dumps(entry, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
        handle, temp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
        self.stats.writes += 1
        return path
