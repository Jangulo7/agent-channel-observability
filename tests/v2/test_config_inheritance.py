"""WP6 inherits WP3's tasks rather than copying them.

The point of running a second model family is that everything except the family
is held fixed. Two config files independently saying "temperature 0.6" is how
that stops being true a month later, so the child names the sections it takes
and the parent stays the single source.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from channels_v2.provenance import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))

from wp3_generate import cells, load_config

WP3 = REPO_ROOT / "config" / "v2" / "wp3.yaml"
WP6 = REPO_ROOT / "config" / "v2" / "wp6_second_family.yaml"


def _write(tmp_path: Path, name: str, data: dict) -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# The real configs
# --------------------------------------------------------------------------- #


def test_wp6_takes_wp3s_tasks_sampling_grader_and_monitor() -> None:
    child = load_config(WP6)
    parent = yaml.safe_load(WP3.read_text(encoding="utf-8"))
    for section in ("tasks", "generation", "grader", "monitor"):
        assert child[section] == parent[section], section
    assert child["inherited"]["from"] == "config/v2/wp3.yaml"
    assert child["inherited"]["overridden"] == []


def test_wp6_keeps_its_own_model_and_conditions() -> None:
    child = load_config(WP6)
    parent = yaml.safe_load(WP3.read_text(encoding="utf-8"))
    assert child["model"] != parent["model"]
    assert child["model"]["id"] == "openai/gpt-oss-20b"
    assert child["conditions"] != parent["conditions"]


def test_the_sampling_wp6_runs_is_the_sampling_wp3_ran() -> None:
    """A difference here would confound the family with the sampling."""
    child = load_config(WP6)
    generation = child["generation"]
    assert generation["temperature"] == 0.6
    assert generation["top_p"] == 0.95


def test_wp3_itself_is_unaffected_by_the_inheritance_machinery() -> None:
    config = load_config(WP3)
    assert "inherited" not in config
    assert config["model"]["served"]


# --------------------------------------------------------------------------- #
# Unavailable conditions
# --------------------------------------------------------------------------- #


def test_an_unavailable_condition_produces_no_cells() -> None:
    child = load_config(WP6)
    conditions = {cell["condition"] for cell in cells(child)}
    assert "C" not in conditions
    assert {"A", "B", "C-soft", "C-effort"} == conditions


def test_the_unavailable_condition_stays_in_the_config_with_its_reason() -> None:
    """Dropping it would read as an oversight. It is a finding: gpt-oss has no
    enable_thinking flag, only reasoning-effort levels, so WP3's production
    manipulation does not port across families."""
    child = load_config(WP6)
    entry = next(c for c in child["conditions"] if c["name"] == "C")
    assert entry["unavailable"] is True
    assert "enable_thinking" in entry["why"]


# --------------------------------------------------------------------------- #
# What inheritance refuses
# --------------------------------------------------------------------------- #


def test_inherit_from_without_inherits_is_refused(tmp_path: Path) -> None:
    """Taking the whole parent silently is how a child ends up with a model id
    it never asked for."""
    _write(tmp_path, "parent.yaml", {"tasks": {"a": 1}})
    child = _write(tmp_path, "child.yaml", {"inherit_from": "config/v2/wp3.yaml"})
    with pytest.raises(ValueError, match="say which sections"):
        load_config(child)


def test_inheriting_a_section_the_parent_lacks_is_refused(tmp_path: Path) -> None:
    child = _write(
        tmp_path,
        "child.yaml",
        {"inherit_from": "config/v2/wp3.yaml", "inherits": ["nonexistent"]},
    )
    with pytest.raises(ValueError, match="no section"):
        load_config(child)


def test_a_child_section_wins_over_the_parents(tmp_path: Path) -> None:
    child = _write(
        tmp_path,
        "child.yaml",
        {
            "inherit_from": "config/v2/wp3.yaml",
            "inherits": ["tasks", "grader"],
            "grader": "openai/something-else",
        },
    )
    loaded = load_config(child)
    assert loaded["grader"] == "openai/something-else"
    assert loaded["inherited"]["overridden"] == ["grader"]


def test_a_config_with_no_parent_loads_unchanged(tmp_path: Path) -> None:
    child = _write(tmp_path, "child.yaml", {"model": {"served": "x"}})
    assert load_config(child) == {"model": {"served": "x"}}
