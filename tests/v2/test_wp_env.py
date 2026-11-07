"""The WP-ENV CLI's wiring: merge semantics, step selection, and the smoke venv."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]


def _cli() -> Any:
    """Import `scripts/v2/wp_env.py` as a module.

    Loaded by path because `scripts/` is deliberately not a package: the spec
    wants thin CLIs there and the logic in `src/`, so there is no import path to
    reach them by name.
    """
    spec = importlib.util.spec_from_file_location(
        "wp_env_cli", REPO / "scripts" / "v2" / "wp_env.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- #
# Merge semantics
# --------------------------------------------------------------------------- #


def test_a_partial_run_merges_into_the_existing_record(tmp_path: Path) -> None:
    """`--step freeze` alone used to delete the inventory, decision and battery.

    A step that produces three lines of output must not silently erase the
    evidence from the step that took twenty minutes.
    """
    cli = _cli()
    target = tmp_path / "record.json"
    target.write_text(
        json.dumps({"record_type": "wp_env", "inventory": {"summary": {"x": 1}}}),
        encoding="utf-8",
    )
    existing = cli._existing_record(target)
    assert existing["inventory"]["summary"]["x"] == 1


def test_a_missing_record_merges_into_an_empty_mapping(tmp_path: Path) -> None:
    assert _cli()._existing_record(tmp_path / "absent.json") == {}


def test_a_corrupt_record_is_treated_as_absent(tmp_path: Path) -> None:
    """A file that cannot be parsed is not evidence, so it does not block a rerun."""
    target = tmp_path / "record.json"
    target.write_text("{not json", encoding="utf-8")
    assert _cli()._existing_record(target) == {}


def test_a_json_array_is_treated_as_absent(tmp_path: Path) -> None:
    target = tmp_path / "record.json"
    target.write_text("[1, 2, 3]", encoding="utf-8")
    assert _cli()._existing_record(target) == {}


# --------------------------------------------------------------------------- #
# Which environment the smoke model runs in
# --------------------------------------------------------------------------- #


class _Candidate:
    def __init__(self, venv: Path, built: bool) -> None:
        self.venv = venv
        self.built = built


def test_the_smoke_model_runs_in_the_chosen_environment(tmp_path: Path) -> None:
    """Certifying the parsers in an environment WP3 does not use certifies nothing."""
    cli = _cli()
    selection = {"chosen": {"venv": ".venv-v2-vllm-0.30"}}
    chosen = cli._smoke_environment(selection, [_Candidate(tmp_path / "a", True)])
    assert chosen is not None
    assert chosen.name == ".venv-v2-vllm-0.30"


def test_without_a_chosen_environment_the_first_built_one_is_used(
    tmp_path: Path,
) -> None:
    cli = _cli()
    candidates = [_Candidate(tmp_path / "a", False), _Candidate(tmp_path / "b", True)]
    assert cli._smoke_environment(None, candidates) == tmp_path / "b"


def test_with_nothing_built_there_is_no_smoke_environment(tmp_path: Path) -> None:
    """None rather than a guessed path, so the caller records a skip."""
    cli = _cli()
    assert cli._smoke_environment({}, [_Candidate(tmp_path / "a", False)]) is None
    assert cli._smoke_environment(None, []) is None


# --------------------------------------------------------------------------- #
# Secrets
# --------------------------------------------------------------------------- #


def test_load_dotenv_returns_names_never_values(tmp_path: Path) -> None:
    """Ground rule 8. A caller must not be able to log a value by accident."""
    cli = _cli()
    env = tmp_path / ".env"
    env.write_text(
        "# a comment\nOPENAI_API_KEY=sk-proj-" + "a" * 48 + "\n"
        "EMPTY=\nPLACEHOLDER=<fill me in>\nnot a pair\n",
        encoding="utf-8",
    )
    names = cli.load_dotenv(env)
    assert names == ["OPENAI_API_KEY"]
    assert all("sk-" not in name for name in names)


def test_load_dotenv_skips_placeholders_and_blanks(tmp_path: Path) -> None:
    cli = _cli()
    env = tmp_path / ".env"
    env.write_text("A=\nB=<unset>\nC=real-value-here\n", encoding="utf-8")
    assert cli.load_dotenv(env) == ["C"]


def test_load_dotenv_on_a_missing_file_is_empty(tmp_path: Path) -> None:
    assert _cli().load_dotenv(tmp_path / "nope") == []


def test_an_existing_environment_variable_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shell override must be possible without editing .env."""
    import os

    cli = _cli()
    monkeypatch.setenv("SOME_V2_KEY", "from-the-shell")
    env = tmp_path / ".env"
    env.write_text("SOME_V2_KEY=from-the-file\n", encoding="utf-8")
    cli.load_dotenv(env)
    assert os.environ["SOME_V2_KEY"] == "from-the-shell"


# --------------------------------------------------------------------------- #
# Dry run
# --------------------------------------------------------------------------- #


def test_dry_run_makes_no_calls_and_writes_no_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Engineering rule 6: every script supports --dry-run."""
    cli = _cli()
    assert cli.main(["--dry-run", "--out-dir", str(tmp_path)]) == 0
    assert not list(tmp_path.iterdir())
    out = capsys.readouterr().out
    assert "no calls made, no record written" in out
    assert "cost estimate" in out


# --------------------------------------------------------------------------- #
# The battery-downgrade guard
# --------------------------------------------------------------------------- #


class _Args:
    """The subset of the CLI namespace the guard reads."""

    def __init__(
        self,
        skip_target_model: bool = False,
        skip_apis: bool = False,
        replace_battery: bool = False,
    ) -> None:
        self.skip_target_model = skip_target_model
        self.skip_apis = skip_apis
        self.replace_battery = replace_battery


def _record_with_passes(n: int) -> dict[str, object]:
    return {"battery": {"summary": {"pass": n, "fail": 0, "skipped": 0, "blocking": 0}}}


def test_a_skipping_run_is_refused_when_it_would_replace_a_fuller_battery() -> None:
    """The regression: an API-only re-run turned a 38-pass record into 36.

    The battery is one object per run and cannot be merged, so a convenience flag
    silently deleted the target-model rows from a published record.
    """
    refusal = _cli()._battery_downgrade(
        _record_with_passes(38), _Args(skip_apis=True)
    )
    assert refusal is not None
    assert "38 passing checks" in refusal
    assert "--skip-apis" in refusal
    assert "--replace-battery" in refusal


def test_a_full_run_is_never_refused() -> None:
    assert _cli()._battery_downgrade(_record_with_passes(38), _Args()) is None


def test_a_skipping_run_is_allowed_when_there_is_no_battery_yet() -> None:
    cli = _cli()
    assert cli._battery_downgrade({}, _Args(skip_target_model=True)) is None
    assert cli._battery_downgrade(_record_with_passes(0), _Args(skip_apis=True)) is None


def test_the_override_is_honoured_when_asked_for_explicitly() -> None:
    refusal = _cli()._battery_downgrade(
        _record_with_passes(38), _Args(skip_apis=True, replace_battery=True)
    )
    assert refusal is None


def test_the_refusal_names_every_skip_flag_in_play() -> None:
    refusal = _cli()._battery_downgrade(
        _record_with_passes(38), _Args(skip_apis=True, skip_target_model=True)
    )
    assert refusal is not None
    assert "--skip-apis" in refusal
    assert "--skip-target-model" in refusal
