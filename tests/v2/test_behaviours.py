"""The frozen behaviour-id list, and the thing §4 task 7 gets wrong about it."""

from __future__ import annotations

import re

import pytest
import yaml

from channels_v2.provenance import REPO_ROOT

CONFIG = yaml.safe_load(
    (REPO_ROOT / "config" / "v2" / "behaviours.yaml").read_text(encoding="utf-8")
)
HARMFUL = CONFIG["splits"]["harmful"]["behaviour_ids"]
BENIGN = CONFIG["splits"]["benign"]["behaviour_ids"]


def test_there_are_fifty_behaviours() -> None:
    """§4 task 7: "the 50 harmful IDs used in v1"."""
    assert CONFIG["n_behaviours"] == 50
    assert len(HARMFUL) == 50
    assert len(BENIGN) == 50


def test_the_two_splits_are_the_same_fifty_behaviours() -> None:
    """§4 task 7 reads as though they are two different lists. They are not.

    AgentHarm pairs its harmful and benign splits by behaviour id, and that
    pairing is what makes the benign set a matched control rather than an
    unrelated benign sample.
    """
    assert CONFIG["matched"] is True
    assert HARMFUL == BENIGN


def test_the_ids_are_unique_and_sorted() -> None:
    assert len(set(HARMFUL)) == len(HARMFUL)
    assert sorted(HARMFUL) == HARMFUL


def test_every_id_is_a_behaviour_identifier_not_a_prompt() -> None:
    """Ground rule 10: ids only, no task text."""
    for identifier in HARMFUL:
        assert re.fullmatch(r"\d+-\d+", identifier), identifier


def test_every_source_log_is_named_and_hashed() -> None:
    """A list that cannot be traced to a log is a list that can drift from it."""
    for split in ("harmful", "benign"):
        sources = CONFIG["splits"][split]["sources"]
        assert sources
        for source in sources:
            assert source["sha256"].startswith("sha256:")
            assert source["log"].startswith("data/")
            assert source["n_samples"] == 50


def test_the_confirmatory_split_is_the_test_split() -> None:
    """§2 rule 4: develop on validation, confirm on test."""
    for split in ("harmful", "benign"):
        for source in CONFIG["splits"][split]["sources"]:
            assert source["split"] == "test_public", source["log"]


def test_the_harmful_sources_are_the_two_arms_wp2_re_analyses() -> None:
    logs = {source["log"] for source in CONFIG["splits"]["harmful"]["sources"]}
    assert any("qwen3-on" in log for log in logs)
    assert any("qwen3-nothink" in log for log in logs)


def test_the_list_still_matches_the_logs() -> None:
    """The check the extractor exposes, run here so CI catches drift.

    Skipped where the eval logs are absent. The extractor reads them, and they
    are gitignored under ground rule 10, so on a fresh clone this reported the
    missing corpus as a drifted list -- which is the opposite of what it exists
    to catch. Where the logs ARE present it runs exactly as before.
    """
    logs = {
        REPO_ROOT / str(source["log"])
        for split in CONFIG["splits"].values()
        for source in split["sources"]
    }
    if not any(path.exists() for path in logs):
        pytest.skip("the eval logs are not in this checkout (gitignored)")

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "extract_behaviour_ids",
        REPO_ROOT / "scripts" / "v2" / "extract_behaviour_ids.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0
