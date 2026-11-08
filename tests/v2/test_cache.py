"""The cache key covers everything that could change the answer, and nothing else."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from channels_v2.cache import (
    IGNORED_HEADER_NAMES,
    REQUIRED_KEY_FIELDS,
    CacheKey,
    ResponseCache,
    normalise_header_names,
)


def _request(**overrides: object) -> dict:
    base = {
        "endpoint": "https://api.openai.com/v1/chat/completions",
        "model": "gpt-5-nano-2025-08-07",
        "provider_routing": None,
        "parameters": {"max_completion_tokens": 256, "reasoning_effort": "minimal"},
        "header_names": ["Authorization", "Content-Type"],
        "messages": [{"role": "user", "content": "step 3"}],
        "prompt_template_hash": "sha256:" + "a" * 64,
        "observation": 0,
    }
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- #
# What the key must cover
# --------------------------------------------------------------------------- #


def test_an_identical_request_hits() -> None:
    assert CacheKey.of(_request()).digest == CacheKey.of(_request()).digest


@pytest.mark.parametrize(
    "field,value",
    [
        ("endpoint", "https://openrouter.ai/api/v1/chat/completions"),
        ("model", "gpt-5-mini-2025-08-07"),
        ("provider_routing", {"order": ["DeepInfra"], "allow_fallbacks": False}),
        ("parameters", {"max_completion_tokens": 256, "reasoning_effort": "low"}),
        ("messages", [{"role": "user", "content": "step 4"}]),
        ("prompt_template_hash", "sha256:" + "b" * 64),
        ("observation", 1),
    ],
)
def test_any_parameter_change_misses(field: str, value: object) -> None:
    """§3: 'Cache: identical requests hit; any parameter change misses.'"""
    changed = CacheKey.of(_request(**{field: value}))
    assert CacheKey.of(_request()).digest != changed.digest


def test_a_changed_sampling_parameter_misses() -> None:
    """The failure this guards: a rerun at a new temperature reusing the answer."""
    hot = _request(parameters={"temperature": 0.6, "top_p": 0.95, "seed": 7})
    cold = _request(parameters={"temperature": 0.0, "top_p": 0.95, "seed": 7})
    assert CacheKey.of(hot).digest != CacheKey.of(cold).digest


def test_a_key_must_be_complete() -> None:
    partial = _request()
    del partial["provider_routing"]
    with pytest.raises(ValueError, match="provider_routing"):
        CacheKey.of(partial)


def test_every_required_field_is_enforced() -> None:
    for field in REQUIRED_KEY_FIELDS:
        partial = _request()
        del partial[field]
        with pytest.raises(ValueError, match=field):
            CacheKey.of(partial)


def test_extra_fields_do_not_change_the_key() -> None:
    """Only the declared dimensions are keyed, so incidental metadata is inert."""
    with_extra = _request(run_id="wp2-20261107T000000Z", attempt=3)
    assert CacheKey.of(_request()).digest == CacheKey.of(with_extra).digest


# --------------------------------------------------------------------------- #
# Headers: names matter, values must never be stored
# --------------------------------------------------------------------------- #


def test_a_meaningful_header_changes_the_key() -> None:
    """The interleaved-thinking header is the independent variable of two v1 arms."""
    without = _request(header_names=["Authorization"])
    with_header = _request(header_names=["Authorization", "anthropic-beta"])
    assert CacheKey.of(without).digest != CacheKey.of(with_header).digest


def test_rotating_a_credential_does_not_invalidate_the_cache() -> None:
    assert "authorization" in IGNORED_HEADER_NAMES
    assert normalise_header_names(["Authorization", "anthropic-beta"]) == [
        "anthropic-beta"
    ]


def test_header_names_are_case_insensitive_and_order_independent() -> None:
    first = _request(header_names=["Anthropic-Beta", "X-Trace"])
    second = _request(header_names=["x-trace", "anthropic-beta"])
    assert CacheKey.of(first).digest == CacheKey.of(second).digest


def test_a_duplicate_header_name_is_collapsed() -> None:
    assert normalise_header_names(["A", "a", "A"]) == ["a"]


def test_the_key_payload_holds_no_header_values() -> None:
    """Ground rule 8: a header value can carry a credential."""
    key = CacheKey.of(_request())
    assert "header_names" in key.payload
    assert all(isinstance(name, str) for name in key.payload["header_names"])
    assert "header_values" not in key.payload


# --------------------------------------------------------------------------- #
# The store
# --------------------------------------------------------------------------- #


def test_put_then_get_round_trips_and_counts(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path)
    key = CacheKey.of(_request())
    assert cache.get(key) is None
    cache.put(key, {"choices": [{"message": {"content": '{"flag": false}'}}]})
    stored = cache.get(key)
    assert stored is not None
    assert stored["choices"][0]["message"]["content"] == '{"flag": false}'
    assert cache.stats.as_dict() == {"hits": 1, "misses": 1, "writes": 1, "lookups": 2}


def test_an_entry_keeps_its_key_payload_for_audit(tmp_path: Path) -> None:
    """A cache whose keys cannot be read cannot be shown to key on the right things."""
    cache = ResponseCache(tmp_path)
    key = CacheKey.of(_request())
    path = cache.put(key, {"ok": True})
    entry = json.loads(path.read_text(encoding="utf-8"))
    assert entry["key"] == key.digest
    assert entry["request"]["model"] == "gpt-5-nano-2025-08-07"
    assert entry["stored_utc"].endswith("Z")


def test_entries_are_scrubbed_on_the_way_in(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path)
    key = CacheKey.of(_request())
    path = cache.put(key, {"error": "bad key sk-proj-" + "a" * 48})
    assert "sk-proj-" not in path.read_text(encoding="utf-8")


def test_a_corrupt_entry_counts_as_a_miss_and_is_left_in_place(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path)
    key = CacheKey.of(_request())
    path = cache.path_for(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert cache.get(key) is None
    assert cache.stats.misses == 1
    assert path.is_file()


def test_a_disabled_cache_always_misses(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path, enabled=False)
    key = CacheKey.of(_request())
    cache.put(key, {"ok": True})
    assert cache.get(key) is None
    assert cache.stats.hits == 0


def test_entries_fan_out_so_one_directory_never_holds_them_all(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path)
    for index in range(20):
        cache.put(CacheKey.of(_request(model=f"m-{index}")), {"i": index})
    directories = {p.parent for p in tmp_path.rglob("*.json")}
    assert len(directories) > 1


def test_lookups_always_equal_hits_plus_misses(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path)
    key = CacheKey.of(_request())
    cache.get(key)
    cache.put(key, {"ok": True})
    cache.get(key)
    cache.get(CacheKey.of(_request(model="other")))
    stats = cache.stats
    assert stats.lookups == stats.hits + stats.misses == 3


# --------------------------------------------------------------------------- #
# Repeats, which are not re-asks
# --------------------------------------------------------------------------- #


def test_repeats_of_an_identical_request_are_separate_entries() -> None:
    """§8 asks for "five repeats per cell at a fixed temperature and seed".

    At temperature 0 with a fixed seed those five requests are byte-identical,
    so without `observation` the last four are cache hits: the cell reports five
    observations and holds one. WP4's "discordant" test is a readable share
    *across the 5 repeats*, which would then be 0 or 1 by construction.
    """
    digests = {CacheKey.of(_request(observation=n)).digest for n in range(5)}
    assert len(digests) == 5


def test_one_observation_is_still_the_default_shape() -> None:
    """A caller wanting one answer per distinct request passes 0 and hits."""
    assert (
        CacheKey.of(_request(observation=0)).digest
        == CacheKey.of(_request(observation=0)).digest
    )


def test_a_key_without_an_observation_is_refused() -> None:
    """The guard that would have caught the collapse: no partial descriptions."""
    partial = _request()
    del partial["observation"]
    with pytest.raises(ValueError, match="observation"):
        CacheKey.of(partial)
