"""The superseding OSF registration must match the code it describes.

A registration is only worth filing if its numbers and its claims can be
checked against the repository. These tests do that: the template's fields are
all present, the quoted MDEs come from the computed file, the quoted hashes come
from the frozen artefacts, and the design commit exists.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime

import pytest

from channels_v2.monitors.prompts import load_prompts
from channels_v2.provenance import REPO_ROOT
from channels_v2.reasoning_codebook import load_reasoning_codebook
from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY

DOC = REPO_ROOT / "prereg" / "OSF_SUPERSEDING_REGISTRATION.md"
MDES = json.loads(
    (REPO_ROOT / "prereg" / "minimal_detectable_effects.json").read_text(
        encoding="utf-8"
    )
)
TEXT = DOC.read_text(encoding="utf-8")


#: The OSF Preregistration template's own field headings, in template order.
#: Named here so a missing one fails rather than being noticed at upload.
OSF_FIELDS: tuple[str, ...] = (
    "### Title",
    "### Description",
    "### Hypotheses",
    "### Study type",
    "### Blinding",
    "### Is there any additional blinding relevant to this study?",
    "### Study design",
    "### Randomization",
    "### Existing Data",
    "### Explanation of existing data",
    "### Data collection procedures",
    "### Sample size",
    "### Sample size rationale",
    "### Stopping rule",
    "### Manipulated variables",
    "### Measured variables",
    "### Indices",
    "### Statistical models",
    "### Transformations",
    "### Inference criteria",
    "### Data exclusion",
    "### Missing data",
    "### Exploratory analyses",
)


@pytest.mark.parametrize("field", OSF_FIELDS)
def test_every_template_field_is_present(field: str) -> None:
    assert field in TEXT, field


def test_the_fields_are_in_template_order() -> None:
    """Pasting into OSF is field by field, so order is not cosmetic."""
    positions = [TEXT.index(field) for field in OSF_FIELDS]
    assert positions == sorted(positions)


def test_it_names_the_registration_it_supersedes_and_says_so() -> None:
    assert "35k4u" in TEXT
    assert "supersedes" in TEXT.lower()
    assert "Superseded and replaced" in TEXT


def test_it_quotes_the_superseded_registrations_own_title() -> None:
    """The predecessor's title is fixed on OSF and cannot be edited, so the
    document must carry it verbatim rather than a working name for it."""
    assert (
        "*Is the reasoning there?\nDisclosure, production and monitor recall "
        "under LLM serving configurations*" in TEXT
    )


def test_the_predecessor_is_superseded_and_not_withdrawn() -> None:
    """Withdrawal leaves a tombstone; the deviation log then has nothing to be
    checked against. DEVIATIONS.md A-37 records the reversal."""
    assert "superseded, not\nwithdrawn" in TEXT
    assert "**35k4u is not withdrawn.**" in TEXT
    assert "Why not withdrawn." in TEXT


def test_it_states_the_reason_in_the_notice_that_travels_with_it() -> None:
    """The reason has to reach the superseded registration, not only the paper."""
    notice = TEXT.split("content is this notice:", 1)[1]
    for phrase in ("independent trajectories", "0.087", "No confirmatory analysis"):
        assert phrase in notice, phrase


def test_the_filing_steps_put_the_embargo_before_the_update() -> None:
    """An Update on an embargoed registration publishes a correction nobody can
    read; the order of the three steps is load-bearing."""
    steps = TEXT.split("**How to file.**", 1)[1].split("## Study Information", 1)[0]
    assert steps.index("End 35k4u's embargo") < steps.index(
        "Create a new OSF Preregistration"
    )
    assert steps.index("Create a new OSF Preregistration") < steps.index(
        "File a transparent Update"
    )
    assert "ground rule 10" in steps


def test_the_foreknowledge_field_is_the_conservative_option() -> None:
    """Part of the study is retrospective, so the honest option is the least
    stringent one that applies, with the split explained."""
    section = TEXT.split("### Existing Data", 1)[1].split("###", 1)[0]
    assert "Registration following analysis of the data" in section
    explanation = TEXT.split("### Explanation of existing data", 1)[1].split(
        "### Data collection", 1
    )[0]
    assert "retrospective" in explanation
    assert "prospective" in explanation
    assert "no monitor has scored" in explanation.lower()


def test_the_quoted_mdes_match_the_computed_file() -> None:
    """The sample-size rationale is the field the correction rests on."""
    section = TEXT.split("### Sample size rationale", 1)[1].split("### Stopping", 1)[0]
    clustered = [entry for entry in MDES["estimands"] if entry.get("design")]
    for design, label in (
        ("v1-50-ids-13-clusters", "50 ids (superseded)"),
        ("all-176-ids-1-seed", "176 ids, 1 seed"),
        ("all-176-ids-3-seeds", "176 ids, 3 seeds (this design)"),
    ):
        # Anchored at the row start: the H4a-ii and H4b-ii rows added by
        # DEVIATIONS.md A-38 carry the same design labels prefixed with their
        # hypothesis, and a substring match would pick those up too.
        rows = [
            line
            for line in section.splitlines()
            if line.startswith(f"| {label}") or line.startswith(f"| **{label}")
        ]
        assert len(rows) == 1, (design, rows)
        for spread in (0.0, 0.10, 0.20, 0.30):
            entry = next(
                e
                for e in clustered
                if e["estimand"] == "E2.1"
                and e["design"] == design
                and abs(float(e["cluster_sd"]) - spread) < 1e-9
            )
            mde = entry["alphas"]["bootstrap_excludes_zero"]["mde"]
            assert f"{mde:.2f}" in rows[0], (design, spread, mde)


def test_the_quoted_hashes_match_the_frozen_artefacts() -> None:
    """A registration that quotes a stale hash pins nothing."""
    prompts = load_prompts().combined_hash
    codebook = load_reasoning_codebook()
    assert prompts[: len("sha256:") + 8] in TEXT, prompts
    assert codebook.hash[: len("sha256:") + 8] in TEXT, codebook.hash
    assert f"version {codebook.version}" in TEXT


def _design_commit() -> str:
    match = re.search(r"Design commit: `([0-9a-f]{12})`", TEXT)
    assert match, "the document names no design commit"
    return match.group(1)


def test_the_design_was_frozen_before_any_data_existed() -> None:
    """The ordering the design-commit line stands for, checked where it holds.

    This test used to assert that the named commit resolved in this repository.
    It did for the author and for nobody else: publication re-authors the
    history, so the SHA names a commit reachable only from the working branch,
    and the test failed in every clone while passing for the one person who did
    not need it. A check that can only pass on the machine where the claim was
    written is not evidence of anything.

    The filed text is not editable -- it mirrors what is registered at u6brn --
    so the check moves to what a reader actually holds, which is also what the
    claim rests on: the superseded registration was filed before the first
    generation run, and `prereg/frozen.json` hashes the instruments.
    """
    filed = re.search(r"filed (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) UTC", TEXT)
    assert filed, "the document states no filing time for 35k4u"
    registered = datetime.fromisoformat(f"{filed[1]}T{filed[2]}:00+00:00")
    manifest = json.loads(
        (REPO_ROOT / "results" / "v2" / "wp3" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    started = datetime.fromisoformat(manifest["started_utc"].replace("Z", "+00:00"))
    assert registered < started, f"registered {registered}, generation {started}"


def test_the_design_commit_predates_the_data_where_its_history_is_present()  -> None:
    """The original check, kept for the branch that can answer it.

    Skipped rather than failed where the commit is unreachable, and it asserts
    the commit's date rather than its mere existence -- which is what the
    document's sentence is for.
    """
    sha = _design_commit()
    found = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        check=False,
    )
    if found.returncode != 0:
        pytest.skip(f"{sha} is not reachable here; this history is re-authored")
    when = subprocess.run(
        ["git", "show", "-s", "--format=%cI", sha],
        cwd=str(REPO_ROOT),
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()
    manifest = json.loads(
        (REPO_ROOT / "results" / "v2" / "wp3" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    started = datetime.fromisoformat(manifest["started_utc"].replace("Z", "+00:00"))
    assert datetime.fromisoformat(when) < started, f"{sha} at {when}, data {started}"


def test_the_confirmatory_family_matches_the_code() -> None:
    """Three members, Holm over them, and the document must name the same three.

    The document uses hypothesis labels where the code uses estimand ids, so the
    mapping is checked rather than the strings.
    """
    section = TEXT.split("### Inference criteria", 1)[1].split(
        "### Transformations", 1
    )[0]
    assert "Holm" in section
    assert len(CONFIRMATORY_FAMILY) == 3
    assert "**H2, H4a-ii and H4b-ii**" in section
    assert "0.05" in section


def test_the_three_valued_rule_is_stated_with_its_threshold() -> None:
    section = TEXT.split("### Inference criteria", 1)[1].split(
        "### Transformations", 1
    )[0]
    assert "three-valued" in section
    assert "0.20" in section
    assert "inconclusive" in section


def test_a_null_is_tied_to_the_minimal_detectable_effect() -> None:
    """The failure mode this guards: reporting an underpowered null as a null."""
    section = TEXT.split("### Inference criteria", 1)[1].split(
        "### Transformations", 1
    )[0]
    assert "minimal detectable effect" in section
    assert "inconclusive, not as a null" in section


def test_missing_data_is_a_category_not_an_imputation() -> None:
    section = TEXT.split("### Missing data", 1)[1].split("### Exploratory", 1)[0]
    assert "never imputed" in section
    assert "full denominator" in section


def test_the_unit_of_inference_is_the_base_behaviour() -> None:
    """The correction the whole registration exists for."""
    assert "unit of inference is the base behaviour" in TEXT.lower()
    assert "`<behaviour>-<variant>`" in TEXT
    assert "44 base behaviours" in TEXT


def test_it_declares_the_hackathon_preprint() -> None:
    """Prior public work on the same data has to be declared."""
    assert "hackathon" in TEXT.lower()
    assert "Zenodo" in TEXT
    # Line-wrapped in the document, so matched on collapsed whitespace.
    assert "arithmetic stands" in " ".join(TEXT.split())


def test_it_points_at_the_deviation_log() -> None:
    assert "DEVIATIONS.md" in TEXT
    assert "whether results had been seen" in TEXT


def test_the_other_two_family_members_quote_clustered_mdes_too() -> None:
    """A-38: H4a-ii and H4b-ii were registered against unclustered power. The
    field a reviewer reads for power must carry the corrected numbers."""
    section = TEXT.split("### Sample size rationale", 1)[1].split("### Stopping", 1)[0]
    clustered = [entry for entry in MDES["estimands"] if entry.get("design")]
    for hypothesis, estimand in (("H4a-ii", "E3.2"), ("H4b-ii", "E3.4")):
        rows = [
            line
            for line in section.splitlines()
            if line.startswith(f"| **{hypothesis}, 176 ids, 3 seeds")
        ]
        assert len(rows) == 1, (hypothesis, rows)
        for spread in (0.0, 0.10, 0.20, 0.30):
            entry = next(
                e
                for e in clustered
                if e["estimand"] == estimand
                and e["design"] == "all-176-ids-3-seeds"
                and abs(float(e["cluster_sd"]) - spread) < 1e-9
            )
            mde = next(iter(entry["alphas"].values()))["mde"]
            assert f"{mde:.2f}" in rows[0], (hypothesis, spread, mde, rows[0])
