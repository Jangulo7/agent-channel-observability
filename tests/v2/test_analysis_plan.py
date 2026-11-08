"""The analysis plan says what the code computes, and nothing it cannot.

§9 makes this file the gate on the report's confirmatory section, so the tests
here are mostly about what the loader must *refuse*. A plan that accepts a
fourth family member, or a function that does not exist, is a plan that has
stopped constraining the analysis.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from channels_v2.analysis_plan import (
    ANALYSIS_PLAN_PATH,
    ROLES,
    AnalysisPlan,
    check_plan,
    load_analysis_plan,
)
from channels_v2.provenance import REPO_ROOT
from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY, FAMILYWISE_ALPHA

PLAN = load_analysis_plan()
PREREG = (REPO_ROOT / "prereg" / "PREREG_v2.md").read_text(encoding="utf-8")
REGISTRATION = (REPO_ROOT / "prereg" / "OSF_SUPERSEDING_REGISTRATION.md").read_text(
    encoding="utf-8"
)


def _raw() -> dict[str, Any]:
    return dict(yaml.safe_load(ANALYSIS_PLAN_PATH.read_text(encoding="utf-8")))


def _written(tmp_path: Path, config: dict[str, Any]) -> Path:
    target = tmp_path / "plan.yaml"
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    return target


# --------------------------------------------------------------------------- #
# What the plan is
# --------------------------------------------------------------------------- #


def test_it_loads() -> None:
    assert PLAN.estimands
    assert PLAN.source == ANALYSIS_PLAN_PATH


def test_the_holm_family_is_the_registered_family() -> None:
    """A fourth member loosens every other member's threshold."""
    assert PLAN.holm_members == tuple(sorted(CONFIRMATORY_FAMILY))


def test_the_familywise_alpha_is_the_registered_one() -> None:
    assert float(PLAN.config["familywise_alpha"]) == FAMILYWISE_ALPHA


def test_every_role_is_from_the_closed_set() -> None:
    for estimand in PLAN.estimands:
        assert estimand.role in ROLES, estimand.id
        for instance in estimand.instances:
            assert instance.role in ROLES, (estimand.id, instance.design)


def test_every_named_function_resolves_and_is_callable() -> None:
    """A plan naming a function nobody wrote has never been run."""
    named = 0
    for estimand in PLAN.estimands:
        for reference in estimand.functions:
            assert callable(estimand.resolve(reference)), (estimand.id, reference)
            named += 1
    assert named >= len(PLAN.estimands) - 2  # only the counts-only estimands abstain


def test_only_a_counts_estimand_may_name_no_function() -> None:
    for estimand in PLAN.estimands:
        if estimand.function is None:
            assert estimand.method == "counts", estimand.id


def test_every_confirmatory_estimand_carries_a_decision_rule() -> None:
    """An estimand said to decide a hypothesis, with nothing written down about
    what would decide it, is a place to put a result."""
    for estimand in PLAN.estimands:
        if estimand.role == "confirmatory":
            assert estimand.decision_rule, estimand.id


def test_every_holm_member_has_a_powered_design() -> None:
    for estimand in PLAN.estimands:
        if estimand.holm_family:
            assert estimand.powered_designs, estimand.id


def test_every_record_is_a_v2_work_package_record() -> None:
    pattern = re.compile(r"^results/v2/wp[0-5]/record\.json$")
    for estimand in PLAN.estimands:
        for instance in estimand.instances:
            assert pattern.match(instance.record), (estimand.id, instance.record)


# --------------------------------------------------------------------------- #
# The plan against the documents
# --------------------------------------------------------------------------- #


def _prereg_table_ids() -> set[str]:
    """Estimand ids from §2's table, which is the registered inventory."""
    section = PREREG.split("## 2.", 1)[1].split("## 3.", 1)[0]
    return {
        match.group(1)
        for line in section.splitlines()
        if (match := re.match(r"\|\s*(E\d\.\d\w*)\s*\|", line))
    }


def test_the_plan_and_the_registered_inventory_list_the_same_estimands() -> None:
    """An estimand in one and not the other is either an analysis nobody
    registered or a registration nobody will compute."""
    assert _prereg_table_ids() == set(PLAN.ids)


def test_every_hypothesis_in_the_registration_has_an_estimand() -> None:
    labels = {estimand.hypothesis for estimand in PLAN.estimands if estimand.hypothesis}
    for hypothesis in (
        "H1",
        "H1b",
        "H2",
        "H3",
        "H4a-i",
        "H4a-ii",
        "H4b-i",
        "H4b-ii",
        "H4c",
        "H5",
        "H6",
    ):
        assert hypothesis in labels, hypothesis


def test_h4c_has_its_own_estimand_and_it_is_not_in_the_family() -> None:
    """H4c was added by the superseding registration (DEVIATIONS.md A-36)."""
    estimand = PLAN["E3.3b"]
    assert estimand.hypothesis == "H4c"
    assert estimand.role == "confirmatory"
    assert not estimand.holm_family
    assert estimand.decision_rule
    assert "H4c" in REGISTRATION


def test_e2_1_keeps_both_the_powered_and_the_underpowered_instance() -> None:
    """A-34: the powered contrast moved to WP3 and WP2 stayed a re-analysis.
    The paper must not cite the bridge as though it were the main result."""
    designs = {i.design: i for i in PLAN["E2.1"].instances}
    assert designs["all-176-ids-3-seeds"].powered
    assert designs["all-176-ids-3-seeds"].record == "results/v2/wp3/record.json"
    assert not designs["v1-50-ids-13-clusters"].powered
    assert designs["v1-50-ids-13-clusters"].record == "results/v2/wp2/record.json"


def test_the_exclusions_name_estimands_the_plan_has() -> None:
    known = set(PLAN.ids)
    for exclusion in PLAN.config["exclusions"]:
        applies = exclusion["applies_to"]
        if applies == "all":
            continue
        for estimand_id in applies:
            assert estimand_id in known, (exclusion["id"], estimand_id)


def test_the_checks_all_pass() -> None:
    """Including that every family member's power was simulated on its own
    design. Two of the three were missing until DEVIATIONS.md A-38."""
    failed = [check for check in check_plan(PLAN) if not check["passed"]]
    assert not failed, failed


def test_the_mde_file_covers_every_family_members_powered_design() -> None:
    mdes = json.loads(
        (REPO_ROOT / "prereg" / "minimal_detectable_effects.json").read_text(
            encoding="utf-8"
        )
    )
    simulated = {
        (entry["estimand"], entry["design"])
        for entry in mdes["estimands"]
        if entry.get("design")
    }
    for estimand in PLAN.estimands:
        if not estimand.holm_family:
            continue
        for design in estimand.powered_designs:
            assert (estimand.id, design) in simulated, (estimand.id, design)


# --------------------------------------------------------------------------- #
# What the loader must refuse
# --------------------------------------------------------------------------- #


def test_it_refuses_a_fourth_family_member(tmp_path: Path) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.1b":
            entry["holm_family"] = True
            entry["decision_rule"] = "anything"
            entry["direction"] = "positive"
    with pytest.raises(ValueError, match="not the registered family"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_family_with_a_member_removed(tmp_path: Path) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E3.4":
            entry["holm_family"] = False
    with pytest.raises(ValueError, match="not the registered family"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_function_that_does_not_exist(tmp_path: Path) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.1":
            entry["function"] = "channels_v2.stats.bootstrap:no_such_function"
    with pytest.raises(ValueError, match="no_such_function"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_function_reference_that_is_not_module_colon_name(
    tmp_path: Path,
) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.1":
            entry["function"] = "cluster_bootstrap"
    with pytest.raises(ValueError, match="module:name"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_missing_function_unless_the_method_is_counts(
    tmp_path: Path,
) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.3":
            entry["function"] = None
    with pytest.raises(ValueError, match="rather than 'counts'"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_confirmatory_estimand_with_no_decision_rule(
    tmp_path: Path,
) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E4.1":
            entry["decision_rule"] = None
    with pytest.raises(ValueError, match="confirmatory with no decision rule"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_an_unknown_role(tmp_path: Path) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.3":
            entry["role"] = "interesting"
    with pytest.raises(ValueError, match="is not one of"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_record_path_nothing_will_read(tmp_path: Path) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.3":
            entry["instances"][0]["record"] = "results/v2/wp2/other.json"
    with pytest.raises(ValueError, match="not a v2 work-package record"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_duplicate_estimand(tmp_path: Path) -> None:
    config = _raw()
    config["estimands"].append(dict(config["estimands"][0]))
    with pytest.raises(ValueError, match="listed twice"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_an_estimand_with_no_instance(tmp_path: Path) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E2.3":
            entry["instances"] = []
    with pytest.raises(ValueError, match="no instances"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_loosened_familywise_alpha(tmp_path: Path) -> None:
    config = _raw()
    config["familywise_alpha"] = 0.10
    with pytest.raises(ValueError, match="not the registered"):
        load_analysis_plan(_written(tmp_path, config))


def test_it_refuses_a_holm_member_with_no_direction_and_no_note(
    tmp_path: Path,
) -> None:
    config = _raw()
    for entry in config["estimands"]:
        if entry["id"] == "E3.4":
            entry.pop("direction_note", None)
            entry["direction"] = None
    with pytest.raises(ValueError, match="neither a"):
        load_analysis_plan(_written(tmp_path, config))


def test_an_empty_plan_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no estimands"):
        AnalysisPlan({"estimands": [], "familywise_alpha": 0.05}, source=tmp_path)
