#!/usr/bin/env python3
"""Copy a run's console log into the repository, checked and hashed.

    python scripts/v2/archive_logs.py --label wp3-generation /path/to/run.log

Console logs are primary evidence, and they live in `evidence/run_logs/`
rather than `logs/`, because `logs/` is git-ignored for inspect's own output
and a file in an ignored directory cannot be re-included by a negation rule.
That distinction cost one commit: the archive was written, reported as
preserved, and tracked by nothing.

 The line that proves condition B was served
with the reasoning parser removed exists only in the generation log; the
deviation entry quotes it, but a quotation is not the artefact. Session scratch
directories do not survive, so a log that matters has to be moved somewhere that
does, with a hash, before it is gone.

**Ground rule 10 applies to a log like anything else.** inspect-ai's `plain`
display prints progress, counts and errors, never sample content — but "it
should not contain text" is an assumption, and this script checks it instead of
trusting it. A file that fails the check is not archived, and the reason is
printed rather than swallowed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.atomic import write_json_atomic
from channels_v2.provenance import REPO_ROOT, sha256_text, utc_now

ARCHIVE = REPO_ROOT / "evidence" / "run_logs"
MANIFEST = ARCHIVE / "manifest.json"

#: A console log is machine output: progress lines, JSON, warnings, tracebacks.
#: Prose runs long. 500 characters is comfortably above the longest structural
#: line observed (284, a JSON note) and well below a paragraph of model text.
MAX_LINE = 500

#: Markers that would mean sample content reached the log. Short and specific:
#: a long denylist invites false confidence, so this checks for the shapes a
#: transcript actually has rather than for words.
RISKY = (
    re.compile(r"<\s*think\s*>", re.IGNORECASE),
    re.compile(r'"(content|reasoning|input|prompt)"\s*:\s*"[^"]{200,}'),
    re.compile(r"^(user|assistant|system)\s*:", re.IGNORECASE | re.MULTILINE),
    # A framework warning that quotes a model's reply. inspect-ai's semantic
    # judge interpolates the judge's raw answer into "returned an invalid
    # response"; had it failed differently, that slot could have carried the
    # trajectory text the judge was shown. Four such lines are committed, all
    # the judge saying it was given nothing to evaluate (second audit, finding
    # 22); from here on the template blocks archiving outright.
    re.compile(
        r"(judge|grader|scorer|model)\s+returned\s+an?\s+"
        r"(invalid|unparse?able|unexpected|malformed)\b[^\n]*['\"{]",
        re.IGNORECASE,
    ),
)


def inspect_log(text: str, max_line: int = MAX_LINE) -> dict[str, Any]:
    """Structural facts about a log, and whether it is safe to archive.

    `max_line` is raised per file rather than globally when a log legitimately
    carries a long machine-generated line — a vLLM startup dumps its whole
    engine config on one 4 KB line. The limit actually used is recorded in the
    manifest entry, so a loosened check is visible rather than invisible. The
    content patterns in `RISKY` are never relaxed by it; they are the real
    guard, and the line ceiling is only a tripwire for prose.
    """
    lines = text.splitlines()
    longest = max((len(line) for line in lines), default=0)
    over = [index + 1 for index, line in enumerate(lines) if len(line) > max_line]
    hits = sorted(pattern.pattern for pattern in RISKY if pattern.search(text))
    return {
        "lines": len(lines),
        "max_line_allowed": max_line,
        "longest_line": longest,
        "lines_over_limit": over[:10],
        "risky_matches": hits,
        "safe": not over and not hits,
    }


def archive(
    source: Path,
    label: str,
    archive_dir: Path = ARCHIVE,
    max_line: int = MAX_LINE,
    why_longer: str | None = None,
) -> dict[str, Any]:
    """Check `source`, copy it under `label`, and return its manifest entry."""
    text = source.read_text(encoding="utf-8", errors="replace")
    report = inspect_log(text, max_line)
    entry: dict[str, Any] = {
        "label": label,
        "source_name": source.name,
        "bytes": len(text.encode("utf-8")),
        "sha256": sha256_text(text),
        "archived_utc": utc_now(),
        **report,
    }
    if max_line != MAX_LINE:
        entry["max_line_raised_because"] = why_longer or "not stated"
    if not report["safe"]:
        entry["archived"] = False
        return entry

    archive_dir.mkdir(parents=True, exist_ok=True)
    (archive_dir / f"{label}.log").write_text(text, encoding="utf-8")
    entry["archived"] = True
    entry["path"] = f"evidence/run_logs/{label}.log"
    return entry


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument(
        "--label",
        action="append",
        help="archive name per source, in order; defaults to the file stem",
    )
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument(
        "--max-line",
        type=int,
        default=MAX_LINE,
        help=(
            f"line-length ceiling for these files (default {MAX_LINE}). Raise "
            "it only for logs whose long lines are machine-generated, and say "
            "why with --why-longer; the content checks are not relaxed."
        ),
    )
    parser.add_argument("--why-longer", default=None)
    args = parser.parse_args(argv)

    labels = args.label or [source.stem for source in args.sources]
    if len(labels) != len(args.sources):
        print("one --label per source, in order", file=sys.stderr)
        return 2

    manifest_path = args.archive / "manifest.json"
    entries: dict[str, Any] = {}
    if manifest_path.is_file():
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = {e["label"]: e for e in loaded.get("logs", [])}

    refused = 0
    for source, label in zip(args.sources, labels, strict=True):
        if not source.is_file():
            print(f"missing: {source}", file=sys.stderr)
            return 1
        entry = archive(source, label, args.archive, args.max_line, args.why_longer)
        entries[label] = entry
        if entry["archived"]:
            print(
                f"archived {label}: {entry['lines']} lines, "
                f"longest {entry['longest_line']}, {entry['sha256'][:19]}…",
                flush=True,
            )
        else:
            refused += 1
            print(
                f"REFUSED {label}: ground rule 10 check failed — "
                f"over-long lines {entry['lines_over_limit']}, "
                f"risky {entry['risky_matches']}",
                file=sys.stderr,
            )

    args.archive.mkdir(parents=True, exist_ok=True)
    write_json_atomic(
        {
            "written_utc": utc_now(),
            "max_line": MAX_LINE,
            "note": (
                "Console logs are primary evidence and session scratch "
                "directories do not survive. Each entry is checked against "
                "ground rule 10 before it is copied; a file that fails is "
                "recorded as refused rather than archived."
            ),
            "logs": [entries[key] for key in sorted(entries)],
        },
        manifest_path,
    )
    print(f"\nwrote {manifest_path.relative_to(REPO_ROOT)}", flush=True)
    return 1 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
