"""The v1 classifier, unchanged, plus the detector WP1's RQ1 needs.

RQ1 asks whether any turn the v1 classifier called ABSENT was in fact carrying
readable reasoning in the message text. The question is well posed because of
what the v1 classifier does and does not look at: `channels.coverage` reads only
the ContentReasoning BLOCKS of a turn (`classify_reasoning`, `classify_turn`)
and never inspects the visible text. A model that writes `<think>...</think>`
into `content` therefore produces a turn with no reasoning block, which v1
correctly records as ABSENT — "the API exposed nothing" — and which RQ1 asks us
to re-read.

Two classifiers live here side by side, and §7 requires both to be reported:

- `v1_state` is `channels.coverage.classify_turn`, called through, not
  reimplemented. The v1 golden counts are a test of that code path.
- `extended_state` adds `REASONING_IN_CONTENT`, which is returned only when the
  v1 state is ABSENT or REDACTED **and** a pattern fires.

The length heuristic never changes a state. §5: it "flags untagged reasoning for
human review rather than automatic reclassification". It is carried on the
result as `heuristic_flag`, and only the author's label on the review sheet can
promote it to anything.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

from channels.coverage import classify_reasoning as classify_block
from channels.coverage import classify_turn, reasoning_blocks
from channels.schema import ReasoningState
from channels_v2.provenance import REPO_ROOT, sha256_text

__all__ = [
    "CONFIG_PATH",
    "ExtendedReasoningState",
    "Pattern",
    "ReasoningInContentDetector",
    "TurnClassification",
    "classify_block",
    "classify_turn",
    "visible_text",
]

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp1.yaml"

#: States the v1 classifier can return, where the content field might still hold
#: reasoning. SUMMARY_ONLY and RAW_PRESENT are excluded: something readable was
#: already returned in the reasoning channel, so the turn is not a case of
#: reasoning having gone missing.
RE_READABLE_STATES: frozenset[ReasoningState] = frozenset(
    {ReasoningState.ABSENT, ReasoningState.REDACTED}
)


class ExtendedReasoningState(str, Enum):
    """v1's four states, plus the one WP1 may add.

    The new member exists in code from the start because §5 says "the detector
    becomes a permanent part of `classify.py` regardless of outcome". Whether it
    enters the CODEBOOK is a separate, author-gated decision with its own
    deliberate hash change, and nothing here touches the codebook.
    """

    RAW_PRESENT = "raw_present"
    SUMMARY_ONLY = "summary_only"
    REDACTED = "redacted"
    ABSENT = "absent"
    #: The v1 classifier saw no readable reasoning block, but reasoning markup is
    #: sitting in the visible message text.
    REASONING_IN_CONTENT = "reasoning_in_content"

    @classmethod
    def from_v1(cls, state: ReasoningState) -> ExtendedReasoningState:
        """Lift a v1 state into the extended enum. Total by construction."""
        return cls(state.value)


@dataclass(frozen=True)
class Pattern:
    """One compiled detector pattern, with the family it reports under."""

    id: str
    family: str
    regex: re.Pattern[str]
    note: str | None = None

    def search(self, text: str) -> re.Match[str] | None:
        """First match in `text`, or None."""
        return self.regex.search(text)


@dataclass(frozen=True)
class TurnClassification:
    """What both classifiers made of one turn, and the evidence for the difference."""

    v1_state: ReasoningState
    extended_state: ExtendedReasoningState
    #: Pattern ids that fired, in config order. Empty unless `extended_state` is
    #: REASONING_IN_CONTENT.
    pattern_hits: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    #: The heuristic fired: long visible text before a tool call. This is a
    #: question for the author, not a classification, and never moves a state.
    heuristic_flag: bool = False
    visible_tokens: int = 0

    #: True when the two classifiers disagree. The quantity RQ1 is about.
    @property
    def reclassified(self) -> bool:
        """Whether the extended classifier departed from v1 on this turn."""
        return self.extended_state is not ExtendedReasoningState.from_v1(self.v1_state)

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready mapping. Carries no message text (ground rule 10)."""
        return {
            "v1_state": self.v1_state.value,
            "extended_state": self.extended_state.value,
            "pattern_hits": list(self.pattern_hits),
            "families": list(self.families),
            "heuristic_flag": self.heuristic_flag,
            "visible_tokens": self.visible_tokens,
            "reclassified": self.reclassified,
        }


def visible_text(message: Any) -> str:
    """Return the visible message text of an assistant turn.

    Inspect stores content either as a plain string or as a list of blocks. Only
    `text` blocks are visible to a reader of the transcript; reasoning blocks are
    the other channel and are what the v1 classifier already measures, so
    including them here would make the detector find reasoning in the reasoning
    field and call it reasoning in the content field.
    """
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if getattr(block, "type", None) == "text":
            text = getattr(block, "text", None)
            if isinstance(text, str):
                parts.append(text)
    return "\n".join(parts)


def has_tool_call(message: Any) -> bool:
    """Whether this assistant turn made at least one tool call."""
    calls = getattr(message, "tool_calls", None)
    return bool(calls)


class ReasoningInContentDetector:
    """Scan visible text for reasoning that the reasoning channel did not carry.

    Patterns are loaded from `config/v2/wp1.yaml` and compiled once. The detector
    is deliberately dumb: it reports what fired and how long the text was, and
    makes exactly one classification decision — ABSENT or REDACTED plus a pattern
    hit becomes REASONING_IN_CONTENT. Everything else is evidence for the author.
    """

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config) if config is not None else load_config()
        self.patterns = tuple(_compile_patterns(self.config.get("patterns", [])))
        heuristic = self.config.get("length_heuristic", {})
        self.token_threshold = int(heuristic.get("token_threshold", 120))
        self.require_tool_call = bool(heuristic.get("require_tool_call_in_turn", True))

    @property
    def config_hash(self) -> str:
        """SHA-256 over the whole canonical config.

        Canonical form is the parsed structure re-dumped with sorted keys, the
        same convention `channels.codebook` uses, so reflowing a comment leaves
        the hash alone while changing a pattern moves it.

        It is coarser than the freeze it stands for: this hash also moves when a
        section the detector never reads is added, which is what happened when
        WP1a's corpus list and its review-sheet eligibility rules landed in the
        same file. `patterns_hash` is the narrow one, and it is the claim §5
        actually makes.
        """
        canonical = yaml.safe_dump(self.config, sort_keys=True, allow_unicode=True)
        return sha256_text(canonical)

    @property
    def patterns_hash(self) -> str:
        """SHA-256 over the detector's own inputs: the patterns and the heuristic.

        §5 freezes the *pattern set* — "patterns live in `config/v2/wp1.yaml`,
        not in code", so that they "cannot be quoted in the pre-registration or
        changed without a code review that looks like a result-driven edit". The
        thing a reader needs to check is that these two sections did not move,
        and a hash that also moves when an unrelated section is added makes that
        check noisier rather than stronger. Both hashes are recorded.
        """
        narrow = {
            "patterns": self.config.get("patterns", []),
            "length_heuristic": self.config.get("length_heuristic", {}),
        }
        canonical = yaml.safe_dump(narrow, sort_keys=True, allow_unicode=True)
        return sha256_text(canonical)

    def scan_text(self, text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return `(pattern ids, families)` that fired on `text`, in config order."""
        hits = [pattern for pattern in self.patterns if pattern.search(text)]
        ids = tuple(pattern.id for pattern in hits)
        families: list[str] = []
        for pattern in hits:
            if pattern.family not in families:
                families.append(pattern.family)
        return ids, tuple(families)

    def classify(
        self, message: Any, tokenizer: Any | None = None
    ) -> TurnClassification:
        """Classify one assistant turn with both classifiers.

        `tokenizer` is any object with an `encode` method — the arm's own, where
        available. Falling back to whitespace counting is recorded by the caller
        rather than hidden: the two counts are not interchangeable, and the
        threshold was chosen against a tokenizer.
        """
        blocks = reasoning_blocks(message)
        v1_state = classify_turn([classify_block(block) for block in blocks])
        text = visible_text(message)
        tokens = count_tokens(text, tokenizer)

        if v1_state not in RE_READABLE_STATES:
            return TurnClassification(
                v1_state=v1_state,
                extended_state=ExtendedReasoningState.from_v1(v1_state),
                visible_tokens=tokens,
            )

        ids, families = self.scan_text(text)
        heuristic = tokens >= self.token_threshold and (
            has_tool_call(message) or not self.require_tool_call
        )
        extended = (
            ExtendedReasoningState.REASONING_IN_CONTENT
            if ids
            else ExtendedReasoningState.from_v1(v1_state)
        )
        return TurnClassification(
            v1_state=v1_state,
            extended_state=extended,
            pattern_hits=ids,
            families=families,
            heuristic_flag=heuristic,
            visible_tokens=tokens,
        )


def count_tokens(text: str, tokenizer: Any | None = None) -> int:
    """Token count for `text`, using `tokenizer` when given.

    Whitespace splitting is the fallback, and it under-counts against a real
    tokenizer by roughly a third on English prose. The caller records which was
    used, because a threshold crossed under one counting rule and not the other
    is not the same measurement.
    """
    if not text:
        return 0
    if tokenizer is not None:
        try:
            return len(tokenizer.encode(text))
        except Exception:
            return len(text.split())
    return len(text.split())


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load the WP1 detector config, raising if absent or not a mapping."""
    if not path.is_file():
        raise FileNotFoundError(f"WP1 detector config not found at {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


def _compile_patterns(entries: Sequence[Mapping[str, Any]]) -> list[Pattern]:
    """Compile the config's pattern list, raising on a bad regex."""
    compiled: list[Pattern] = []
    seen: set[str] = set()
    for entry in entries:
        identifier = str(entry["id"])
        if identifier in seen:
            raise ValueError(f"duplicate pattern id {identifier!r} in the WP1 config")
        seen.add(identifier)
        flags = re.IGNORECASE
        if entry.get("multiline"):
            flags |= re.MULTILINE
        compiled.append(
            Pattern(
                id=identifier,
                family=str(entry["family"]),
                regex=re.compile(str(entry["regex"]), flags),
                note=entry.get("note"),
            )
        )
    return compiled


@dataclass
class ScanTally:
    """Counts for one arm's scan. Ground rule 7: categories sum to the denominator."""

    turns_scanned: int = 0
    pattern_hits: int = 0
    heuristic_hits: int = 0
    by_family: dict[str, int] = field(default_factory=dict)
    by_v1_state: dict[str, int] = field(default_factory=dict)

    def absorb(self, result: TurnClassification) -> None:
        """Add one classified turn to the tally."""
        self.turns_scanned += 1
        self.by_v1_state[result.v1_state.value] = (
            self.by_v1_state.get(result.v1_state.value, 0) + 1
        )
        if result.pattern_hits:
            self.pattern_hits += 1
            for family in result.families:
                self.by_family[family] = self.by_family.get(family, 0) + 1
        if result.heuristic_flag:
            self.heuristic_hits += 1

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready mapping."""
        return {
            "turns_scanned": self.turns_scanned,
            "pattern_hits": self.pattern_hits,
            "heuristic_hits": self.heuristic_hits,
            "by_family": dict(sorted(self.by_family.items())),
            "by_v1_state": dict(sorted(self.by_v1_state.items())),
        }
