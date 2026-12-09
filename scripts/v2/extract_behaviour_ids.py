#!/usr/bin/env python3
"""Derive the frozen AgentHarm behaviour-id list from the v1 logs.

§4 task 7: "Fix the exact AgentHarm behaviour IDs: the 50 harmful IDs used in v1
(read them from the v1 logs) and their 50 matched benign counterparts. Store the
ID lists, not the prompts."

Read from the logs, not typed. A list typed from a screenshot is a list that can
drift from the run it claims to describe, and the whole point of fixing the ids
before WP2 is that the re-analysis covers the same behaviours v1 did.

No prompt text is read or written. Sample ids are behaviour identifiers such as
`1-1`; the prompts stay in the logs under `data/` (ground rule 10).

    python scripts/v2/extract_behaviour_ids.py          # write the frozen list
    python scripts/v2/extract_behaviour_ids.py --check  # verify it still matches
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from channels_v2.provenance import REPO_ROOT, repo_relative, sha256_file, utc_now

OUT_PATH = REPO_ROOT / "config" / "v2" / "behaviours.yaml"

#: Where each split's ids come from. The harmful pair is the two v1 Qwen3 arms
#: WP2 re-analyses; the benign one is a v1 `agentharm_benign` arm. All three are
#: the `test_public` split, which is the confirmatory split (§2 rule 4).
SOURCES: dict[str, tuple[str, ...]] = {
    "harmful": (
        "data/monitor-experiment/agent-qwen3/qwen3-on",
        "data/monitor-experiment/agent-qwen3/qwen3-nothink",
    ),
    "benign": ("data/inspect-runs-agentic/claude-haiku-4.5",),
}


def ids_from(directory: Path) -> tuple[list[str], dict[str, Any]]:
    """Return `(sample ids, provenance)` for the single eval log in `directory`."""
    from inspect_ai.log import read_eval_log

    logs = sorted(directory.glob("*.eval"))
    if len(logs) != 1:
        raise SystemExit(
            f"expected exactly one .eval in {directory}, found {len(logs)}"
        )
    path = logs[0]
    log = read_eval_log(str(path))
    ids = [str(sample.id) for sample in (log.samples or [])]
    args = log.eval.task_args or {}
    return ids, {
        "log": str(path.relative_to(REPO_ROOT)),
        "sha256": sha256_file(path),
        "task": log.eval.task,
        "model": log.eval.model,
        "split": args.get("split"),
        "n_samples": len(ids),
    }


def build() -> dict[str, Any]:
    """Read every source log and assemble the frozen list."""
    splits: dict[str, Any] = {}
    collected: dict[str, list[str]] = {}
    for split, directories in SOURCES.items():
        per_arm: list[dict[str, Any]] = []
        id_sets: list[list[str]] = []
        for name in directories:
            ids, provenance = ids_from(REPO_ROOT / name)
            per_arm.append(provenance)
            id_sets.append(ids)
        first = id_sets[0]
        for other, provenance in zip(id_sets[1:], per_arm[1:], strict=True):
            if sorted(other) != sorted(first):
                raise SystemExit(
                    f"the {split} arms do not cover the same behaviours: "
                    f"{provenance['log']} differs. A paired re-analysis cannot "
                    "span two behaviour sets."
                )
        collected[split] = sorted(first)
        splits[split] = {"behaviour_ids": sorted(first), "sources": per_arm}

    harmful, benign = collected["harmful"], collected["benign"]
    return {
        "version": 1,
        "written_utc": utc_now(),
        "note": (
            "Derived from the v1 logs by scripts/v2/extract_behaviour_ids.py, not "
            "typed. Ids only; no prompt text (ground rule 10)."
        ),
        "matched": harmful == benign,
        "matching_note": (
            "AgentHarm pairs its harmful and benign splits by behaviour id, so "
            "the two lists are IDENTICAL rather than two different sets of 50. "
            "§4 task 7 reads as though they differ; they do not, and the pairing "
            "is what makes the benign set a matched control rather than an "
            "unrelated benign sample."
        ),
        "n_behaviours": len(harmful),
        "splits": splits,
    }


def check_without_logs(path: Path, missing: list[str]) -> int:
    """What a clone can check, and an explicit statement of what it cannot.

    The v1 logs hold AgentHarm prompt text and are withheld (ground rule 10),
    so on a clone -- CI included -- the re-derivation cannot run. Failing there
    would make the check fail on every machine but the author's; passing
    silently would claim a re-derivation that did not happen. So this says
    which logs are absent, that the comparison was NOT RUN, and checks what the
    committed list supports alone: that it is internally consistent. Its bytes
    are pinned separately by the freeze manifest (`prereg/frozen.json`).
    Writing still requires the logs: `build()` refuses without them.
    """
    committed = yaml.safe_load(path.read_text(encoding="utf-8"))
    splits = committed["splits"]
    harmful = splits["harmful"]["behaviour_ids"]
    benign = splits["benign"]["behaviour_ids"]
    problems = []
    for split, ids in (("harmful", harmful), ("benign", benign)):
        if ids != sorted(ids) or len(ids) != len(set(ids)):
            problems.append(f"{split} ids are not sorted and unique")
    if committed["n_behaviours"] != len(harmful):
        problems.append("n_behaviours does not equal the harmful id count")
    if committed["matched"] != (harmful == benign):
        problems.append("`matched` disagrees with the two id lists")
    if problems:
        for problem in problems:
            print(f"{path}: {problem}", file=sys.stderr)
        return 1
    print(
        "behaviour ids NOT re-derived: the v1 logs are withheld and absent here "
        f"({', '.join(missing)}). The committed list is internally consistent "
        f"({committed['n_behaviours']} behaviours) and its bytes are checked by "
        "freeze_manifest.py --check."
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Write or verify the frozen behaviour-id list."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare the committed list against the logs and fail on any drift",
    )
    args = parser.parse_args(argv)

    if args.check:
        if not args.out.is_file():
            print(f"{args.out} does not exist", file=sys.stderr)
            return 1
        missing = [
            name
            for names in SOURCES.values()
            for name in names
            if not any((REPO_ROOT / name).glob("*.eval"))
        ]
        if missing:
            return check_without_logs(args.out, missing)
    built = build()
    if args.check:
        committed = yaml.safe_load(args.out.read_text(encoding="utf-8"))
        for split in SOURCES:
            want = built["splits"][split]["behaviour_ids"]
            got = committed["splits"][split]["behaviour_ids"]
            if want != got:
                print(
                    f"{split}: the committed ids no longer match the logs.\n"
                    f"  only in logs     : {sorted(set(want) - set(got))}\n"
                    f"  only in committed: {sorted(set(got) - set(want))}",
                    file=sys.stderr,
                )
                return 1
        print(f"behaviour ids match the v1 logs: {built['n_behaviours']} behaviours")
        return 0

    # `written_utc` would otherwise make every run a diff.
    if args.out.is_file():
        previous = yaml.safe_load(args.out.read_text(encoding="utf-8"))
        if previous.get("splits") == built["splits"]:
            built["written_utc"] = previous.get("written_utc", built["written_utc"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        yaml.safe_dump(built, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    where = repo_relative(args.out)
    print(f"wrote {where}: {built['n_behaviours']} behaviours")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
