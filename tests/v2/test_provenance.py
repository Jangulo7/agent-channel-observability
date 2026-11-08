"""Run manifests: written before the work, finalised after, never half-populated."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from channels_v2.provenance import (
    CallTally,
    EnvironmentState,
    GitState,
    HardwareState,
    Manifest,
    open_manifest,
    sha256_file,
    sha256_text,
    utc_now,
)


def test_utc_now_is_utc_and_second_resolution() -> None:
    stamp = utc_now()
    assert stamp.endswith("Z")
    assert len(stamp) == len("2026-11-07T15:00:00Z")


def test_sha256_text_matches_a_known_digest() -> None:
    # The empty string's SHA-256 is a published constant, so this pins the format
    # (the `sha256:` prefix) as well as the algorithm.
    assert sha256_text("") == (
        "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


def test_sha256_file_matches_sha256_text(tmp_path: Path) -> None:
    target = tmp_path / "x.txt"
    target.write_text("661", encoding="utf-8")
    assert sha256_file(target) == sha256_text("661")


def test_open_manifest_writes_a_running_manifest_before_any_work(
    tmp_path: Path,
) -> None:
    """A killed run must leave evidence it started; that is why this writes early."""
    manifest = open_manifest("wp-test", "a test run", tmp_path)
    written = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert written["status"] == "running"
    assert written["work_package"] == "wp-test"
    assert written["finished_utc"] is None
    assert manifest.run_id.startswith("wp-test-")


def test_finalise_stamps_the_end_and_the_status(tmp_path: Path) -> None:
    manifest = open_manifest("wp-test", "a test run", tmp_path)
    manifest.finalise("complete")
    written = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert written["status"] == "complete"
    assert written["finished_utc"] is not None


def test_a_failed_run_is_recorded_as_failed_not_absent(tmp_path: Path) -> None:
    manifest = open_manifest("wp-test", "a test run", tmp_path)
    manifest.finalise("failed")
    written = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert written["status"] == "failed"


def test_outcome_categories_always_sum_to_the_call_count() -> None:
    """Ground rule 7: every call lands in exactly one category, nothing is dropped."""
    manifest = _bare_manifest()
    manifest.record_outcome("grader", "ok", 7)
    manifest.record_outcome("grader", "api_error", 2)
    manifest.record_outcome("grader", "parse_error", 1)
    tally = manifest.tallies["grader"]
    assert tally.calls == 10
    assert sum(tally.outcomes.values()) == tally.calls


def test_providers_observed_are_counted_per_endpoint() -> None:
    manifest = _bare_manifest()
    manifest.record_provider("probe", "DeepInfra", 4)
    manifest.record_provider("probe", "Phala")
    assert manifest.tallies["probe"].providers_observed == {"DeepInfra": 4, "Phala": 1}


def test_total_cost_sums_across_endpoints() -> None:
    manifest = _bare_manifest()
    manifest.tally("a").cost_usd = 0.125
    manifest.tally("b").cost_usd = 0.375
    assert manifest.total_cost_usd() == 0.5


def test_a_manifest_without_a_path_refuses_to_write() -> None:
    with pytest.raises(ValueError, match="no path"):
        _bare_manifest().write()


def test_header_names_carry_no_values() -> None:
    """Ground rule 8: a header value can carry a key, so only names are recorded."""
    assert "value" not in str(Manifest.model_fields["header_names"].annotation)
    field = Manifest.model_fields["header_names"]
    assert field.default == ()


def test_environment_state_reports_absent_packages_as_absent() -> None:
    state = EnvironmentState.observe(tracked=("definitely-not-a-real-package",))
    assert state.packages["definitely-not-a-real-package"] == "absent"


def test_environment_state_records_the_torch_cuda_build() -> None:
    """`2.13.0+cu128` and `+cu130` are different binaries, so both are recorded."""
    state = EnvironmentState.observe(tracked=())
    assert "torch.version.cuda" in state.packages
    assert "torch.cuda.arch_list" in state.packages


def test_git_state_never_raises_and_reports_dirtiness() -> None:
    state = GitState.observe()
    assert state.dirty is None or isinstance(state.dirty, bool)
    if state.dirty:
        assert state.dirty_paths


def test_hardware_state_never_raises() -> None:
    state = HardwareState.observe()
    assert state.kernel


def test_call_tally_defaults_are_zero() -> None:
    tally = CallTally()
    assert (tally.calls, tally.cost_usd, tally.outcomes) == (0, 0.0, {})


def _bare_manifest() -> Manifest:
    """A manifest with no path, for testing the pure accounting methods."""
    return Manifest(
        run_id="t",
        work_package="wp-test",
        description="d",
        started_utc=utc_now(),
        git=GitState(commit=None),
        environment=EnvironmentState(
            python_version="3.12.3", python_executable="x", platform="y"
        ),
        hardware=HardwareState(),
    )


def test_repo_relative_handles_a_path_typed_on_a_command_line() -> None:
    """The case that broke three scripts after their work was done: a relative
    path is not "already relative" to `Path.relative_to` — it raises."""
    from channels_v2.provenance import REPO_ROOT, repo_relative

    assert repo_relative("results/v2/wp3/record.json") == Path(
        "results/v2/wp3/record.json"
    )
    assert repo_relative(REPO_ROOT / "results" / "v2") == Path("results/v2")


def test_repo_relative_leaves_a_path_outside_the_repository_alone() -> None:
    """Writing to a scratch directory is legitimate, and its absolute path is
    the right thing to print there."""
    from channels_v2.provenance import repo_relative

    outside = Path("/tmp/somewhere/else.json")
    assert repo_relative(outside) == outside


def test_repo_relative_never_raises_on_anything_a_cli_can_produce() -> None:
    from channels_v2.provenance import REPO_ROOT, repo_relative

    for candidate in (".", "..", "/", "relative/path", str(REPO_ROOT), "~"):
        assert isinstance(repo_relative(candidate), Path), candidate
