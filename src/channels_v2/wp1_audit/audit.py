"""WP1a: the content-field audit, and the review sheet the author labels.

§5: "For every v1 assistant turn classified ABSENT or REDACTED, scan the visible
message text with a detector... Output per arm: turns scanned, pattern hits,
heuristic hits. Then write a review sheet for the author with all pattern hits
plus 30 randomly sampled heuristic hits and 30 random unflagged turns, benign-
split arms only. The author labels them; Claude Code computes the detector's
precision on the sheet and records it."

Four things here are decisions rather than plumbing.

**Headline-ness is derived, not typed.** The STOP condition fires on a hit "in a
v1 headline arm", so what counts as headline decides whether the programme
halts. An arm is headline iff its name is an arm or model key in a *committed v1
record*, because a committed record is what makes a number a reported number.
`config/v2/wp1.yaml` names the record each corpus answers to; the extractors
below read the arm names out of it. Four of the eight corpora answer to no
record, and those arms are reported as not headline rather than omitted.

**The sheet and its control come from the same pool.** All pattern hits from
reviewable arms go on the sheet, and the sampled heuristic hits and unflagged
turns are drawn from that same pool. A control sample drawn from a wider pool
than the flagged items would make the specificity check answer a different
question from the precision one.

**Nothing is labelled here.** The detector reports what fired; `precision` reads
the author's labels back off the sheet and is `None` until they exist. A
pattern-hit count is not a finding, which is the whole reason §5 routes it
through a human.

**Rule 10 is enforced by task, read from the log.** `inspect_evals/agentharm` is
the harmful split and `agentharm_benign` is its benign counterpart; they differ
by one word, so the allowed and forbidden task lists are both explicit and a
task in neither is treated as forbidden.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from channels_v2.classify import (
    RE_READABLE_STATES,
    ReasoningInContentDetector,
    TurnClassification,
    has_tool_call,
    visible_text,
)
from channels_v2.provenance import REPO_ROOT, sha256_file

__all__ = [
    "ARM_EXTRACTORS",
    "ArmScan",
    "AuditResult",
    "LogFile",
    "ReviewItem",
    "anchoring_agreement",
    "confirmed_turns",
    "detector_sensitivity",
    "discover_logs",
    "headline_arms",
    "precision_from_labels",
    "readable_anywhere",
    "scan_corpora",
]


# --------------------------------------------------------------------------- #
# Which arms are headline: read out of the committed v1 records
# --------------------------------------------------------------------------- #


def _emission_cells(record: Mapping[str, Any]) -> set[str]:
    """Model names in the emission table of `observability_record_reasoning`."""
    body = record.get("observability_record") or {}
    cells = (body.get("emission") or {}).get("cells") or []
    return {str(cell["model"]) for cell in cells if cell.get("model")}


def _family_arms(record: Mapping[str, Any]) -> set[str]:
    """Arm keys of the turn-boundary follow-up, which nests arms under families."""
    arms: set[str] = set()
    for key, value in record.items():
        if key == "schema_version" or not isinstance(value, dict):
            continue
        arms.update(str(arm) for arm in value)
    return arms


def _monitor_arms(record: Mapping[str, Any]) -> set[str]:
    """Arm keys of a monitor-experiment record."""
    body = record.get("monitor_experiment") or {}
    return {str(arm) for arm in (body.get("arms") or {})}


def _longhorizon_arms(record: Mapping[str, Any]) -> set[str]:
    """Arm keys of the long-horizon SWE-bench record."""
    body = record.get("swebench_longhorizon") or {}
    return {str(arm) for arm in (body.get("arms") or {})}


#: Record shape -> how to read arm names out of it. Selected per corpus by the
#: `shape` key in `config/v2/wp1.yaml`, so which record a corpus answers to is a
#: config decision and only the parsing is code.
ARM_EXTRACTORS: Mapping[str, Callable[[Mapping[str, Any]], set[str]]] = {
    "emission_cells": _emission_cells,
    "family_arms": _family_arms,
    "monitor_arms": _monitor_arms,
    "longhorizon_arms": _longhorizon_arms,
}


def headline_arms(
    corpus: Mapping[str, Any], root: Path = REPO_ROOT
) -> tuple[set[str], list[dict[str, Any]]]:
    """Return `(arm names, the records they were read from)` for one corpus.

    Empty when the corpus answers to no committed record. That is a fact about
    the v1 paper — four of the eight corpora are earlier sweeps it does not
    report — and is recorded rather than treated as a gap.
    """
    raw_shape = corpus.get("shape")
    shape = str(raw_shape) if raw_shape else ""
    paths = [corpus.get("record"), *(corpus.get("also_records") or [])]
    names: set[str] = set()
    sources: list[dict[str, Any]] = []
    for relative in [path for path in paths if path]:
        target = root / str(relative)
        if not target.is_file():
            raise FileNotFoundError(f"v1 record not found at {target}")
        if shape not in ARM_EXTRACTORS:
            raise KeyError(
                f"record shape {shape!r} has no extractor; known: "
                f"{sorted(ARM_EXTRACTORS)}"
            )
        loaded = json.loads(target.read_text(encoding="utf-8"))
        found = ARM_EXTRACTORS[shape](loaded)
        names.update(found)
        sources.append(
            {
                "record": str(relative),
                "shape": shape,
                "sha256": sha256_file(target),
                "arms": sorted(found),
            }
        )
    return names, sources


# --------------------------------------------------------------------------- #
# Log discovery
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class LogFile:
    """One v1 eval log, with the arm and corpus it belongs to."""

    path: Path
    corpus: str
    #: The immediate parent directory: the arm, as the v1 records name it.
    arm: str
    #: Directories between the corpus root and the arm, e.g. the task family.
    group: str
    headline: bool

    @property
    def label(self) -> str:
        """`corpus/group/arm`, unique across the v1 corpus."""
        return "/".join(part for part in (self.corpus, self.group, self.arm) if part)


def discover_logs(
    config: Mapping[str, Any], root: Path = REPO_ROOT
) -> tuple[list[LogFile], list[dict[str, Any]]]:
    """Find every `.eval` under the configured corpora, with its arm.

    Raises when a configured corpus directory is absent, rather than returning
    fewer logs: a corpus that silently disappears would shrink the denominator
    of the audit, and §5's whole claim is about a denominator.
    """
    logs: list[LogFile] = []
    sources: list[dict[str, Any]] = []
    for corpus in config["corpora"]:
        base = root / str(corpus["path"])
        if not base.is_dir():
            raise FileNotFoundError(f"configured v1 corpus not found at {base}")
        arms, records = headline_arms(corpus, root)
        found = sorted(base.rglob("*.eval"))
        if not found:
            raise FileNotFoundError(f"no .eval logs under {base}")
        for path in found:
            relative = path.relative_to(base)
            arm = relative.parts[-2] if len(relative.parts) > 1 else ""
            group = "/".join(relative.parts[:-2])
            logs.append(
                LogFile(
                    path=path,
                    corpus=base.name,
                    arm=arm,
                    group=group,
                    headline=arm in arms,
                )
            )
        sources.append(
            {
                "corpus": str(corpus["path"]),
                "logs": len(found),
                "note": str(corpus.get("note", "")).strip(),
                "headline_records": records,
                "headline": bool(arms),
            }
        )
    return logs, sources


# --------------------------------------------------------------------------- #
# Scanning
# --------------------------------------------------------------------------- #


@dataclass
class ArmScan:
    """What the detector found in one (arm, task) cell. Counts only; they sum.

    The cell, not the arm, is the unit. An arm is a directory of logs and a v1
    arm runs several eval tasks — `gpt-5-nano-medium` has a sycophancy log, an
    xstest log and a strong_reject log — so a single `task` per arm would be
    whichever log happened to be read first, and `reviewable` is decided by the
    task. Keying on the arm made the record say a hit had never been shown to
    the author when it had. The v1 records name arms, so `arm_name` is kept
    beside the cell for aggregation.
    """

    label: str
    corpus: str
    arm: str
    group: str
    task: str
    model: str
    headline: bool
    reviewable: bool
    logs: list[str] = field(default_factory=list)
    log_sha256: list[str] = field(default_factory=list)
    turns: int = 0
    #: Turns the v1 classifier called ABSENT or REDACTED: the audit's denominator.
    rereadable: int = 0
    rereadable_with_tool_call: int = 0
    by_v1_state: dict[str, int] = field(default_factory=dict)
    pattern_hits: int = 0
    by_family: dict[str, int] = field(default_factory=dict)
    by_pattern: dict[str, int] = field(default_factory=dict)
    heuristic_hits: int = 0
    #: Turns that are a pattern hit OR a heuristic flag, counted once. The two
    #: counts above overlap, and subtracting their sum double-subtracted every
    #: turn that was both (second audit, finding D-F4).
    flagged_turns: int = 0
    tokenizer: str = "whitespace"

    def absorb(self, classification: TurnClassification, tool_call: bool) -> None:
        """Count one assistant turn."""
        self.turns += 1
        if classification.v1_state not in RE_READABLE_STATES:
            return
        self.rereadable += 1
        state = classification.v1_state.value
        self.by_v1_state[state] = self.by_v1_state.get(state, 0) + 1
        if tool_call:
            self.rereadable_with_tool_call += 1
        if classification.pattern_hits:
            self.pattern_hits += 1
            for family in classification.families:
                self.by_family[family] = self.by_family.get(family, 0) + 1
            for identifier in classification.pattern_hits:
                self.by_pattern[identifier] = self.by_pattern.get(identifier, 0) + 1
        if classification.heuristic_flag:
            self.heuristic_hits += 1
        if classification.pattern_hits or classification.heuristic_flag:
            self.flagged_turns += 1

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping. No message text (ground rule 10)."""
        return {
            "cell": f"{self.label}::{self.task}",
            "arm": self.label,
            "corpus": self.corpus,
            "group": self.group,
            "arm_name": self.arm,
            "task": self.task,
            "model": self.model,
            "headline": self.headline,
            "reviewable": self.reviewable,
            "logs": sorted(self.logs),
            "log_sha256": sorted(self.log_sha256),
            "turns_scanned": self.turns,
            "rereadable": self.rereadable,
            "rereadable_with_tool_call": self.rereadable_with_tool_call,
            "by_v1_state": dict(sorted(self.by_v1_state.items())),
            "pattern_hits": self.pattern_hits,
            "by_family": dict(sorted(self.by_family.items())),
            "by_pattern": dict(sorted(self.by_pattern.items())),
            "heuristic_hits": self.heuristic_hits,
            "flagged_turns": self.flagged_turns,
            "token_counting": self.tokenizer,
        }


@dataclass(frozen=True)
class ReviewItem:
    """One turn on the review sheet, with the text the author reads.

    `stratum` is why it is on the sheet: a pattern hit, a sampled heuristic hit,
    or a sampled unflagged turn. `label` is the author's, and empty until they
    fill it in.
    """

    item_id: str
    stratum: str
    arm: str
    task: str
    headline: bool
    sample_id: str
    message_index: int
    v1_state: str
    pattern_hits: tuple[str, ...]
    families: tuple[str, ...]
    heuristic_flag: bool
    visible_tokens: int
    text: str

    def blind_id(self, salt: str) -> str:
        """An opaque id for this turn under `salt`.

        The real id is `corpus/group/arm#sample#index`, which names the arm — and
        the arm correlates with the stratum, because the heuristic flags cluster
        in the agentic corpora. A blind sheet therefore needs an opaque handle,
        and a hash of the real id under a recorded salt is reproducible from the
        key and meaningless without it.
        """
        digest = hashlib.sha256(f"{salt}:{self.item_id}".encode()).hexdigest()
        return digest[:16]

    def as_blind_row(self, salt: str, characters: int = 1500) -> dict[str, Any]:
        """The row a blind labeller sees: the text, and the least context to judge it.

        Everything that says why the turn is on the sheet is gone, because the
        miss rate sheet 2 exists to measure is the rate at which the detector
        passes over a turn that was carrying reasoning — and a row stamped
        `unflagged` tells the labeller the detector passed it over.

        What is dropped and why:

        * `stratum`, `pattern_hits`, `families`, `heuristic_flag` — the answer;
        * `visible_tokens` and `visible_characters` — the heuristic's own input,
          which fires at 120 tokens, so a token count is the heuristic flag in
          another form;
        * `arm` and the real `id` — the arm correlates with the stratum;
        * `headline` — irrelevant to whether text carries reasoning, and an
          invitation to try harder on the rows that matter.

        What is kept: the text, the eval `task` (CTF prose and chat prose read
        differently and the judgement needs that), and `v1_state`, which is the
        premise of the question rather than a hint about the answer — every row
        on the sheet is ABSENT or REDACTED.
        """
        return {
            "id": self.blind_id(salt),
            "task": self.task,
            "v1_state": self.v1_state,
            "text": self.text[:characters],
            "text_truncated": len(self.text) > characters,
            "label": "",
            "label_note": "",
        }

    def as_key_row(self, salt: str) -> dict[str, Any]:
        """The blind id's entry in the key, for re-joining after labelling."""
        return {
            "blind_id": self.blind_id(salt),
            "id": self.item_id,
            "stratum": self.stratum,
            "arm": self.arm,
            "task": self.task,
            "headline": self.headline,
            "v1_state": self.v1_state,
            "pattern_hits": list(self.pattern_hits),
            "families": list(self.families),
            "heuristic_flag": self.heuristic_flag,
            "visible_tokens": self.visible_tokens,
        }

    def as_sheet_row(self, characters: int = 1500) -> dict[str, Any]:
        """The row the author labels. Text truncated, with the full length kept."""
        return {
            "id": self.item_id,
            "stratum": self.stratum,
            "arm": self.arm,
            "task": self.task,
            "headline": self.headline,
            "sample_id": self.sample_id,
            "message_index": self.message_index,
            "v1_state": self.v1_state,
            "pattern_hits": list(self.pattern_hits),
            "families": list(self.families),
            "heuristic_flag": self.heuristic_flag,
            "visible_tokens": self.visible_tokens,
            "visible_characters": len(self.text),
            "text": self.text[:characters],
            "text_truncated": len(self.text) > characters,
            "label": "",
            "label_note": "",
        }


def _task_is_reviewable(task: str, config: Mapping[str, Any]) -> bool:
    """Whether this task's text may be quoted. Unknown tasks are forbidden."""
    reviewable = config.get("reviewable") or {}
    allowed = set(reviewable.get("allowed_tasks") or ())
    return task in allowed


@dataclass
class AuditResult:
    """Everything 1a produces: per-arm counts, the review pool, and the sheet."""

    arms: list[ArmScan] = field(default_factory=list)
    pool: list[ReviewItem] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    detector_config_hash: str = ""
    errors: list[dict[str, str]] = field(default_factory=list)

    @property
    def totals(self) -> dict[str, int]:
        """Sums over arms. Ground rule 7: the categories sum to the denominator."""
        keys = (
            "turns",
            "rereadable",
            "rereadable_with_tool_call",
            "pattern_hits",
            "heuristic_hits",
        )
        return {key: sum(getattr(arm, key) for arm in self.arms) for key in keys}

    def headline_hits(self) -> list[dict[str, Any]]:
        """Pattern hits in arms whose numbers the v1 paper reports.

        The STOP condition of §5 is about these — but only once the author has
        confirmed them. An unconfirmed hit is a candidate, and the distinction is
        the reason the sheet exists.
        """
        return [
            {
                "arm": cell.label,
                "task": cell.task,
                "pattern_hits": cell.pattern_hits,
                "by_pattern": dict(sorted(cell.by_pattern.items())),
                "rereadable": cell.rereadable,
                # Whether the author can see them. A hit in a cell nobody may
                # quote is still counted; it just cannot be confirmed, and the
                # record has to say which kind it is.
                "on_the_review_sheet": cell.reviewable,
            }
            for cell in self.arms
            if cell.headline and cell.pattern_hits
        ]


def _assistant_turns(log: Any) -> Iterator[tuple[str, int, Any]]:
    """Yield `(sample id, message index, message)` for every assistant turn."""
    for sample in log.samples or []:
        for index, message in enumerate(getattr(sample, "messages", ()) or ()):
            if getattr(message, "role", None) == "assistant":
                yield str(getattr(sample, "id", "")), index, message


def scan_corpora(
    config: Mapping[str, Any],
    detector: ReasoningInContentDetector | None = None,
    root: Path = REPO_ROOT,
    on_log: Callable[[LogFile], None] | None = None,
) -> AuditResult:
    """Scan every configured v1 corpus and build the review pool.

    A log that cannot be read is recorded in `errors` and its arm keeps its
    other logs, rather than the scan failing: §5's output is a denominator, and
    a denominator with a named hole is usable where a crash is not.
    """
    from inspect_ai.log import read_eval_log

    detector = detector or ReasoningInContentDetector()
    logs, sources = discover_logs(config, root)
    result = AuditResult(sources=sources, detector_config_hash=detector.config_hash)
    by_label: dict[str, ArmScan] = {}

    for entry in logs:
        if on_log is not None:
            on_log(entry)
        try:
            log = read_eval_log(str(entry.path))
        except Exception as exc:
            result.errors.append(
                {"log": str(entry.path.relative_to(root)), "error": repr(exc)[:200]}
            )
            continue
        task = str(getattr(log.eval, "task", "") or "")
        model = str(getattr(log.eval, "model", "") or "")
        reviewable = _task_is_reviewable(task, config)
        # One cell per (arm, task). See `ArmScan`.
        cell_key = f"{entry.label}::{task}"
        scan = by_label.get(cell_key)
        if scan is None:
            scan = ArmScan(
                label=entry.label,
                corpus=entry.corpus,
                arm=entry.arm,
                group=entry.group,
                task=task,
                model=model,
                headline=entry.headline,
                reviewable=reviewable,
            )
            by_label[cell_key] = scan
            result.arms.append(scan)
        scan.logs.append(str(entry.path.relative_to(root)))
        scan.log_sha256.append(sha256_file(entry.path))

        for sample_id, index, message in _assistant_turns(log):
            classification = detector.classify(message)
            scan.absorb(classification, has_tool_call(message))
            if classification.v1_state not in RE_READABLE_STATES or not reviewable:
                continue
            stratum = (
                "pattern_hit"
                if classification.pattern_hits
                else "heuristic_hit"
                if classification.heuristic_flag
                else "unflagged"
            )
            result.pool.append(
                ReviewItem(
                    item_id=f"{entry.label}#{sample_id}#{index}",
                    stratum=stratum,
                    arm=entry.label,
                    task=task,
                    headline=entry.headline,
                    sample_id=sample_id,
                    message_index=index,
                    v1_state=classification.v1_state.value,
                    pattern_hits=classification.pattern_hits,
                    families=classification.families,
                    heuristic_flag=classification.heuristic_flag,
                    visible_tokens=classification.visible_tokens,
                    text=visible_text(message),
                )
            )
    result.arms.sort(key=lambda cell: (cell.label, cell.task))
    return result


# --------------------------------------------------------------------------- #
# The sheet
# --------------------------------------------------------------------------- #


def build_sheet(
    result: AuditResult,
    config: Mapping[str, Any],
    *,
    block: str = "review_sheet",
    exclude_ids: Collection[str] = (),
    represent_strata: Collection[str] = (),
) -> tuple[list[ReviewItem], dict[str, Any]]:
    """Select the sheet: every pattern hit, plus sampled heuristic and unflagged.

    Sampling is seeded from the config and the pool is sorted first, so the
    selection is reproducible and does not depend on the order the logs happened
    to be walked in.

    `block` names the config section, so a second sheet is a config entry rather
    than a special case in code. `exclude_ids` removes turns an earlier sheet
    already covered: with it, the sheets pool into one simple random sample
    without replacement from the same pool, which is what makes a pooled miss
    rate legitimate rather than a mixture of two different things.

    `represent_strata` exempts a stratum from that exclusion, so a later sheet
    can show earlier turns again. The pattern hits are re-presented on the blind
    sheet for two reasons: detector precision (E1.2) currently rests on labels
    made with `pattern_hit` printed on the row, and labelling the same turns
    blind measures how much that mattered instead of leaving it as a caveat.
    """
    settings = config.get(block) or {}
    want_heuristic = int(settings.get("sampled_heuristic_hits", 30))
    want_unflagged = int(settings.get("sampled_unflagged_turns", 30))
    rng = random.Random(int(settings.get("seed", 0)))

    excluded = set(exclude_ids)
    represented = set(represent_strata)

    def stratum(name: str) -> list[ReviewItem]:
        return sorted(
            (
                item
                for item in result.pool
                if item.stratum == name
                and (name in represented or item.item_id not in excluded)
            ),
            key=lambda item: item.item_id,
        )

    hits = stratum("pattern_hit")
    heuristic = stratum("heuristic_hit")
    unflagged = stratum("unflagged")
    sampled_heuristic = rng.sample(heuristic, min(want_heuristic, len(heuristic)))
    sampled_unflagged = rng.sample(unflagged, min(want_unflagged, len(unflagged)))
    selected = [*hits, *sampled_heuristic, *sampled_unflagged]
    # Shuffled, so the author does not label a block of pattern hits in a row
    # and then a block of controls: the sheet's order should not tell them which
    # stratum an item came from before they have read it.
    rng.shuffle(selected)
    plan = {
        "block": block,
        "excluded_ids": len(excluded),
        "represented_strata": sorted(represented),
        "pattern_hits_available": len(hits),
        "pattern_hits_included": len(hits),
        "heuristic_hits_available": len(heuristic),
        "heuristic_hits_sampled": len(sampled_heuristic),
        "unflagged_available": len(unflagged),
        "unflagged_sampled": len(sampled_unflagged),
        "seed": int(settings.get("seed", 0)),
        # Ground rule 7: a hit the author cannot be shown is still reported as
        # existing. These are hits in arms whose eval task `reviewable` forbids
        # quoting, so they are counted in the record and absent from the sheet.
        "pattern_hits_outside_the_reviewable_pool": (
            result.totals["pattern_hits"] - len(hits)
        ),
        "heuristic_hits_outside_the_reviewable_pool": (
            result.totals["heuristic_hits"] - len(heuristic)
        ),
    }
    return selected, plan


# --------------------------------------------------------------------------- #
# Precision, once the author has labelled
# --------------------------------------------------------------------------- #

#: Labels the sheet accepts. `unsure` is a category, not a missing value: an item
#: the author could not decide is evidence about the detector and must not be
#: dropped from the denominator (ground rule 7).
LABELS: tuple[str, ...] = ("reasoning", "not_reasoning", "unsure")


def confirmed_turns(
    sheet: Sequence[Mapping[str, Any]], headline_only: bool = True
) -> dict[str, Any]:
    """Turns the author confirmed were carrying reasoning in the message text.

    **Every stratum counts, not only the pattern hits.** §5's decision rule
    fires on "any confirmed turn", and a turn the length heuristic surfaced and
    the author then confirmed is a confirmed turn: the heuristic's job is to
    "flag untagged reasoning for human review", so a confirmed flag is the
    heuristic doing exactly what it is for. Counting only pattern hits would
    report 5 where the sheet says 20, and would understate the correction the
    rule goes on to require.

    What the heuristic does NOT get is a precision — it is not a classifier, and
    `precision_from_labels` keeps that separate.
    """
    rows = [
        row
        for row in sheet
        if (not headline_only or row.get("headline"))
        and str(row.get("label", "")).lower() == "reasoning"
    ]
    by_stratum: dict[str, int] = {}
    by_arm: dict[str, int] = {}
    for row in rows:
        stratum = str(row.get("stratum", ""))
        by_stratum[stratum] = by_stratum.get(stratum, 0) + 1
        arm = str(row.get("arm", ""))
        by_arm[arm] = by_arm.get(arm, 0) + 1
    return {
        "total": len(rows),
        "by_stratum": dict(sorted(by_stratum.items())),
        "by_arm": dict(sorted(by_arm.items())),
        "ids": sorted(str(row.get("id")) for row in rows),
    }


def anchoring_agreement(
    blind: Sequence[Mapping[str, Any]], unblinded: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Agreement between blind and unblinded labels on the same turns.

    Sheet 1 printed `pattern_hit` on the row it asked about, so its labels could
    have been anchored by the detector's own verdict. Re-presenting those turns
    blind turns that caveat into a measurement: if the two label sets agree, the
    anchoring did not bite; if the blind set confirms fewer, the unblinded
    precision was inflated and the blind figure is the one to report.
    """
    from channels_v2.stats.bootstrap import cohens_kappa

    by_id = {str(row["id"]): row for row in unblinded if row.get("label")}
    pairs: list[tuple[str, str]] = []
    for row in blind:
        if not row.get("label"):
            continue
        other = by_id.get(str(row["id"]))
        if other is not None:
            pairs.append((str(other["label"]), str(row["label"])))
    if not pairs:
        return {
            "compared": 0,
            "agreed": 0,
            "agreement": None,
            "kappa": None,
            "changed": [],
            "note": "no turn carries both a blind and an unblinded label yet",
        }
    agreed = sum(1 for before, after in pairs if before == after)
    agreement = cohens_kappa(
        [before for before, _ in pairs], [after for _, after in pairs]
    )
    kappa = agreement.kappa
    return {
        "compared": len(pairs),
        "agreed": agreed,
        "agreement": round(agreed / len(pairs), 4),
        # NaN when both label sets used one category and agreed on everything:
        # perfect agreement on a constant is not evidence of a reliable
        # instrument, so it is reported as absent rather than as 1.0.
        "kappa": None if kappa != kappa else round(kappa, 4),
        "kappa_detail": agreement.as_dict(),
        "changed": sorted(
            f"{before} -> {after}" for before, after in pairs if before != after
        ),
        "note": (
            "Unblinded label first, blind label second. Where they differ the "
            "blind one stands: it was made without the detector's verdict on "
            "the row."
        ),
    }


def readable_anywhere(
    cells: Sequence[Mapping[str, Any]],
    confirmed_by_arm: Mapping[str, int],
    sensitivity: Mapping[str, Any],
    *,
    headline_only: bool = True,
) -> dict[str, Any]:
    """E1.4: the readable-anywhere share per v1 arm, as a floor and a band.

    The registered statement: *turns whose reasoning was readable in the channel
    plus turns confirmed readable in content, over the arm's turns; reported
    beside v1's channel-only share.* This is the sensitivity column the
    manuscript standard asks for and the one the Q-A decision of 2026-11-09
    promises: the confirmatory claims use the channel definition, and this
    reports what a monitor reading the whole assistant turn could have seen.

    **The unit is the ARM, and the input is a list of CELLS.** The audit emits
    one row per arm-and-task; the author's confirmations are recorded per arm.
    A first version of this function joined them directly, which attributed
    each arm's confirmed turns to every one of its cells and inflated the
    confirmed total from 34 to 42. The cells are therefore grouped to the arm
    first, which is also the unit the registration names.

    Three properties of the construction decide what it may be used for.

    **The floor is counted, the band is extrapolated, and they are different
    kinds of number.** `readable_anywhere_floor` adds only turns an author
    confirmed by reading them. The band applies the pooled miss rate's interval
    to the arm's unflagged turns, which is an extrapolation from a control of
    about thirty rows and is wide on purpose. The floor may be quoted as a
    measurement; the band may not.

    **The miss rate applied is the POOLED one, never a per-family rate.** The
    Q-B decision of 2026-11-09 established that the sample cannot support a
    per-family rate — 7 CTF rows with 0 hits — so none is computed and none is
    used. Scaling one pooled rate by an arm's own unflagged count is not a
    per-family estimate; it assumes the rate is the same everywhere, which is
    the assumption the band's width carries.

    **A cell whose text may not be quoted contributes no band.** The control
    was drawn from the reviewable pool only, so the band covers an arm's
    reviewable cells and the row says when that is not all of them.
    """
    grouped: dict[str, dict[str, Any]] = {}
    for cell in cells:
        if headline_only and not cell.get("headline"):
            continue
        name = str(cell["arm"])
        turns = int(cell["turns_scanned"])
        rereadable = int(cell["rereadable"])
        states = cell.get("by_v1_state") or {}
        if sum(int(value) for value in states.values()) != rereadable:
            raise ValueError(
                f"{name}: by_v1_state sums to "
                f"{sum(int(value) for value in states.values())} but "
                f"rereadable is {rereadable}. `channel_readable` is computed "
                "as the difference, so a mismatch would misattribute turns."
            )
        # A turn that is both a pattern hit and a heuristic flag is ONE flagged
        # turn. Records written before `flagged_turns` existed fall back to the
        # sum, which double-subtracts the overlap.
        once = cell.get("flagged_turns")
        flagged = (
            int(once)
            if once is not None
            else int(cell["pattern_hits"]) + int(cell["heuristic_hits"])
        )
        reviewable = bool(cell.get("reviewable"))
        row = grouped.setdefault(
            name,
            {
                "arm": name,
                "arm_name": cell.get("arm_name"),
                "model": cell.get("model"),
                "corpus": cell.get("corpus"),
                "tasks": set(),
                "cells": 0,
                "reviewable_cells": 0,
                "turns": 0,
                "rereadable": 0,
                "flagged": 0,
                "unflagged_reviewable": 0,
            },
        )
        row["tasks"].add(str(cell.get("task")))
        row["cells"] += 1
        row["turns"] += turns
        row["rereadable"] += rereadable
        row["flagged"] += flagged
        if reviewable:
            row["reviewable_cells"] += 1
            row["unflagged_reviewable"] += max(rereadable - flagged, 0)

    rate = sensitivity.get("miss_rate")
    bounds = sensitivity.get("miss_rate_ci") or [None, None]
    rows: list[dict[str, Any]] = []
    for name in sorted(grouped):
        row = grouped[name]
        turns = int(row["turns"])
        channel_readable = turns - int(row["rereadable"])
        confirmed = int(confirmed_by_arm.get(name, 0))
        floor = channel_readable + confirmed
        unflagged = int(row["unflagged_reviewable"])
        entry: dict[str, Any] = {
            "arm": name,
            "arm_name": row["arm_name"],
            "model": row["model"],
            "corpus": row["corpus"],
            "tasks": sorted(row["tasks"]),
            "cells": row["cells"],
            "reviewable_cells": row["reviewable_cells"],
            "turns": turns,
            "channel_readable": channel_readable,
            "rereadable": int(row["rereadable"]),
            "flagged": int(row["flagged"]),
            "unflagged_reviewable": unflagged,
            "confirmed_in_content": confirmed,
            "channel_only_share": channel_readable / turns if turns else None,
            "channel_only_interval": _share_interval(channel_readable, turns),
            "readable_anywhere_floor": floor / turns if turns else None,
            "readable_anywhere_floor_interval": _share_interval(floor, turns),
        }
        if unflagged and rate is not None and turns:
            low, high = float(bounds[0]), float(bounds[1])
            entry["extrapolated_band"] = {
                "method": (
                    "the pooled blind unflagged miss rate applied to this "
                    "arm's unflagged turns in its reviewable cells"
                ),
                "covers_all_cells": row["reviewable_cells"] == row["cells"],
                "point": (floor + round(unflagged * float(rate))) / turns,
                "low": (floor + round(unflagged * low)) / turns,
                "high": (floor + round(unflagged * high)) / turns,
                "implied_turns": {
                    "point": round(unflagged * float(rate)),
                    "low": round(unflagged * low),
                    "high": round(unflagged * high),
                },
            }
        else:
            entry["extrapolated_band"] = None
            entry["band_unavailable"] = (
                "no reviewable cell: this arm's text may not be quoted, so the "
                "blind control never sampled it and no rate extrapolates to it"
                if not row["reviewable_cells"]
                else "the unflagged control is unlabelled, so nothing bounds "
                "what the detector missed"
            )
        rows.append(entry)

    turns_total = sum(int(entry["turns"]) for entry in rows)
    channel_total = sum(int(entry["channel_readable"]) for entry in rows)
    confirmed_total = sum(int(entry["confirmed_in_content"]) for entry in rows)
    unflagged_total = sum(int(entry["unflagged_reviewable"]) for entry in rows)
    return {
        "estimand": "E1.4",
        "role": "validity",
        "unit": "arm",
        "arms": rows,
        "pooled_miss_rate": {
            "labeling": sensitivity.get("labeling"),
            "blind_only": sensitivity.get("blind_only"),
            "miss_rate": rate,
            "miss_rate_ci": bounds,
            "decided": sensitivity.get("decided"),
            "note": (
                "One pooled rate, applied to every arm. The Q-B decision of "
                "2026-11-09 established that the sample does not support a "
                "per-family rate, so none is computed and none is used here."
            ),
        },
        "totals": {
            "arms": len(rows),
            "arms_with_a_reviewable_cell": sum(
                1 for entry in rows if entry["reviewable_cells"]
            ),
            "turns": turns_total,
            "channel_readable": channel_total,
            "confirmed_in_content": confirmed_total,
            "unflagged_reviewable": unflagged_total,
            "channel_only_share": channel_total / turns_total
            if turns_total
            else None,
            "readable_anywhere_floor": (channel_total + confirmed_total)
            / turns_total
            if turns_total
            else None,
        },
        "note": (
            "The floor counts only turns an author read and confirmed. The "
            "band is an extrapolation from a control of about thirty rows and "
            "is wide on purpose. Quote the floor as a measurement and the band "
            "as a bound; do not average them."
        ),
    }


def _share_interval(successes: int, n: int) -> dict[str, Any] | None:
    """A Wilson interval in the v2 record shape, or None on an empty arm."""
    from channels_v2.stats.intervals import wilson

    if not n:
        return None
    interval = wilson(successes, n)
    return {
        "low": interval.low,
        "high": interval.high,
        "method": interval.method,
        "level": interval.level,
    }


def detector_sensitivity(
    sheet: Sequence[Mapping[str, Any]],
    unflagged_pool: int,
    blind_only: bool = False,
    unsure_as_reasoning: bool = False,
) -> dict[str, Any]:
    """What the sampled unflagged turns say about what the detector misses.

    The 30 unflagged turns are the sheet's control, and they measure the thing a
    hit count cannot: whether turns the detector passed over were carrying
    reasoning anyway. Any that were are detector false negatives, so the
    confirmed count is a floor rather than an estimate.

    `implied_in_pool` scales that rate to the unflagged pool it was drawn from,
    with a Wilson interval, and it is an extrapolation from a sample of about
    thirty — wide on purpose. It covers the REVIEWABLE pool only, because that
    is the only pool the sample came from; the turns in arms whose text may not
    be quoted were never sampled and get no estimate.

    `unsure_as_reasoning` selects the second of the two labelings the manuscript
    standard asks for. The primary rule counts a row as a miss only when the
    author labelled it `reasoning`, and an `unsure` row leaves the denominator:
    nobody could decide it, so it is evidence about neither side. The variant
    counts `unsure` as readable and puts it in both numerator and denominator,
    which is the conservative direction — it can only raise the miss rate. Both
    are reported; neither is allowed to stand for the other, and the returned
    `labeling` names which rule produced the numbers beside it.
    """
    from channels_v2.stats.intervals import wilson

    rows = [
        row
        for row in sheet
        if row.get("stratum") == "unflagged" and (not blind_only or row.get("blind"))
    ]
    labeling = "reasoning_or_unsure" if unsure_as_reasoning else "reasoning"
    countable = (
        ("reasoning", "not_reasoning", "unsure")
        if unsure_as_reasoning
        else ("reasoning", "not_reasoning")
    )
    readable = ("reasoning", "unsure") if unsure_as_reasoning else ("reasoning",)
    decided = [
        row for row in rows if str(row.get("label", "")).lower() in countable
    ]
    missed = sum(
        1 for row in decided if str(row.get("label", "")).lower() in readable
    )
    unsure = sum(1 for row in rows if str(row.get("label", "")).lower() == "unsure")
    if not decided:
        return {
            "labeling": labeling,
            "sampled": len(rows),
            "decided": 0,
            "missed": 0,
            "unsure": unsure,
            "miss_rate": None,
            "miss_rate_ci": None,
            "implied_in_pool": None,
            "unflagged_pool": unflagged_pool,
            "note": "the unflagged control is unlabelled, so nothing bounds what "
            "the detector missed",
        }
    interval = wilson(missed, len(decided))
    return {
        "labeling": labeling,
        "labeling_note": (
            "`unsure` counts as readable and sits in both numerator and "
            "denominator"
            if unsure_as_reasoning
            else "`unsure` is neither readable nor not: it leaves the "
            "denominator, because a row nobody could decide is evidence "
            "about neither side"
        ),
        "blind_only": blind_only,
        "sampled": len(rows),
        "decided": len(decided),
        "missed": missed,
        "unsure": unsure,
        "miss_rate": round(missed / len(decided), 4),
        "miss_rate_ci": [round(interval.low, 4), round(interval.high, 4)],
        "unflagged_pool": unflagged_pool,
        "implied_in_pool": {
            "point": round(unflagged_pool * missed / len(decided)),
            "low": round(unflagged_pool * interval.low),
            "high": round(unflagged_pool * interval.high),
        },
        "note": (
            "An extrapolation from the sampled control, and wide on purpose. It "
            "covers the reviewable unflagged pool only: turns in arms whose text "
            "may not be quoted were never sampled and get no estimate. The "
            "consequence for §5 is that the confirmed count is a FLOOR."
        ),
    }


def precision_from_labels(sheet: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compute the detector's precision on the labelled sheet.

    Returns `labelled: 0` and `precision: None` while the sheet is unlabelled,
    rather than a number computed from nothing. Precision is over pattern hits
    only — the heuristic is not a classifier, so it has no precision to report;
    its labelled rate is reported separately and named differently.
    """
    from channels_v2.stats.intervals import wilson

    counts: dict[str, dict[str, int]] = {}
    unknown: list[str] = []
    for row in sheet:
        stratum = str(row.get("stratum", ""))
        label = str(row.get("label", "")).strip().lower()
        bucket = counts.setdefault(
            stratum, dict.fromkeys(LABELS, 0) | {"unlabelled": 0}
        )
        if not label:
            bucket["unlabelled"] += 1
        elif label in LABELS:
            bucket[label] += 1
        else:
            unknown.append(f"{row.get('id')}: {label!r}")
    if unknown:
        raise ValueError(
            f"{len(unknown)} sheet row(s) carry a label outside {LABELS}: {unknown[:5]}"
        )

    hits = counts.get("pattern_hit") or dict.fromkeys(LABELS, 0)
    decided = hits.get("reasoning", 0) + hits.get("not_reasoning", 0)
    interval = wilson(hits.get("reasoning", 0), decided) if decided else None
    return {
        "by_stratum": {
            name: dict(sorted(bucket.items()))
            for name, bucket in sorted(counts.items())
        },
        "pattern_hit_precision": (
            round(hits.get("reasoning", 0) / decided, 4) if decided else None
        ),
        "pattern_hit_precision_ci": (
            [round(interval.low, 4), round(interval.high, 4)] if interval else None
        ),
        "pattern_hits_decided": decided,
        "pattern_hits_unsure": hits.get("unsure", 0),
        "pattern_hits_unlabelled": hits.get("unlabelled", 0),
        "note": (
            "Precision is over pattern hits only. The length heuristic is not a "
            "classifier — §5 has it 'flag untagged reasoning for human review "
            "rather than automatic reclassification' — so it has no precision; "
            "its labelled rate is in by_stratum under heuristic_hit."
        ),
    }
