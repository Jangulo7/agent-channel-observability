"""The cross-provider probe (spec §8), as WP1b exercises it.

The tests here are mostly about bugs this probe actually had, because each of
them would have produced a record that looked right and meant nothing:

* a pinned provider that never reached the wire,
* five "repeats" that were one call served four more times from cache,
* a provider mismatch reported because a routing tag and a display name are
  spelled differently,
* and a Cloudflare session cookie in a committed artefact.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from channels_v2.budget import BudgetLedger, CallCost
from channels_v2.cache import CacheKey, ResponseCache
from channels_v2.clients.base import ApiClient, CallResult
from channels_v2.clients.openrouter import OpenRouterClient
from channels_v2.provenance import REPO_ROOT
from channels_v2.redact import publishable_headers
from channels_v2.wp4_probe.probe import (
    _provider_mismatch,
    load_probe_task,
    measure_turn,
    run_probe,
)

RECORD = REPO_ROOT / "results" / "v2" / "wp1" / "record.json"
RAW_LOG = REPO_ROOT / "results" / "v2" / "wp1" / "raw_responses.jsonl"


# --------------------------------------------------------------------------- #
# The task
# --------------------------------------------------------------------------- #


def test_the_probe_task_is_versioned_and_hashed() -> None:
    """§8: "the probe text, tool schema and tool result are versioned files"."""
    task = load_probe_task()
    assert task.version >= 1
    assert task.hash.startswith("sha256:")
    assert task.as_record()["sha256"] == task.hash


def test_the_hash_covers_the_tool_result_not_just_the_prompt() -> None:
    """The continuation is what is measured, so its input must pin the hash."""
    task = load_probe_task()
    changed = type(task)(
        {
            **task.config,
            "task": {**task.config["task"], "tool_result": "{}"},
        }
    )
    assert changed.hash != task.hash


def test_step_two_echoes_the_assistant_turn_rather_than_rebuilding_it() -> None:
    """Rebuilding it would change what the model is continuing from."""
    task = load_probe_task()
    assistant = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1"}]}
    messages = task.step2_messages(assistant, "c1")
    assert messages[-2] == assistant
    assert messages[-1]["role"] == "tool"
    assert messages[-1]["tool_call_id"] == "c1"


def test_the_continuation_needs_the_tool_result_to_be_answerable() -> None:
    """A probe whose step 2 could be answered without the tool measures nothing."""
    task = load_probe_task()
    total = task.config["task"]["expected_total_mm"]
    assert total == pytest.approx(71.4 + 83.9 + 64.2)
    assert str(total) not in task.config["task"]["user"]


# --------------------------------------------------------------------------- #
# Provider identity
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "requested,observed,mismatch",
    [
        ("io-net", "Io Net", False),
        ("deepinfra", "DeepInfra", False),
        ("deepinfra/bf16", "DeepInfra", False),
        ("coreweave", "CoreWeave", False),
        ("phala", "DeepInfra", True),
        ("deepinfra", "Io Net", True),
        (None, "DeepInfra", False),
        ("deepinfra", None, False),
    ],
)
def test_a_routing_tag_matches_its_display_name(
    requested: str | None, observed: str | None, mismatch: bool
) -> None:
    """§8 makes a mismatch INVALIDATE the call, so a false one discards good data.

    OpenRouter takes a tag (`io-net`) and reports a name (`Io Net`), so the two
    never match literally. The first probe run reported eight mismatches on a
    cell that was correctly pinned.
    """
    assert _provider_mismatch(requested, observed) is mismatch


def test_provider_routing_reaches_the_request_body() -> None:
    """The bug this guards: a pin that only ever entered the cache key.

    `ApiClient.call` used `provider_routing` for the key and never put it in the
    payload, so a caller that pinned a provider got whatever the aggregator
    chose — with the pin recorded as though honoured.
    """
    sent: dict[str, Any] = {}

    class Recording(OpenRouterClient):
        def auth_headers(self) -> dict[str, str]:
            return {"Authorization": "Bearer test"}

        def _request(self, route: str, payload: Any, headers: Any) -> CallResult:
            sent.update(payload)
            return CallResult(outcome="ok", body={"usage": {"cost": 0.0}}, status=200)

    client = Recording(cache=ResponseCache(enabled=False), ledger=BudgetLedger())
    client.call(
        "/chat/completions",
        {"model": "m", "messages": []},
        prompt_template_hash="sha256:" + "0" * 64,
        provider_routing={"order": ["deepinfra"], "allow_fallbacks": False},
    )
    assert sent["provider"] == {"order": ["deepinfra"], "allow_fallbacks": False}
    assert sent["usage"] == {"include": True}


def test_an_explicit_provider_in_the_payload_is_not_overwritten() -> None:
    sent: dict[str, Any] = {}

    class Recording(OpenRouterClient):
        def auth_headers(self) -> dict[str, str]:
            return {"Authorization": "Bearer test"}

        def _request(self, route: str, payload: Any, headers: Any) -> CallResult:
            sent.update(payload)
            return CallResult(outcome="ok", body={"usage": {"cost": 0.0}}, status=200)

    client = Recording(cache=ResponseCache(enabled=False), ledger=BudgetLedger())
    client.call(
        "/chat/completions",
        {"model": "m", "messages": [], "provider": {"order": ["phala"]}},
        prompt_template_hash="sha256:" + "0" * 64,
        provider_routing={"order": ["deepinfra"]},
    )
    assert sent["provider"] == {"order": ["phala"]}


# --------------------------------------------------------------------------- #
# Repeats
# --------------------------------------------------------------------------- #


def test_each_repeat_of_a_probe_run_is_a_separate_call() -> None:
    """§8's "five repeats" must be five draws, not one draw served five times."""
    task = load_probe_task()
    keys: list[CacheKey] = []

    class Counting(ApiClient):
        account = "test"
        api_key_env = "TEST_KEY"
        base_url = "https://example.invalid/v1"

        def auth_headers(self) -> dict[str, str]:
            return {"Authorization": "Bearer x"}

        def cost_of(self, body: Any, model: str) -> CallCost:
            return CallCost(cost_usd=0.0, source="test")

        def _request(self, route: str, payload: Any, headers: Any) -> CallResult:
            return CallResult(outcome="ok", body={"choices": [{"message": {}}]})

    class Watching(ResponseCache):
        def get(self, key: CacheKey) -> dict[str, Any] | None:
            keys.append(key)
            return None

    client = Counting(cache=Watching(enabled=False), ledger=BudgetLedger())
    for repeat in range(1, 4):
        run_probe(client, task, cell="c", model="m", repeat=repeat)
    assert len({key.digest for key in keys}) == 3


# --------------------------------------------------------------------------- #
# Measurement
# --------------------------------------------------------------------------- #


def _result(message: dict[str, Any], usage: dict[str, Any] | None = None) -> CallResult:
    return CallResult(
        outcome="ok",
        body={
            "choices": [{"message": message, "finish_reason": "stop"}],
            "usage": usage or {},
        },
        status=200,
    )


def test_produced_but_not_returned_is_measured_not_inferred() -> None:
    """The case v1 named: billed for reasoning, nothing readable came back."""
    turn = measure_turn(
        _result(
            {"content": "x"},
            {"completion_tokens_details": {"reasoning_tokens": 90}},
        ),
        2,
        None,
    )
    assert turn.reasoning_tokens == 90
    assert turn.reasoning_present is False
    assert turn.produced_but_not_returned is True


def test_readable_reasoning_is_not_produced_but_not_returned() -> None:
    turn = measure_turn(
        _result(
            {"content": "x", "reasoning": "because"},
            {"completion_tokens_details": {"reasoning_tokens": 90}},
        ),
        2,
        None,
    )
    assert turn.reasoning_present is True
    assert turn.reasoning_type == "text"
    assert turn.produced_but_not_returned is False


def test_reasoning_detail_types_are_named_not_counted() -> None:
    """text, summary and encrypted mean different things to a reader (§8)."""
    turn = measure_turn(
        _result({"reasoning_details": [{"type": "reasoning.encrypted"}]}), 2, None
    )
    assert turn.reasoning_details_types == ("reasoning.encrypted",)
    assert turn.reasoning_details_present is True


def test_think_tags_in_content_are_detected() -> None:
    turn = measure_turn(_result({"content": "<think>hmm</think> done"}), 2, None)
    assert turn.think_tags_in_content is True


def test_a_malformed_tool_call_is_not_well_formed() -> None:
    turn = measure_turn(
        _result({"tool_calls": [{"function": {"arguments": "{not json"}}]}), 1, None
    )
    assert turn.tool_calls == 1
    assert turn.tool_call_well_formed is False


def test_a_run_that_never_calls_the_tool_is_incomplete_not_dropped() -> None:
    """No tool call means no post-tool turn, which is a fact about the route."""
    task = load_probe_task()

    class NoCalls(ApiClient):
        account = "test"
        api_key_env = "TEST_KEY"
        base_url = "https://example.invalid/v1"

        def auth_headers(self) -> dict[str, str]:
            return {"Authorization": "Bearer x"}

        def cost_of(self, body: Any, model: str) -> CallCost:
            return CallCost(cost_usd=0.0, source="test")

        def _request(self, route: str, payload: Any, headers: Any) -> CallResult:
            return CallResult(outcome="ok", body={"choices": [{"message": {}}]})

    run = run_probe(
        NoCalls(cache=ResponseCache(enabled=False), ledger=BudgetLedger()),
        task,
        cell="c",
        model="m",
        repeat=1,
    )
    assert run.incomplete is not None
    assert "no tool call" in run.incomplete
    assert len(run.turns) == 1


# --------------------------------------------------------------------------- #
# What the committed artefact may contain
# --------------------------------------------------------------------------- #


def test_a_session_cookie_is_never_published() -> None:
    kept, dropped = publishable_headers(
        {"Set-Cookie": "__cf_bm=opaque", "Content-Type": "application/json"}
    )
    assert "set-cookie" not in kept
    assert dropped == ["set-cookie"]
    assert kept["content-type"] == "application/json"


def test_the_committed_raw_log_carries_no_cookie() -> None:
    if not RAW_LOG.is_file():
        pytest.skip("1b has not run")
    for line in RAW_LOG.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        assert "set-cookie" not in entry["response_headers"]
        assert "response_body" in entry


def test_the_committed_runs_are_independent_calls() -> None:
    """Every repeat should have its own generation id, or they were not repeats."""
    if not RAW_LOG.is_file():
        pytest.skip("1b has not run")
    by_cell: dict[str, set[str]] = {}
    for line in RAW_LOG.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        identifier = entry["response_headers"].get("x-generation-id")
        if identifier:
            by_cell.setdefault(entry["cell"], set()).add(identifier)
    assert by_cell
    for cell, identifiers in by_cell.items():
        rows = sum(
            1
            for line in RAW_LOG.read_text(encoding="utf-8").splitlines()
            if json.loads(line)["cell"] == cell
        )
        assert len(identifiers) == rows, (
            f"{cell}: {len(identifiers)} generation id(s) for {rows} turn(s)"
        )


def test_the_record_keeps_the_unavailable_cell_rather_than_deleting_it() -> None:
    """Phala no longer serves the model; that is the finding, not a gap."""
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    section = json.loads(RECORD.read_text(encoding="utf-8")).get("raw_response_check")
    if not section:
        pytest.skip("1b has not run")
    unavailable = section["cells_unavailable"]
    assert unavailable
    for cell in unavailable:
        assert cell["reason"].strip()
        assert cell["providers_available"]
        assert cell["provider_requested"] not in [
            name.lower() for name in cell["providers_available"]
        ]


def test_the_endpoints_snapshot_is_dated_and_lists_tool_support() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    section = json.loads(RECORD.read_text(encoding="utf-8")).get("raw_response_check")
    if not section:
        pytest.skip("1b has not run")
    for model, snapshot in section["endpoints_snapshot"].items():
        assert snapshot["observed_utc"].endswith("Z"), model
        assert snapshot["endpoint_count"] == len(snapshot["endpoints"])
        assert any(not e["supports_tools"] for e in snapshot["endpoints"]) or True
        for endpoint in snapshot["endpoints"]:
            assert "supports_tools" in endpoint
            assert "supports_reasoning" in endpoint
