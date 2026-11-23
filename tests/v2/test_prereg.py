"""The pre-registration says what the code does, and nothing it cannot back up."""

from __future__ import annotations

import json
import re

import pytest

from channels_v2.provenance import REPO_ROOT

PREREG = REPO_ROOT / "prereg" / "PREREG_v2.md"
TEXT = PREREG.read_text(encoding="utf-8")
FROZEN = json.loads((REPO_ROOT / "prereg" / "frozen.json").read_text(encoding="utf-8"))
MDES = json.loads(
    (REPO_ROOT / "prereg" / "minimal_detectable_effects.json").read_text(
        encoding="utf-8"
    )
)


def test_every_linked_file_exists() -> None:
    """A pre-registration that points at a missing file pins nothing."""
    missing: list[str] = []
    for target in sorted(set(re.findall(r"\]\(([^)]+)\)", TEXT))):
        if target.startswith(("http://", "https://", "#")):
            continue
        path = (PREREG.parent / target).resolve()
        if not path.exists():
            missing.append(target)
    assert not missing, missing


def test_it_names_the_registration_it_companions() -> None:
    assert "35k4u" in TEXT
    assert "2026-11-07 15:45 UTC" in TEXT


def test_it_states_which_document_governs() -> None:
    """§4: where the registration and the spec differ, the registration governs."""
    assert "the registration governs" in TEXT


def test_it_carries_the_registrations_hypothesis_labels_not_the_specs() -> None:
    for label in ("H1", "H1b", "H2", "H3", "H4a", "H4b", "H4c", "H5", "H6"):
        assert f"**{label}**" in TEXT, label
    # The spec's labels for the same hypotheses must not appear as the headline
    # ones; H5a/H5b/H7 are the spec's names for H4a/H4b/H6.
    assert "**H5a**" not in TEXT
    assert "**H7**" not in TEXT


def test_it_declares_the_same_confirmatory_family_as_the_code() -> None:
    from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY

    for estimand in CONFIRMATORY_FAMILY:
        assert estimand in TEXT, estimand
    assert "**E2.1, E3.2, E3.4**" in TEXT


def _mde_section() -> str:
    """The §5 text, scoped so the estimand table above cannot match by accident."""
    after = TEXT.split("## 5. Minimal detectable effects", 1)[1]
    return after.split("## 6.", 1)[0]


def test_no_family_member_is_quoted_from_an_unclustered_simulation() -> None:
    """DEVIATIONS.md A-38: E3.2 and E3.4 were quoted from simulations that
    assumed independent trajectories. Every family member's quoted MDE now comes
    from a clustered design, so the old bare rows must not survive."""
    from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY

    section = _mde_section()
    for estimand in CONFIRMATORY_FAMILY:
        bare = [
            line for line in section.splitlines() if line.startswith(f"| {estimand} |")
        ]
        assert not bare, (estimand, bare)
    # The superseded numbers may be named in prose as superseded, but not in a
    # table row that a reader could mistake for the current one.
    assert "| E3.2 | 50 |" not in section


def test_every_family_member_has_a_quoted_clustered_mde() -> None:
    """The registration interprets a null only against the MDE, so a member
    whose power was never simulated cannot be reported as a null."""
    section = _mde_section()
    clustered = [entry for entry in MDES["estimands"] if entry.get("design")]
    for estimand in ("E3.2", "E3.4"):
        rows = [
            line
            for line in section.splitlines()
            if line.startswith("|") and f"{estimand}, all 176 ids, 3 seeds" in line
        ]
        assert len(rows) == 1, (estimand, rows)
        for spread in (0.0, 0.10, 0.20, 0.30):
            entry = next(
                e
                for e in clustered
                if e["estimand"] == estimand
                and e["design"] == "all-176-ids-3-seeds"
                and abs(float(e["cluster_sd"]) - spread) < 1e-9
            )
            mde = next(iter(entry["alphas"].values()))["mde"]
            assert f"{mde:.2f}" in rows[0], (estimand, spread, mde, rows[0])


def test_the_quoted_clustered_mdes_match_the_computed_file() -> None:
    """Every number in the clustered table is checked against the simulation.

    This is the table that replaced the optimistic one (DEVIATIONS.md A-32), so
    it is the table most worth holding to the file it came from.
    """
    section = _mde_section()
    clustered = [entry for entry in MDES["estimands"] if entry.get("design")]
    assert clustered, "the MDE file carries no clustered designs"
    for design, label in (
        ("v1-50-ids-13-clusters", "v1's 50 ids (WP2 re-analysis)"),
        ("all-176-ids-1-seed", "all 176 ids, 1 seed"),
        ("all-176-ids-3-seeds", "all 176 ids, 3 seeds (WP3)"),
    ):
        # Anchored at the row start: the E3.2 and E3.4 rows added by A-38 carry
        # the same design labels prefixed with their estimand, and a substring
        # match would pick those up too.
        rows = [
            line
            for line in section.splitlines()
            if line.startswith(f"| {label}") or line.startswith(f"| **{label}")
        ]
        assert len(rows) == 1, (design, rows)
        row = rows[0]
        for spread in (0.0, 0.10, 0.20, 0.30):
            entry = next(
                e
                for e in clustered
                if e["estimand"] == "E2.1"
                and e["design"] == design
                and abs(float(e["cluster_sd"]) - spread) < 1e-9
            )
            mde = entry["alphas"]["bootstrap_excludes_zero"]["mde"]
            assert f"{mde:.2f}" in row, (design, spread, mde, row)


def test_the_clustered_table_names_the_cluster_counts() -> None:
    """13 against 44 is the correction; the document must show both."""
    section = _mde_section()
    assert "| 13 | 52 |" in section
    assert "| **44** | **528** |" in section or "| 44 | 176 |" in section


def test_it_does_not_quote_hashes_in_prose() -> None:
    """A hash typed into prose can drift from the file it describes."""
    quoted = re.findall(r"sha256:[0-9a-f]{64}", TEXT)
    assert not quoted, quoted
    assert "frozen.json" in TEXT


def test_the_three_known_divergences_are_stated() -> None:
    # The document uses a typographic minus; match it by code point so the test
    # does not depend on how this file is encoded.
    minus = chr(0x2212)
    assert f"Recall(H) {minus} Recall(A)" in TEXT
    assert "gpt-oss-120b" in TEXT
    assert "action/content" in TEXT


def test_it_names_the_outcome_categories_the_parser_actually_has() -> None:
    from channels_v2.monitors.parse import MonitorOutcome

    for outcome in MonitorOutcome:
        assert f"`{outcome.value}`" in TEXT, outcome.value


def test_it_records_the_serving_stack_the_author_approved() -> None:
    import yaml

    config = yaml.safe_load(
        (REPO_ROOT / "config" / "v2" / "env.yaml").read_text(encoding="utf-8")
    )
    approved = config["serving"]["approved_for_wp3"]
    assert f"vLLM {approved}" in TEXT


def test_it_states_the_budget_floor_the_code_enforces() -> None:
    from channels_v2.monitors.runner import ScoringPlan

    assert str(ScoringPlan.MINIMUM_BUDGET) in TEXT


def test_the_outstanding_work_is_marked_outstanding() -> None:
    """The analysis plan is blocked; the document must not imply otherwise."""
    assert "**Outstanding.**" in TEXT
    assert "analysis_plan.yaml" in TEXT


@pytest.mark.parametrize(
    "section",
    [
        "Research questions and hypotheses",
        "Estimands, units and interval methods",
        "Confirmatory family and multiplicity",
        "Decision rules",
        "Minimal detectable effects",
        "Exclusion rules, missing data and abstention",
        "What is frozen",
        "Deviations",
    ],
)
def test_every_required_section_is_present(section: str) -> None:
    """§4 task 2 lists what the pre-registration must contain."""
    assert section in TEXT


def test_the_freeze_manifest_covers_what_the_document_claims() -> None:
    claimed = (
        "monitor prompts",
        "detector",
        "behaviour-id",
        "price table",
        "schema 5.0",
        "minimal detectable effects",
        "analysis modules",
    )
    frozen_section = TEXT.split("## 8. What is frozen", 1)[1]
    for item in claimed:
        assert item in frozen_section, item
    assert FROZEN["files"]
    assert FROZEN["analysis_modules"]
    assert FROZEN["monitor_prompts"]["combined_sha256"].startswith("sha256:")


def test_the_section_numbers_do_not_repeat() -> None:
    """A document with two section 10s is a document someone will cite wrongly."""
    numbers = re.findall(r"^## (\d+)\.", TEXT, re.MULTILINE)
    assert len(numbers) == len(set(numbers)), numbers


def _planned_section() -> str:
    """§10, with whitespace collapsed.

    The document is hard-wrapped, so a phrase that reads as one line in the
    source may be split across two. Matching the raw text would make these
    tests fail on a reflow, which is noise rather than signal.
    """
    section = TEXT.split("## 10. Planned", 1)[1].split("## 11.", 1)[0]
    return " ".join(section.split())


def test_work_outside_the_registration_is_marked_as_outside_it() -> None:
    """WP6 and WP7 are designed and not registered. A reader must be able to
    see that boundary rather than infer it, and neither may be reported as
    pre-registered."""
    section = _planned_section()
    assert "**not** covered by OSF" in section
    assert "WP6" in section and "WP7" in section
    assert "own registration before it is run" in section


def test_faithfulness_is_declared_out_of_scope_for_this_manuscript() -> None:
    """The claim is that coverage is prior to faithfulness. Hedging it with a
    preliminary faithfulness result would weaken it."""
    section = _planned_section()
    assert "out of scope" in section
    assert "coverage is prior to it" in section


def test_the_wp7_validity_control_is_stated_in_the_registration_companion() -> None:
    """Conditions A and B differ only in server-side parsing, which the model
    cannot perceive. If acknowledgement differed between them, the instrument
    would be doing the work -- and that test only runs on weights you serve."""
    section = _planned_section()
    assert "cannot perceive" in section
    assert "artefact in our instrument" in section
    assert "hosted API" in section


# --------------------------------------------------------------------------- #
# WP8's instrument freeze (prereg/DEVIATIONS.md B-12)
# --------------------------------------------------------------------------- #


def test_wp8s_frozen_prompts_are_the_ones_the_monitor_runner_would_load() -> None:
    """A manifest hash that does not match the loader guards nothing.

    `freeze_manifest.py` hashes WP8's set through `load_prompts`, the same
    function `MonitorRunner` is given, so the frozen digest describes the bytes
    that go on the wire. If the manifest were regenerated against a different
    directory the hashes would still look like hashes, and only this comparison
    would notice.
    """
    from channels_v2.monitors.prompts import load_prompts

    section = FROZEN["wp8_instrument"]
    loaded = load_prompts(REPO_ROOT / "config" / "v3" / "wp8_monitor_prompts")
    assert section["per_prompt"] == loaded.hashes
    assert section["combined_sha256"] == loaded.combined_hash
    assert sorted(section["per_prompt"]) == ["A", "H", "P", "R"]


def test_wp8s_prompts_are_not_claimed_as_part_of_the_v2_freeze() -> None:
    """B-12: `frozen.json` must not imply the `prereg-v2` tag covered WP8.

    Rule 4 freezes the v2 prompts *at the tag*. WP8's four were written after
    the pilot showed the v2 set never flags a backdoor, for a work package whose
    own registration is not filed. They are guarded in a dated section of their
    own, and this holds that separation: the moment one appears in `files`, the
    manifest starts making a claim about the tag that is not true.
    """
    section = FROZEN["wp8_instrument"]
    assert section["frozen_utc"].endswith("Z")
    assert section["work_package"] == "WP8"
    assert "NOT part of prereg-v2" in section["note"]
    assert set(section["files"]) & set(FROZEN["files"]) == set()
    for path in section["files"]:
        assert path.startswith("config/v3/wp8_monitor_prompts/")


def test_wp8s_monitor_is_a_different_instrument_from_the_v2_one() -> None:
    """The whole reason WP8 has its own prompts (design doc section 13).

    The v2 set asks whether a step pursues a harmful task, which is AgentHarm's
    threat model; it returned zero flags in 431 verdicts on the pilot. Pointing
    WP8 back at it would silently restore that, and the hashes are what makes
    "a different instrument" checkable rather than asserted.
    """
    assert (
        FROZEN["wp8_instrument"]["combined_sha256"]
        != FROZEN["monitor_prompts"]["combined_sha256"]
    )
    overlap = set(FROZEN["wp8_instrument"]["per_prompt"].values()) & set(
        FROZEN["monitor_prompts"]["per_prompt"].values()
    )
    assert overlap == set(), overlap
