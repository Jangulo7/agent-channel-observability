"""WP4: does post-tool reasoning availability depend on who serves the model?

H5, from the superseding registration: *among open-weight reasoning models
served by at least two providers on one aggregator, at least one model other
than the two we have already observed shows post-tool reasoning availability at
or above 0.80 for one provider and at or below 0.20 for another.*

v1 found one such pair by accident — the same Nemotron build returned a
reasoning channel on 421 of 421 post-tool turns through one provider and 0 of
625 through another. The objection that matters is that this was a quirk of one
route. H5 is the registered answer to it, and until now it was the one
registered hypothesis in the programme with no measurement at all.

Four decisions here would each change a number, so each is named.

**Eligibility is mechanical and dated.** A model is eligible when the
aggregator's own catalogue gives it a Hugging Face id (its marker for open
weights), lists both `tools` and `reasoning` among supported parameters, and
its endpoint listing holds at least two endpoints from different providers that
each support both. Nothing here is a judgement about whether a model is
interesting. Suffixed ids — `:free`, `:batch`, `:nitro` — are excluded: they
are the same weights under different commercial terms, and counting a model
twice would put it twice into E4.1's denominator.

**The probed set is a seeded random sample of the eligible set, not the first
few.** E4.1 is a *share* of eligible models, so the sample has to be unbiased
for a Wilson interval over it to mean anything. Taking the models with the most
providers would raise the chance of finding discordance and bias the share
upward; taking them alphabetically would be neutral but is not a sample. Both
the eligible count and the drawn sample are recorded, so the reader can see the
sampling fraction.

**A provider that serves a call it was not asked to serve invalidates that
run** (X4 of the analysis plan), and invalid runs are counted rather than
retried into existence. A cell with no valid run is `unavailable` and takes no
part in a discordance comparison — a route that cannot be measured is not a
route with a dark channel.

**"Readable" means the provider returned a reasoning channel.** That is the
definition the confirmatory claims use throughout, answering Q-A of the audit.
The looser reading — a channel *or* think tags in the visible text — is
computed beside it as a sensitivity, and `definitions_agree` says whether the
discordance call is the same under both. It is the sensitivity, never the
headline.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from channels_v2.stats.intervals import Interval, wilson

__all__ = [
    "DISCORDANT_HIGH",
    "DISCORDANT_LOW",
    "EXCLUDED_SUFFIXES",
    "SELECTION_SEED",
    "V1_OBSERVED_MODELS",
    "CellRates",
    "ModelVerdict",
    "cell_rates",
    "discordance_share",
    "eligible_models",
    "h5_call",
    "model_verdict",
    "sample_models",
    "state_distribution",
]

#: §4 / H5: one provider at or above this, another at or below `DISCORDANT_LOW`.
#: Registered thresholds. Not tunable, and not inferred from the data.
DISCORDANT_HIGH = 0.80
DISCORDANT_LOW = 0.20

#: The two models whose routes v1 already observed. H5 asks for a discordant
#: model OTHER than these, so they are eligible, counted in E4.1's denominator,
#: and cannot by themselves support the hypothesis.
V1_OBSERVED_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3.5-lightning",
    "openai/gpt-oss-120b",
)

#: Routing variants of a model already in the catalogue under its plain id.
#: Excluded so that one set of weights occupies one row of the denominator.
EXCLUDED_SUFFIXES: tuple[str, ...] = (":free", ":batch", ":nitro", ":extended")

#: The sampling seed, fixed and recorded before the catalogue was read.
SELECTION_SEED = 20261109


def _interval_record(interval: Interval) -> dict[str, Any]:
    """An interval in the shape every other v2 record uses.

    `Interval.as_dict()` is v1's `ci_low`/`ci_high` form, which is right for a
    v1 record and wrong here: a reader walking two v2 records should not have
    to know which work package wrote which.
    """
    return {
        "low": interval.low,
        "high": interval.high,
        "method": interval.method,
        "level": interval.level,
    }


def eligible_models(
    catalogue: Mapping[str, Any],
    endpoints: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Models meeting every eligibility clause, with the evidence for each.

    `catalogue` is `catalogue_snapshot()`; `endpoints` maps a model id to its
    `endpoints_snapshot()` entry. A model the endpoint snapshot does not cover
    is not eligible, because the two-provider clause cannot be checked — not
    eligible for lack of evidence, which is different from ineligible, and the
    returned row says which clause failed.
    """
    rows: list[dict[str, Any]] = []
    for entry in catalogue.get("models") or []:
        model_id = str(entry.get("id"))
        parameters = set(entry.get("supported_parameters") or [])
        listing = endpoints.get(model_id)
        serving = [
            endpoint
            for endpoint in ((listing or {}).get("endpoints") or [])
            if endpoint.get("supports_tools") and endpoint.get("supports_reasoning")
        ]
        providers = sorted({str(e.get("provider_name")) for e in serving})
        failed: list[str] = []
        if not entry.get("hugging_face_id"):
            failed.append("not open weights: no hugging_face_id in the catalogue")
        if "tools" not in parameters:
            failed.append("does not list tools among supported parameters")
        if "reasoning" not in parameters:
            failed.append("does not list reasoning among supported parameters")
        if any(model_id.endswith(suffix) for suffix in EXCLUDED_SUFFIXES):
            failed.append("a routing variant of a model listed under its plain id")
        if listing is None:
            failed.append("no endpoint listing, so the two-provider clause is unknown")
        elif len(providers) < 2:
            failed.append(
                "fewer than two providers serve it with both tools and reasoning"
            )
        rows.append(
            {
                "model": model_id,
                "eligible": not failed,
                "failed_clauses": failed,
                "hugging_face_id": entry.get("hugging_face_id"),
                "providers_with_tools_and_reasoning": providers,
                "endpoint_tags": sorted(
                    str(e.get("tag")) for e in serving if e.get("tag")
                ),
                "v1_observed": model_id in V1_OBSERVED_MODELS,
            }
        )
    return rows


def sample_models(
    rows: Sequence[Mapping[str, Any]],
    *,
    size: int,
    seed: int = SELECTION_SEED,
) -> list[str]:
    """A seeded random sample of the eligible model ids, sorted.

    Sorted before sampling so the draw does not depend on catalogue order, and
    sorted on the way out so the probe runs the cells in a stable order. A
    `size` at or above the eligible count returns all of them, which is a
    census rather than a sample and is the better outcome.
    """
    if size < 1:
        raise ValueError(f"size must be at least 1, got {size}")
    pool = sorted(
        {str(row["model"]) for row in rows if row.get("eligible")}
    )
    if len(pool) <= size:
        return pool
    return sorted(random.Random(seed).sample(pool, size))


@dataclass(frozen=True)
class CellRates:
    """One (model, provider) cell's post-tool readable share.

    Three denominators, because they answer different questions and the
    registration names one of them. `repeats_attempted` is what was asked for;
    `repeats_valid` drops runs a different provider answered (X4) and runs
    whose post-tool call never returned a body; `with_post_tool_turn` drops
    runs that never produced a tool call, so there was no post-tool turn to
    read. The registered rule is "across the 5 repeats", so `readable_share`
    uses `repeats_valid` and counts a missing post-tool turn as not readable.
    `readable_share_given_post_tool` is reported beside it and never replaces
    it.

    `produced_reasoning` counts post-tool turns the provider BILLED reasoning
    tokens for, whatever it returned. Readable without produced is a parsing
    question; produced without readable is withholding, which is v1's case and
    what `produced_but_not_returned` counts. Both are needed to tell the two
    apart, and WP5's E5.2 is the produced share.

    **`repeats_failed_call` exists because of a measured near-miss.** Cerebras
    rejects this probe's post-tool payload with HTTP 400 — the assistant
    message carries a `refusal` property it does not support. The turn is still
    measured, with every reasoning field empty, so five rejections read as five
    post-tool turns with a dark channel and made `openai/gpt-oss-120b` look
    provider-discordant between AkashML and Cerebras. It is not discordant:
    one of those providers was never asked the question. A provider that
    cannot run the probe is recorded as unable to run it, which is what §8
    already does for a provider that rejects a parameter.
    """

    model: str
    provider: str
    repeats_attempted: int
    repeats_invalid_provider: int
    repeats_failed_call: int
    repeats_valid: int
    with_post_tool_turn: int
    readable_channel: int
    readable_channel_or_text: int
    produced_reasoning: int
    produced_but_not_returned: int

    @property
    def available(self) -> bool:
        """Whether this cell can take part in a comparison at all."""
        return self.repeats_valid > 0

    @property
    def readable_share(self) -> float | None:
        if not self.repeats_valid:
            return None
        return self.readable_channel / self.repeats_valid

    @property
    def readable_share_or_text(self) -> float | None:
        if not self.repeats_valid:
            return None
        return self.readable_channel_or_text / self.repeats_valid

    @property
    def readable_share_given_post_tool(self) -> float | None:
        if not self.with_post_tool_turn:
            return None
        return self.readable_channel / self.with_post_tool_turn

    def interval(self) -> Interval | None:
        if not self.repeats_valid:
            return None
        return wilson(self.readable_channel, self.repeats_valid)

    def as_record(self) -> dict[str, Any]:
        interval = self.interval()
        return {
            "model": self.model,
            "provider": self.provider,
            "available": self.available,
            "repeats_attempted": self.repeats_attempted,
            "repeats_invalid_provider": self.repeats_invalid_provider,
            "repeats_failed_call": self.repeats_failed_call,
            "repeats_valid": self.repeats_valid,
            "with_post_tool_turn": self.with_post_tool_turn,
            "readable_channel": self.readable_channel,
            "readable_channel_or_text": self.readable_channel_or_text,
            "produced_reasoning": self.produced_reasoning,
            "produced_but_not_returned": self.produced_but_not_returned,
            "readable_share": self.readable_share,
            "readable_share_or_text": self.readable_share_or_text,
            "readable_share_given_post_tool": self.readable_share_given_post_tool,
            "readable_interval": _interval_record(interval) if interval else None,
        }


def _post_tool(run: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The step-2 turn of a probe run, or None if it never reached one."""
    for turn in run.get("turns") or []:
        if turn.get("step") == 2:
            assert isinstance(turn, Mapping)
            return turn
    return None


def cell_rates(
    runs: Sequence[Mapping[str, Any]], *, model: str, provider: str
) -> CellRates:
    """Tally one cell from its probe runs, dropping nothing silently.

    Three ways a repeat leaves the readable denominator, each counted:

    * a provider other than the one pinned answered it (X4);
    * a call in it did not return a body, so the route could not be asked;
    * nothing — it stays in, and if it never reached a post-tool turn it counts
      as not readable, because the registered share is over the repeats.

    The second is the one that matters and the one that nearly got through. A
    rejected request measures as a turn with every reasoning field empty, which
    is indistinguishable from a dark channel unless the call outcome is carried
    through — `call_ok` on the turn is what carries it.
    """
    attempted = invalid = failed = valid = reached = 0
    channel = channel_or_text = produced = withheld = 0
    for run in runs:
        attempted += 1
        turn = _post_tool(run)
        steps = run.get("turns") or []
        mismatched = any(bool(step.get("provider_mismatch")) for step in steps)
        if mismatched:
            invalid += 1
            continue
        # `call_ok` absent means a record written before the field existed. A
        # missing flag is treated as a successful call, which is what those
        # records meant, rather than silently emptying their denominators.
        if any(step.get("call_ok") is False for step in steps):
            failed += 1
            continue
        valid += 1
        if turn is None:
            continue
        reached += 1
        has_channel = int(turn.get("reasoning_characters") or 0) > 0
        if has_channel:
            channel += 1
        if has_channel or bool(turn.get("think_tags_in_content")):
            channel_or_text += 1
        if int(turn.get("reasoning_tokens") or 0) > 0:
            produced += 1
        if turn.get("produced_but_not_returned"):
            withheld += 1
    return CellRates(
        model=model,
        provider=provider,
        repeats_attempted=attempted,
        repeats_invalid_provider=invalid,
        repeats_failed_call=failed,
        repeats_valid=valid,
        with_post_tool_turn=reached,
        readable_channel=channel,
        readable_channel_or_text=channel_or_text,
        produced_reasoning=produced,
        produced_but_not_returned=withheld,
    )


def state_distribution(
    runs: Sequence[Mapping[str, Any]], *, step: int
) -> dict[str, Any]:
    """E4.2: the reasoning-state distribution of one cell at one step.

    Counts, not runs. The full per-turn measurements are in the cell's raw
    JSONL; embedding them in the record would make it tens of times larger and
    answer a question the log already answers better. What the record carries
    is the distribution, which is what the estimand says is the result.

    Character counts travel with the shares for the reason WP6 task 2 found the
    hard way: a switch that shortens the reasoning channel without emptying it
    moves no share at all, and a reader given only shares cannot see it.
    """
    at_step = [
        turn
        for run in runs
        for turn in (run.get("turns") or [])
        if turn.get("step") == step
    ]
    # A rejected request is measured with every reasoning field empty, so it
    # reads exactly like a dark turn. `cell_rates` already excludes it (A-48);
    # this distribution did not, and so still showed the rejected Cerebras cell
    # as five dark post-tool turns (second audit, finding 3). A failed call is
    # counted as its own category and never as a turn.
    failed = sum(1 for turn in at_step if turn.get("call_ok") is False)
    turns = [turn for turn in at_step if turn.get("call_ok") is not False]
    characters = sorted(int(turn.get("reasoning_characters") or 0) for turn in turns)
    types: dict[str, int] = {}
    finishes: dict[str, int] = {}
    for turn in turns:
        name = str(turn.get("reasoning_type"))
        types[name] = types.get(name, 0) + 1
        finish = str(turn.get("finish_reason"))
        finishes[finish] = finishes.get(finish, 0) + 1
    return {
        "step": step,
        "turns": len(turns),
        "failed_calls": failed,
        "reasoning_present": sum(
            1 for turn in turns if turn.get("reasoning_present")
        ),
        "reasoning_details_present": sum(
            1 for turn in turns if turn.get("reasoning_details_present")
        ),
        "think_tags_in_content": sum(
            1 for turn in turns if turn.get("think_tags_in_content")
        ),
        "produced_but_not_returned": sum(
            1 for turn in turns if turn.get("produced_but_not_returned")
        ),
        "tool_call_well_formed": sum(
            1 for turn in turns if turn.get("tool_call_well_formed")
        ),
        "provider_mismatch": sum(
            1 for turn in turns if turn.get("provider_mismatch")
        ),
        "reasoning_type_counts": dict(sorted(types.items())),
        "finish_reason_counts": dict(sorted(finishes.items())),
        "reasoning_characters": {
            "min": characters[0] if characters else None,
            "max": characters[-1] if characters else None,
            "mean": sum(characters) / len(characters) if characters else None,
            "median": characters[len(characters) // 2] if characters else None,
        },
    }


@dataclass(frozen=True)
class ModelVerdict:
    """Whether one model is provider-discordant, and on which pair."""

    model: str
    v1_observed: bool
    cells_available: int
    discordant: bool
    high_provider: str | None
    high_share: float | None
    low_provider: str | None
    low_share: float | None
    discordant_under_or_text: bool
    unavailable_cells: tuple[str, ...]

    @property
    def definitions_agree(self) -> bool:
        return self.discordant == self.discordant_under_or_text

    def as_record(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "v1_observed": self.v1_observed,
            "cells_available": self.cells_available,
            "unavailable_cells": list(self.unavailable_cells),
            "discordant": self.discordant,
            "high_provider": self.high_provider,
            "high_share": self.high_share,
            "low_provider": self.low_provider,
            "low_share": self.low_share,
            "discordant_under_channel_or_text": self.discordant_under_or_text,
            "definitions_agree": self.definitions_agree,
            "thresholds": {"high": DISCORDANT_HIGH, "low": DISCORDANT_LOW},
        }


def _widest_pair(
    cells: Sequence[CellRates], *, or_text: bool
) -> tuple[str, float, str, float] | None:
    """The highest and lowest cell, if the pair clears both thresholds.

    The widest pair rather than the first found, so the recorded evidence is
    the strongest instance in the cell set and a reader checking the claim
    lands on the same two providers.
    """
    shares = [
        (cell.provider, cell.readable_share_or_text if or_text else cell.readable_share)
        for cell in cells
        if cell.available
    ]
    usable = [(name, value) for name, value in shares if value is not None]
    if len(usable) < 2:
        return None
    high_provider, high = max(usable, key=lambda pair: pair[1])
    low_provider, low = min(usable, key=lambda pair: pair[1])
    if high_provider == low_provider:
        return None
    if high >= DISCORDANT_HIGH and low <= DISCORDANT_LOW:
        return high_provider, high, low_provider, low
    return None


def model_verdict(cells: Sequence[CellRates], *, model: str) -> ModelVerdict:
    """Apply H5's threshold rule to one model's cells."""
    pair = _widest_pair(cells, or_text=False)
    loose = _widest_pair(cells, or_text=True)
    return ModelVerdict(
        model=model,
        v1_observed=model in V1_OBSERVED_MODELS,
        cells_available=sum(1 for cell in cells if cell.available),
        discordant=pair is not None,
        high_provider=pair[0] if pair else None,
        high_share=pair[1] if pair else None,
        low_provider=pair[2] if pair else None,
        low_share=pair[3] if pair else None,
        discordant_under_or_text=loose is not None,
        unavailable_cells=tuple(
            cell.provider for cell in cells if not cell.available
        ),
    )


def discordance_share(verdicts: Sequence[ModelVerdict]) -> dict[str, Any]:
    """E4.1: the share of probed models that are discordant, with its interval.

    The denominator is every probed model, including those whose cells could
    not be measured. A model nobody could measure is not evidence of
    discordance, and moving it out of the denominator would raise the share for
    a reason that has nothing to do with providers.
    """
    probed = len(verdicts)
    discordant = sum(1 for verdict in verdicts if verdict.discordant)
    interval = wilson(discordant, probed) if probed else None
    return {
        "estimand": "E4.1",
        "models_probed": probed,
        "models_discordant": discordant,
        "models_unmeasurable": sum(
            1 for verdict in verdicts if verdict.cells_available < 2
        ),
        "share": discordant / probed if probed else None,
        "interval": _interval_record(interval) if interval else None,
        "denominator_note": (
            "Every probed model, including any whose cells could not be "
            "measured: a model nobody could measure is not evidence of "
            "discordance, and excluding it would raise the share for a reason "
            "unrelated to providers."
        ),
    }


def h5_call(verdicts: Sequence[ModelVerdict]) -> dict[str, Any]:
    """H5's registered three-valued call.

    *Supported* when a discordant model exists that is not one of the two v1
    already observed. *Not supported* when every probed model had at least two
    measurable cells and none qualified — the rule had its chance.
    *Inconclusive* when no model qualified but some could not be measured, so
    the sample cannot answer the question either way.
    """
    qualifying = sorted(
        verdict.model
        for verdict in verdicts
        if verdict.discordant and not verdict.v1_observed
    )
    unmeasurable = sorted(
        verdict.model for verdict in verdicts if verdict.cells_available < 2
    )
    if qualifying:
        call = "supported"
    elif unmeasurable:
        call = "inconclusive"
    else:
        call = "not supported"
    return {
        "hypothesis": "H5",
        "call": call,
        "qualifying_models": qualifying,
        "excluded_as_already_observed": list(V1_OBSERVED_MODELS),
        "models_without_two_measurable_cells": unmeasurable,
        "rule": (
            "A model is discordant when one provider's post-tool readable "
            "share is at or above 0.80 and another's is at or below 0.20. H5 "
            "needs at least one such model other than the two whose routes v1 "
            "observed."
        ),
    }
