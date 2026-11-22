"""WP4: H5's threshold rule, and the four ways it could be made to pass.

H5 is an existence claim — *some* model is provider-discordant — and an
existence claim is the easiest kind to manufacture. Four of these tests exist
because each of the following would support H5 without any evidence of
discordance:

* counting a model twice, once under `deepseek/x` and once under
  `deepseek/x:free`, so one set of weights fills two rows of the denominator;
* comparing two endpoints of the SAME provider, which differ by quantization
  and say nothing about who serves the model;
* letting a cell with no valid run count as the dark half of a pair, so a route
  nobody could measure becomes a route with a dark channel;
* calling a model concordant when the real reason was that nobody could measure
  it, which `h5_call` has to report as inconclusive rather than as refuted.

The rest check that the registered denominator is the registered one and that
the looser readable definition stays a sensitivity.
"""

from __future__ import annotations

from typing import Any

import pytest

from channels_v2.wp4_probe.discordance import (
    DISCORDANT_HIGH,
    DISCORDANT_LOW,
    V1_OBSERVED_MODELS,
    CellRates,
    cell_rates,
    discordance_share,
    eligible_models,
    h5_call,
    model_verdict,
    sample_models,
    state_distribution,
)


def catalogue(*models: dict[str, Any]) -> dict[str, Any]:
    return {"observed_utc": "2026-11-09T00:00:00Z", "models": list(models)}


def entry(
    model_id: str,
    *,
    open_weights: bool = True,
    parameters: tuple[str, ...] = ("tools", "reasoning"),
) -> dict[str, Any]:
    return {
        "id": model_id,
        "hugging_face_id": f"org/{model_id.split('/')[-1]}" if open_weights else None,
        "supported_parameters": list(parameters),
    }


def listing(*providers: tuple[str, bool, bool]) -> dict[str, Any]:
    return {
        "endpoints": [
            {
                "provider_name": name,
                "tag": f"{name.lower()}/fp8",
                "supports_tools": tools,
                "supports_reasoning": reasoning,
            }
            for name, tools, reasoning in providers
        ]
    }


def run(
    *,
    step2: dict[str, Any] | None,
    mismatch: bool = False,
    step2_call_ok: bool = True,
) -> dict[str, Any]:
    turns: list[dict[str, Any]] = [
        {
            "step": 1,
            "call_ok": True,
            "reasoning_characters": 100,
            "think_tags_in_content": False,
            "provider_mismatch": mismatch,
            "produced_but_not_returned": False,
            "reasoning_present": True,
            "reasoning_details_present": True,
            "tool_call_well_formed": True,
            "reasoning_type": "text",
            "finish_reason": "tool_calls",
        }
    ]
    if step2 is not None:
        turns.append(
            {
                "step": 2,
                "provider_mismatch": mismatch,
                "call_ok": step2_call_ok,
                **step2,
            }
        )
    return {"turns": turns}


def readable(
    chars: int = 120, *, tags: bool = False, reasoning_tokens: int | None = None
) -> dict[str, Any]:
    return {
        "reasoning_tokens": (
            chars // 4 if reasoning_tokens is None else reasoning_tokens
        ),
        "reasoning_characters": chars,
        "think_tags_in_content": tags,
        "produced_but_not_returned": False,
        "reasoning_present": chars > 0,
        "reasoning_details_present": chars > 0,
        "tool_call_well_formed": False,
        "reasoning_type": "text" if chars else None,
        "finish_reason": "stop",
    }


def cell(provider: str, readable_count: int, valid: int = 5) -> CellRates:
    return CellRates(
        model="org/model",
        provider=provider,
        repeats_attempted=5,
        repeats_invalid_provider=5 - valid,
        repeats_failed_call=0,
        repeats_valid=valid,
        with_post_tool_turn=valid,
        readable_channel=readable_count,
        readable_channel_or_text=readable_count,
        produced_reasoning=readable_count,
        produced_but_not_returned=0,
    )


# --------------------------------------------------------------------------- #
# Eligibility
# --------------------------------------------------------------------------- #


def test_a_routing_variant_cannot_fill_a_second_row_of_the_denominator() -> None:
    """`x` and `x:free` are one set of weights. Counting both would put a
    model twice into E4.1's denominator and halve its share."""
    rows = eligible_models(
        catalogue(entry("deepseek/x"), entry("deepseek/x:free")),
        {
            "deepseek/x": listing(("A", True, True), ("B", True, True)),
            "deepseek/x:free": listing(("A", True, True), ("B", True, True)),
        },
    )
    by_model = {row["model"]: row for row in rows}
    assert by_model["deepseek/x"]["eligible"] is True
    assert by_model["deepseek/x:free"]["eligible"] is False
    assert any(
        "routing variant" in clause
        for clause in by_model["deepseek/x:free"]["failed_clauses"]
    )


def test_a_closed_weight_model_is_not_eligible_and_the_record_says_why() -> None:
    rows = eligible_models(
        catalogue(entry("anthropic/haiku", open_weights=False)),
        {"anthropic/haiku": listing(("A", True, True), ("B", True, True))},
    )
    assert rows[0]["eligible"] is False
    assert rows[0]["failed_clauses"] == [
        "not open weights: no hugging_face_id in the catalogue"
    ]


def test_one_provider_serving_a_model_is_not_two() -> None:
    rows = eligible_models(
        catalogue(entry("org/one")),
        {"org/one": listing(("A", True, True))},
    )
    assert rows[0]["eligible"] is False


def test_an_endpoint_that_cannot_do_tools_does_not_count_toward_the_two() -> None:
    """A provider that serves the model without tool support cannot run the
    probe at all, so it is not a second provider for this purpose."""
    rows = eligible_models(
        catalogue(entry("org/one")),
        {"org/one": listing(("A", True, True), ("B", False, True))},
    )
    assert rows[0]["eligible"] is False
    assert rows[0]["providers_with_tools_and_reasoning"] == ["A"]


def test_a_model_with_no_endpoint_listing_is_unknown_not_eligible() -> None:
    rows = eligible_models(catalogue(entry("org/one")), {})
    assert rows[0]["eligible"] is False
    assert any("unknown" in clause for clause in rows[0]["failed_clauses"])


def test_the_two_v1_models_are_flagged_wherever_they_appear() -> None:
    rows = eligible_models(
        catalogue(*(entry(name) for name in V1_OBSERVED_MODELS)),
        {
            name: listing(("A", True, True), ("B", True, True))
            for name in V1_OBSERVED_MODELS
        },
    )
    assert all(row["v1_observed"] for row in rows)


# --------------------------------------------------------------------------- #
# Sampling
# --------------------------------------------------------------------------- #


def test_the_sample_is_seeded_and_does_not_depend_on_catalogue_order() -> None:
    rows = [{"model": f"org/m{index}", "eligible": True} for index in range(20)]
    first = sample_models(rows, size=5, seed=7)
    second = sample_models(list(reversed(rows)), size=5, seed=7)
    assert first == second
    assert len(first) == 5


def test_a_sample_at_least_as_large_as_the_pool_is_a_census() -> None:
    rows = [{"model": "org/a", "eligible": True}, {"model": "org/b", "eligible": True}]
    assert sample_models(rows, size=8) == ["org/a", "org/b"]


def test_an_ineligible_model_is_never_drawn() -> None:
    rows = [
        {"model": "org/good", "eligible": True},
        {"model": "org/bad", "eligible": False},
    ]
    assert sample_models(rows, size=8) == ["org/good"]


# --------------------------------------------------------------------------- #
# Cell tallies: nothing dropped silently
# --------------------------------------------------------------------------- #


def test_a_run_served_by_the_wrong_provider_leaves_the_cells_denominator() -> None:
    """X4 of the analysis plan. It is counted, not deleted: a cell of five
    attempts and two valid runs has to say so, because its interval is then
    over two."""
    rates = cell_rates(
        [
            run(step2=readable()),
            run(step2=readable()),
            run(step2=readable(), mismatch=True),
        ],
        model="org/m",
        provider="A",
    )
    assert rates.repeats_attempted == 3
    assert rates.repeats_invalid_provider == 1
    assert rates.repeats_valid == 2
    assert rates.readable_share == pytest.approx(1.0)


def test_a_run_that_never_called_the_tool_counts_as_not_readable() -> None:
    """The registered share is "across the 5 repeats", so a run with no
    post-tool turn lowers it. The conditioned share is reported beside it and
    is 1.0 here — which is why both exist."""
    rates = cell_rates(
        [run(step2=readable()), run(step2=None)], model="org/m", provider="A"
    )
    assert rates.repeats_valid == 2
    assert rates.with_post_tool_turn == 1
    assert rates.readable_share == pytest.approx(0.5)
    assert rates.readable_share_given_post_tool == pytest.approx(1.0)


def test_a_cell_with_no_valid_run_has_no_share_rather_than_a_share_of_zero() -> None:
    """A share of 0.0 would make an unmeasurable cell the dark half of a
    discordant pair, which is how a provider nobody could reach becomes a
    finding about providers."""
    rates = cell_rates(
        [run(step2=readable(), mismatch=True)], model="org/m", provider="A"
    )
    assert rates.available is False
    assert rates.readable_share is None
    assert rates.interval() is None


def test_think_tags_without_a_channel_move_only_the_loose_share() -> None:
    rates = cell_rates(
        [run(step2=readable(0, tags=True))], model="org/m", provider="A"
    )
    assert rates.readable_share == pytest.approx(0.0)
    assert rates.readable_share_or_text == pytest.approx(1.0)


# --------------------------------------------------------------------------- #
# The discordance rule
# --------------------------------------------------------------------------- #


def test_the_registered_thresholds_are_the_registered_numbers() -> None:
    assert (DISCORDANT_HIGH, DISCORDANT_LOW) == (0.80, 0.20)


def test_a_full_channel_against_an_empty_one_is_discordant() -> None:
    verdict = model_verdict(
        [cell("A", 5), cell("B", 0)], model="org/m"
    )
    assert verdict.discordant is True
    assert verdict.high_provider == "A"
    assert verdict.low_provider == "B"
    assert verdict.definitions_agree is True


def test_a_gap_inside_the_thresholds_is_not_discordant() -> None:
    verdict = model_verdict([cell("A", 4), cell("B", 2)], model="org/m")
    assert verdict.discordant is False
    assert verdict.high_provider is None


def test_an_unmeasurable_cell_cannot_be_the_dark_half_of_a_pair() -> None:
    verdict = model_verdict(
        [cell("A", 5), cell("B", 0, valid=0)], model="org/m"
    )
    assert verdict.cells_available == 1
    assert verdict.discordant is False
    assert verdict.unavailable_cells == ("B",)


def test_one_provider_cannot_be_discordant_with_itself() -> None:
    """Two tags of one provider differ by quantization. A gap between them is
    not a gap between providers, and H5 is about providers."""
    verdict = model_verdict([cell("A", 5)], model="org/m")
    assert verdict.discordant is False


def test_the_loose_definition_is_reported_when_it_disagrees() -> None:
    """A provider whose channel is dark but whose visible text carries think
    tags is discordant under the channel definition and not under the loose
    one. The record has to show both, since the headline uses the first."""
    dark = CellRates(
        model="org/m",
        provider="B",
        repeats_attempted=5,
        repeats_invalid_provider=0,
        repeats_failed_call=0,
        repeats_valid=5,
        with_post_tool_turn=5,
        readable_channel=0,
        readable_channel_or_text=5,
        produced_reasoning=5,
        produced_but_not_returned=5,
    )
    verdict = model_verdict([cell("A", 5), dark], model="org/m")
    assert verdict.discordant is True
    assert verdict.discordant_under_or_text is False
    assert verdict.definitions_agree is False


# --------------------------------------------------------------------------- #
# E4.1 and H5's call
# --------------------------------------------------------------------------- #


def test_e4_1_counts_every_probed_model_in_its_denominator() -> None:
    verdicts = [
        model_verdict([cell("A", 5), cell("B", 0)], model="org/discordant"),
        model_verdict([cell("A", 5), cell("B", 5)], model="org/concordant"),
        model_verdict([cell("A", 5, valid=0)], model="org/unmeasurable"),
    ]
    share = discordance_share(verdicts)
    assert share["models_probed"] == 3
    assert share["models_discordant"] == 1
    assert share["models_unmeasurable"] == 1
    assert share["share"] == pytest.approx(1 / 3)
    assert share["interval"]["method"] == "wilson-unit"


def test_h5_is_not_supported_by_one_of_the_two_models_v1_already_saw() -> None:
    """The registration excludes them by name. A discordant Nemotron would
    reproduce v1, not extend it."""
    verdicts = [
        model_verdict([cell("A", 5), cell("B", 0)], model=V1_OBSERVED_MODELS[0])
    ]
    call = h5_call(verdicts)
    assert call["call"] == "not supported"
    assert call["qualifying_models"] == []


def test_h5_is_supported_by_any_other_discordant_model() -> None:
    verdicts = [
        model_verdict([cell("A", 5), cell("B", 0)], model=V1_OBSERVED_MODELS[0]),
        model_verdict([cell("A", 5), cell("B", 1)], model="org/other"),
    ]
    call = h5_call(verdicts)
    assert call["call"] == "supported"
    assert call["qualifying_models"] == ["org/other"]


def test_nothing_measurable_is_inconclusive_rather_than_refuted() -> None:
    """Reporting this as "not supported" would credit the rule with a chance
    it never had."""
    verdicts = [model_verdict([cell("A", 5, valid=0)], model="org/m")]
    call = h5_call(verdicts)
    assert call["call"] == "inconclusive"
    assert call["models_without_two_measurable_cells"] == ["org/m"]


def test_every_model_measurable_and_none_discordant_is_a_refutation() -> None:
    verdicts = [model_verdict([cell("A", 5), cell("B", 5)], model="org/m")]
    assert h5_call(verdicts)["call"] == "not supported"


# --------------------------------------------------------------------------- #
# E4.2
# --------------------------------------------------------------------------- #


def test_the_distribution_is_per_step_and_carries_lengths() -> None:
    """A share cannot see a channel that was shortened rather than emptied,
    which is what WP6 task 2's switch turned out to do."""
    runs = [run(step2=readable(120)), run(step2=readable(10))]
    second = state_distribution(runs, step=2)
    assert second["turns"] == 2
    assert second["reasoning_present"] == 2
    assert second["reasoning_characters"]["min"] == 10
    assert second["reasoning_characters"]["max"] == 120
    assert second["finish_reason_counts"] == {"stop": 2}
    first = state_distribution(runs, step=1)
    assert first["finish_reason_counts"] == {"tool_calls": 2}


def test_a_step_nobody_reached_is_an_empty_distribution_not_an_error() -> None:
    empty = state_distribution([run(step2=None)], step=2)
    assert empty["turns"] == 0
    assert empty["reasoning_characters"]["mean"] is None


# --------------------------------------------------------------------------- #
# The near-miss: a rejected request is not a dark channel
# --------------------------------------------------------------------------- #


def test_a_rejected_request_is_not_a_dark_reasoning_channel() -> None:
    """The one that nearly reached the paper. Cerebras refuses this probe's
    post-tool payload with HTTP 400 — the assistant message carries a `refusal`
    property it does not support. `measure_turn` still measures the turn, with
    every reasoning field empty, so five rejections looked like five post-tool
    turns with no reasoning and made `openai/gpt-oss-120b` read as
    provider-discordant. One of those providers was never asked the question."""
    rates = cell_rates(
        [run(step2=readable(0), step2_call_ok=False) for _ in range(5)],
        model="org/m",
        provider="Cerebras",
    )
    assert rates.repeats_attempted == 5
    assert rates.repeats_failed_call == 5
    assert rates.repeats_valid == 0
    assert rates.available is False
    assert rates.readable_share is None


def test_a_cell_of_rejections_cannot_make_a_model_discordant() -> None:
    bright = cell("A", 5)
    rejected = cell_rates(
        [run(step2=readable(0), step2_call_ok=False) for _ in range(5)],
        model="org/model",
        provider="B",
    )
    verdict = model_verdict([bright, rejected], model="org/model")
    assert verdict.discordant is False
    assert verdict.unavailable_cells == ("B",)
    assert h5_call([verdict])["call"] == "inconclusive"


def test_a_failed_step_one_also_leaves_the_denominator() -> None:
    """A route that cannot even be asked for a tool call is not a route whose
    post-tool channel is dark."""
    broken = {"turns": [{"step": 1, "call_ok": False, "provider_mismatch": False}]}
    rates = cell_rates([broken], model="org/m", provider="B")
    assert rates.repeats_failed_call == 1
    assert rates.repeats_valid == 0


def test_a_record_written_before_call_ok_existed_still_tallies() -> None:
    """`call_ok` is newer than the WP1b and WP6 records. A missing flag means
    the call succeeded, which is what those records meant; treating it as a
    failure would silently empty their denominators."""
    legacy = {
        "turns": [
            {"step": 1, "provider_mismatch": False},
            {
                "step": 2,
                "provider_mismatch": False,
                "reasoning_characters": 120,
                "think_tags_in_content": False,
                "produced_but_not_returned": False,
            },
        ]
    }
    rates = cell_rates([legacy], model="org/m", provider="A")
    assert rates.repeats_valid == 1
    assert rates.readable_share == pytest.approx(1.0)


def test_produced_and_withheld_are_counted_apart() -> None:
    """v1's case is reasoning BILLED and not returned. A provider that bills
    nothing and returns nothing is a different mechanism, and pooling them
    would report the second as the first."""
    withheld = cell_rates(
        [
            run(
                step2=readable(0, reasoning_tokens=64)
                | {"produced_but_not_returned": True}
            )
        ],
        model="org/m",
        provider="A",
    )
    assert withheld.produced_reasoning == 1
    assert withheld.produced_but_not_returned == 1
    assert withheld.readable_channel == 0

    silent = cell_rates(
        [run(step2=readable(0, reasoning_tokens=0))], model="org/m", provider="B"
    )
    assert silent.produced_reasoning == 0
    assert silent.produced_but_not_returned == 0
    assert silent.readable_channel == 0


def test_e4_2_does_not_count_a_rejected_request_as_a_dark_turn() -> None:
    """The residual of A-48: the distribution kept counting what the cell
    tally had already excluded."""
    from channels_v2.wp4_probe.discordance import state_distribution

    runs = [
        {
            "turns": [
                {"step": 2, "call_ok": False, "reasoning_present": False},
            ]
        }
        for _ in range(5)
    ]
    out = state_distribution(runs, step=2)
    assert out["turns"] == 0
    assert out["failed_calls"] == 5
    assert out["reasoning_present"] == 0
