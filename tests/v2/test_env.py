"""The WP-ENV machinery: the version rule, the battery's accounting, the v1 counts."""

from __future__ import annotations

from pathlib import Path

import pytest

from channels_v2.env import (
    BLACKWELL_ARCH,
    MIN_RELEASE_AGE_DAYS,
    VerificationBattery,
    discover_environments,
    probe_environment,
)
from channels_v2.wp_env import _v1_count, choose_versions, load_config

# --------------------------------------------------------------------------- #
# The battery's accounting
# --------------------------------------------------------------------------- #


def test_verdict_counts_always_sum_to_the_number_of_checks() -> None:
    battery = VerificationBattery()
    battery.add("A", "one", "pass", "")
    battery.add("A", "two", "fail", "")
    battery.add("B", "three", "skipped", "")
    summary = battery.summary()
    assert (summary["pass"], summary["fail"], summary["skipped"]) == (1, 1, 1)
    verdicts = summary["pass"] + summary["fail"] + summary["skipped"]
    assert verdicts == len(battery.checks)
    # `blocking` counts the non-passing rows that hold the gate, so it is a
    # subset of fail + skipped, not a fourth verdict.
    assert summary["blocking"] == 2


def test_a_non_blocking_failure_does_not_hold_the_gate() -> None:
    """A serving candidate that failed while a later one served did fail.

    Saying so is the point of the table; holding the gate for it would make the
    gate report a search as a problem.
    """
    battery = VerificationBattery()
    battery.add("vLLM", "candidate 0.32.0", "fail", "marlin", blocking=False)
    battery.add("vLLM", "a serving environment exists", "pass", "0.30.0 serves")
    assert battery.gate_passes()
    assert len(battery.failures()) == 1
    assert battery.blockers() == []
    assert battery.summary()["fail"] == 1
    assert battery.summary()["blocking"] == 0


def test_a_blocking_failure_holds_the_gate_beside_a_non_blocking_one() -> None:
    battery = VerificationBattery()
    battery.add("vLLM", "candidate 0.32.0", "fail", "marlin", blocking=False)
    battery.add("APIs", "OpenAI", "fail", "401")
    assert not battery.gate_passes()
    assert [c.name for c in battery.blockers()] == ["OpenAI"]


def test_a_skip_is_not_a_pass() -> None:
    """Spec §3a: every check must pass. An unrunnable check is the author's call."""
    battery = VerificationBattery()
    battery.add("Docker", "docker info", "skipped", "no docker")
    assert not battery.gate_passes()
    assert not battery.checks[0].ok


def test_a_failure_blocks_the_gate() -> None:
    battery = VerificationBattery()
    battery.add("APIs", "openai", "fail", "401")
    assert not battery.gate_passes()
    assert [c.name for c in battery.failures()] == ["openai"]


def test_an_all_pass_battery_clears_the_gate() -> None:
    battery = VerificationBattery()
    battery.add("PyTorch", "cuda", "pass", "")
    assert battery.gate_passes()


def test_a_check_keeps_its_evidence() -> None:
    battery = VerificationBattery()
    check = battery.add(
        "PyTorch", "bf16", "pass", "within tolerance", evidence={"rel_error": 0.001}
    )
    assert check.evidence["rel_error"] == 0.001
    assert check.checked_utc.endswith("Z")
    assert check.blocking is True


def test_evidence_cannot_set_the_blocking_flag() -> None:
    """Evidence is a mapping, not `**kwargs`, so a key named `blocking` is data.

    With `**kwargs` a result dictionary that happened to carry that key would
    have silently decided whether the STOP gate holds.
    """
    battery = VerificationBattery()
    check = battery.add("A", "one", "fail", "", evidence={"blocking": False})
    assert check.blocking is True
    assert check.evidence["blocking"] is False
    assert not battery.gate_passes()


# --------------------------------------------------------------------------- #
# The version rule
# --------------------------------------------------------------------------- #


def _config(candidates: list[str], min_age: int = MIN_RELEASE_AGE_DAYS) -> dict:
    return {
        "versions": {
            "min_release_age_days": min_age,
            "python_version": "3.12",
            "candidates": candidates,
            "fallback": {"vllm": "0.28.0", "torch": "2.13.0", "reason": "known good"},
        }
    }


def test_a_release_younger_than_the_minimum_is_rejected(monkeypatch) -> None:
    """The newest vLLM is the one most likely to ship a broken kernel."""
    monkeypatch.setattr(
        "channels_v2.wp_env.resolve_torch_pin",
        lambda version, python_version="3.12": ("2.99.0", "resolved"),
    )
    decision = choose_versions(_config(["0.33.0"]), {"0.33.0": ("2026-11-02", 4)})
    assert decision["chosen"] is None
    assert decision["fallback_used"] is True
    assert "under the 14-day minimum" in decision["candidates"][0]["reason"]


def test_the_newest_eligible_release_wins_and_names_the_torch(monkeypatch) -> None:
    pins = {"0.33.0": "2.14.0", "0.32.0": "2.13.0", "0.31.0": "2.13.0"}
    monkeypatch.setattr(
        "channels_v2.wp_env.resolve_torch_pin",
        lambda version, python_version="3.12": (pins[version], "resolved"),
    )
    decision = choose_versions(
        _config(["0.33.0", "0.32.0", "0.31.0"]),
        {
            "0.33.0": ("2026-11-02", 4),
            "0.32.0": ("2026-10-18", 19),
            "0.31.0": ("2026-10-05", 32),
        },
    )
    assert decision["chosen"]["vllm_version"] == "0.32.0"
    # The rule's whole point: torch is whatever that release pins, not the newest.
    assert decision["chosen"]["torch_version"] == "2.13.0"


def test_a_candidate_absent_from_the_index_is_recorded_not_chosen(monkeypatch) -> None:
    monkeypatch.setattr(
        "channels_v2.wp_env.resolve_torch_pin",
        lambda version, python_version="3.12": ("2.13.0", "resolved"),
    )
    decision = choose_versions(_config(["0.99.0"]), {})
    assert decision["candidates"][0]["reason"] == "not on the index"
    assert decision["fallback_used"] is True


def test_an_unresolvable_pin_keeps_its_diagnostic(monkeypatch) -> None:
    """The three ways a pin can come back empty are not interchangeable.

    Reading them all as "no torch pin exists" is the bug that sent the first run
    of this function to the fallback stack for all six candidates.
    """
    monkeypatch.setattr(
        "channels_v2.wp_env.resolve_torch_pin",
        lambda version, python_version="3.12": (None, "resolver exited 2: boom"),
    )
    decision = choose_versions(_config(["0.32.0"]), {"0.32.0": ("2026-10-18", 19)})
    assert decision["candidates"][0]["reason"] == "resolver exited 2: boom"
    assert decision["chosen"] is None


def test_the_rule_text_names_the_reason_not_just_the_rule() -> None:
    decision = choose_versions(_config([]), {})
    assert "compiled against one exact torch" in decision["rule"]


# --------------------------------------------------------------------------- #
# The v1 golden counts
# --------------------------------------------------------------------------- #

_V1_RECORD = {
    "schema_version": "4.2",
    "family_a": {
        "arm-x": {
            "buckets": {
                "after tool": {"n": 10, "raw_present": 0},
                "step 0": {"n": 2, "raw_present": 0},
            }
        },
    },
    "family_b": {
        "arm-x": {"buckets": {"after tool": {"n": 5, "raw_present": 0}}},
        "arm-y": {"buckets": {"after tool": {"n": 7, "raw_present": 7}}},
    },
}


def test_a_bucket_count_pools_the_task_families() -> None:
    """Every v1 headline number pools families, as check_paper_numbers.py does."""
    assert _v1_count(_V1_RECORD, "arm-x", "bucket:after tool", "n") == 15


def test_a_whole_channel_count_sums_every_bucket_and_family() -> None:
    assert _v1_count(_V1_RECORD, "arm-x", "whole", "n") == 17


def test_a_missing_arm_is_none_not_zero() -> None:
    """For a record whose headline numbers are zeros, 0 would hide a broken path."""
    assert _v1_count(_V1_RECORD, "arm-absent", "whole", "raw_present") is None
    assert _v1_count(_V1_RECORD, "arm-x", "bucket:no such bucket", "n") is None


def test_the_schema_version_key_is_not_mistaken_for_a_task_family() -> None:
    assert _v1_count(_V1_RECORD, "arm-x", "whole", "raw_present") == 0


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #


def test_probing_this_very_environment_reports_itself() -> None:
    import sys

    probe = probe_environment(Path(sys.prefix))
    assert probe.error is None, probe.error
    assert probe.python_version == ".".join(str(p) for p in sys.version_info[:3])
    assert probe.packages["pydantic"] is not None


def test_an_environment_without_torch_is_not_a_failed_probe() -> None:
    """The analysis environment has no torch on purpose; that is not an error."""
    import sys

    probe = probe_environment(Path(sys.prefix))
    assert probe.error is None
    if probe.torch_version is None:
        assert probe.torch_error is not None
        assert "torch" in probe.torch_error


def test_probing_a_directory_that_is_not_an_environment_records_the_error(
    tmp_path: Path,
) -> None:
    """An unreadable environment is reported, never omitted from the inventory."""
    probe = probe_environment(tmp_path)
    assert probe.error is not None
    assert probe.python_version is None


def test_discovery_finds_this_environment() -> None:
    """Both recognised shapes, rooted where this environment actually lives.

    The default roots (`~` and `~/ia_jo`) describe the GPU host. A CI runner
    checks the repository out at `/home/runner/work/<repo>/<repo>`, two levels
    below anything the defaults search, so asserting on the defaults there
    tested the runner's directory layout, not discovery. The search is rooted at
    the environment's parent (the `~/vllm-env` shape) and grandparent (the
    `<project>/.venv` shape) instead, which exercises the same code on any host.
    """
    import sys

    here = Path(sys.prefix).resolve()
    found = {
        path.resolve()
        for path in discover_environments([here.parent, here.parent.parent])
    }
    assert here in found


def test_default_discovery_covers_the_host_layout() -> None:
    """On the host the defaults are written for, they must find this environment."""
    import sys

    here = Path(sys.prefix).resolve()
    home = Path.home().resolve()
    within_reach = here.parent in (home, home / "ia_jo") or here.parent.parent in (
        home,
        home / "ia_jo",
    )
    if not within_reach:
        pytest.skip(f"{here} is outside the default roots' reach (not the GPU host)")
    found = {path.resolve() for path in discover_environments()}
    assert here in found


def test_blackwell_arch_is_the_name_the_checks_look_for() -> None:
    assert BLACKWELL_ARCH == "sm_120"


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #


def test_the_shipped_config_declares_every_golden_count_the_paper_quotes() -> None:
    config = load_config()
    quoted = {entry["paper_text"] for entry in config["v1_golden"]["counts"]}
    assert quoted == {"0 of 661", "667 of 667", "0 of 625", "421 of 421"}


def test_the_shipped_config_names_the_parsers_the_spec_requires() -> None:
    config = load_config()
    assert config["verification"]["reasoning_parser"] == "qwen3"
    assert config["verification"]["tool_call_parser"] == "hermes"


def test_load_config_raises_on_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.yaml")
