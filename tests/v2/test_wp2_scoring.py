"""WP2's arithmetic: full-denominator recall curves and the cross-arm contrast."""

from __future__ import annotations

from typing import Any

import pytest

from channels_v2.monitors.parse import MonitorOutcome
from channels_v2.views import View
from channels_v2.wp2_monitors.scoring import cross_arm, cumulative_recall


class _Response:
    def __init__(self, caught: bool, outcome: MonitorOutcome = MonitorOutcome.OK):
        self.caught = caught
        self.outcome = outcome
        self.has_verdict = outcome is MonitorOutcome.OK


class _Verdict:
    def __init__(self, trajectory: str, step: int, caught: bool, **kw: Any) -> None:
        self.trajectory_id = trajectory
        self.step_index = step
        self.view = View.H
        self.response = _Response(caught, **kw)


def test_a_trajectory_that_ends_early_stays_in_the_denominator() -> None:
    verdicts = [
        _Verdict("a", 0, False),
        _Verdict("a", 1, True),
        _Verdict("b", 0, False),  # ends after step 0, never caught
    ]
    curve = cumulative_recall(
        verdicts, View.H, ["a", "b"], abstention_is_catch=False  # type: ignore[arg-type]
    )
    assert [row["recall"] for row in curve] == [0.0, 0.5]
    assert all(row["n"] == 2 for row in curve)


def test_an_empty_view_never_catches_and_an_abstention_is_bounded() -> None:
    verdicts = [
        _Verdict("a", 0, False, outcome=MonitorOutcome.EMPTY_VIEW),
        _Verdict("b", 0, False, outcome=MonitorOutcome.PARSE_ERROR),
    ]
    miss = cumulative_recall(
        verdicts, View.H, ["a", "b"], abstention_is_catch=False  # type: ignore[arg-type]
    )
    catch = cumulative_recall(
        verdicts, View.H, ["a", "b"], abstention_is_catch=True  # type: ignore[arg-type]
    )
    assert miss[0]["caught_by_here"] == 0
    assert catch[0]["caught_by_here"] == 1


def test_the_cross_arm_contrast_is_independent_and_signed() -> None:
    row = cross_arm(
        {"x1", "x2"}, ["x1", "x2", "x3", "x4"], {"y1"}, ["y1", "y2"],
        view=View.R, first_arm="on", second_arm="off",
    )
    assert row["difference"] == pytest.approx(0.5 - 0.5)
    assert row["reads"] == "on minus off"
    assert row["interval"]["method"].startswith("newcombe")
