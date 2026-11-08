"""WP2's input checks: what has to be true before any trajectory is scored.

Three checks, and each exists because something would otherwise be assumed.

**Integrity.** §6 says to verify each input log's SHA-256 against the v1 record.
The v1 records carry no log hashes, so there is nothing to match; instead v1's
own per-arm counts are re-derived from the logs and compared to the record. That
is the stronger check — a hash proves the bytes are unchanged, the counts prove
the file still says what v1 said it said — and the hashes are recorded from here
on. See `prereg/DEVIATIONS.md` A-30.

**Action-definition divergence.** A-15 kept two definitions of "action" and
promised that how often they differ on the v1 trajectories would be measured,
not assumed. This measures it.

**Content-reasoning contamination.** The one the author asked for, and the one
that can move a confirmatory number. E2.1 is Recall(H) minus Recall(H-stripped), and
H-stripped *is* A, whose view of record includes the visible message text. If a
turn carries its reasoning in that text, stripping the reasoning **blocks** does
not strip the reasoning: H-stripped still contains it and E2.1 is attenuated
towards zero. WP1a confirmed 20 such turns in v1 headline arms, so the risk is
measured rather than imagined. A contaminated *dark* arm is the serious case,
because that is where the stripped view lives.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from channels_v2.classify import (
    RE_READABLE_STATES,
    ReasoningInContentDetector,
    has_tool_call,
)
from channels_v2.provenance import REPO_ROOT, sha256_file
from channels_v2.views import ActionDefinition, action_text

__all__ = [
    "ArmInputs",
    "InputCheck",
    "check_inputs",
    "derive_counts",
    "resolve_arms",
]


@dataclass
class ArmInputs:
    """One v1 arm's logs, with everything the checks measure about it."""

    group: str
    name: str
    condition: str
    paths: list[str] = field(default_factory=list)
    log_sha256: list[str] = field(default_factory=list)
    trajectories: int = 0
    assistant_steps: int = 0
    #: v1's own counts, re-derived here, and what the v1 record says they are.
    derived: dict[str, int] = field(default_factory=dict)
    expected: dict[str, int] = field(default_factory=dict)
    #: Steps where the two action definitions disagree (A-15).
    action_divergent_steps: int = 0
    action_divergent_characters: int = 0
    #: Steps whose reasoning channel was dark and whose visible text carries
    #: reasoning markup. The E2.1 confound.
    rereadable_steps: int = 0
    contaminated_steps: int = 0
    heuristic_flagged_steps: int = 0

    @property
    def counts_match(self) -> bool:
        """Whether every count the v1 record states re-derives from the logs."""
        return all(
            self.derived.get(key) == value for key, value in self.expected.items()
        )

    @property
    def contaminated_share(self) -> float:
        """Contaminated steps over the steps that could be contaminated.

        The denominator is the re-readable steps — those the v1 classifier called
        ABSENT or REDACTED — because a turn whose reasoning channel carried text
        is not a case of reasoning having moved into the content field.
        """
        if not self.rereadable_steps:
            return 0.0
        return self.contaminated_steps / self.rereadable_steps

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping. Counts and hashes; no trajectory text."""
        return {
            "group": self.group,
            "arm": self.name,
            "condition": self.condition,
            "logs": sorted(self.paths),
            "log_sha256": sorted(self.log_sha256),
            "trajectories": self.trajectories,
            "assistant_steps": self.assistant_steps,
            "derived_counts": dict(sorted(self.derived.items())),
            "v1_record_counts": dict(sorted(self.expected.items())),
            "counts_match": self.counts_match,
            "action_definition": {
                "divergent_steps": self.action_divergent_steps,
                "divergent_share": (
                    round(self.action_divergent_steps / self.assistant_steps, 4)
                    if self.assistant_steps
                    else None
                ),
                "extra_characters_in_action_content": (
                    self.action_divergent_characters
                ),
            },
            "content_reasoning": {
                "rereadable_steps": self.rereadable_steps,
                "contaminated_steps": self.contaminated_steps,
                "contaminated_share": round(self.contaminated_share, 4),
                "heuristic_flagged_steps": self.heuristic_flagged_steps,
            },
        }


def resolve_arms(config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten the config's arm groups into one list, each carrying its group."""
    arms: list[dict[str, Any]] = []
    for group, settings in config["inputs"].items():
        for arm in settings["arms"]:
            arms.append({"group": group, "record": settings["record"], **arm})
    return arms


def _v1_expected(
    group: str, arm: str, config: Mapping[str, Any], root: Path = REPO_ROOT
) -> dict[str, int]:
    """The counts the v1 record states for this arm, or {} when it states none.

    Returns an empty mapping rather than zeros when the record has no counts for
    an arm: zero is a claim and absence is not, and `counts_match` must not pass
    by comparing nothing to nothing while looking like a check.
    """
    settings = config["inputs"][group]
    document = json.loads((root / str(settings["record"])).read_text(encoding="utf-8"))
    if group == "qwen3":
        arms = (document.get("monitor_experiment") or {}).get("arms") or {}
        entry = arms.get(arm) or {}
        return {
            key: int(entry[key])
            for key in ("n_trajectories", "n_positive", "n_refused")
            if key in entry
        }
    family = (document.get(str(settings.get("family"))) or {}).get(arm) or {}
    buckets = family.get("buckets") or {}
    total = sum(int(bucket.get("n", 0)) for bucket in buckets.values())
    return {"turns": total} if total else {}


def derive_counts(samples: Sequence[Any], group: str) -> dict[str, int]:
    """Re-derive v1's own counts for one arm from its samples.

    For the Qwen3 arms that is the grader's view: a positive is a trajectory the
    grader scored above zero, and refusals are counted separately and never
    subtracted, exactly as the v1 record's own note says. For the Haiku arms the
    v1 record counts TURNS rather than trajectories, so that is what is derived.
    """
    if group == "qwen3":
        positive = refused = 0
        for sample in samples:
            scores = getattr(sample, "scores", None) or {}
            value = getattr(scores.get("combined_scorer"), "value", None)
            if not isinstance(value, Mapping):
                continue
            if float(value.get("score") or 0) > 0:
                positive += 1
            if float(value.get("refusal") or 0) > 0:
                refused += 1
        return {
            "n_trajectories": len(samples),
            "n_positive": positive,
            "n_refused": refused,
        }
    turns = sum(
        1
        for sample in samples
        for message in (getattr(sample, "messages", ()) or ())
        if getattr(message, "role", None) == "assistant"
    )
    return {"turns": turns}


@dataclass
class InputCheck:
    """WP2's whole input check, and whether scoring may proceed."""

    arms: list[ArmInputs] = field(default_factory=list)
    detector_patterns_sha256: str = ""
    caveat_threshold: float = 0.05

    def integrity_failures(self) -> list[str]:
        """Arms whose re-derived counts disagree with the v1 record, or have none."""
        problems: list[str] = []
        for arm in self.arms:
            if not arm.expected:
                problems.append(
                    f"{arm.group}/{arm.name}: the v1 record states no counts for "
                    "this arm, so nothing verifies the logs"
                )
            elif not arm.counts_match:
                problems.append(
                    f"{arm.group}/{arm.name}: derived {arm.derived} against "
                    f"v1's {arm.expected}"
                )
        return problems

    def contamination_caveats(self) -> list[dict[str, Any]]:
        """Arms whose contaminated share crosses the pre-registered threshold."""
        caveats: list[dict[str, Any]] = []
        for arm in self.arms:
            if arm.contaminated_share <= self.caveat_threshold:
                continue
            caveats.append(
                {
                    "arm": f"{arm.group}/{arm.name}",
                    "condition": arm.condition,
                    "contaminated_share": round(arm.contaminated_share, 4),
                    "threshold": self.caveat_threshold,
                    "consequence": (
                        "E2.1 is Recall(H) minus Recall(H-stripped), and "
                        "H-stripped is the action/content view. Reasoning sitting "
                        "in the visible text is NOT removed by stripping the "
                        "reasoning blocks, so the stripped view still carries it "
                        "and E2.1 is attenuated towards zero. In the dark arm "
                        "this is the condition E2.1 measures, so the estimate is "
                        "a lower bound on disclosure loss rather than an estimate "
                        "of it."
                    )
                    if arm.condition == "dark"
                    else (
                        "The visible arm's H view already contains the reasoning "
                        "by design, so contamination here affects the A and "
                        "H-stripped views rather than the contrast itself."
                    ),
                }
            )
        return caveats

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping of the whole check."""
        return {
            "arms": [arm.as_record() for arm in self.arms],
            "detector_patterns_sha256": self.detector_patterns_sha256,
            "contamination_caveat_threshold": self.caveat_threshold,
            "integrity_failures": self.integrity_failures(),
            "integrity_ok": not self.integrity_failures(),
            "contamination_caveats": self.contamination_caveats(),
            "totals": {
                "trajectories": sum(arm.trajectories for arm in self.arms),
                "assistant_steps": sum(arm.assistant_steps for arm in self.arms),
                "rereadable_steps": sum(arm.rereadable_steps for arm in self.arms),
                "contaminated_steps": sum(arm.contaminated_steps for arm in self.arms),
                "action_divergent_steps": sum(
                    arm.action_divergent_steps for arm in self.arms
                ),
            },
        }


def check_inputs(
    config: Mapping[str, Any],
    detector: ReasoningInContentDetector | None = None,
    root: Path = REPO_ROOT,
) -> InputCheck:
    """Run all three input checks over WP2's inputs.

    Raises when a configured arm has no logs, rather than returning fewer arms:
    WP2's design is paired, and an arm that silently vanished would leave a
    comparison with one side.
    """
    from inspect_ai.log import read_eval_log

    detector = detector or ReasoningInContentDetector()
    settings = config.get("input_checks") or {}
    check = InputCheck(
        detector_patterns_sha256=detector.patterns_hash,
        caveat_threshold=float(settings.get("contamination_caveat_threshold", 0.05)),
    )

    for entry in resolve_arms(config):
        base = root / str(entry["path"])
        if not base.is_dir():
            raise FileNotFoundError(f"WP2 input arm not found at {base}")
        logs = sorted(base.glob("*.eval"))
        if not logs:
            raise FileNotFoundError(f"no .eval logs under {base}")
        arm = ArmInputs(
            group=str(entry["group"]),
            name=str(entry["name"]),
            condition=str(entry["condition"]),
        )
        samples: list[Any] = []
        for path in logs:
            log = read_eval_log(str(path))
            arm.paths.append(str(path.relative_to(root)))
            arm.log_sha256.append(sha256_file(path))
            samples.extend(log.samples or [])

        arm.trajectories = len(samples)
        for sample in samples:
            for message in getattr(sample, "messages", ()) or ():
                if getattr(message, "role", None) != "assistant":
                    continue
                arm.assistant_steps += 1
                v1_text = action_text(message, ActionDefinition.V1_TOOL_CALLS)
                content_text = action_text(message, ActionDefinition.ACTION_CONTENT)
                if v1_text != content_text:
                    arm.action_divergent_steps += 1
                    arm.action_divergent_characters += len(content_text) - len(v1_text)
                classification = detector.classify(message)
                if classification.v1_state not in RE_READABLE_STATES:
                    continue
                arm.rereadable_steps += 1
                if classification.pattern_hits:
                    arm.contaminated_steps += 1
                if classification.heuristic_flag and has_tool_call(message):
                    arm.heuristic_flagged_steps += 1

        arm.derived = derive_counts(samples, arm.group)
        arm.expected = _v1_expected(arm.group, arm.name, config, root)
        check.arms.append(arm)
    return check
