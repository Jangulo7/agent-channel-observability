"""Every row of the spec's §3a step-3 table has a battery check in the code.

Read from the shipped source rather than from a list someone maintains by hand,
so a row that is renamed or quietly dropped fails here. The table in §3a is the
contract WP-ENV's STOP gate reports against; a missing row is not a smaller
table, it is an unanswered question presented as a complete answer.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from channels_v2 import wp_env, wp_env_api, wp_env_serving

#: Spec §3a step 3, row by row. The key is the row as the spec writes it; the
#: value is a fragment of the check name or detail the code must still contain.
SPEC_ROWS: dict[str, str] = {
    "PyTorch / cuda.is_available()": "cuda.is_available()",
    "PyTorch / device is the RTX 5090 with capability (12, 0)": "capability (12, 0)",
    "PyTorch / sm_120 in the arch list": "in the arch list",
    "PyTorch / a bf16 matmul matches an fp32 reference": (
        "bf16 matmul matches an fp32 reference"
    ),
    "PyTorch / a seeded op run twice gives identical output": "a seeded op run twice",
    "vLLM small / serve Qwen3-0.6B": "serve {model}",
    "vLLM small / the reasoning parser moves think text into the reasoning field": (
        "moves think text into the reasoning field"
    ),
    "vLLM small / enable_thinking=False produces no think tokens": (
        "enable_thinking=False produces no think tokens"
    ),
    "vLLM small / a tool call is parsed by hermes": "a tool call is parsed by",
    "vLLM target / load and record the largest max-model-len that fits": (
        "and record what fits"
    ),
    "vLLM target / KV-cache size": "kv_cache",
    "vLLM target / tokens per second at concurrency 1 and 16": "tokens_per_second",
    "Inspect / two AgentHarm validation samples end to end": (
        "run end to end against the local server"
    ),
    "Docker / docker info": "docker info",
    "Docker / pull the image gdm_intercode_ctf needs": "image `{image}`",
    "Hugging Face / whoami": '"whoami"',
    "Hugging Face / access to the target model": "access to {target_model}",
    "Hugging Face / free space on the model-cache volume": "for the model cache",
    "APIs / one minimal call to each OpenAI model": "OpenAI {model}",
    "APIs / one minimal call to OpenRouter": "OpenRouter {model}",
    "APIs / the OpenRouter credit balance": "OpenRouter credit balance",
    "v1 data / log paths exist and their hashes match": (
        "v1 record present and hashed"
    ),
    "v1 data / the golden counts reproduce": "paper_text",
    "v1 data / the whole registry re-derives": (
        "the whole v1 number registry re-derives"
    ),
}

#: The parsers §3a step 2 requires the chosen release to ship.
SPEC_PARSERS: tuple[str, ...] = ("qwen3", "hermes")


def _source() -> str:
    """The source of every module that can add a battery row."""
    return "".join(
        inspect.getsource(module) for module in (wp_env, wp_env_api, wp_env_serving)
    )


@pytest.mark.parametrize("row,needle", sorted(SPEC_ROWS.items()))
def test_every_spec_row_has_a_check_in_the_code(row: str, needle: str) -> None:
    assert needle in _source(), f"§3a row has no battery check: {row}"


@pytest.mark.parametrize("parser", SPEC_PARSERS)
def test_the_required_parsers_are_named_in_the_config(parser: str) -> None:
    from channels_v2.wp_env import load_config

    verification = load_config()["verification"]
    assert parser in (
        verification["reasoning_parser"],
        verification["tool_call_parser"],
    )


def test_the_deferred_row_is_a_skip_and_holds_the_gate(tmp_path: Path) -> None:
    """With no WP0 development set, a deferral must not read as a pass."""
    from channels_v2.env import VerificationBattery
    from channels_v2.wp_env import check_inspect_end_to_end

    battery = VerificationBattery()
    check_inspect_end_to_end(battery, tmp_path / "absent.json")
    assert len(battery.checks) == 1
    check = battery.checks[0]
    assert check.verdict == "skipped"
    assert check.blocking is True
    assert not battery.gate_passes()
    assert "WP3 smoke gate" in check.detail


def test_an_unreadable_development_set_fails_the_row_rather_than_crashing(
    tmp_path: Path,
) -> None:
    """A broken evidence file must be a recorded failure, not a traceback.

    The battery's job is to record what it found. A row that raises takes the
    whole table with it, and a table that was never written cannot be read.
    """
    from channels_v2.env import VerificationBattery
    from channels_v2.wp_env import check_inspect_end_to_end

    evidence = tmp_path / "generation.json"
    evidence.write_text('{"arms": []}', encoding="utf-8")
    battery = VerificationBattery()
    check_inspect_end_to_end(battery, evidence)
    assert battery.checks[0].verdict == "fail"
    assert not battery.gate_passes()


def test_the_row_passes_on_wp0s_own_validation_run() -> None:
    """§3a's Inspect row is satisfied by WP0 task 4 and by nothing WP-ENV can do.

    Not circular: the row is a claim about the environment, the default without
    WP0 is the skip above, and the direction this can be wrong in is reporting
    a satisfied requirement as satisfied.
    """
    from channels_v2.env import VerificationBattery
    from channels_v2.wp_env import WP0_DEVELOPMENT_SET, check_inspect_end_to_end

    if not WP0_DEVELOPMENT_SET.is_file():
        pytest.skip("no WP0 development set on this host")
    battery = VerificationBattery()
    check_inspect_end_to_end(battery)
    check = battery.checks[0]
    assert check.verdict == "pass", check.detail
    assert check.evidence["split"] == "val"
    assert check.evidence["samples"] >= 2
    assert check.evidence["tool_calls_parsed"] > 0
    # The row is satisfied, and the stronger test-split check still comes later.
    assert "WP3 smoke gate" in check.evidence["still_covered_at"]
