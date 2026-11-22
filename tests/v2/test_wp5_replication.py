"""WP5: H6, and the four ways a replication can flatter itself.

A replication is easy to get wrong in the direction of agreement, so each of
these guards one way this one could have:

* **quoting v1 from memory.** The baseline is read from the frozen v1 record by
  the same derivation v1's own number checker uses, so WP5's baseline and v1's
  published numbers cannot drift. `test_the_baseline_matches_v1s_published_
  numbers` pins all four arms.
* **calling an unreachable arm dark.** Phala no longer serves the model. A
  contrast with an arm nobody could measure is `inconclusive`; reporting it as
  a refutation would credit the rule with a chance it never had, and reporting
  it as a replication would be worse.
* **letting a failed call stand in for a dark channel.** The same trap WP4 hit.
  WP5 uses WP4's tally, so the guard is inherited, and a test pins that it is.
* **flipping a direction.** `expectation` records what v1 MEASURED, so the dark
  and bright arms cannot be swapped by a sign error in the comparison.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from channels_v2.provenance import REPO_ROOT
from channels_v2.wp4_probe.discordance import CellRates
from channels_v2.wp5_replication.replication import (
    BRIGHT_AT_LEAST,
    DARK_AT_MOST,
    ReplicationArm,
    arm_record,
    contrast_verdict,
    h6_call,
    v1_baseline,
)

RECORD = REPO_ROOT / "results" / "v2" / "wp5" / "record.json"


def rates(readable: int, valid: int = 20, *, failed: int = 0) -> CellRates:
    return CellRates(
        model="m",
        provider="p",
        repeats_attempted=valid + failed,
        repeats_invalid_provider=0,
        repeats_failed_call=failed,
        repeats_valid=valid,
        with_post_tool_turn=valid,
        readable_channel=readable,
        readable_channel_or_text=readable,
        produced_reasoning=readable,
        produced_but_not_returned=0,
    )


def arm(name: str, expectation: str, contrast: str = "c") -> ReplicationArm:
    return ReplicationArm(
        name=name, contrast=contrast, model="m", expectation=expectation
    )


# --------------------------------------------------------------------------- #
# The baseline comes out of v1's record
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("v1_arm", "readable", "turns"),
    [
        ("claude-haiku-4.5-interleaved", 667, 667),
        ("claude-haiku-4.5-replicate", 0, 661),
        ("nemotron-3.5-pin-deepinfra", 0, 559),
        ("nemotron-3.5-pin-phala", 355, 355),
    ],
)
def test_the_baseline_matches_v1s_published_numbers(
    v1_arm: str, readable: int, turns: int
) -> None:
    """These four pairs are in v1's manuscript. If the loader ever disagrees
    with them, either v1's record moved — which ground rule 1 forbids — or the
    derivation drifted from the one v1's checker uses."""
    baseline = v1_baseline(v1_arm)
    assert baseline is not None, v1_arm
    assert (baseline["readable"], baseline["post_tool_turns"]) == (readable, turns)


def test_an_arm_v1_never_ran_has_no_baseline_rather_than_zeros() -> None:
    """A missing arm is not an arm that measured nothing."""
    assert v1_baseline("no-such-arm") is None


# --------------------------------------------------------------------------- #
# Direction, and the thresholds
# --------------------------------------------------------------------------- #


def test_the_registered_thresholds_are_the_registered_numbers() -> None:
    assert (DARK_AT_MOST, BRIGHT_AT_LEAST) == (0.05, 0.95)


def test_an_expectation_outside_the_two_directions_is_refused() -> None:
    with pytest.raises(ValueError, match="dark"):
        ReplicationArm(name="x", contrast="c", model="m", expectation="either")


def test_a_dark_arm_still_dark_and_a_bright_arm_still_bright_replicate() -> None:
    dark = arm_record(arm("d", "dark"), rates(0), None)
    bright = arm_record(arm("b", "bright"), rates(20), None)
    assert dark["replicated_direction"] is True
    assert bright["replicated_direction"] is True
    verdict = contrast_verdict("c", dark, bright)
    assert verdict["call"] == "replicates"
    assert verdict["arms_that_moved"] == []


def test_a_bright_arm_gone_dark_refutes_the_contrast() -> None:
    """What the header contrast did: v1 saw 667 of 667, this run sees none."""
    dark = arm_record(arm("d", "dark"), rates(0), None)
    bright = arm_record(arm("b", "bright"), rates(0), None)
    verdict = contrast_verdict("header", dark, bright)
    assert verdict["call"] == "does not replicate"
    assert verdict["arms_that_moved"] == ["b"]


def test_a_dark_arm_gone_bright_also_refutes_the_contrast() -> None:
    """What the route contrast's DeepInfra arm did: v1 saw 0 of 559."""
    dark = arm_record(arm("d", "dark"), rates(20), None)
    bright = arm_record(arm("b", "bright"), rates(20), None)
    verdict = contrast_verdict("route", dark, bright)
    assert verdict["call"] == "does not replicate"
    assert verdict["arms_that_moved"] == ["d"]


def test_a_share_inside_the_thresholds_is_not_a_replication() -> None:
    """0.90 is neither at most 0.05 nor at least 0.95. The rule is a threshold
    on each arm, not a gap between them."""
    dark = arm_record(arm("d", "dark"), rates(0), None)
    bright = arm_record(arm("b", "bright"), rates(18), None)
    assert bright["replicated_direction"] is False
    assert contrast_verdict("c", dark, bright)["call"] == "does not replicate"


# --------------------------------------------------------------------------- #
# An arm nobody could measure
# --------------------------------------------------------------------------- #


def test_an_unreachable_arm_makes_the_contrast_inconclusive() -> None:
    dark = arm_record(arm("d", "dark"), rates(20), None)
    gone = arm_record(
        ReplicationArm(
            name="b",
            contrast="c",
            model="m",
            expectation="bright",
            unavailable="the provider no longer serves this model",
        ),
        None,
        None,
    )
    assert gone["now"] is None
    assert gone["replicated_direction"] is None
    verdict = contrast_verdict("route", dark, gone)
    assert verdict["call"] == "inconclusive"
    assert verdict["arms_not_measured"] == ["b"]
    # The dark arm still moved, and the record says so even though the
    # contrast cannot be called.
    assert verdict["arms_that_moved"] == ["d"]


def test_an_arm_whose_every_call_failed_is_also_not_measured() -> None:
    """Inherited from WP4's tally: five rejected requests are not five dark
    turns. If this ever fails, WP5 has stopped sharing that guard."""
    dark = arm_record(arm("d", "dark"), rates(0), None)
    broken = arm_record(arm("b", "bright"), rates(0, valid=0, failed=20), None)
    assert broken["now"]["repeats_failed_call"] == 20
    assert broken["now"]["readable_share"] is None
    assert broken["replicated_direction"] is None
    assert contrast_verdict("c", dark, broken)["call"] == "inconclusive"


# --------------------------------------------------------------------------- #
# H6 over both contrasts
# --------------------------------------------------------------------------- #


def verdict(name: str, call: str) -> dict[str, Any]:
    return {"contrast": name, "call": call}


def test_h6_needs_both_contrasts_to_replicate() -> None:
    assert h6_call(
        [verdict("header", "replicates"), verdict("route", "replicates")]
    )["call"] == "supported"


def test_one_measured_failure_refutes_h6_whatever_the_other_contrast_does() -> None:
    """H6 asks for both, so a single measured failure settles it. An
    unmeasurable arm elsewhere cannot take that evidence away."""
    for other in ("replicates", "inconclusive", "does not replicate"):
        call = h6_call(
            [verdict("header", "does not replicate"), verdict("route", other)]
        )
        assert call["call"] == "not supported", other


def test_h6_is_inconclusive_when_nothing_failed_but_something_was_unmeasured() -> None:
    call = h6_call([verdict("header", "replicates"), verdict("route", "inconclusive")])
    assert call["call"] == "inconclusive"


# --------------------------------------------------------------------------- #
# The committed record
# --------------------------------------------------------------------------- #


def record() -> dict[str, Any]:
    if not RECORD.is_file():
        pytest.skip("WP5 has not run")
    loaded = json.loads(RECORD.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_every_declared_arm_is_in_the_record_including_the_unavailable_one() -> None:
    """An arm absent from the record would read as an arm the design never
    had, and the missing one is the whole reason the route contrast cannot be
    called."""
    rows = record()["arms"]
    names = {str(row["arm"]) for row in rows}
    assert {"header-on", "header-off", "route-deepinfra", "route-phala"} <= names
    phala = next(row for row in rows if row["arm"] == "route-phala")
    assert phala["now"] is None
    assert phala["unavailable"]


def test_each_contrast_pairs_one_dark_arm_with_one_bright_arm() -> None:
    rows = {str(row["arm"]): row for row in record()["arms"]}
    for contrast in record()["e5_1"]["contrasts"]:
        dark = rows[str(contrast["dark_arm"])]
        bright = rows[str(contrast["bright_arm"])]
        assert dark["expectation"] == "dark", contrast["contrast"]
        assert bright["expectation"] == "bright", contrast["contrast"]


def test_the_recorded_verdicts_follow_from_the_recorded_shares() -> None:
    """The calls are recomputed from the record's own numbers, so a verdict
    that was written by hand or left stale by an edit fails here."""
    rows = {str(row["arm"]): row for row in record()["arms"]}
    for contrast in record()["e5_1"]["contrasts"]:
        recomputed = contrast_verdict(
            str(contrast["contrast"]),
            rows[str(contrast["dark_arm"])],
            rows[str(contrast["bright_arm"])],
        )
        assert recomputed["call"] == contrast["call"], contrast["contrast"]
        assert recomputed["arms_that_moved"] == contrast["arms_that_moved"]


def test_h6s_recorded_call_follows_from_the_recorded_contrasts() -> None:
    block = record()
    assert (
        h6_call(block["e5_1"]["contrasts"])["call"] == block["h6"]["call"]
    )


def test_the_endpoints_snapshot_is_the_evidence_that_phala_is_gone() -> None:
    """The claim is about the fleet, so it has to rest on the fleet's own
    answer rather than on a 404 from a pinned request."""
    snapshot = record()["endpoints_snapshot"]
    listing = snapshot["nvidia/nemotron-3.5-lightning"]
    providers = {str(name).lower() for name in listing["providers"]}
    assert "phala" not in providers
    assert listing["endpoint_count"] >= 2


# --------------------------------------------------------------------------- #
# DEVIATIONS.md B-4: the reasoning request is held at v1's, per arm
# --------------------------------------------------------------------------- #


def _wp5_driver() -> Any:
    import importlib.util

    from channels_v2.provenance import REPO_ROOT

    spec = importlib.util.spec_from_file_location(
        "wp5_driver_under_test", REPO_ROOT / "scripts" / "v2" / "wp5.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_an_arm_can_send_no_reasoning_key_at_all() -> None:
    wp5 = _wp5_driver()
    config = wp5.load_config(
        wp5.REPO_ROOT / "config" / "v2" / "wp5_v1_parameters.yaml"
    )
    arms = {arm.name: arm for arm in wp5.arms_from_config(config)}
    assert arms["route-deepinfra"].reasoning is None
    assert arms["route-deepinfra"].as_record()["reasoning_sent"] is None
    assert dict(arms["header-on"].reasoning or {}) == {"max_tokens": 2048}


def test_the_original_config_still_sends_its_default_to_every_arm() -> None:
    wp5 = _wp5_driver()
    arms = wp5.arms_from_config(wp5.load_config())
    assert {tuple(sorted((arm.reasoning or {}).items())) for arm in arms} == {
        (("enabled", True),)
    }


def test_the_v1_parameter_arms_send_what_v1_recorded_sending() -> None:
    """The replication is only a replication if each arm's request is v1's.
    Read from v1's frozen record, not restated here."""
    from channels_v2.wp5_replication.replication import V1_FOLLOWUP_RECORD

    wp5 = _wp5_driver()
    v1 = json.loads(V1_FOLLOWUP_RECORD.read_text(encoding="utf-8"))
    config = wp5.load_config(
        wp5.REPO_ROOT / "config" / "v2" / "wp5_v1_parameters.yaml"
    )
    checked = 0
    for arm in wp5.arms_from_config(config):
        if not arm.v1_arm:
            continue
        recorded = {
            json.dumps(block["first_call_config"].get("extra_body_reasoning"))
            for family, arms in v1.items()
            if isinstance(arms, dict)
            for name, block in arms.items()
            if name == arm.v1_arm and isinstance(block, dict)
        }
        assert len(recorded) == 1, (arm.v1_arm, recorded)
        sent = json.dumps(dict(arm.reasoning) if arm.reasoning else None)
        assert sent == recorded.pop(), arm.name
        checked += 1
    assert checked == 4


def test_the_registered_h6_test_sends_v1s_request_on_the_wire() -> None:
    """The record, not only the config, shows what each v1 arm sent."""
    path = REPO_ROOT / "results" / "v2" / "wp5_v1_parameters" / "record.json"
    if not path.is_file():
        pytest.skip("not run")
    record = json.loads(path.read_text(encoding="utf-8"))
    sent = {row["arm"]: row["reasoning_sent"] for row in record["arms"]}
    assert sent["header-on"] == {"max_tokens": 2048}
    assert sent["header-off"] == {"max_tokens": 2048}
    assert sent["route-deepinfra"] is None


def test_the_measurement_window_comes_from_the_responses() -> None:
    for name in ("wp5", "wp5_v1_parameters"):
        path = REPO_ROOT / "results" / "v2" / name / "record.json"
        if not path.is_file():
            continue
        window = json.loads(path.read_text(encoding="utf-8"))["measurement_window"]
        assert "created" in window["basis"]
        assert window["responses_dated"] > 0
