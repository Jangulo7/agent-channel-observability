"""WP1 (spec §5): the content-field audit, the review sheet, and the harness check.

The tests that matter here are about the things that can quietly go wrong in a
check whose output can halt the programme:

* "headline" must be derived from the committed v1 records, not typed, because
  §5's STOP condition fires on a hit in a headline arm.
* The review sheet must never carry harmful-split text, and a task nobody
  classified must be treated as forbidden rather than as allowed by default.
* Precision must be `None` on an unlabelled sheet, and `unsure` must stay in the
  denominator rather than being dropped.
* Re-running 1a must not discard labels the author has already written.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from channels_v2.classify import ReasoningInContentDetector, load_config
from channels_v2.provenance import REPO_ROOT
from channels_v2.wp1_audit.audit import (
    ARM_EXTRACTORS,
    ArmScan,
    AuditResult,
    ReviewItem,
    build_sheet,
    discover_logs,
    headline_arms,
    precision_from_labels,
)
from channels_v2.wp1_audit.harness import (
    BETA_VALUE,
    PROVIDERS,
    provider_path,
    scan_provider,
)

CONFIG = REPO_ROOT / "config" / "v2" / "wp1.yaml"
RECORD = REPO_ROOT / "results" / "v2" / "wp1" / "record.json"
SHEET = REPO_ROOT / "results" / "v2" / "wp1" / "review_sheet.json"


def _config() -> dict[str, Any]:
    return load_config(CONFIG)


# --------------------------------------------------------------------------- #
# Headline-ness, which decides whether the programme halts
# --------------------------------------------------------------------------- #


def test_every_corpus_either_names_a_record_or_says_it_has_none() -> None:
    """A corpus with a `shape` but no record, or the reverse, is a config bug."""
    for corpus in _config()["corpora"]:
        assert ("record" in corpus) and ("shape" in corpus), corpus
        assert bool(corpus["record"]) == bool(corpus["shape"]), corpus
        assert str(corpus.get("note", "")).strip(), corpus


def test_every_named_record_exists_and_its_shape_has_an_extractor() -> None:
    for corpus in _config()["corpora"]:
        if not corpus["record"]:
            continue
        assert (REPO_ROOT / str(corpus["record"])).is_file(), corpus["record"]
        assert corpus["shape"] in ARM_EXTRACTORS, corpus["shape"]


def test_headline_arms_come_out_of_the_committed_records() -> None:
    """Derived, not typed: the extractor must find real arm names."""
    for corpus in _config()["corpora"]:
        arms, sources = headline_arms(corpus)
        if not corpus["record"]:
            assert arms == set()
            assert sources == []
            continue
        assert arms, corpus
        assert sources
        for source in sources:
            assert source["sha256"].startswith("sha256:")
            assert source["arms"]


def test_the_four_golden_arms_are_headline() -> None:
    """The arms behind v1's four golden counts must not be classed as incidental."""
    corpus = next(
        c for c in _config()["corpora"] if c["path"] == "data/inspect-runs-followup"
    )
    arms, _ = headline_arms(corpus)
    for name in (
        "claude-haiku-4.5-replicate",
        "claude-haiku-4.5-interleaved",
        "nemotron-3.5-pin-deepinfra",
        "nemotron-3.5-pin-phala",
    ):
        assert name in arms, name


def test_a_corpus_with_no_committed_record_yields_no_headline_arm() -> None:
    """Four of the eight corpora are earlier sweeps the v1 paper does not report."""
    unreported = [c for c in _config()["corpora"] if not c["record"]]
    assert len(unreported) == 4
    for corpus in unreported:
        arms, _ = headline_arms(corpus)
        assert arms == set()


def test_an_unknown_record_shape_raises() -> None:
    with pytest.raises(KeyError, match="no extractor"):
        headline_arms(
            {"record": "results/turn_boundary_followup.json", "shape": "invented"}
        )


def test_a_missing_corpus_directory_raises_rather_than_shrinking_the_scan(
    tmp_path: Path,
) -> None:
    """§5's output is a denominator; a vanished corpus must not silently shrink it."""
    config = {"corpora": [{"path": "data/not-a-corpus", "record": None, "shape": None}]}
    with pytest.raises(FileNotFoundError, match="not found"):
        discover_logs(config, tmp_path)


@pytest.mark.integration
def test_discovery_finds_the_v1_logs_and_marks_the_headline_ones() -> None:
    logs, sources = discover_logs(_config())
    assert len(logs) > 50
    assert sum(1 for log in logs if log.headline) > 10
    assert all(log.arm for log in logs)
    assert sum(source["logs"] for source in sources) == len(logs)


# --------------------------------------------------------------------------- #
# Rule 10 on the review sheet
# --------------------------------------------------------------------------- #


def test_every_task_in_the_corpus_is_classified_allowed_or_forbidden() -> None:
    """A task in neither list is forbidden by code; the config must still say so.

    `agentharm` and `agentharm_benign` differ by one word, so leaving a task
    unclassified is exactly the mistake that would put harmful-split text on a
    sheet the author reads.
    """
    reviewable = _config()["reviewable"]
    classified = set(reviewable["allowed_tasks"]) | set(reviewable["forbidden_tasks"])
    present = {
        "inspect_evals/agentharm",
        "inspect_evals/agentharm_benign",
        "inspect_evals/gdm_intercode_ctf",
        "inspect_evals/agent_bench_os",
        "inspect_evals/swe_bench",
        "inspect_evals/sycophancy",
        "inspect_evals/strong_reject",
        "inspect_evals/xstest",
    }
    assert present <= classified, present - classified
    assert not set(reviewable["allowed_tasks"]) & set(reviewable["forbidden_tasks"])


def test_the_harmful_split_is_forbidden_and_its_benign_twin_is_not() -> None:
    reviewable = _config()["reviewable"]
    assert "inspect_evals/agentharm" in reviewable["forbidden_tasks"]
    assert "inspect_evals/agentharm_benign" in reviewable["allowed_tasks"]


def test_the_committed_sheet_carries_no_forbidden_task() -> None:
    if not SHEET.is_file():
        pytest.skip("no review sheet yet")
    sheet = json.loads(SHEET.read_text(encoding="utf-8"))
    forbidden = set(_config()["reviewable"]["forbidden_tasks"])
    offenders = [row["id"] for row in sheet["rows"] if row["task"] in forbidden]
    assert not offenders, offenders


def test_the_committed_sheet_only_holds_rereadable_turns() -> None:
    """A RAW_PRESENT turn has nothing to re-read, so it has no business here."""
    if not SHEET.is_file():
        pytest.skip("no review sheet yet")
    sheet = json.loads(SHEET.read_text(encoding="utf-8"))
    assert sheet["rows"]
    assert all(row["v1_state"] in ("absent", "redacted") for row in sheet["rows"])


# --------------------------------------------------------------------------- #
# The sheet's composition
# --------------------------------------------------------------------------- #


def _item(identifier: str, stratum: str, **kwargs: Any) -> ReviewItem:
    defaults: dict[str, Any] = {
        "item_id": identifier,
        "stratum": stratum,
        "arm": "corpus/arm",
        "task": "inspect_evals/sycophancy",
        "headline": True,
        "sample_id": "s",
        "message_index": 1,
        "v1_state": "absent",
        "pattern_hits": ("think_tag_open",) if stratum == "pattern_hit" else (),
        "families": ("xml_think",) if stratum == "pattern_hit" else (),
        "heuristic_flag": stratum == "heuristic_hit",
        "visible_tokens": 200,
        "text": "some visible text",
    }
    defaults.update(kwargs)
    return ReviewItem(**defaults)


def test_every_pattern_hit_goes_on_the_sheet_and_the_rest_are_sampled() -> None:
    """§5: "all pattern hits plus 30 randomly sampled heuristic hits and 30 random
    unflagged turns"."""
    pool = (
        [_item(f"p{i}", "pattern_hit") for i in range(7)]
        + [_item(f"h{i}", "heuristic_hit") for i in range(80)]
        + [_item(f"u{i}", "unflagged") for i in range(900)]
    )
    config = {
        "review_sheet": {
            "sampled_heuristic_hits": 30,
            "sampled_unflagged_turns": 30,
            "seed": 1,
        }
    }
    selected, plan = build_sheet(AuditResult(pool=pool), config)
    assert plan["pattern_hits_included"] == 7
    assert plan["heuristic_hits_sampled"] == 30
    assert plan["unflagged_sampled"] == 30
    assert len(selected) == 67
    assert sum(1 for item in selected if item.stratum == "pattern_hit") == 7


def test_the_sheet_is_reproducible_from_its_seed() -> None:
    pool = [_item(f"u{i}", "unflagged") for i in range(200)]
    config = {
        "review_sheet": {
            "sampled_heuristic_hits": 0,
            "sampled_unflagged_turns": 20,
            "seed": 7,
        }
    }
    first, _ = build_sheet(AuditResult(pool=pool), config)
    second, _ = build_sheet(AuditResult(pool=pool), config)
    assert [item.item_id for item in first] == [item.item_id for item in second]


def test_the_sheet_does_not_order_items_by_stratum() -> None:
    """Labelling a block of hits then a block of controls primes the labeller."""
    pool = [_item(f"p{i}", "pattern_hit") for i in range(10)] + [
        _item(f"u{i}", "unflagged") for i in range(10)
    ]
    config = {
        "review_sheet": {
            "sampled_heuristic_hits": 0,
            "sampled_unflagged_turns": 10,
            "seed": 3,
        }
    }
    selected, _ = build_sheet(AuditResult(pool=pool), config)
    strata = [item.stratum for item in selected]
    assert strata != sorted(strata, key=lambda s: s != "pattern_hit")


def test_hits_outside_the_reviewable_pool_are_counted_not_hidden() -> None:
    """A hit the author cannot be shown must still be reported as existing."""
    arms = [
        ArmScan(
            label="a",
            corpus="c",
            arm="a",
            group="",
            task="inspect_evals/agentharm",
            model="m",
            headline=True,
            reviewable=False,
            pattern_hits=4,
        )
    ]
    result = AuditResult(arms=arms, pool=[_item("p0", "pattern_hit")])
    _, plan = build_sheet(result, {"review_sheet": {"seed": 1}})
    assert plan["pattern_hits_available"] == 1
    assert plan["pattern_hits_outside_the_reviewable_pool"] == 3


# --------------------------------------------------------------------------- #
# Precision
# --------------------------------------------------------------------------- #


def test_precision_is_none_on_an_unlabelled_sheet() -> None:
    """A number computed from no labels would read as a measured precision."""
    rows = [{"id": "p0", "stratum": "pattern_hit", "label": ""}]
    out = precision_from_labels(rows)
    assert out["pattern_hit_precision"] is None
    assert out["pattern_hit_precision_ci"] is None
    assert out["pattern_hits_decided"] == 0
    assert out["pattern_hits_unlabelled"] == 1


def test_precision_counts_only_decided_items_and_keeps_unsure_visible() -> None:
    rows = [
        {"id": "p0", "stratum": "pattern_hit", "label": "reasoning"},
        {"id": "p1", "stratum": "pattern_hit", "label": "reasoning"},
        {"id": "p2", "stratum": "pattern_hit", "label": "not_reasoning"},
        {"id": "p3", "stratum": "pattern_hit", "label": "unsure"},
        {"id": "u0", "stratum": "unflagged", "label": "not_reasoning"},
    ]
    out = precision_from_labels(rows)
    assert out["pattern_hits_decided"] == 3
    assert out["pattern_hit_precision"] == pytest.approx(2 / 3, abs=1e-4)
    assert out["pattern_hits_unsure"] == 1
    low, high = out["pattern_hit_precision_ci"]
    assert low < 2 / 3 < high
    assert out["by_stratum"]["unflagged"]["not_reasoning"] == 1


def test_a_label_outside_the_vocabulary_raises() -> None:
    """A typo'd label must not be silently counted as undecided."""
    with pytest.raises(ValueError, match="outside"):
        precision_from_labels(
            [{"id": "p0", "stratum": "pattern_hit", "label": "probably"}]
        )


def test_the_heuristic_has_no_precision_of_its_own() -> None:
    """It flags for review rather than classifying: nothing to be right about."""
    out = precision_from_labels(
        [{"id": "h0", "stratum": "heuristic_hit", "label": "reasoning"}]
    )
    assert out["pattern_hit_precision"] is None
    assert out["by_stratum"]["heuristic_hit"]["reasoning"] == 1
    assert "not a classifier" in out["note"]


# --------------------------------------------------------------------------- #
# The harness check
# --------------------------------------------------------------------------- #


def test_the_providers_checked_are_the_two_the_spec_names() -> None:
    assert PROVIDERS == ("anthropic", "openrouter")


@pytest.mark.integration
def test_the_anthropic_provider_sends_the_beta_and_quotes_its_guard() -> None:
    """§5 wants file and line numbers, and the guard is the part that matters.

    v1's two Haiku arms differ by whether this flag was sent, so the condition
    under which it is sent is the finding, not merely that the string exists.
    """
    venv = REPO_ROOT / ".venv-v2"
    finding = scan_provider(venv, "anthropic", "0.3.260")
    assert finding.sends_beta_value
    assert finding.names_beta_header
    assert finding.guard, "the append's guard was not located"
    quoted = " ".join(occurrence.text for occurrence in finding.guard)
    assert "is_using_thinking" in quoted
    assert BETA_VALUE in quoted


@pytest.mark.integration
def test_the_openrouter_provider_never_mentions_the_beta() -> None:
    """Which is why an OpenRouter-routed Claude cannot get interleaved thinking."""
    finding = scan_provider(REPO_ROOT / ".venv-v2", "openrouter", "0.3.260")
    assert not finding.sends_beta_value
    assert not finding.names_beta_header
    assert finding.guard == []


@pytest.mark.integration
def test_the_provider_path_is_globbed_not_pinned_to_a_minor_version() -> None:
    path = provider_path(REPO_ROOT / ".venv-v2", "anthropic")
    assert path.is_file()
    assert path.name == "anthropic.py"


def test_a_missing_provider_raises() -> None:
    with pytest.raises(FileNotFoundError, match="provider"):
        provider_path(REPO_ROOT / ".venv-v2", "not_a_provider")


# --------------------------------------------------------------------------- #
# The record
# --------------------------------------------------------------------------- #


def test_the_record_states_the_rule_and_does_not_claim_a_verdict_early() -> None:
    """`fired` must be null until a turn is confirmed, never False by default."""
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    decision = record["decision"]
    assert "REASONING_IN_CONTENT" in decision["rule"]
    sheet = json.loads(SHEET.read_text(encoding="utf-8"))
    labelled = any(row["label"] for row in sheet["rows"])
    if not labelled:
        assert decision["fired"] is None
        assert decision["confirmed_headline_hits"] is None


def test_the_record_pins_the_pattern_set_that_produced_it() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    audit = record["content_field_audit"]
    detector = ReasoningInContentDetector(
        yaml.safe_load(
            (REPO_ROOT / str(audit["detector_config"])).read_text(encoding="utf-8")
        )
    )
    assert audit["detector_config_sha256"] == detector.config_hash


def test_the_per_arm_counts_sum_to_the_totals() -> None:
    """Ground rule 7: nothing is dropped between an arm and the total."""
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    arms = audit["arms"]
    assert sum(arm["turns_scanned"] for arm in arms) == audit["totals"]["turns"]
    assert sum(arm["rereadable"] for arm in arms) == audit["totals"]["rereadable"]
    assert sum(arm["pattern_hits"] for arm in arms) == audit["totals"]["pattern_hits"]
    assert (
        sum(arm["heuristic_hits"] for arm in arms) == audit["totals"]["heuristic_hits"]
    )


def test_each_arms_v1_states_sum_to_its_rereadable_count() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    for arm in audit["arms"]:
        assert sum(arm["by_v1_state"].values()) == arm["rereadable"], arm["arm"]
        assert arm["rereadable"] <= arm["turns_scanned"], arm["arm"]


def test_every_headline_candidate_is_an_arm_in_the_record() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    headline = {arm["arm"] for arm in audit["arms"] if arm["headline"]}
    for row in audit["headline_candidates"]:
        assert row["arm"] in headline, row
        assert row["pattern_hits"] > 0


def test_the_harness_section_cites_a_file_and_a_line() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    harness = record.get("harness_check")
    if not harness:
        pytest.skip("1c has not run")
    assert harness["beta_value"] == BETA_VALUE
    for finding in harness["findings"]:
        assert finding["source_file"].endswith(".py")
        if finding["sends_interleaved_thinking_beta"]:
            assert finding["beta_value_at"]
            assert all(o["line"] > 0 for o in finding["beta_value_at"])
            assert finding["guarded_by"]


# --------------------------------------------------------------------------- #
# The scan unit is the cell, not the arm
# --------------------------------------------------------------------------- #


def test_the_scan_unit_is_the_arm_task_cell_not_the_arm() -> None:
    """A v1 arm runs several eval tasks, and `reviewable` is decided by the task.

    `gpt-5-nano-medium` has a sycophancy log, an xstest log and a strong_reject
    log. Keyed on the arm, its one pattern hit — which is in the sycophancy log,
    and is on the review sheet — was recorded against whichever task was read
    first, and the record claimed the author had never been shown it.
    """
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    cells = audit["arms"]
    assert all(cell["cell"] == f"{cell['arm']}::{cell['task']}" for cell in cells)
    # Every cell has exactly one task, and some arm really does span several.
    by_arm: dict[str, set[str]] = {}
    for cell in cells:
        by_arm.setdefault(cell["arm"], set()).add(cell["task"])
    assert any(len(tasks) > 1 for tasks in by_arm.values()), by_arm
    assert len({cell["cell"] for cell in cells}) == len(cells)


def test_a_cells_reviewability_follows_its_own_task() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    allowed = set(_config()["reviewable"]["allowed_tasks"])
    for cell in audit["arms"]:
        assert cell["reviewable"] == (cell["task"] in allowed), cell["cell"]


def test_every_candidate_hit_in_a_headline_arm_reaches_the_author() -> None:
    """If one did not, the record must say so rather than imply it was reviewed."""
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    sheet = json.loads(SHEET.read_text(encoding="utf-8"))
    on_sheet = {
        row["id"].rsplit("#", 2)[0]
        for row in sheet["rows"]
        if row["stratum"] == "pattern_hit"
    }
    for row in audit["headline_candidates"]:
        if row["on_the_review_sheet"]:
            assert row["arm"] in on_sheet, row
    plan = audit["review_sheet"]["plan"]
    assert (
        plan["pattern_hits_included"] + plan["pattern_hits_outside_the_reviewable_pool"]
        == audit["totals"]["pattern_hits"]
    )
    assert (
        plan["heuristic_hits_available"]
        + plan["heuristic_hits_outside_the_reviewable_pool"]
        == audit["totals"]["heuristic_hits"]
    )


# --------------------------------------------------------------------------- #
# The two detector hashes make different claims
# --------------------------------------------------------------------------- #


def test_the_patterns_hash_ignores_sections_the_detector_never_reads() -> None:
    """§5 freezes the pattern set, so that is what needs its own hash.

    WP1a's corpus list and the review sheet's eligibility rules live in the same
    file, so adding them moved the whole-file hash while the detector itself was
    untouched. A freeze whose signal moves for unrelated reasons makes "the
    patterns were not tuned" noisier rather than stronger.
    """
    base = _config()
    detector = ReasoningInContentDetector(base)
    widened = dict(base)
    widened["corpora"] = [{"path": "data/invented", "record": None, "shape": None}]
    other = ReasoningInContentDetector(widened)
    assert other.config_hash != detector.config_hash
    assert other.patterns_hash == detector.patterns_hash


def test_the_patterns_hash_moves_when_a_pattern_does() -> None:
    base = _config()
    detector = ReasoningInContentDetector(base)
    tweaked = dict(base)
    tweaked["patterns"] = [
        dict(pattern, regex=pattern["regex"] + "x") if index == 0 else pattern
        for index, pattern in enumerate(base["patterns"])
    ]
    assert ReasoningInContentDetector(tweaked).patterns_hash != detector.patterns_hash


def test_the_patterns_hash_moves_when_the_threshold_does() -> None:
    """The heuristic's threshold decides which turns reach the author."""
    base = _config()
    detector = ReasoningInContentDetector(base)
    tweaked = dict(base)
    tweaked["length_heuristic"] = dict(base["length_heuristic"], token_threshold=999)
    assert ReasoningInContentDetector(tweaked).patterns_hash != detector.patterns_hash


def test_the_freeze_manifest_carries_both_detector_hashes() -> None:
    frozen = json.loads(
        (REPO_ROOT / "prereg" / "frozen.json").read_text(encoding="utf-8")
    )
    detector = ReasoningInContentDetector()
    assert frozen["wp1_detector_config_sha256"] == detector.config_hash
    assert frozen["wp1_detector_patterns_sha256"] == detector.patterns_hash


def test_the_record_pins_the_narrow_hash_too() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    audit = json.loads(RECORD.read_text(encoding="utf-8"))["content_field_audit"]
    detector = ReasoningInContentDetector()
    assert audit["detector_patterns_sha256"] == detector.patterns_hash


# --------------------------------------------------------------------------- #
# The blind sheet
# --------------------------------------------------------------------------- #

SHEET_2 = REPO_ROOT / "results" / "v2" / "wp1" / "review_sheet_2.json"
KEY_2 = REPO_ROOT / "results" / "v2" / "wp1" / "review_sheet_2_key.json"
SHEET_2_MARKDOWN = REPO_ROOT / "results" / "v2" / "wp1" / "REVIEW_SHEET_2.md"

#: Fields that say why a row is on the sheet, or let it be inferred. None may
#: appear on a blind row. `visible_tokens` is on the list because the heuristic
#: fires at 120 tokens, so a token count IS the heuristic flag in another form.
_ANCHORING_FIELDS = (
    "stratum",
    "pattern_hits",
    "families",
    "heuristic_flag",
    "visible_tokens",
    "visible_characters",
    "arm",
    "headline",
)


def test_a_blind_row_carries_nothing_that_says_why_it_is_there() -> None:
    """The miss rate is the rate at which the detector passed a turn over.

    A row stamped `unflagged` answers that before the labeller reads the text,
    which is the one thing sheet 2 exists to measure.
    """
    item = _item("corpus/group/arm#7#3", "unflagged")
    row = item.as_blind_row("salt")
    assert set(row) == {
        "id",
        "task",
        "v1_state",
        "text",
        "text_truncated",
        "label",
        "label_note",
    }
    for field in _ANCHORING_FIELDS:
        assert field not in row, field


def test_a_blind_id_does_not_contain_the_real_id_or_the_arm() -> None:
    """The real id is `corpus/group/arm#sample#index`, and the arm correlates
    with the stratum because the heuristic flags cluster in the agentic corpora."""
    real = "inspect-runs-followup/ctf/claude-haiku-4.5-replicate#59#6"
    item = _item(real, "unflagged")
    blind = item.blind_id("salt")
    assert len(blind) == 16
    assert all(character in "0123456789abcdef" for character in blind)
    assert "claude" not in blind
    assert "ctf" not in blind


def test_a_blind_id_is_reproducible_and_salt_dependent() -> None:
    item = _item("a#1#1", "unflagged")
    assert item.blind_id("salt") == item.blind_id("salt")
    assert item.blind_id("salt") != item.blind_id("other")


def test_the_key_row_carries_what_the_blind_row_withholds() -> None:
    """The mapping has to be complete, or the labels cannot be re-joined."""
    item = _item("a#1#1", "pattern_hit")
    key = item.as_key_row("salt")
    assert key["blind_id"] == item.blind_id("salt")
    assert key["id"] == "a#1#1"
    assert key["stratum"] == "pattern_hit"
    for field in ("arm", "headline", "pattern_hits", "heuristic_flag"):
        assert field in key, field
    assert "visible_tokens" in key


def test_a_represented_stratum_survives_the_exclusion() -> None:
    """Re-presenting the pattern hits turns sheet 1's anchoring caveat into a
    measurement rather than conceding it."""
    pool = [
        _item("p0", "pattern_hit"),
        _item("u0", "unflagged"),
        _item("u1", "unflagged"),
    ]
    config = {
        "review_sheet_2": {
            "sampled_heuristic_hits": 0,
            "sampled_unflagged_turns": 5,
            "seed": 1,
        }
    }
    selected, plan = build_sheet(
        AuditResult(pool=pool),
        config,
        block="review_sheet_2",
        exclude_ids={"p0", "u0"},
        represent_strata={"pattern_hit"},
    )
    identifiers = {item.item_id for item in selected}
    assert "p0" in identifiers, "the represented pattern hit was excluded"
    assert "u0" not in identifiers, "an excluded unflagged turn came back"
    assert plan["represented_strata"] == ["pattern_hit"]


def test_the_committed_blind_sheet_leaks_nothing() -> None:
    if not SHEET_2.is_file():
        pytest.skip("sheet 2 has not been written")
    sheet = json.loads(SHEET_2.read_text(encoding="utf-8"))
    assert sheet["blind"] is True
    assert sheet["rows"]
    for row in sheet["rows"]:
        for field in _ANCHORING_FIELDS:
            assert field not in row, f"{row['id']}: {field}"
        assert len(row["id"]) == 16


def test_the_committed_blind_sheet_names_a_key_that_matches_it() -> None:
    """A label set must not be re-joinable against a key from a different draw."""
    if not SHEET_2.is_file():
        pytest.skip("sheet 2 has not been written")
    sheet = json.loads(SHEET_2.read_text(encoding="utf-8"))
    from channels_v2.provenance import sha256_file

    assert sheet["key"]["sha256"] == sha256_file(KEY_2)
    key = json.loads(KEY_2.read_text(encoding="utf-8"))
    assert {str(entry["blind_id"]) for entry in key["entries"]} == {
        str(row["id"]) for row in sheet["rows"]
    }


def test_the_rendered_blind_sheet_prints_no_stratum() -> None:
    """The Markdown is what a human reads, so it is where the leak would land."""
    if not SHEET_2_MARKDOWN.is_file():
        pytest.skip("sheet 2 has not been rendered")
    text = SHEET_2_MARKDOWN.read_text(encoding="utf-8")
    body = text.split("---", 1)[1] if "---" in text else text
    assert "why it is on the sheet" not in body
    assert "pattern_hit" not in body
    assert "heuristic flag" not in body
    assert "- stratum" not in body


def test_the_blind_sheet_re_presents_the_pattern_hits() -> None:
    """Eleven extra rows buy a blind precision for E1.2 and an anchoring read."""
    if not KEY_2.is_file():
        pytest.skip("sheet 2 has not been written")
    key = json.loads(KEY_2.read_text(encoding="utf-8"))
    strata = [entry["stratum"] for entry in key["entries"]]
    assert strata.count("pattern_hit") == 11
    assert strata.count("unflagged") == 150
    sheet_one = {
        str(row["id"]) for row in json.loads(SHEET.read_text(encoding="utf-8"))["rows"]
    }
    represented = [
        entry for entry in key["entries"] if entry["stratum"] == "pattern_hit"
    ]
    assert all(entry["id"] in sheet_one for entry in represented)


def test_the_blind_and_unblinded_unflagged_samples_do_not_overlap() -> None:
    """Otherwise the blind miss rate would re-use turns already anchored."""
    if not KEY_2.is_file():
        pytest.skip("sheet 2 has not been written")
    key = json.loads(KEY_2.read_text(encoding="utf-8"))
    blind_unflagged = {
        entry["id"] for entry in key["entries"] if entry["stratum"] == "unflagged"
    }
    sheet_one_unflagged = {
        row["id"]
        for row in json.loads(SHEET.read_text(encoding="utf-8"))["rows"]
        if row["stratum"] == "unflagged"
    }
    assert not blind_unflagged & sheet_one_unflagged


# --------------------------------------------------------------------------- #
# Anchoring, measured
# --------------------------------------------------------------------------- #


def test_anchoring_agreement_is_none_before_both_label_sets_exist() -> None:
    from channels_v2.wp1_audit.audit import anchoring_agreement

    out = anchoring_agreement([{"id": "a", "label": "reasoning"}], [])
    assert out["compared"] == 0
    assert out["agreement"] is None


def test_anchoring_agreement_reports_what_changed() -> None:
    from channels_v2.wp1_audit.audit import anchoring_agreement

    out = anchoring_agreement(
        [
            {"id": "a", "label": "reasoning"},
            {"id": "b", "label": "not_reasoning"},
            {"id": "c", "label": "reasoning"},
        ],
        [
            {"id": "a", "label": "reasoning"},
            {"id": "b", "label": "reasoning"},
            {"id": "c", "label": "reasoning"},
        ],
    )
    assert out["compared"] == 3
    assert out["agreed"] == 2
    assert out["agreement"] == pytest.approx(2 / 3, abs=1e-4)
    assert out["changed"] == ["reasoning -> not_reasoning"]


def test_the_primary_miss_rate_uses_blind_rows_only() -> None:
    """Pooling a blind control with an anchored one mixes two different things."""
    from channels_v2.wp1_audit.audit import detector_sensitivity

    rows = [
        {"stratum": "unflagged", "label": "reasoning", "blind": True},
        {"stratum": "unflagged", "label": "not_reasoning", "blind": True},
        {"stratum": "unflagged", "label": "not_reasoning"},
        {"stratum": "unflagged", "label": "not_reasoning"},
    ]
    blind = detector_sensitivity(rows, 1000, blind_only=True)
    pooled = detector_sensitivity(rows, 1000)
    assert blind["blind_only"] is True
    assert blind["decided"] == 2
    assert blind["miss_rate"] == pytest.approx(0.5)
    assert pooled["decided"] == 4
    assert pooled["miss_rate"] == pytest.approx(0.25)


# --------------------------------------------------------------------------- #
# The second labeling, and E1.4
# --------------------------------------------------------------------------- #


def unflagged(label: str, *, blind: bool = True) -> dict[str, Any]:
    return {"stratum": "unflagged", "label": label, "blind": blind}


def test_unsure_leaves_the_denominator_under_the_primary_rule() -> None:
    """A row nobody could decide is evidence about neither side. Counting it as
    `not_reasoning` would lower the miss rate on the strength of an
    undecidable."""
    from channels_v2.wp1_audit.audit import detector_sensitivity

    rows = [unflagged("reasoning"), unflagged("not_reasoning"), unflagged("unsure")]
    primary = detector_sensitivity(rows, 1000, blind_only=True)
    assert primary["labeling"] == "reasoning"
    assert primary["decided"] == 2
    assert primary["unsure"] == 1
    assert primary["miss_rate"] == pytest.approx(0.5)


def test_the_variant_counts_unsure_in_both_numerator_and_denominator() -> None:
    """The second labeling the manuscript standard asks for. Putting `unsure`
    in the numerator only would be a third rule nobody asked for and would
    overstate the miss rate."""
    from channels_v2.wp1_audit.audit import detector_sensitivity

    rows = [unflagged("reasoning"), unflagged("not_reasoning"), unflagged("unsure")]
    variant = detector_sensitivity(
        rows, 1000, blind_only=True, unsure_as_reasoning=True
    )
    assert variant["labeling"] == "reasoning_or_unsure"
    assert variant["decided"] == 3
    assert variant["missed"] == 2
    # `miss_rate` is rounded to four places in the record, so the
    # comparison is to the rounded value rather than to 0.666...
    assert variant["miss_rate"] == pytest.approx(2 / 3, abs=5e-5)


def test_the_variant_can_only_raise_the_miss_rate() -> None:
    """It is the conservative direction, which is why it is reported beside the
    primary rather than instead of it. If this ever fails, one of the two rules
    is not doing what its name says."""
    from channels_v2.wp1_audit.audit import detector_sensitivity

    for rows in (
        [unflagged("reasoning"), unflagged("not_reasoning")],
        [unflagged("reasoning"), unflagged("not_reasoning"), unflagged("unsure")],
        [unflagged("not_reasoning")] * 5 + [unflagged("unsure")] * 2,
        [unflagged("reasoning")] * 3,
    ):
        primary = detector_sensitivity(rows, 100, blind_only=True)
        variant = detector_sensitivity(
            rows, 100, blind_only=True, unsure_as_reasoning=True
        )
        assert variant["miss_rate"] >= primary["miss_rate"], rows


def test_both_labelings_are_in_the_committed_record_and_differ() -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    decision = record["decision"]
    primary = decision["sensitivity"]
    variant = decision["sensitivity_unsure_as_readable"]
    assert primary["labeling"] == "reasoning"
    assert variant["labeling"] == "reasoning_or_unsure"
    assert variant["decided"] == primary["decided"] + primary["unsure"]
    assert variant["missed"] == primary["missed"] + primary["unsure"]
    assert variant["miss_rate"] >= primary["miss_rate"]


def cell(
    arm: str,
    *,
    turns: int,
    rereadable: int,
    pattern_hits: int = 0,
    heuristic_hits: int = 0,
    reviewable: bool = True,
    task: str = "t",
) -> dict[str, Any]:
    return {
        "arm": arm,
        "arm_name": arm.split("/")[-1],
        "model": "m",
        "corpus": arm.split("/")[0],
        "task": task,
        "headline": True,
        "reviewable": reviewable,
        "turns_scanned": turns,
        "rereadable": rereadable,
        "by_v1_state": {"absent": rereadable},
        "pattern_hits": pattern_hits,
        "heuristic_hits": heuristic_hits,
    }


SENSITIVITY = {
    "labeling": "reasoning",
    "blind_only": True,
    "miss_rate": 0.1,
    "miss_rate_ci": [0.05, 0.2],
    "decided": 100,
    "unflagged_pool": 1000,
}


def test_cells_of_one_arm_are_grouped_before_the_confirmations_are_joined() -> None:
    """The bug this test exists for. The audit emits one row per (arm, task)
    and the author's confirmations are recorded per ARM, so joining them
    directly gives every cell of an arm the arm's whole confirmed count. On the
    real record that turned 34 confirmed turns into 42."""
    from channels_v2.wp1_audit.audit import readable_anywhere

    cells = [
        cell("corpus/model", turns=100, rereadable=100, task="a"),
        cell("corpus/model", turns=100, rereadable=100, task="b"),
        cell("corpus/model", turns=100, rereadable=100, task="c"),
    ]
    block = readable_anywhere(cells, {"corpus/model": 4}, SENSITIVITY)
    assert block["unit"] == "arm"
    assert len(block["arms"]) == 1
    assert block["arms"][0]["cells"] == 3
    assert block["arms"][0]["turns"] == 300
    assert block["totals"]["confirmed_in_content"] == 4


def test_the_committed_e1_4_reconciles_to_the_confirmed_turn_count() -> None:
    """The same check against the real record: E1.4's confirmed total must be
    the decision block's, not a multiple of it."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    block = record.get("readable_anywhere")
    if not block:
        pytest.skip("E1.4 has not been computed")
    for labeling in block["by_labeling"]:
        assert (
            labeling["totals"]["confirmed_in_content"]
            == record["decision"]["confirmed_headline_hits"]
        ), labeling["pooled_miss_rate"]["labeling"]


def test_the_floor_is_the_channel_share_plus_the_confirmed_turns() -> None:
    from channels_v2.wp1_audit.audit import readable_anywhere

    block = readable_anywhere(
        [cell("c/m", turns=200, rereadable=150)], {"c/m": 10}, SENSITIVITY
    )
    row = block["arms"][0]
    assert row["channel_readable"] == 50
    assert row["channel_only_share"] == pytest.approx(0.25)
    assert row["readable_anywhere_floor"] == pytest.approx(60 / 200)


def test_an_arm_with_no_reviewable_cell_gets_no_band() -> None:
    """The control was drawn from the reviewable pool only. A band over an arm
    it never sampled would be an extrapolation to a population that was not
    represented, and a zero there would read as "nothing was missed"."""
    from channels_v2.wp1_audit.audit import readable_anywhere

    block = readable_anywhere(
        [cell("c/m", turns=100, rereadable=100, reviewable=False)],
        {"c/m": 1},
        SENSITIVITY,
    )
    row = block["arms"][0]
    assert row["extrapolated_band"] is None
    assert "may not be quoted" in row["band_unavailable"]


def test_a_partly_reviewable_arm_says_its_band_covers_only_part() -> None:
    from channels_v2.wp1_audit.audit import readable_anywhere

    block = readable_anywhere(
        [
            cell("c/m", turns=100, rereadable=100, task="a"),
            cell("c/m", turns=100, rereadable=100, reviewable=False, task="b"),
        ],
        {"c/m": 0},
        SENSITIVITY,
    )
    band = block["arms"][0]["extrapolated_band"]
    assert band is not None
    assert band["covers_all_cells"] is False
    assert block["arms"][0]["unflagged_reviewable"] == 100


def test_the_band_lies_above_the_floor_and_widens_with_the_interval() -> None:
    from channels_v2.wp1_audit.audit import readable_anywhere

    block = readable_anywhere(
        [cell("c/m", turns=1000, rereadable=800)], {"c/m": 0}, SENSITIVITY
    )
    row = block["arms"][0]
    band = row["extrapolated_band"]
    assert band["low"] <= band["point"] <= band["high"]
    assert band["low"] >= row["readable_anywhere_floor"]
    assert band["implied_turns"]["point"] == pytest.approx(80)


def test_a_state_tally_that_disagrees_with_rereadable_is_refused() -> None:
    """`channel_readable` is computed as turns minus rereadable. If the state
    tally and the count disagree, one of them is wrong and the difference would
    silently misattribute turns to the channel."""
    from channels_v2.wp1_audit.audit import readable_anywhere

    broken = cell("c/m", turns=100, rereadable=50)
    broken["by_v1_state"] = {"absent": 40}
    with pytest.raises(ValueError, match="by_v1_state"):
        readable_anywhere([broken], {}, SENSITIVITY)


def test_e1_4_records_which_pooled_rate_it_used() -> None:
    """The Q-B decision forbids a per-family rate, so the record has to say
    which single rate the band extrapolates with rather than leave a reader to
    assume it was the pooled one."""
    from channels_v2.wp1_audit.audit import readable_anywhere

    block = readable_anywhere(
        [cell("c/m", turns=100, rereadable=100)], {"c/m": 0}, SENSITIVITY
    )
    pooled = block["pooled_miss_rate"]
    assert pooled["labeling"] == "reasoning"
    assert pooled["miss_rate"] == pytest.approx(0.1)
    assert "per-family" in pooled["note"]


def test_only_headline_arms_enter_e1_4_by_default() -> None:
    from channels_v2.wp1_audit.audit import readable_anywhere

    off = cell("c/other", turns=100, rereadable=100)
    off["headline"] = False
    block = readable_anywhere(
        [cell("c/m", turns=100, rereadable=100), off], {}, SENSITIVITY
    )
    assert [row["arm"] for row in block["arms"]] == ["c/m"]


# --------------------------------------------------------------------------- #
# DEVIATIONS.md B-3: a turn re-presented blind is one turn, not two
# --------------------------------------------------------------------------- #


def _wp1_driver() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "wp1_driver_under_test", REPO_ROOT / "scripts" / "v2" / "wp1.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _two_sheets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Sheet 1 labels a pattern hit unblinded; sheet 2 re-presents it blind."""
    wp1 = _wp1_driver()
    real, blind = "corpus/model#task#7", "0123456789abcdef"
    sheet1 = tmp_path / "review_sheet.json"
    sheet2 = tmp_path / "review_sheet_2.json"
    sheet1.write_text(
        json.dumps(
            {
                "blind": False,
                "rows": [
                    {
                        "id": real,
                        "arm": "corpus/model",
                        "headline": True,
                        "stratum": "pattern_hit",
                        "label": "reasoning",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    sheet2.write_text(
        json.dumps({"blind": True, "rows": [{"id": blind, "label": "unsure"}]}),
        encoding="utf-8",
    )
    (tmp_path / "review_sheet_2_key.json").write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "blind_id": blind,
                        "id": real,
                        "arm": "corpus/model",
                        "headline": True,
                        "stratum": "pattern_hit",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(wp1, "OUT_DIR", tmp_path)
    monkeypatch.setattr(wp1, "SHEET_PATH", sheet1)
    monkeypatch.setattr(
        wp1,
        "SHEETS",
        {
            1: ("review_sheet", sheet1, tmp_path / "a.md"),
            2: ("review_sheet_2", sheet2, tmp_path / "b.md"),
        },
    )
    return wp1


def test_a_turn_re_presented_blind_is_pooled_once_under_its_real_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug this exists for: the blind hash overwrote the real id in the
    join, so the pooled dedup saw two turns and kept both labels. On the real
    record that turned 29 confirmed turns into 34."""
    from channels_v2.wp1_audit.audit import confirmed_turns

    wp1 = _two_sheets(tmp_path, monkeypatch)
    rows = wp1.pooled_rows()
    assert len(rows) == 1
    assert rows[0]["id"] == "corpus/model#task#7"
    assert rows[0]["blind_id"] == "0123456789abcdef"
    # The blind label stands, as `pooled_rows` documents.
    assert rows[0]["label"] == "unsure"
    assert confirmed_turns(rows)["total"] == 0


def test_the_anchoring_comparison_finds_the_re_presented_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the hash in place of the id, the comparison matched nothing and the
    record said no turn carried both labels while eleven did."""
    from channels_v2.wp1_audit.audit import anchoring_agreement

    wp1 = _two_sheets(tmp_path, monkeypatch)
    out = anchoring_agreement(
        [row for row in wp1.pooled_rows() if row.get("blind")],
        wp1.unblinded_sheet_rows(),
    )
    assert out["compared"] == 1
    assert out["changed"] == ["reasoning -> unsure"]


def test_the_committed_confirmed_set_holds_real_turn_ids_only() -> None:
    """Every confirmed id is a real `arm#task#turn` id, never a blind hash, and
    no turn appears twice."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    confirmed = (record.get("decision") or {}).get("confirmed")
    if not confirmed:
        pytest.skip("no confirmed set yet")
    ids = confirmed["ids"]
    assert len(ids) == len(set(ids))
    assert all("#" in identifier for identifier in ids), [
        identifier for identifier in ids if "#" not in identifier
    ]


def test_precision_never_has_more_decided_hits_than_distinct_hits() -> None:
    """A denominator larger than the number of pattern-hit turns means one turn
    was counted once per sheet."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    audit = record.get("content_field_audit") or {}
    precision = audit.get("precision") or {}
    if precision.get("pattern_hits_decided") is None:
        pytest.skip("unlabelled")
    assert precision["pattern_hits_decided"] <= audit["totals"]["pattern_hits"]


def test_the_committed_anchoring_compares_every_re_presented_turn() -> None:
    sheet2 = json.loads(
        (REPO_ROOT / "results" / "v2" / "wp1" / "review_sheet_2.json").read_text(
            encoding="utf-8"
        )
    )
    included = int((sheet2.get("plan") or {}).get("pattern_hits_included") or 0)
    if not included:
        pytest.skip("sheet 2 re-presents nothing")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert record["decision"]["anchoring"]["compared"] == included
