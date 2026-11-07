"""The WP-ENV report generator: every number comes from a record field."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]


def _reporter() -> Any:
    spec = importlib.util.spec_from_file_location(
        "report_wp_env", REPO / "scripts" / "v2" / "report_wp_env.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _record() -> dict[str, Any]:
    return {
        "record_type": "wp_env",
        "run_id": "wp-env-test",
        "spec_section": "3a",
        "written_utc": "2026-11-07T15:05:22Z",
        "version_decision": {
            "rule": "newest at least 14 days old",
            "candidates": [
                {
                    "vllm_version": "0.33.0",
                    "uploaded_utc": "2026-11-02",
                    "age_days": 4,
                    "torch_version": None,
                    "eligible": False,
                    "reason": "4 days old",
                },
                {
                    "vllm_version": "0.32.0",
                    "uploaded_utc": "2026-10-18",
                    "age_days": 19,
                    "torch_version": "2.13.0",
                    "eligible": True,
                    "reason": "19 days old",
                },
            ],
            "chosen": {
                "vllm_version": "0.32.0",
                "uploaded_utc": "2026-10-18",
                "age_days": 19,
                "torch_version": "2.13.0",
                "eligible": True,
                "reason": "19 days old",
            },
            "fallback_used": False,
        },
        "verification": {
            "serving_selection": {
                "target_model": "Qwen/Qwen3-32B-AWQ",
                "chosen": {
                    "vllm": "0.30.0",
                    "venv": ".venv-v2-vllm-0.30",
                    "result": {
                        "max_model_len": 32768,
                        "kv_cache": {"tokens": 68944, "line": "GPU KV cache size"},
                    },
                },
                "attempts": [
                    {
                        "vllm": "0.32.0",
                        "venv": ".venv-v2-vllm",
                        "served": False,
                        "result": {
                            "attempts": [
                                {
                                    "failure_kind": "not a memory failure",
                                    "error": "marlin",
                                }
                            ]
                        },
                    },
                    {
                        "vllm": "0.30.0",
                        "venv": ".venv-v2-vllm-0.30",
                        "served": True,
                        "result": {
                            "max_model_len": 32768,
                            "kv_cache": {"tokens": 68944},
                        },
                    },
                ],
                "candidates_declared": [
                    {"vllm": "0.32.0"},
                    {"vllm": "0.31.0"},
                    {"vllm": "0.30.0"},
                ],
            }
        },
        "battery": {
            "summary": {"pass": 2, "fail": 2, "skipped": 1, "blocking": 2},
            "gate_passes": False,
            "checks": [
                {
                    "area": "PyTorch",
                    "name": "sm_120 in the arch list",
                    "verdict": "pass",
                    "detail": "sm_120 present",
                    "evidence": {},
                    "checked_utc": "2026-11-07T15:00:00Z",
                },
                {
                    "area": "Docker",
                    "name": "docker info",
                    "verdict": "fail",
                    "detail": "unavailable",
                    "evidence": {"consequence": "WP5 CTF arms cannot run"},
                    "checked_utc": "2026-11-07T15:00:00Z",
                },
                {
                    "area": "Inspect",
                    "name": "end to end",
                    "verdict": "skipped",
                    "detail": "deferred",
                    "evidence": {},
                    "checked_utc": "2026-11-07T15:00:00Z",
                },
                {
                    "area": "APIs",
                    "name": "OpenRouter",
                    "verdict": "pass",
                    "detail": "55.42 USD | with a pipe",
                    "evidence": {},
                    "checked_utc": "2026-11-07T15:00:00Z",
                },
                {
                    "area": "vLLM, target model",
                    "name": "load under vLLM 0.32.0",
                    "verdict": "fail",
                    "detail": "marlin_gemm",
                    "blocking": False,
                    "evidence": {},
                    "checked_utc": "2026-11-07T15:00:00Z",
                },
            ],
        },
    }


def test_the_report_states_the_chosen_stack_and_the_serving_selection() -> None:
    text = _reporter().render(_record(), {})
    assert "vLLM `0.32.0`" in text
    assert "torch `2.13.0`" in text
    # The selection is the finding the author most needs: the chooser's pick is
    # not what serves.
    assert "vLLM `0.30.0`" in text
    assert "68944-token KV cache" in text


def test_every_candidate_tried_appears_in_the_serving_table() -> None:
    text = _reporter().render(_record(), {})
    assert "| `0.32.0` | `.venv-v2-vllm` | no |" in text
    assert "| `0.30.0` | `.venv-v2-vllm-0.30` | yes |" in text
    # Declared but never reached, because selection stops at the first success.
    assert "Declared but not reached" in text
    assert "`0.31.0`" in text


def test_a_blocked_gate_is_stated_as_blocked() -> None:
    text = _reporter().render(_record(), {})
    assert "STOP gate: **BLOCKED**" in text
    assert "2 pass · 2 fail · 1 skipped · 2 blocking" in text


def test_a_non_blocking_failure_is_marked_as_evidence_not_as_a_blocker() -> None:
    """The table must show the failed candidate without calling it a blocker."""
    text = _reporter().render(_record(), {})
    assert "| load under vLLM 0.32.0 | **FAIL** | no (evidence) |" in text
    # And it must not appear under Blockers.
    blockers = text.split("## Blockers, and what each one stops", 1)[1]
    assert "load under vLLM 0.32.0" not in blockers
    assert "docker info" in blockers


def test_a_blocker_carries_its_consequence() -> None:
    text = _reporter().render(_record(), {})
    assert "**Consequence.** WP5 CTF arms cannot run" in text


def test_a_pipe_in_a_detail_does_not_break_the_table() -> None:
    """A detail containing `|` would otherwise split a markdown cell."""
    text = _reporter().render(_record(), {})
    assert "55.42 USD \\| with a pipe" in text


def test_the_report_says_where_its_numbers_come_from() -> None:
    text = _reporter().render(_record(), {})
    assert "results/v2/env/record.json" in text
    assert "Every number below is a record field" in text


def test_rendering_is_deterministic() -> None:
    """`make v2-all` must be byte-identical on a rerun (spec §11)."""
    reporter = _reporter()
    assert reporter.render(_record(), {}) == reporter.render(_record(), {})


def test_a_record_without_a_battery_still_renders() -> None:
    """A `--step inventory --step decide` run has no battery yet."""
    record = _record()
    del record["battery"]
    text = _reporter().render(record, {})
    assert "WP-ENV report" in text
