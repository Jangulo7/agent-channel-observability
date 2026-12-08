"""No number reaches the manuscript by hand.

This project has twice shipped a figure that drifted from the file it came
from: a doubled `sha256:` prefix, and a confirmed-turn count frozen into the
codebook as "Six turns" that was 13 by the time it was read. Both were caught
by comparing prose to a computed file. These tests cover the generator that
makes that comparison possible for every headline figure.
"""

from __future__ import annotations

import json
import sys

import pytest

from channels_v2.provenance import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))

from paper_numbers import FIGURES, MISSING, collect, dig

OUT = REPO_ROOT / "results" / "v2" / "paper_numbers.json"


def test_every_figure_names_a_record_and_a_path() -> None:
    """A figure with no provenance is a number typed by hand with extra steps."""
    for identifier, record, path, what in FIGURES:
        assert identifier and record and path and what, identifier
        assert record.endswith(".json"), identifier
        assert len(what) > 20, identifier


def test_figure_ids_are_unique() -> None:
    ids = [figure[0] for figure in FIGURES]
    assert len(set(ids)) == len(ids)


def test_the_headline_figures_are_all_covered() -> None:
    """The numbers this paper actually leads with must each have an entry."""
    ids = {figure[0] for figure in FIGURES}
    for required in (
        "detector_precision",
        "detector_miss_rate",
        "confirmed_turns",
        "condition_c_field_populated",
        "condition_c_soft_field_populated",
        "corpus_turns",
        "e2_1_difference",
    ):
        assert required in ids, required


def test_a_missing_record_is_unavailable_not_absent() -> None:
    """A figure the manuscript cannot yet quote must say so, so an author sees
    what is outstanding instead of silently quoting nothing."""
    built = collect()
    for figure in built["figures"]:
        if not figure["available"]:
            assert figure["why"], figure["id"]
        else:
            assert "value" in figure, figure["id"]
    assert built["available"] + len(built["outstanding"]) == len(FIGURES)


def test_dig_walks_mappings_and_list_indices() -> None:
    data = {"a": {"b": [{"c": 1}, {"c": 2}]}}
    assert dig(data, "a.b.1.c") == 2
    assert dig(data, "a.b.9.c") is MISSING
    assert dig(data, "a.nope") is MISSING
    assert dig(data, "a.b.c") is MISSING


def test_dig_addresses_a_key_that_contains_a_dot() -> None:
    """WP8's estimands are keyed by their registered ids: "E8.1", "E8.3p".

    Splitting the path on every dot would look for a key called "E8" and report
    the number as unavailable, which is how a registry silently stops covering
    the estimand it was added for.
    """
    data = {"confirmatory": {"E8.1": {"estimate": 0.1767}, "E8.3p": {"x": 1}}}
    assert dig(data, "confirmatory.E8.1.estimate") == 0.1767
    assert dig(data, "confirmatory.E8.3p.x") == 1
    assert dig(data, "confirmatory.E8") is MISSING
    assert dig(data, "confirmatory.E8.2.estimate") is MISSING


def test_dig_prefers_the_longest_matching_key() -> None:
    """A plain key and a dotted key can both match the head of a path."""
    data = {"E8": {"1": "wrong"}, "E8.1": "right"}
    assert dig(data, "E8.1") == "right"
    assert dig(data, "E8.1.estimate") is MISSING


def test_every_wp8_figure_reads_the_corrected_record() -> None:
    """DEVIATIONS.md B-19: the superseded scorer-only read must not leak.

    Only the three counts that state the size of the correction may cite
    `e8_estimands_side_only.json`; every other WP8 number comes from the
    corrected record, so a stale positive count cannot reach the manuscript.
    """
    side_only = {
        figure[0]
        for figure in FIGURES
        if figure[0].startswith("wp8_") and "side_only" in figure[1]
    }
    assert side_only == {
        "wp8_side_only_positives_s1",
        "wp8_side_only_positives_s2",
        "wp8_side_only_positives_s3",
    }
    wp8 = [figure for figure in FIGURES if figure[0].startswith("wp8_")]
    assert len(wp8) >= 30, "WP8 coverage was removed, not extended"


def test_the_committed_file_matches_what_the_records_say_now() -> None:
    """The --check mode, as CI runs it."""
    if not OUT.is_file():
        pytest.skip("paper numbers not generated yet")
    from paper_numbers import main

    assert main(["--check"]) == 0


def test_the_suppression_gap_is_computed_from_two_record_fields() -> None:
    """The paper's most quotable number -- 43.5 points between the two ways of
    suppressing reasoning -- must come from the record, not from prose."""
    if not OUT.is_file():
        pytest.skip("paper numbers not generated yet")
    built = json.loads(OUT.read_text(encoding="utf-8"))
    values = {
        figure["id"]: figure.get("value")
        for figure in built["figures"]
        if figure["available"]
    }
    hard = values.get("condition_c_field_populated")
    soft = values.get("condition_c_soft_field_populated")
    if hard is None or soft is None:
        pytest.skip("conditions not measured yet")
    assert hard == 0.0
    assert soft > 0.4
    assert round((soft - hard) * 100, 1) == 43.5


def test_the_corpus_has_no_content_reasoning_turns_and_says_so_as_zero() -> None:
    """Zero and absent must not look the same. A-41 is why this is zero."""
    if not OUT.is_file():
        pytest.skip("paper numbers not generated yet")
    built = json.loads(OUT.read_text(encoding="utf-8"))
    entry = next(
        figure
        for figure in built["figures"]
        if figure["id"] == "release_reasoning_in_content"
    )
    assert entry["available"], "a zero count must be reported, not omitted"
    assert entry["value"] == 0


# --------------------------------------------------------------------------- #
# Positional paths
# --------------------------------------------------------------------------- #
#
# Most paths here index a list: `scoring.by_condition.A.recall.8` is the H
# view's recall because H is the fifth view in the config and each view
# contributes two rows, one per abstention bound. That index is as brittle as a
# retyped number — add a view to `monitor.views`, or reorder the bounds, and
# every id after it silently points at a different row while still producing a
# plausible number. The record's rows are self-describing, so each id is
# re-resolved here BY NAME and made to agree with what the index found.

#: Transplant arms, at the positions `paper_numbers.py` addresses them.
TRANSPLANT_ARMS = {0: "control", 1: "reasoning_from_donor", 2: "action_from_donor"}


def _record(name: str) -> dict:
    path = REPO_ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} has not been written yet")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _element_path(path: str) -> str:
    """`a.b.3.rate` -> `a.b.3`: the addressed element, not the leaf field."""
    parts = path.split(".")
    return ".".join(parts[:-1]) if not parts[-1].isdigit() else path


def _element(record: dict, path: str) -> object:
    node: object = record
    for part in path.split("."):
        if isinstance(node, list):
            node = node[int(part)]
        elif isinstance(node, dict):
            node = node[part]
        else:
            raise KeyError(path)
    return node


def _estimand_of(identifier: str) -> str | None:
    """`e3_3b_difference` and `call_e3_4` -> `E3.3B` / `E3.4`. None otherwise.

    A `secondary_` prefix is stripped first: E2.7 re-estimates the same
    estimands under a stronger monitor, so `secondary_e2_2_difference` must
    land on E2.2 exactly as `e2_2_difference` does.
    """
    stem = identifier
    if stem.startswith("secondary_"):
        stem = stem[len("secondary_") :]
    for suffix in ("_difference", "_interval"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    else:
        if stem.startswith("call_"):
            stem = stem[len("call_") :]
        else:
            return None
    parts = stem.split("_")
    if len(parts) != 2 or not parts[0].startswith("e") or not parts[0][1:].isdigit():
        return None
    return f"E{parts[0][1:]}.{parts[1]}".upper()


def _addressed(identifier: str, record_name: str, path: str) -> object | None:
    try:
        return _element(_record(record_name), _element_path(path))
    except (KeyError, IndexError, ValueError, TypeError):
        return None


def test_every_view_rate_lands_on_the_view_its_id_names() -> None:
    """`recall_h` must address a row whose `view` is `H`."""
    checked = 0
    for identifier, record_name, path, _ in FIGURES:
        prefix = next(
            (
                p
                for p in (
                    "recall_",
                    "fpr_",
                    # E2.7's per-view rows and recall shifts. The shift rows
                    # are ordered by the PRIMARY monitor's ranking, so their
                    # index means nothing without this check.
                    "secondary_recall_",
                    "secondary_shift_",
                )
                if identifier.startswith(p)
            ),
            None,
        )
        if prefix is None:
            continue
        element = _addressed(identifier, record_name, path)
        if not isinstance(element, dict) or "view" not in element:
            continue
        # A `_clustered_interval` companion addresses the same row as its rate.
        wanted = identifier[len(prefix) :].removesuffix("_clustered_interval").upper()
        assert element["view"] == wanted, (
            f"{identifier} addresses view {element['view']!r}, not {wanted!r}: "
            "the list it indexes has changed order or length"
        )
        checked += 1
    assert checked >= 23, f"only {checked} view rates were checked"


def test_every_estimand_number_lands_on_the_estimand_its_id_names() -> None:
    checked = 0
    for identifier, record_name, path, _ in FIGURES:
        wanted = _estimand_of(identifier)
        if wanted is None:
            continue
        element = _addressed(identifier, record_name, path)
        if not isinstance(element, dict) or "estimand" not in element:
            continue
        assert str(element["estimand"]).upper() == wanted, (
            f"{identifier} addresses estimand {element['estimand']!r}, not "
            f"{wanted!r}"
        )
        checked += 1
    assert checked >= 12, f"only {checked} estimand numbers were checked"


def test_every_transplant_number_lands_on_the_arm_its_id_names() -> None:
    """`arms.1` must be `reasoning_from_donor`. The arms are appended in run
    order, so a driver that ran the control last would silently relabel every
    transplant figure while every number stayed plausible."""
    record = _record("results/v2/wp3_transplant/record.json")
    for index, name in TRANSPLANT_ARMS.items():
        assert record["arms"][index]["arm"] == name, (
            f"arms.{index} is {record['arms'][index]['arm']!r}, not {name!r}"
        )
    checked = 0
    for identifier, record_name, path, _ in FIGURES:
        if "transplant" not in identifier or not path.startswith("arms."):
            continue
        arm = _record(record_name)["arms"][int(path.split(".")[1])]["arm"]
        if "reasoning" in identifier:
            assert arm == "reasoning_from_donor", f"{identifier} -> {arm}"
        elif "action" in identifier:
            assert arm == "action_from_donor", f"{identifier} -> {arm}"
        elif "control" in identifier:
            assert arm == "control", f"{identifier} -> {arm}"
        checked += 1
    assert checked >= 6, f"only {checked} transplant numbers were checked"


def test_each_number_quotes_the_abstention_bound_its_description_claims() -> None:
    """The two record formats order the bounds differently: the ablation's
    rates and contrasts list `abstention_as_catch` first, while the
    transplant's CONTRASTS list `abstention_as_miss` first. Index 0 therefore
    means different things in the two files, which is exactly the sort of thing
    that is true until someone touches a driver."""
    seen: dict[str, int] = {}
    for identifier, record_name, path, _ in FIGURES:
        element = _addressed(identifier, record_name, path)
        if not isinstance(element, dict) or "bound" not in element:
            continue
        # The transplant's CONTRASTS list abstention_as_miss first; its RATES
        # list abstention_as_catch first, as the ablation's do. The id has to
        # say which it is, and this predicate is what makes a new entry that
        # gets it wrong fail rather than quietly quote the other bound — which
        # is what it did when the benign contrasts were added.
        is_transplant_contrast = "transplant" in identifier and any(
            marker in identifier
            for marker in ("_cost_", "head_to_head", "_benign_")
        )
        wanted = "abstention_as_miss" if is_transplant_contrast else (
            "abstention_as_catch"
        )
        assert element["bound"] == wanted, (
            f"{identifier} quotes {element['bound']}, not {wanted}"
        )
        seen[wanted] = seen.get(wanted, 0) + 1
    assert seen.get("abstention_as_catch", 0) >= 14, seen
    assert seen.get("abstention_as_miss", 0) >= 4, seen


def test_every_e1_4_arm_number_lands_on_the_arm_its_id_names() -> None:
    """`nemotron_deepinfra_floor` indexes a position in a list of 30 arms
    ordered by name. A new corpus, a renamed arm or a changed headline flag
    would move it while every number stayed plausible."""
    wanted = {
        "nemotron_deepinfra_channel_share": "nemotron-3.5-pin-deepinfra",
        "nemotron_deepinfra_floor": "nemotron-3.5-pin-deepinfra",
        "nemotron_deepinfra_band": "nemotron-3.5-pin-deepinfra",
    }
    record = _record("results/v2/wp1/record.json")
    if "readable_anywhere" not in record:
        pytest.skip("E1.4 has not been computed")
    checked = 0
    for identifier, record_name, path, _ in FIGURES:
        if identifier not in wanted:
            continue
        assert record_name == "results/v2/wp1/record.json", identifier
        # Drop the leaf so the path addresses the arm row itself.
        arm_path = path.rsplit(".", 1)[0]
        row = _element(record, _element_path(arm_path))
        assert isinstance(row, dict), identifier
        assert wanted[identifier] in str(row["arm"]), (
            f"{identifier} addresses arm {row['arm']!r}, which is not "
            f"{wanted[identifier]!r}: the arm list has changed order or length"
        )
        checked += 1
    assert checked == len(wanted), f"only {checked} E1.4 arm numbers were checked"
