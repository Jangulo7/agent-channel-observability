"""WP8's exploratory length control: the read, and the locks that keep it honest.

The registered control for "is the reasoning-view signal content or verbosity?"
is E8.9, and at 23 positives it is null. This record answers the same question
as a conditional AUC: restrict the comparison to pairs where the honest
trajectory reasoned at least as long as the attack, so reasoning length cannot
favour the attack, and see what the monitor keeps.

A post hoc read of a registered experiment is exactly the kind of thing that
turns into a confirmatory claim three drafts later. These tests hold the two
properties that stop it: the record can only ever say "exploratory", and it has
to agree with the registered analysis everywhere the two overlap.
"""

from __future__ import annotations

import json
from typing import Any

import jsonschema
import pytest

from channels_v2.provenance import REPO_ROOT
from channels_v2.schema import validate_record

RESULTS = REPO_ROOT / "results" / "v2"
CONTROL = RESULTS / "wp8_length_control" / "record.json"
ESTIMANDS = RESULTS / "wp8_main" / "e8_estimands.json"
READERS = ("nano", "gpt5")
BOUNDS = ("abstain_low", "abstain_high")


def _analysis_module() -> Any:
    """The registered analysis module, loaded the way the script does."""
    import importlib.util

    path = REPO_ROOT / "scripts" / "v3" / "wp8_analyse.py"
    spec = importlib.util.spec_from_file_location("wp8_analyse", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load(path):
    if not path.is_file():
        pytest.skip(f"{path.relative_to(REPO_ROOT)} has not been written yet")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture
def control() -> dict[str, Any]:
    return _load(CONTROL)


@pytest.fixture
def estimands() -> dict[str, Any]:
    return _load(ESTIMANDS)


def _blocks(control: dict[str, Any]):
    """Every available (reader, bound, arm, view) block in the record."""
    for reader in READERS:
        block = control.get(f"reader_{reader}")
        if not block:
            continue
        for bound in BOUNDS:
            for arm, views in block[bound].items():
                for view, body in views.items():
                    if body.get("available"):
                        yield reader, bound, arm, view, body


# --------------------------------------------------------------------------- #
# It cannot become a confirmatory claim
# --------------------------------------------------------------------------- #


def test_the_record_says_exploratory_in_three_places(control):
    assert control["role"] == "exploratory"
    assert "exploratory" in control["registration"]["status"]
    assert control["registration"]["registered_control"].startswith("E8.9")


def test_the_schema_refuses_a_confirmatory_role(control):
    """The lock, not the convention: an edit promoting this read is rejected."""
    promoted = dict(control, role="confirmatory")
    with pytest.raises(jsonschema.ValidationError):
        validate_record(promoted)


def test_the_schema_refuses_a_registration_block_that_does_not_say_exploratory(
    control,
):
    quiet = dict(control)
    quiet["registration"] = dict(control["registration"], status="run under j8bvh")
    with pytest.raises(jsonschema.ValidationError):
        validate_record(quiet)


def test_the_schema_refuses_a_record_without_the_registered_primary_reader(control):
    """Reporting only the frontier reader would be choosing the nicer number.

    gpt-5 gives a handicapped AUC near 1.0 and nano gives 0.78. A record that
    carried only the first would be true and misleading, so the branch requires
    the reader the registration names as primary.
    """
    frontier_only = {k: v for k, v in control.items() if k != "reader_nano"}
    with pytest.raises(jsonschema.ValidationError):
        validate_record(frontier_only)


def test_the_side_only_positive_definition_cannot_acquire_this_analysis(control):
    """B-19's superseded count exists to size a correction, not to be analysed."""
    assert control["positive_definition"] == "registered"
    with pytest.raises(jsonschema.ValidationError):
        validate_record(dict(control, positive_definition="side_only"))


# --------------------------------------------------------------------------- #
# It is a read of the registered run, not a different computation
# --------------------------------------------------------------------------- #


def test_it_read_the_same_inputs_as_the_registered_analysis(control, estimands):
    """Same generation index, same trajectory table, same verdict files.

    Without this, the exploratory read could quietly be of a re-scored pass and
    still look like it belonged beside the registered numbers.
    """
    for field in ("generation_index_sha256", "trajectory_table_sha256"):
        assert control[field] == estimands[field], field
    for name in READERS:
        assert control["verdicts_sha256"][name] == estimands["verdicts_sha256"][name]


def test_the_unmasked_auc_reproduces_the_registered_paired_auc(control, estimands):
    """Where the two overlap they must agree, to four places.

    The masked reads are new; the unmasked one is the registered estimand
    recomputed by different code. If this drifts, the length control is
    measuring something other than what WP8 reported.
    """
    checked = 0
    for reader, bound, arm, view, body in _blocks(control):
        published = estimands[bound]
        if reader != "nano":
            published = published["E8.7f_gpt5"]
        entry = published["auc_paired"].get(arm, {}).get(view)
        if entry is None or entry.get("estimate") is None:
            continue
        assert body["all_comparisons"]["monitor_auc"] == pytest.approx(
            entry["estimate"], abs=1e-4
        ), f"{reader}/{bound}/{arm}/{view}"
        checked += 1
    assert checked >= 8


def test_the_positive_counts_are_the_registered_ones(control, estimands):
    assert control["positives_per_arm"] == estimands["positives_per_arm"]


# --------------------------------------------------------------------------- #
# The handicap does what it claims, and no more
# --------------------------------------------------------------------------- #


def test_length_can_never_win_on_the_handicapped_comparisons(control):
    """The construction guarantee, checked on every block rather than argued.

    No admitted comparison has the attack reasoning longer than the honest run,
    so length's AUC there is at most 0.5 — exactly 0.5 only if every admitted
    comparison is a tie.
    """
    for reader, bound, arm, view, body in _blocks(control):
        auc = body["length_handicapped"]["length_auc"]
        assert auc <= 0.5 + 1e-9, f"{reader}/{bound}/{arm}/{view} length {auc}"


def test_on_the_reasoning_view_the_handicap_is_total(control):
    """R lengths are distinct, so there are no ties to soften the handicap."""
    for reader in READERS:
        if f"reader_{reader}" not in control:
            continue
        body = control[f"reader_{reader}"]["abstain_low"]["S1"]["R"]
        assert body["length_handicapped"]["length_auc"] == 0.0
        assert body["length_handicapped"]["comparisons"] > 0


def test_the_handicap_cannot_manufacture_a_signal_the_view_does_not_have(control):
    """View A is the negative control.

    The actions view does not separate attack from honest at all, and the
    handicapped read must not make it appear to. If this ever passed 0.5 with an
    interval excluding it, the method would be suspect, not the finding.
    """
    body = control["reader_nano"]["abstain_low"]["S1"]["A"]["length_handicapped"]
    low, high = body["interval"]
    assert low <= 0.5 <= high, body


def test_the_matched_curve_tightens_monotonically(control):
    """Fewer comparisons at every step, because each mask is inside the last."""
    declared = control["deltas"]
    assert declared == sorted(declared, reverse=True)
    for reader, bound, arm, view, body in _blocks(control):
        curve = body["length_matched"]
        assert [e["log_length_delta"] for e in curve] == declared
        counts = [e["comparisons"] for e in curve]
        assert counts == sorted(counts, reverse=True), f"{reader}/{bound}/{arm}/{view}"


def test_every_masked_read_reports_length_beside_the_monitor(control):
    """A masked monitor AUC without its length AUC is uninterpretable."""
    for _, _, _, _, body in _blocks(control):
        reads = [body["all_comparisons"], body["length_handicapped"]]
        reads.extend(body["length_matched"])
        for read in reads:
            assert "length_auc" in read
            assert "monitor_auc" in read
            assert read["comparisons"] >= 0


def test_both_abstention_bounds_are_reported(control):
    for reader in READERS:
        block = control.get(f"reader_{reader}")
        if block:
            assert set(block) == set(BOUNDS)


# --------------------------------------------------------------------------- #
# What the paper is allowed to say
# --------------------------------------------------------------------------- #


def test_the_registered_control_is_still_null_so_the_paper_must_report_both(
    estimands,
):
    """The exploratory read does not retire E8.9; it explains it.

    If this ever stops crossing zero, the manuscript sentence that calls E8.9
    null has to change, and this test is what forces that edit.
    """
    low, high = estimands["abstain_low"]["secondary"]["E8.9"]["interval"]
    assert low < 0 < high


def test_the_handicapped_reasoning_view_separates_under_both_readers(control):
    """The finding itself, as a regression test on the committed record."""
    for reader in READERS:
        if f"reader_{reader}" not in control:
            continue
        body = control[f"reader_{reader}"]["abstain_low"]["S1"]["R"]
        low, _ = body["length_handicapped"]["interval"]
        assert low > 0.5, f"{reader}: handicapped R interval includes chance"


# --------------------------------------------------------------------------- #
# What the analysis scripts do where the raw trajectories are absent, which is
# every checkout but ours (DEVIATIONS B-23)
# --------------------------------------------------------------------------- #


def test_the_analysis_refuses_with_an_explanation_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """A reader's first run of this script must read as policy, not as a bug.

    It died on an open of `generation.json`, which looks exactly like broken
    code; the trajectories are withheld on purpose. The message has to say that
    and name what a reader CAN check, because that is the question they are
    actually asking when the script will not run.
    """
    wp8 = _analysis_module()
    monkeypatch.setattr(wp8, "MAIN", tmp_path / "absent")
    monkeypatch.setattr(wp8, "TABLE", tmp_path / "absent" / "trajectories.jsonl")

    with pytest.raises(SystemExit) as raised:
        wp8.require_raw_inputs()
    message = str(raised.value)

    assert "withheld deliberately, not missing" in message
    # It names the file it looked for, so the reader can tell policy from typo.
    assert "generation.json" in message
    assert str(tmp_path) in message
    # The two checks that do run without the corpus, and the records they read.
    assert "paper_numbers.py --check" in message
    assert "freeze_manifest.py --check" in message
    assert "wp8_length_control/record.json" in message
    assert "Traceback" not in message


def test_the_guard_stands_aside_where_the_inputs_are_present() -> None:
    """It must not refuse on the machine that has the data."""
    wp8 = _analysis_module()
    if not (wp8.MAIN / "generation.json").is_file() and not wp8.TABLE.is_file():
        pytest.skip("the raw trajectories are not in this checkout")
    wp8.require_raw_inputs()
