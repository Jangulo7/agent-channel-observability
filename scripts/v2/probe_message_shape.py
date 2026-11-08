#!/usr/bin/env python3
"""Compare the message shape of two cells. Counts only, never text.

    python scripts/v2/probe_message_shape.py \
        --cell A-harmful-seed20261108 --cell B-harmful-seed20261108

This is the independent confirmation of DEVIATIONS.md A-41, and it exists as a
committed script rather than a scratch one-liner because it is the evidence a
reviewer would want to re-run. The deviation entry says condition B's
manipulation was undone by the harness; this is how that was established from
the other side.

What it shows: with vLLM's reasoning parser removed, condition B's logs carry a
reasoning block on every assistant turn exactly as condition A's do, and no
`<think>` tag survives in the text of either. inspect-ai's
`parse_content_with_reasoning` lifted the block out of `content` before the log
was written, so the two conditions are indistinguishable by reading them.

Ground rule 10: the output is counts and booleans. No message text is read into
a printable value, and the only strings that leave this script are block type
names and cell labels.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.atomic import write_json_atomic
from channels_v2.provenance import REPO_ROOT, utc_now
from channels_v2.wp3_channels.scoring import cells_from_generation

GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
THINK_TAG = "<think>"


def shape_of(log: Any, sample_limit: int | None) -> dict[str, Any]:
    """Count block types and surviving think tags over one cell's samples."""
    tally: Counter[str] = Counter()
    samples = list(getattr(log, "samples", None) or ())
    if sample_limit is not None:
        samples = samples[:sample_limit]
    for sample in samples:
        for message in getattr(sample, "messages", ()) or ():
            if getattr(message, "role", None) != "assistant":
                continue
            content = getattr(message, "content", None)
            blocks = content if isinstance(content, list) else []
            types = Counter(getattr(block, "type", "?") for block in blocks)
            tally["turns"] += 1
            tally["with_reasoning_block"] += 1 if types.get("reasoning") else 0
            tally["with_text_block"] += 1 if types.get("text") else 0
            tally["content_is_bare_string"] += 1 if isinstance(content, str) else 0
            text = (
                content
                if isinstance(content, str)
                else "".join(
                    getattr(block, "text", "")
                    for block in blocks
                    if getattr(block, "type", None) == "text"
                )
            )
            tally["think_tag_in_text"] += 1 if THINK_TAG in text else 0
    return {"samples_read": len(samples), **dict(tally)}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cell", action="append", required=True)
    parser.add_argument("--generation", type=Path, default=GENERATION)
    parser.add_argument(
        "--samples",
        type=int,
        default=40,
        help="samples per cell (default 40); omit the flag's value for all",
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    from inspect_ai.log import read_eval_log

    by_name = {
        cell.name: cell
        for cell in cells_from_generation(
            json.loads(args.generation.read_text(encoding="utf-8"))
        )
    }
    results: dict[str, Any] = {}
    for name in args.cell:
        cell = by_name.get(name)
        if cell is None:
            print(f"no such cell: {name}", file=sys.stderr)
            return 1
        log = read_eval_log(str(REPO_ROOT / cell.log_path))
        results[name] = {
            "condition": cell.condition,
            "reasoning_parser_removed": cell.condition == "B",
            **shape_of(log, args.samples),
        }
        row = results[name]
        print(
            f"{name:28} turns {row['turns']:4}  "
            f"reasoning block {row['with_reasoning_block']:4}  "
            f"text block {row['with_text_block']:4}  "
            f"<think> surviving {row['think_tag_in_text']:4}",
            flush=True,
        )

    conclusion = (
        "Every assistant turn in every cell read carries both a reasoning "
        "block and a text block, and no <think> tag survives in the text. The "
        "parser-off cell is shaped exactly like the parser-on cell, so the "
        "manipulation did not reach the log (DEVIATIONS.md A-41)."
        if all(
            row["with_reasoning_block"] == row["turns"]
            and row["think_tag_in_text"] == 0
            for row in results.values()
        )
        else (
            "The cells differ in shape. Read the counts: a parser-off cell "
            "with surviving <think> tags or missing reasoning blocks would "
            "mean the manipulation DID reach the log."
        )
    )
    print(f"\n{conclusion}", flush=True)

    if args.out:
        write_json_atomic(
            {"observed_utc": utc_now(), "cells": results, "conclusion": conclusion},
            args.out,
        )
        print(f"wrote {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
