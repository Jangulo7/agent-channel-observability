"""The scrubber. Written after a real leak, so the regression is tested by name."""

from __future__ import annotations

import pytest

from channels_v2.redact import REDACTED, scrub, scrub_payload, trim


def test_the_leak_that_caused_this_module() -> None:
    """OpenAI's 401 quotes the key back in masked form; that is still key material."""
    body = (
        "Incorrect API key provided: sk-proj-"
        + "*" * 152
        + "xoEA. You can find your API key at https://platform.openai.com/"
    )
    scrubbed = scrub(body)
    assert scrubbed is not None
    assert "sk-proj-" not in scrubbed
    assert "xoEA" not in scrubbed
    assert REDACTED in scrubbed
    # The surrounding message is still readable, which is the point: the author
    # must be able to see that the failure was a bad key.
    assert "Incorrect API key provided" in scrubbed


@pytest.mark.parametrize(
    "secret",
    [
        "sk-proj-abcdefghijklmnopqrstuvwxyz",
        "sk-svcacct-abcdefghijklmnopqrstuvwxyz",
        "sk-or-v1-0123456789abcdef0123456789",
        "hf_ABCDEFGHIJKLMNOPQRSTUVWXYZabcd",
        "sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
        "AKIAIOSFODNN7EXAMPLE",
    ],
)
def test_known_credential_shapes_are_removed(secret: str) -> None:
    scrubbed = scrub(f"failed with {secret} in the body")
    assert scrubbed is not None
    assert secret not in scrubbed
    assert REDACTED in scrubbed


def test_bearer_headers_are_removed_whatever_the_token_shape() -> None:
    scrubbed = scrub("Authorization: Bearer zzzz-not-a-known-prefix-999")
    assert scrubbed is not None
    assert "zzzz-not-a-known-prefix-999" not in scrubbed


def test_an_exact_live_secret_is_removed_even_without_a_known_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A key that matches no pattern is still the value of a known variable."""
    monkeypatch.setenv("OPENAI_API_KEY", "totally-ordinary-looking-string-1234")
    scrubbed = scrub("the request used totally-ordinary-looking-string-1234")
    assert scrubbed is not None
    assert "totally-ordinary-looking-string-1234" not in scrubbed


def test_a_short_env_value_is_not_scrubbed_by_exact_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Redacting a 3-character secret would redact every mention of that word."""
    monkeypatch.setenv("HF_TOKEN", "abc")
    assert scrub("abc appears in prose") == "abc appears in prose"


def test_a_short_prefixed_string_is_not_a_credential() -> None:
    """`sk-proj-abcdefgh` is also a plausible identifier.

    The patterns require a realistic body length precisely so that short
    prefixed strings — and field names like `hf_cache_size_gib` — survive. A
    fixture shorter than a real key will therefore not be redacted, and that is
    the intended behaviour, not a gap.
    """
    assert scrub("sk-proj-abcdefgh") == "sk-proj-abcdefgh"
    assert scrub("hf_cache") == "hf_cache"


def test_realistic_key_lengths_are_redacted() -> None:
    assert scrub("sk-proj-" + "a" * 48) == REDACTED
    assert scrub("hf_" + "B" * 34) == REDACTED
    assert scrub("sk-or-v1-" + "c" * 64) == REDACTED


def test_none_passes_through() -> None:
    assert scrub(None) is None
    assert trim(None) is None


def test_ordinary_text_is_untouched() -> None:
    text = "0 of 661 post-tool turns were readable in the DeepInfra arm"
    assert scrub(text) == text


def test_scrub_payload_walks_nested_structures_and_keeps_their_shape() -> None:
    payload = {
        "models": {"gpt-5-nano": {"error": "bad key sk-proj-abcdefghijklmnopqrst"}},
        "tails": ["hf_ABCDEFGHIJKLMNOPQRSTUVWXYZabcd", 661, None, True],
        "tuple": ("sk-or-v1-0123456789abcdef0123456789",),
    }
    scrubbed = scrub_payload(payload)
    assert "sk-proj-" not in str(scrubbed)
    assert "hf_ABCDEF" not in str(scrubbed)
    assert scrubbed["tails"][1] == 661
    assert scrubbed["tails"][2] is None
    assert scrubbed["tails"][3] is True
    assert isinstance(scrubbed["tuple"], tuple)


def test_scrub_payload_scrubs_mapping_keys_too() -> None:
    scrubbed = scrub_payload({"sk-proj-abcdefghijklmnopqrstuv": 1})
    assert list(scrubbed) == [REDACTED]


# --------------------------------------------------------------------------- #
# The scrubber must not eat the schema
# --------------------------------------------------------------------------- #

#: Every field name and string value this project writes that could plausibly trip
#: a credential pattern. `hf_cache_size_gib` is the one that actually did: the
#: first `hf_` pattern allowed underscores, and because mapping KEYS are scrubbed
#: too, that key was renamed to `<redacted>` in a published record and the datum
#: was lost.
PROJECT_IDENTIFIERS = (
    "hf_cache_size_gib",
    "hf_cache",
    "hf_token_present",
    "huggingface",
    "HF_HOME",
    "sk_learn_baseline",
    "token_accounting_inconsistent",
    "provider_reasoning_tokens",
    "reasoning_tokens_gt0",
    "completion_tokens",
    "api_error",
    "parse_error",
    "secret_env_names",
    "access_token_count",
    "gpt-5-nano",
    "gpt-4o-2024-08-06",
    "nvidia/nemotron-3.5-lightning",
    "Qwen/Qwen3-32B-AWQ",
    "claude-haiku-4.5-interleaved",
    "anthropic-beta",
    "interleaved-thinking-2025-05-14",
    "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
)


@pytest.mark.parametrize("identifier", PROJECT_IDENTIFIERS)
def test_the_scrubber_leaves_this_projects_own_identifiers_alone(
    identifier: str,
) -> None:
    assert scrub(identifier) == identifier


def test_a_field_name_is_not_redacted_when_it_is_a_mapping_key() -> None:
    """The exact regression: a record key, not a value, was destroyed."""
    scrubbed = scrub_payload({"hf_cache_size_gib": 159.0, "hf_cache": "/x"})
    assert sorted(scrubbed) == ["hf_cache", "hf_cache_size_gib"]
    assert scrubbed["hf_cache_size_gib"] == 159.0


def test_every_schema_property_name_survives_the_scrubber() -> None:
    """Scrubbing must never rename a field the v5 schema requires.

    Walked from the schema itself rather than from a hand-written list, so a new
    field cannot be added that the scrubber would silently eat.
    """
    from channels_v2.schema import record_schema

    names: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "properties" and isinstance(value, dict):
                    names.update(str(name) for name in value)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(record_schema())
    assert names, "walked the schema and found no property names"
    eaten = sorted(name for name in names if scrub(name) != name)
    assert not eaten, f"the scrubber would rename these schema fields: {eaten}"


def test_trim_marks_what_it_removed() -> None:
    """A silently truncated error has misled more than one debugging session."""
    trimmed = trim("x" * 500, limit=100)
    assert trimmed is not None
    assert trimmed.startswith("x" * 100)
    assert "400 more characters" in trimmed


def test_trim_leaves_a_short_string_alone() -> None:
    assert trim("short", limit=100) == "short"
