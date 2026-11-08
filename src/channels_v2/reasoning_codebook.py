"""The reasoning-state vocabulary as data, versioned and hashed.

WP1's decision rule (spec §5) requires that `REASONING_IN_CONTENT` be added to
"the codebook" with a deliberate hash change, gated so that an undocumented edit
fails the build. The instruction assumes the reasoning states live in the hashed
codebook; in this repository they did not. `data/codebook/v1.yaml` is the
inter-agent normative-objection instrument and `channels.gates.codebook_drift`
guards that one; the reasoning states were a bare Python enum,
`channels.schema.ReasoningState`, with no hash and no gate.

So this module supplies what the rule wanted and the repository lacked. The
vocabulary is `config/v2/reasoning_codebook.yaml`, its hash is pinned in
`prereg/frozen.json`, and CI checks that pin on every build — the freeze
machinery already in place, rather than a second gate that would have to be kept
in step with the first.

Two invariants are worth naming because they are what make the change safe:

* **The four v1 states are unchanged in meaning.** A v1 number keyed on ABSENT
  still means what it meant. `check_vocabulary` asserts the v1 states are
  present and marked `since: 1`, so a later edit cannot quietly redefine one.
* **The code and the data cannot drift apart.** `check_vocabulary` compares the
  file against `ExtendedReasoningState`, so adding a state to one without the
  other fails rather than producing a vocabulary that describes neither.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from channels.schema import ReasoningState
from channels_v2.classify import ExtendedReasoningState
from channels_v2.provenance import REPO_ROOT, sha256_text

__all__ = [
    "CODEBOOK_PATH",
    "ReasoningCodebook",
    "check_vocabulary",
    "load_reasoning_codebook",
]

CODEBOOK_PATH = REPO_ROOT / "config" / "v2" / "reasoning_codebook.yaml"


class ReasoningCodebook:
    """The reasoning-state vocabulary, with its version and its hash."""

    def __init__(self, config: Mapping[str, Any]) -> None:
        self.config = dict(config)

    @property
    def version(self) -> int:
        """The vocabulary's version. Bumped deliberately, with a reason."""
        return int(self.config["version"])

    @property
    def states(self) -> tuple[str, ...]:
        """State names, in file order."""
        return tuple(str(state["name"]) for state in self.config["states"])

    def arms_without_a_registered_figure(self) -> list[dict[str, Any]]:
        """Arms examined for corrections that have no published figure.

        Separate from `affected_v1_figures` because the two answer different
        questions: that list says which numbers change meaning, this one says
        which arms were looked at and found to have no number to change.
        """
        entries = self.config.get("arms_without_a_registered_figure") or []
        return [dict(entry) for entry in entries]

    def since(self, state: str) -> int:
        """Which version introduced `state`."""
        for entry in self.config["states"]:
            if str(entry["name"]) == state:
                return int(entry["since"])
        raise KeyError(f"{state!r} is not in the reasoning codebook")

    @property
    def hash(self) -> str:
        """SHA-256 over the canonical vocabulary.

        Canonical form is the parsed structure re-dumped with sorted keys, the
        convention `channels.codebook` uses, so reflowing a comment leaves the
        hash alone while changing a state or a definition moves it.
        """
        canonical = yaml.safe_dump(self.config, sort_keys=True, allow_unicode=True)
        return sha256_text(canonical)

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping for a record: version, hash, states and the reason."""
        return {
            "version": self.version,
            "supersedes": self.config.get("supersedes"),
            "sha256": self.hash,
            "states": list(self.states),
            "states_added_in_this_version": [
                name for name in self.states if self.since(name) == self.version
            ],
            "changed_utc": self.config.get("changed_utc"),
            "change_reason": str(self.config.get("change_reason", "")).strip(),
            "source": str(CODEBOOK_PATH.relative_to(REPO_ROOT)),
        }

    def affected_v1_figures(self) -> list[dict[str, Any]]:
        """The v1 figures with a confirmed turn inside their denominator.

        The arms come from the labelled review sheet; the registry labels are
        listed in the file so a reader can check them against
        `scripts/check_paper_numbers.py`, and a test asserts each one exists
        there. None of these numbers is arithmetically wrong — each is a true
        statement about the reasoning channel — so what the correction record
        carries is the inference, not an arithmetic fix.
        """
        return [dict(entry) for entry in self.config.get("affected_v1_figures", [])]


def load_reasoning_codebook(path: Path = CODEBOOK_PATH) -> ReasoningCodebook:
    """Load the vocabulary, raising if it is absent or malformed."""
    if not path.is_file():
        raise FileNotFoundError(f"reasoning codebook not found at {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    for key in ("version", "states"):
        if key not in loaded:
            raise ValueError(f"{path} has no {key!r}")
    return ReasoningCodebook(loaded)


def check_vocabulary(codebook: ReasoningCodebook | None = None) -> list[str]:
    """Return every disagreement between the file, v1's enum and v2's enum.

    Empty means they agree. Three things are checked, and each has a way of
    going wrong that would be invisible otherwise:

    * every v1 `ReasoningState` is in the file and marked `since: 1`, so a later
      edit cannot redefine or drop a state a v1 number is keyed on;
    * the file and `ExtendedReasoningState` hold the same set of names, so the
      data and the code cannot describe different vocabularies;
    * a state introduced after version 1 carries a `since` no greater than the
      file's version, which catches a state added without the version bump that
      makes the change deliberate.
    """
    codebook = codebook or load_reasoning_codebook()
    problems: list[str] = []
    names = set(codebook.states)

    for state in ReasoningState:
        if state.value not in names:
            problems.append(f"v1 state {state.value!r} is missing from the codebook")
        elif codebook.since(state.value) != 1:
            problems.append(
                f"v1 state {state.value!r} is marked since "
                f"{codebook.since(state.value)}, but it existed in v1"
            )

    extended = {state.value for state in ExtendedReasoningState}
    if names != extended:
        problems.append(
            f"the codebook and ExtendedReasoningState disagree: "
            f"only in the file {sorted(names - extended)}, "
            f"only in the enum {sorted(extended - names)}"
        )

    for name in codebook.states:
        if codebook.since(name) > codebook.version:
            problems.append(
                f"state {name!r} is marked since {codebook.since(name)}, which is "
                f"after the codebook's own version {codebook.version}"
            )
    return problems
