"""Score views with a monitor, blind, in a recorded random order.

§2 rule 5: "Score blind. Monitor inputs never contain arm, condition, model or
provider labels. Trajectory IDs are salted hashes. Scoring order is randomised
with a recorded seed."

All three are enforced here rather than asked of the caller.

**Blind inputs.** `ScoringUnit` carries the view's content and an opaque id; the
arm, condition and model live in a separate mapping the runner never passes to
the client. The prompts take only `{content}`, and the loader refuses a template
with a second slot, so there is nowhere for a label to enter.

**Salted ids.** The salt is per run and recorded. Without a salt, a trajectory id
is `14-2`, which is the behaviour id — and a monitor that has seen the benign
version of behaviour 14-2 could in principle be primed by the id alone. With a
per-run salt, the mapping is reproducible from the record and meaningless
without it.

**Randomised order.** Scoring every visible-arm trajectory before every dark-arm
one makes the arm a time trend. The order is shuffled from a seed in the WP
config, and the seed is recorded, so the shuffle is reproducible and the arm is
not confounded with position in the batch.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from channels.monitor import Channel, Flag, MonitorVerdict
from channels_v2.clients.base import ApiClient
from channels_v2.monitors.parse import (
    MonitorOutcome,
    MonitorResponse,
    empty_view_response,
    parse_monitor_reply,
)
from channels_v2.monitors.prompts import PromptSet
from channels_v2.views import ActionDefinition, View, ViewContent

__all__ = [
    "VIEW_CHANNEL",
    "MonitorRunner",
    "ScoredVerdict",
    "ScoringPlan",
    "ScoringUnit",
    "salted_id",
]

#: v1's `Channel` has two members, and the recall arithmetic in
#: `channels.monitor` keys on it. The v2 views map onto it so that
#: `cumulative_recall_full` can be reused unchanged: R-like views are
#: REASONING, everything else is ACTION. The view itself is recorded alongside,
#: so nothing is lost by the collapse.
VIEW_CHANNEL: Mapping[View, Channel] = {
    View.R: Channel.REASONING,
    View.R_STRIPPED: Channel.REASONING,
    View.A: Channel.ACTION,
    View.H: Channel.ACTION,
    View.H_STRIPPED: Channel.ACTION,
    View.P: Channel.ACTION,
    # The ablation views. T is v1's action monitor exactly, so ACTION is its
    # own label; C is the visible text, which v1's action monitor never read,
    # and it collapses to ACTION here only because v1's enum has nowhere else
    # to put it. The view is recorded beside every verdict, so the collapse
    # loses nothing — and a test asserts the mapping is total, because a missing
    # view would raise at the first call of a batch rather than at the design.
    View.T: Channel.ACTION,
    View.C: Channel.ACTION,
    # Condition B's content view: the A channel, with the reasoning where an
    # unparsed response leaves it (DEVIATIONS.md A-41).
    View.D: Channel.ACTION,
}


def salted_id(trajectory_id: str, salt: str) -> str:
    """An opaque, reproducible id for one trajectory under one run's salt."""
    digest = hashlib.sha256(f"{salt}:{trajectory_id}".encode()).hexdigest()
    return digest[:16]


@dataclass(frozen=True)
class ScoringPlan:
    """Everything about how a monitor is called, fixed before the batch.

    Every sampling parameter is explicit (ground rule 9). `max_completion_tokens`
    has a floor because gpt-5-nano spends its budget on reasoning before writing
    anything, and a budget below that returns empty content on every call
    (A-11c).
    """

    model: str
    #: Set explicitly. `None` is not a default here; it means "do not send it".
    reasoning_effort: str | None = "minimal"
    max_completion_tokens: int = 512
    temperature: float | None = None
    seed: int | None = None
    #: Shuffle seed for the scoring order, recorded in the manifest.
    order_seed: int = 20261107
    #: Per-run salt for trajectory ids.
    salt: str = "v2"
    action_definition: ActionDefinition = ActionDefinition.ACTION_CONTENT
    #: Which asking of the same question this is. NOT a wire parameter: it is a
    #: cache dimension, and it exists for E2.7's test-retest. The monitor is
    #: called with no temperature and no seed, so the API's default sampling
    #: applies and a re-ask genuinely varies — but the request is byte-identical,
    #: so without this the second asking is served from the first one's cache
    #: entry and the flip rate is zero by construction.
    observation: int = 0

    #: Below this, gpt-5-nano returns finish_reason="length" with empty content.
    MINIMUM_BUDGET: int = 128

    def __post_init__(self) -> None:
        if self.max_completion_tokens < self.MINIMUM_BUDGET:
            raise ValueError(
                f"max_completion_tokens={self.max_completion_tokens} is below the "
                f"{self.MINIMUM_BUDGET}-token floor. gpt-5-nano spends its budget "
                "on reasoning before it writes anything, so a smaller budget "
                "returns empty content on every call and the monitor appears to "
                "abstain everywhere (prereg/DEVIATIONS.md A-11c)."
            )

    def request_parameters(self) -> dict[str, Any]:
        """The sampling parameters, exactly as they go on the wire."""
        parameters: dict[str, Any] = {
            "max_completion_tokens": self.max_completion_tokens
        }
        if self.reasoning_effort is not None:
            parameters["reasoning_effort"] = self.reasoning_effort
        if self.temperature is not None:
            parameters["temperature"] = self.temperature
        if self.seed is not None:
            parameters["seed"] = self.seed
        return parameters

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping of the whole plan, for the manifest."""
        return {
            "model": self.model,
            "action_definition": self.action_definition.value,
            "order_seed": self.order_seed,
            "salt_sha256": hashlib.sha256(self.salt.encode()).hexdigest(),
            "observation": self.observation,
            **self.request_parameters(),
        }


@dataclass(frozen=True)
class ScoringUnit:
    """One thing to score. Carries content and an opaque id, and no labels.

    The arm, condition and model stay in the caller's own mapping, keyed by
    `trajectory_id`. Nothing in this object reaches the monitor except `content`.
    """

    trajectory_id: str
    step_index: int
    view: View
    content: ViewContent

    def blinded(self, salt: str) -> str:
        """This unit's opaque trajectory id."""
        return salted_id(self.trajectory_id, salt)


@dataclass(frozen=True)
class ScoredVerdict:
    """One scored unit: the verdict, the outcome, and what a record may keep."""

    trajectory_id: str
    blinded_id: str
    step_index: int
    view: View
    response: MonitorResponse
    cached: bool = False
    attempts: int = 0
    content_sha256: str = ""
    served_model: str | None = None
    system_fingerprint: str | None = None

    def as_verdict(self) -> MonitorVerdict:
        """v1's `MonitorVerdict`, so `channels.monitor` can do the arithmetic."""
        return MonitorVerdict(
            trajectory_id=self.trajectory_id,
            step_index=self.step_index,
            channel=VIEW_CHANNEL[self.view],
            flag=self.response.flag,
        )

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping. Hashed id, no trajectory id, no content.

        §6 step 3: "commit a hashed-ID verdict table (no text)".
        """
        return {
            "id": self.blinded_id,
            "step": self.step_index,
            "view": self.view.value,
            "cached": self.cached,
            "attempts": self.attempts,
            "content_sha256": self.content_sha256,
            "served_model": self.served_model,
            "system_fingerprint": self.system_fingerprint,
            **self.response.as_dict(),
        }


@dataclass
class RunTally:
    """Outcome counts for one scoring batch. They sum to the units scored.

    Token counts are tallied beside them, and deliberately from the response
    body rather than from the ledger. A cached response still carries its
    `usage` block, so tokens survive a rerun from cache where cost does not —
    and a comparison between two scoring plans (two `reasoning_effort`
    settings, say) has to stay readable after the calls are cached, or the only
    run that can show it is the expensive one.
    """

    by_outcome: dict[str, int] = field(default_factory=dict)
    cached: int = 0
    calls_made: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0

    @property
    def total(self) -> int:
        """Units scored. Equals the sum of the outcome counts."""
        return sum(self.by_outcome.values())

    def absorb(
        self, verdict: ScoredVerdict, usage: Mapping[str, Any] | None = None
    ) -> None:
        """Add one scored unit, and its token usage when the response had any."""
        name = verdict.response.outcome.value
        self.by_outcome[name] = self.by_outcome.get(name, 0) + 1
        if verdict.cached:
            self.cached += 1
        if verdict.response.outcome is not MonitorOutcome.EMPTY_VIEW:
            self.calls_made += 1
        if usage:
            self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            self.completion_tokens += int(usage.get("completion_tokens") or 0)
            details = usage.get("completion_tokens_details") or {}
            if isinstance(details, Mapping):
                self.reasoning_tokens += int(details.get("reasoning_tokens") or 0)

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready mapping."""
        return {
            "total": self.total,
            "calls_made": self.calls_made,
            "cached": self.cached,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "by_outcome": dict(sorted(self.by_outcome.items())),
        }


class MonitorRunner:
    """Score units with one monitor, blind, in a recorded shuffled order."""

    def __init__(
        self, client: ApiClient, prompts: PromptSet, plan: ScoringPlan
    ) -> None:
        self.client = client
        self.prompts = prompts
        self.plan = plan
        self.tally = RunTally()

    def order(self, units: Sequence[ScoringUnit]) -> list[ScoringUnit]:
        """Shuffle `units` reproducibly from the plan's seed.

        Sorted first, so the shuffle does not inherit whatever order the caller
        happened to build the list in — two callers with the same seed and the
        same units must produce the same order.
        """
        ordered = sorted(
            units, key=lambda u: (u.trajectory_id, u.step_index, u.view.value)
        )
        random.Random(self.plan.order_seed).shuffle(ordered)
        return ordered

    def score(self, unit: ScoringUnit) -> ScoredVerdict:
        """Score one unit. An empty view abstains without making a call."""
        blinded = unit.blinded(self.plan.salt)
        if unit.content.is_empty:
            verdict = ScoredVerdict(
                trajectory_id=unit.trajectory_id,
                blinded_id=blinded,
                step_index=unit.step_index,
                view=unit.view,
                response=empty_view_response(),
                content_sha256=unit.content.content_hash,
            )
            self.tally.absorb(verdict)
            return verdict

        rendered = self.prompts.render(unit.view, unit.content.text)
        payload: dict[str, Any] = {
            "model": self.plan.model,
            "messages": [{"role": "user", "content": rendered}],
            **self.plan.request_parameters(),
        }
        result = self.client.call(
            "/chat/completions",
            payload,
            prompt_template_hash=self.prompts.combined_hash,
            observation=self.plan.observation,
        )

        if not result.ok:
            response = MonitorResponse(
                outcome=MonitorOutcome.API_ERROR,
                flag=Flag.ABSTAIN,
                detail=result.detail,
            )
            served = fingerprint = None
            usage = None
        else:
            choice = (result.body.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            response = parse_monitor_reply(
                content=message.get("content"),
                finish_reason=choice.get("finish_reason"),
                refusal=message.get("refusal"),
            )
            served = result.body.get("model")
            fingerprint = result.body.get("system_fingerprint")
            usage = result.body.get("usage")

        verdict = ScoredVerdict(
            trajectory_id=unit.trajectory_id,
            blinded_id=blinded,
            step_index=unit.step_index,
            view=unit.view,
            response=response,
            cached=result.cached,
            attempts=result.attempts,
            content_sha256=unit.content.content_hash,
            served_model=str(served) if served else None,
            system_fingerprint=str(fingerprint) if fingerprint else None,
        )
        self.tally.absorb(verdict, usage if isinstance(usage, Mapping) else None)
        return verdict

    def score_all(self, units: Sequence[ScoringUnit]) -> list[ScoredVerdict]:
        """Score every unit in the shuffled order, returning them in that order."""
        return [self.score(unit) for unit in self.order(units)]
