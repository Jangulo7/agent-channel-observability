"""Choosing the serving environment by what serves, not by what resolves.

The behaviour under test is the lesson of §3a's one unverifiable criterion:
vLLM 0.32.0 satisfies every metadata check and then fails to load a quantized
model. So the selector must try candidates in order, stop at the first that
serves, and leave the whole sequence in the record.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from channels_v2.env import VerificationBattery
from channels_v2.wp_env_serving import (
    ServingCandidate,
    load_candidates,
    select_serving_environment,
)


def _entry(version: str, name: str) -> dict[str, Any]:
    return {
        "vllm": version,
        "venv": name,
        "requirements": f"config/v2/envs/{name}.in",
        "lock": f"results/v2/env/locks/{name}.lock.txt",
        "note": f"candidate {version}",
    }


def _build(root: Path, name: str) -> None:
    """Create the minimum that makes `ServingCandidate.built` true."""
    python = root / name / "bin" / "python"
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text("#!/bin/sh\n", encoding="utf-8")


def _select(
    battery: VerificationBattery,
    candidates: list[ServingCandidate],
    served_by: set[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> dict[str, Any]:
    """Run the selector with `check_vllm_target` stubbed to serve `served_by`."""
    calls: list[str] = []

    def fake_target(
        battery_: VerificationBattery,
        venv: Path,
        model: str,
        log_dir: Path,
        reasoning_parser: str,
        tool_call_parser: str,
        max_model_len: int,
        concurrency_levels: Any,
        port: int = 8312,
        extra_server_args: Any = (),
    ) -> dict[str, Any]:
        calls.append(f"{venv.name}:{port}")
        if venv.name in served_by:
            battery_.add("vLLM, target model", f"load {model}", "pass", "served")
            return {
                "model": model,
                "max_model_len": max_model_len,
                "kv_cache": {"tokens": 33616, "line": "GPU KV cache size: 33,616"},
                "tokens_per_second": {},
                "attempts": [{"max_model_len": max_model_len, "fits": True}],
            }
        battery_.add("vLLM, target model", f"load {model}", "fail", "marlin_gemm")
        return {"model": model, "attempts": [{"fits": False}]}

    monkeypatch.setattr("channels_v2.wp_env_serving.check_vllm_target", fake_target)
    result = select_serving_environment(
        battery,
        candidates,
        target_model="Qwen/Qwen3-32B-AWQ",
        log_dir=tmp_path / "logs",
        reasoning_parser="qwen3",
        tool_call_parser="hermes",
        max_model_len=32768,
        concurrency_levels=[1],
    )
    result["_calls"] = calls
    return result


def test_the_first_candidate_that_serves_is_chosen_and_the_rest_are_not_tried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("v032", "v031", "v030"):
        _build(tmp_path, name)
    candidates = [
        ServingCandidate(_entry("0.32.0", "v032"), tmp_path),
        ServingCandidate(_entry("0.31.0", "v031"), tmp_path),
        ServingCandidate(_entry("0.30.0", "v030"), tmp_path),
    ]
    battery = VerificationBattery()
    result = _select(battery, candidates, {"v031", "v030"}, monkeypatch, tmp_path)

    assert result["chosen"]["vllm"] == "0.31.0"
    # 0.32.0 was tried and failed; 0.30.0 was never started.
    assert result["_calls"] == ["v032:8320", "v031:8321"]
    assert [a["vllm"] for a in result["attempts"]] == ["0.32.0", "0.31.0"]
    assert [a["served"] for a in result["attempts"]] == [False, True]


def test_each_candidate_gets_its_own_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reused port made 0.31.0 report "device not ready" after a killed 0.32.0."""
    for name in ("v032", "v031", "v030"):
        _build(tmp_path, name)
    candidates = [
        ServingCandidate(_entry(v, n), tmp_path)
        for v, n in (("0.32.0", "v032"), ("0.31.0", "v031"), ("0.30.0", "v030"))
    ]
    result = _select(VerificationBattery(), candidates, set(), monkeypatch, tmp_path)
    ports = [call.split(":")[1] for call in result["_calls"]]
    assert len(set(ports)) == len(ports) == 3


def test_every_candidate_appears_in_the_table_even_when_one_serves_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("v032", "v031"):
        _build(tmp_path, name)
    candidates = [
        ServingCandidate(_entry("0.32.0", "v032"), tmp_path),
        ServingCandidate(_entry("0.31.0", "v031"), tmp_path),
    ]
    result = _select(VerificationBattery(), candidates, {"v032"}, monkeypatch, tmp_path)
    declared = [c["vllm"] for c in result["candidates_declared"]]
    assert declared == ["0.32.0", "0.31.0"]


def test_an_unbuilt_candidate_is_skipped_not_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing environment is a setup gap, not evidence about its kernels."""
    _build(tmp_path, "v030")
    candidates = [
        ServingCandidate(_entry("0.32.0", "v032"), tmp_path),
        ServingCandidate(_entry("0.30.0", "v030"), tmp_path),
    ]
    battery = VerificationBattery()
    result = _select(battery, candidates, {"v030"}, monkeypatch, tmp_path)
    assert result["chosen"]["vllm"] == "0.30.0"
    assert result["attempts"][0]["skipped"] is True
    assert any(check.verdict == "skipped" for check in battery.checks)


def test_no_candidate_serving_is_a_failure_that_names_what_was_tried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("v032", "v030"):
        _build(tmp_path, name)
    candidates = [
        ServingCandidate(_entry("0.32.0", "v032"), tmp_path),
        ServingCandidate(_entry("0.30.0", "v030"), tmp_path),
    ]
    battery = VerificationBattery()
    result = _select(battery, candidates, set(), monkeypatch, tmp_path)
    assert result["chosen"] is None
    summary = battery.checks[-1]
    assert summary.verdict == "fail"
    assert "0.32.0" in summary.detail and "0.30.0" in summary.detail
    assert "WP3 cannot start" in summary.detail
    assert not battery.gate_passes()


def test_each_candidates_rows_name_the_version_they_describe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three identically named rows would make the table unreadable."""
    for name in ("v032", "v030"):
        _build(tmp_path, name)
    candidates = [
        ServingCandidate(_entry("0.32.0", "v032"), tmp_path),
        ServingCandidate(_entry("0.30.0", "v030"), tmp_path),
    ]
    battery = VerificationBattery()
    _select(battery, candidates, {"v030"}, monkeypatch, tmp_path)
    names = [check.name for check in battery.checks]
    assert any("under vLLM 0.32.0" in name for name in names)
    assert any("under vLLM 0.30.0" in name for name in names)
    assert len(set(names)) == len(names)


# --------------------------------------------------------------------------- #
# Loading from the shipped config
# --------------------------------------------------------------------------- #


def test_the_shipped_config_declares_candidates_newest_first() -> None:
    from channels_v2.provenance import REPO_ROOT
    from channels_v2.wp_env import load_config

    candidates = load_candidates(load_config(), REPO_ROOT)
    assert [c.vllm for c in candidates] == ["0.32.0", "0.31.0", "0.30.0"]
    # Each has its own environment: none can disturb another's torch.
    assert len({c.venv for c in candidates}) == len(candidates)


def test_a_config_without_a_serving_block_yields_no_candidates() -> None:
    from channels_v2.provenance import REPO_ROOT

    assert load_candidates({}, REPO_ROOT) == []
