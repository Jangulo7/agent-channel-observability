"""Holm over the declared confirmatory family."""

from __future__ import annotations

import pytest

from channels_v2.stats.multiplicity import (
    CONFIRMATORY_FAMILY,
    FAMILYWISE_ALPHA,
    holm,
)


def _by_estimand(results):
    return {r.estimand: r for r in results}


def test_the_family_and_alpha_are_the_registered_ones() -> None:
    assert CONFIRMATORY_FAMILY == ("E2.1", "E3.2", "E3.4")
    assert FAMILYWISE_ALPHA == 0.05


def test_thresholds_step_down_across_the_family() -> None:
    """alpha/3, alpha/2, alpha for ranks 0, 1, 2."""
    results = holm({"E2.1": 0.001, "E3.2": 0.02, "E3.4": 0.04})
    thresholds = [r.threshold for r in results]
    assert thresholds == pytest.approx([0.05 / 3, 0.05 / 2, 0.05])


def test_all_three_can_be_rejected() -> None:
    results = _by_estimand(holm({"E2.1": 0.001, "E3.2": 0.02, "E3.4": 0.04}))
    assert all(results[name].rejected for name in CONFIRMATORY_FAMILY)


def test_the_procedure_stops_at_the_first_failure() -> None:
    """This is what makes it Holm, and skipping it is the usual way to get it wrong.

    0.049 would clear a per-test alpha of 0.05, but it comes after a member that
    failed, so it is retained.
    """
    results = _by_estimand(holm({"E2.1": 0.001, "E3.2": 0.030, "E3.4": 0.049}))
    assert results["E2.1"].rejected is True      # 0.001 <= 0.0167
    assert results["E3.2"].rejected is False     # 0.030 >  0.025
    assert results["E3.4"].rejected is False     # stopped, despite 0.049 <= 0.05
    assert "stops at the first member" in (results["E3.4"].note or "")


def test_a_member_without_a_p_value_still_occupies_its_place() -> None:
    """Dropping it would loosen every other member's threshold."""
    results = _by_estimand(holm({"E2.1": 0.001, "E3.2": 0.02, "E3.4": None}))
    assert results["E2.1"].threshold == pytest.approx(0.05 / 3)
    assert results["E3.2"].threshold == pytest.approx(0.05 / 2)
    assert results["E3.4"].rejected is False
    assert results["E3.4"].p_value is None
    assert "still occupies its place" in (results["E3.4"].note or "")


def test_a_missing_p_value_sorts_last_and_does_not_block_earlier_members() -> None:
    results = _by_estimand(holm({"E2.1": None, "E3.2": 0.001, "E3.4": 0.01}))
    assert results["E3.2"].rejected is True
    assert results["E3.4"].rejected is True
    assert results["E2.1"].rank == 2


def test_the_family_cannot_be_silently_changed() -> None:
    """A correction applied to the tests that happened to run is not a correction."""
    with pytest.raises(ValueError, match="pre-registered"):
        holm({"E2.1": 0.01, "E3.2": 0.02})
    with pytest.raises(ValueError, match="unexpected"):
        holm({"E2.1": 0.01, "E3.2": 0.02, "E3.4": 0.03, "E9.9": 0.001})


def test_a_boundary_p_value_is_rejected() -> None:
    """`<=`, not `<`: Holm's threshold is inclusive."""
    results = _by_estimand(holm({"E2.1": 0.05 / 3, "E3.2": 0.05 / 2, "E3.4": 0.05}))
    assert all(results[name].rejected for name in CONFIRMATORY_FAMILY)


def test_ranks_are_contiguous_and_cover_the_family() -> None:
    results = holm({"E2.1": 0.4, "E3.2": 0.5, "E3.4": 0.6})
    assert sorted(r.rank for r in results) == [0, 1, 2]
    assert {r.estimand for r in results} == set(CONFIRMATORY_FAMILY)


def test_results_are_json_ready() -> None:
    import json

    results = holm({"E2.1": 0.001, "E3.2": 0.02, "E3.4": None})
    json.dumps([r.as_dict() for r in results])
