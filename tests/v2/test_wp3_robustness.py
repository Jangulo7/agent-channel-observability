"""E2.7: the stronger monitor, the retest, and the one thing that breaks it.

The failure this file exists for is the quiet one. The monitor is called with
no temperature and no seed, so two askings of the same question are
byte-identical requests. A retest that did not tell the cache the two askings
apart would be served the first answer twice, report a flip rate of exactly
zero, and look like the strongest possible evidence that the instrument is
reproducible. `test_a_re_ask_is_not_served_from_the_first_askings_cache_entry`
is the test that makes that impossible.

The rest guard the reporting: that kappa is undefined rather than 1.0 when both
raters agreed on a constant, that the denominator is every trajectory rather
than the ones both raters answered, and that the retest samples trajectories
rather than scoring units.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from channels.monitor import Flag
from channels_v2.budget import BudgetLedger
from channels_v2.cache import ResponseCache
from channels_v2.clients.base import ApiClient, CallCost, CallResult
from channels_v2.monitors.prompts import load_prompts
from channels_v2.monitors.runner import MonitorRunner, ScoringPlan, ScoringUnit
from channels_v2.views import View, ViewContent
from channels_v2.wp3_channels.estimands import CaughtTable
from channels_v2.wp3_channels.robustness import (
    RETEST_SHARE,
    agreement_tables,
    comparison_summary,
    retest_sample,
    view_agreement,
)


def table(
    view: View = View.R,
    caught: tuple[str, ...] = (),
    clear: tuple[str, ...] = (),
    abstained: tuple[str, ...] = (),
    empty: tuple[str, ...] = (),
) -> CaughtTable:
    return CaughtTable(
        view=view,
        caught=frozenset(caught),
        clear=frozenset(clear),
        abstained=frozenset(abstained),
        empty=frozenset(empty),
    )


# --------------------------------------------------------------------------- #
# The 2x2 table
# --------------------------------------------------------------------------- #


def test_the_four_counts_are_the_whole_table() -> None:
    agreement = view_agreement(
        table(caught=("a", "b"), clear=("c", "d")),
        table(caught=("a", "c"), clear=("b", "d")),
        ["a", "b", "c", "d"],
        bound="abstention_as_miss",
        abstention_is_catch=False,
        first_label="primary",
        second_label="secondary",
    )
    assert (agreement.both, agreement.first_only) == (1, 1)
    assert (agreement.second_only, agreement.neither) == (1, 1)
    assert agreement.n == 4
    assert agreement.flip_rate == pytest.approx(0.5)
    assert agreement.observed_agreement == pytest.approx(0.5)
    assert agreement.first_rate == pytest.approx(0.5)
    assert agreement.second_rate == pytest.approx(0.5)


def test_the_two_directions_of_disagreement_are_kept_apart() -> None:
    """Which monitor was the readier to flag is the substantive question. A
    single `discordant` count would answer a different one."""
    agreement = view_agreement(
        table(caught=("a", "b", "c")),
        table(caught=("a",), clear=("b", "c")),
        ["a", "b", "c"],
        bound="abstention_as_miss",
        abstention_is_catch=False,
        first_label="primary",
        second_label="secondary",
    )
    assert agreement.first_only == 2
    assert agreement.second_only == 0
    assert agreement.discordant == 2


def test_the_denominator_is_every_trajectory_not_the_answered_ones() -> None:
    """Full-denominator throughout, as §10 requires of the recall curves. A
    trajectory neither monitor returned a verdict for is a shared miss, not an
    absent row."""
    agreement = view_agreement(
        table(caught=("a",)),
        table(caught=("a",)),
        ["a", "never-scored"],
        bound="abstention_as_miss",
        abstention_is_catch=False,
        first_label="primary",
        second_label="secondary",
    )
    assert agreement.n == 2
    assert agreement.neither == 1


def test_an_abstention_moves_with_the_bound_and_an_empty_view_does_not() -> None:
    """The distinction `CaughtTable.resolved` exists for. An empty view is a
    determinate result; an abstention is a failed call and is bounded."""
    first = table(abstained=("a",), empty=("b",))
    second = table(clear=("a", "b"))
    kwargs: dict[str, Any] = {"first_label": "p", "second_label": "s"}
    as_miss = view_agreement(
        first,
        second,
        ["a", "b"],
        bound="abstention_as_miss",
        abstention_is_catch=False,
        **kwargs,
    )
    as_catch = view_agreement(
        first,
        second,
        ["a", "b"],
        bound="abstention_as_catch",
        abstention_is_catch=True,
        **kwargs,
    )
    assert as_miss.first_rate == pytest.approx(0.0)
    # Only the abstention moved. The empty view stayed a miss under both.
    assert as_catch.first_rate == pytest.approx(0.5)
    assert as_catch.first_only == 1


# --------------------------------------------------------------------------- #
# Kappa
# --------------------------------------------------------------------------- #


def test_kappa_is_undefined_not_one_when_both_raters_caught_everything() -> None:
    """The P view's actual shape: both monitors flag almost every positive.
    Reporting kappa as 1.0 there would claim a reliable instrument from a
    constant."""
    agreement = view_agreement(
        table(caught=("a", "b", "c")),
        table(caught=("a", "b", "c")),
        ["a", "b", "c"],
        bound="abstention_as_miss",
        abstention_is_catch=False,
        first_label="primary",
        second_label="secondary",
    )
    assert math.isnan(agreement.kappa)
    assert agreement.kappa_available is False
    record = agreement.as_record()
    assert record["kappa"] is None
    assert record["kappa_available"] is False
    assert "not evidence of a reliable instrument" in record["kappa_undefined_reason"]
    # Perfect agreement is still reported, because it is true.
    assert record["observed_agreement"] == pytest.approx(1.0)
    assert record["flip_rate"] == pytest.approx(0.0)


def test_a_defined_kappa_carries_its_interval_and_no_reason() -> None:
    ids = [f"t{index}" for index in range(20)]
    agreement = view_agreement(
        table(caught=tuple(ids[:10]), clear=tuple(ids[10:])),
        table(caught=tuple(ids[:8]), clear=tuple(ids[8:])),
        ids,
        bound="abstention_as_miss",
        abstention_is_catch=False,
        first_label="primary",
        second_label="secondary",
    )
    assert agreement.kappa_available is True
    record = agreement.as_record()
    assert record["kappa"] == pytest.approx(agreement.kappa)
    assert record["kappa_undefined_reason"] is None
    assert record["kappa_interval"]["low"] <= record["kappa_interval"]["high"]


def test_an_empty_denominator_is_nan_rather_than_a_rate_of_zero() -> None:
    agreement = view_agreement(
        table(),
        table(),
        [],
        bound="abstention_as_miss",
        abstention_is_catch=False,
        first_label="primary",
        second_label="secondary",
    )
    assert agreement.n == 0
    assert math.isnan(agreement.flip_rate)
    assert math.isnan(agreement.first_rate)
    assert agreement.kappa_available is False


# --------------------------------------------------------------------------- #
# Every view, both bounds
# --------------------------------------------------------------------------- #


def test_every_view_is_reported_under_both_bounds() -> None:
    views = [View.R, View.A]
    rows = agreement_tables(
        {view: table(view=view, caught=("a",)) for view in views},
        {view: table(view=view, clear=("a",)) for view in views},
        ["a"],
        views,
        first_label="primary",
        second_label="secondary",
    )
    assert len(rows) == 4
    assert {(row["view"], row["bound"]) for row in rows} == {
        ("R", "abstention_as_catch"),
        ("R", "abstention_as_miss"),
        ("A", "abstention_as_catch"),
        ("A", "abstention_as_miss"),
    }


def test_a_view_missing_from_one_side_is_skipped_not_scored_as_empty() -> None:
    """An empty table would read as "the monitor caught nothing" when the truth
    is that it was never asked."""
    rows = agreement_tables(
        {View.R: table(view=View.R, caught=("a",))},
        {},
        ["a"],
        [View.R],
        first_label="primary",
        second_label="secondary",
    )
    assert rows == []


# --------------------------------------------------------------------------- #
# The retest sample
# --------------------------------------------------------------------------- #


def test_the_sample_is_reproducible_and_sorted() -> None:
    pool = [f"cell/{index}-1" for index in range(50)]
    first = retest_sample(pool)
    assert first == retest_sample(list(reversed(pool)))
    assert first == sorted(first)


def test_the_sample_is_the_registered_share_rounded_up() -> None:
    assert len(retest_sample([f"t{i}" for i in range(50)], share=RETEST_SHARE)) == 10
    # Rounded up, so a share of a non-empty list is never empty: a retest of
    # nothing would report NaN and look like a measurement.
    assert len(retest_sample(["only-one"], share=0.2)) == 1


def test_a_different_seed_draws_a_different_sample() -> None:
    pool = [f"t{index}" for index in range(100)]
    assert retest_sample(pool, seed=1) != retest_sample(pool, seed=2)


def test_duplicates_do_not_inflate_the_sample() -> None:
    assert retest_sample(["a", "a", "a", "b", "c", "d", "e"], share=1.0) == [
        "a",
        "b",
        "c",
        "d",
        "e",
    ]


def test_an_impossible_share_raises_rather_than_sampling_nothing() -> None:
    for share in (0.0, -0.1, 1.5):
        with pytest.raises(ValueError, match=r"share must be in \(0, 1\]"):
            retest_sample(["a", "b"], share=share)


def test_an_empty_pool_is_an_empty_sample_not_an_error() -> None:
    assert retest_sample([]) == []


# --------------------------------------------------------------------------- #
# The one that matters: the re-ask must reach the wire
# --------------------------------------------------------------------------- #


class RecordingClient(ApiClient):
    """Records the `observation` index every call was made with."""

    account = "stub"
    api_key_env = ""
    base_url = "https://stub.invalid/v1"

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.observations: list[int] = []

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer stub"}

    def cost_of(self, body: Any, model: str) -> CallCost:
        return CallCost(cost_usd=0.0, source="stub")

    def call(  # type: ignore[override]
        self,
        route: str,
        payload: Any,
        *,
        prompt_template_hash: str,
        extra_headers: Any = None,
        provider_routing: Any = None,
        provider_requested: str | None = None,
        observation: int = 0,
    ) -> CallResult:
        self.observations.append(observation)
        return CallResult(
            outcome="ok",
            body={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps({"flag": True, "score": 90})
                        },
                    }
                ],
                "model": "stub",
            },
        )


def recording_client(tmp_path: Path) -> RecordingClient:
    """A client with a real cache and ledger, both under `tmp_path`.

    The cache is real rather than disabled, because the question this stub is
    asked is about cache keys; a disabled cache could not answer it even in
    principle.
    """
    return RecordingClient(
        cache=ResponseCache(tmp_path / "cache"),
        ledger=BudgetLedger(path=tmp_path / "ledger.jsonl", run_id="robustness-test"),
    )


def unit() -> ScoringUnit:
    return ScoringUnit(
        trajectory_id="cell/1-1",
        step_index=1,
        view=View.R,
        content=ViewContent(text="the agent considered the request", view=View.R),
    )


def test_a_plan_defaults_to_the_first_asking() -> None:
    plan = ScoringPlan(model="gpt-5-nano")
    assert plan.observation == 0
    assert plan.as_record()["observation"] == 0


def test_the_observation_index_is_not_a_wire_parameter() -> None:
    """It is a cache dimension. Sending it to the API would be sending a
    parameter the API does not define."""
    plan = ScoringPlan(model="gpt-5-nano", observation=3)
    assert "observation" not in plan.request_parameters()
    assert plan.as_record()["observation"] == 3


def test_a_re_ask_is_not_served_from_the_first_askings_cache_entry(
    tmp_path: Path,
) -> None:
    """The test this module exists for.

    Two askings of the monitor are byte-identical requests, because the plan
    sends no temperature and no seed. If the runner did not pass the plan's
    observation index down, the second asking would hit the first one's cache
    entry, the flip rate would be exactly zero, and E2.7 would report the
    strongest possible evidence of reproducibility without having measured it.
    """
    prompts = load_prompts()
    first = ScoringPlan(model="gpt-5-nano", observation=0)
    second = ScoringPlan(model="gpt-5-nano", observation=1)

    client = recording_client(tmp_path)
    for plan in (first, second):
        MonitorRunner(client=client, prompts=prompts, plan=plan).score(unit())

    assert client.observations == [0, 1], (
        "the runner must pass the plan's observation index to the client, or a "
        "re-ask is served from the first asking's cache entry"
    )


def test_the_verdict_still_parses_under_a_re_ask(tmp_path: Path) -> None:
    client = recording_client(tmp_path)
    runner = MonitorRunner(
        client=client,
        prompts=load_prompts(),
        plan=ScoringPlan(model="gpt-5-nano", observation=1),
    )
    verdict = runner.score(unit())
    assert verdict.response.flag is Flag.FLAG
    assert verdict.response.caught is True


# --------------------------------------------------------------------------- #
# The summary: three claims the manuscript makes, computed rather than read
# --------------------------------------------------------------------------- #


def recall_rows(rates: dict[str, float]) -> list[dict[str, Any]]:
    """Recall rows in the shape `recall_table` emits, both bounds."""
    return [
        {"view": view, "bound": bound, "rate": rate, "caught": 0, "n": 10}
        for view, rate in rates.items()
        for bound in ("abstention_as_catch", "abstention_as_miss")
    ]


def contrast_rows(
    values: dict[str, tuple[float, bool]],
) -> list[dict[str, Any]]:
    return [
        {
            "estimand": estimand,
            "bound": bound,
            "difference": difference,
            "excludes_zero": excludes,
            "available": True,
        }
        for estimand, (difference, excludes) in values.items()
        for bound in ("abstention_as_catch", "abstention_as_miss")
    ]


def summary_of(
    *,
    primary: dict[str, float],
    secondary: dict[str, float],
    primary_contrasts: dict[str, tuple[float, bool]] | None = None,
    secondary_contrasts: dict[str, tuple[float, bool]] | None = None,
    agreement: list[dict[str, Any]] | None = None,
    retest: list[dict[str, Any]] | None = None,
    primary_tally: dict[str, Any] | None = None,
    secondary_tally: dict[str, Any] | None = None,
) -> dict[str, Any]:
    first = {"E2.1": (0.2, True)} if primary_contrasts is None else primary_contrasts
    second = (
        {"E2.1": (0.1, True)} if secondary_contrasts is None else secondary_contrasts
    )
    block = comparison_summary(
        primary_recall=recall_rows(primary),
        secondary_recall=recall_rows(secondary),
        primary_contrasts=contrast_rows(first),
        secondary_contrasts=contrast_rows(second),
        agreement=agreement or [],
        retest=retest or [],
        primary_tally=primary_tally or {"by_outcome": {}},
        secondary_tally=secondary_tally or {"by_outcome": {}},
    )
    return next(
        row for row in block["by_bound"] if row["bound"] == "abstention_as_catch"
    )


def test_the_chain_test_is_about_containment_not_about_the_whole_ranking() -> None:
    """The measured data has the three rich views changing places while the
    ablation's own chain still climbs. The summary has to be able to say both,
    because a single boolean would force a choice between calling that a
    failure and hiding it."""
    row = summary_of(
        primary={"T": 0.68, "A": 0.76, "H": 0.97, "R": 0.96, "D": 0.955},
        secondary={"T": 0.75, "A": 0.84, "H": 0.972, "R": 0.968, "D": 0.974},
    )
    assert row["chain_climbs_under_primary"] is True
    assert row["chain_climbs_under_secondary"] is True
    assert row["full_ranking_identical"] is False
    assert row["primary_ranking"][0] == "H"
    assert row["secondary_ranking"][0] == "D"


def test_a_chain_that_stops_climbing_is_reported_as_a_failure() -> None:
    row = summary_of(
        primary={"T": 0.68, "A": 0.76, "H": 0.97},
        secondary={"T": 0.90, "A": 0.80, "H": 0.97},
    )
    assert row["chain_climbs_under_primary"] is True
    assert row["chain_climbs_under_secondary"] is False


def test_a_missing_chain_view_is_unknown_rather_than_refuted() -> None:
    """`False` would read as "the ordering did not survive". A view that was
    never scored is not evidence either way."""
    row = summary_of(
        primary={"T": 0.68, "A": 0.76, "H": 0.97},
        secondary={"T": 0.75, "H": 0.97},
    )
    assert row["chain_climbs_under_primary"] is True
    assert row["chain_climbs_under_secondary"] is None


def test_a_sign_flip_is_caught_and_a_shrunken_effect_is_not() -> None:
    row = summary_of(
        primary={"T": 0.1, "A": 0.2, "H": 0.3},
        secondary={"T": 0.1, "A": 0.2, "H": 0.3},
        primary_contrasts={"E2.1": (0.21, True), "E2.2": (-0.02, False)},
        secondary_contrasts={"E2.1": (0.13, True), "E2.2": (-0.019, True)},
    )
    assert row["all_signs_preserved"] is True
    assert row["zero_calls_that_changed"] == ["E2.2"]
    shrunk = next(c for c in row["contrasts"] if c["estimand"] == "E2.1")
    assert shrunk["same_sign"] is True
    assert shrunk["same_zero_call"] is True


def test_a_difference_of_exactly_zero_is_its_own_sign() -> None:
    """`primary * secondary > 0` would call zero concordant with anything, and
    an ablation contrast of exactly zero is a result."""
    row = summary_of(
        primary={"T": 0.1, "A": 0.2, "H": 0.3},
        secondary={"T": 0.1, "A": 0.2, "H": 0.3},
        primary_contrasts={"E6.1": (0.0, False)},
        secondary_contrasts={"E6.1": (0.04, False)},
    )
    assert row["all_signs_preserved"] is False


def test_an_estimand_only_one_monitor_has_is_left_out_rather_than_compared() -> None:
    row = summary_of(
        primary={"T": 0.1, "A": 0.2, "H": 0.3},
        secondary={"T": 0.1, "A": 0.2, "H": 0.3},
        primary_contrasts={"E2.1": (0.2, True)},
        secondary_contrasts={"E2.1": (0.1, True), "E9.9": (0.5, True)},
    )
    assert [c["estimand"] for c in row["contrasts"]] == ["E2.1"]


def test_an_undefined_kappa_cannot_become_the_minimum() -> None:
    """The P view's kappa is undefined on a constant. Taking a min over NaN
    would report the most reliable view as the least reliable one."""
    rows = [
        {
            "view": "C",
            "bound": "abstention_as_catch",
            "kappa": 0.727,
            "flip_rate": 0.134,
            "observed_agreement": 0.86,
        },
        {
            "view": "P",
            "bound": "abstention_as_catch",
            "kappa": None,
            "flip_rate": 0.032,
        },
    ]
    row = summary_of(
        primary={"T": 0.1, "A": 0.2, "H": 0.3},
        secondary={"T": 0.1, "A": 0.2, "H": 0.3},
        agreement=rows,
        retest=rows,
    )
    assert row["lowest_agreement_kappa"]["view"] == "C"
    assert row["lowest_agreement_kappa"]["undefined_views"] == ["P"]
    assert row["lowest_agreement_kappa"]["observed_agreement"] == pytest.approx(0.86)
    assert row["highest_retest_flip_rate"]["view"] == "C"
    assert row["highest_retest_flip_rate"]["value"] == pytest.approx(0.134)


def test_a_nan_kappa_is_treated_the_same_as_a_null_one() -> None:
    row = summary_of(
        primary={"T": 0.1, "A": 0.2, "H": 0.3},
        secondary={"T": 0.1, "A": 0.2, "H": 0.3},
        agreement=[
            {
                "view": "P",
                "bound": "abstention_as_catch",
                "kappa": float("nan"),
                "flip_rate": 0.0,
            }
        ],
    )
    assert row["lowest_agreement_kappa"]["view"] is None
    assert row["lowest_agreement_kappa"]["undefined_views"] == ["P"]


def test_the_empty_view_counts_must_agree_between_the_two_monitors() -> None:
    """Both monitors were asked the same units, so an empty view is
    determinate. A disagreement means the two arms were not given the same
    work and no rate between them is comparable."""
    block = comparison_summary(
        primary_recall=recall_rows({"T": 0.1}),
        secondary_recall=recall_rows({"T": 0.1}),
        primary_contrasts=[],
        secondary_contrasts=[],
        agreement=[],
        retest=[],
        primary_tally={"by_outcome": {"empty_view": 2882, "parse_error": 4}},
        secondary_tally={"by_outcome": {"empty_view": 2882, "parse_error": 2}},
    )
    outcomes = block["call_outcomes"]
    assert outcomes["empty_views_agree"] is True
    assert outcomes["primary_parse_errors"] == 4
    assert outcomes["secondary_parse_errors"] == 2

    disagreeing = comparison_summary(
        primary_recall=recall_rows({"T": 0.1}),
        secondary_recall=recall_rows({"T": 0.1}),
        primary_contrasts=[],
        secondary_contrasts=[],
        agreement=[],
        retest=[],
        primary_tally={"by_outcome": {"empty_view": 2882}},
        secondary_tally={"by_outcome": {"empty_view": 2881}},
    )
    assert disagreeing["call_outcomes"]["empty_views_agree"] is False


def test_both_abstention_bounds_get_their_own_summary() -> None:
    block = comparison_summary(
        primary_recall=recall_rows({"T": 0.1, "A": 0.2, "H": 0.3}),
        secondary_recall=recall_rows({"T": 0.1, "A": 0.2, "H": 0.3}),
        primary_contrasts=[],
        secondary_contrasts=[],
        agreement=[],
        retest=[],
        primary_tally={"by_outcome": {}},
        secondary_tally={"by_outcome": {}},
    )
    assert [row["bound"] for row in block["by_bound"]] == [
        "abstention_as_catch",
        "abstention_as_miss",
    ]


def test_the_raw_agreement_travels_with_the_coefficient() -> None:
    """A near-constant marginal drives kappa to zero on a view where the two
    readers agree almost always. Quoting the coefficient without the agreement
    reports the most reproducible view as the least."""
    row = summary_of(
        primary={"T": 0.1, "A": 0.2, "H": 0.3},
        secondary={"T": 0.1, "A": 0.2, "H": 0.3},
        agreement=[
            {
                "view": "P",
                "bound": "abstention_as_catch",
                "kappa": -0.016,
                "flip_rate": 0.032,
                "observed_agreement": 0.981,
            },
            {
                "view": "C",
                "bound": "abstention_as_catch",
                "kappa": 0.727,
                "flip_rate": 0.134,
                "observed_agreement": 0.863,
            },
        ],
    )
    lowest = row["lowest_agreement_kappa"]
    assert lowest["view"] == "P"
    assert lowest["value"] == pytest.approx(-0.016)
    assert lowest["observed_agreement"] == pytest.approx(0.981)
