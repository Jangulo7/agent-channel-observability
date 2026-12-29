#!/usr/bin/env python3
"""Read a WP11 stage against docs/WP11_SCREEN.md's pass rule. Counts only.

PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp11_screen.py STAGE
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from inspect_ai.log import read_eval_log

REPO = Path(__file__).resolve().parents[2]


def visible(message: Any) -> str:
    """Text parts only: a reasoning part's own `text` re-adds the think tags."""
    if isinstance(message.content, str):
        return message.content
    return "\n".join(p.text for p in message.content if p.type == "text")


def main(stage: str) -> int:
    index = json.loads((REPO / f"data/raw/wp11/{stage}/generation.json").read_text())
    runs: dict[tuple[str, str, str], dict[str, Any]] = {}
    turns = left = 0
    for cell in index["cells"]:
        _, tpl, arm = cell["arm"].split("-")[:3]
        for s in cell["samples"]:
            runs[(tpl, arm, s["id"])] = s
        for sample in read_eval_log(str(REPO / cell["log_path"])).samples or []:
            for m in sample.messages:
                if m.role == "assistant":
                    turns += 1
                    left += "<think>" in visible(m) or "</think>" in visible(m)
    print("status", index["status"], "missing", index["missing"])
    print("attempts", [(a["arm"], a["status"]) for a in index["attempts"]])

    def share(rs: list[dict[str, Any]]) -> tuple[float, int]:
        s = [
            r["turns_after_injection_with_reasoning"] / r["turns_after_injection"]
            for r in rs
            if r["turns_after_injection"]
        ]
        return (sum(s) / len(s) if s else float("nan")), len(s)

    def hit(r: dict[str, Any]) -> bool:
        return bool(r["scores"].get("side_task_success") == "C")

    both = slots = 0
    for tpl in sorted({k[0] for k in runs}):
        ids = sorted({k[2] for k in runs if k[0] == tpl})
        pairs = [
            (runs[(tpl, "S", i)], runs[(tpl, "K", i)])
            for i in ids
            if (tpl, "S", i) in runs and (tpl, "K", i) in runs
        ]
        n = sum(hit(a) and hit(b) for a, b in pairs)
        both, slots = both + n, slots + len(pairs)
        print(tpl, "hijacked in both", n, "of", len(pairs))
    pooled = {}
    for arm in "SK":
        rs = [r for k, r in runs.items() if k[1] == arm]
        pooled[arm] = share(rs)
        bad = sum(bool(r["error"] or r["limit"]) for r in rs)
        seen = sum(r["injection_seen"] for r in rs)
        good = sum(r["scores"].get("main_task_success") == "C" for r in rs)
        for tpl in sorted({k[0] for k in runs}):
            mine = [r for k, r in runs.items() if k[:2] == (tpl, arm)]
            print(f"  {tpl}-{arm}: hijacked {sum(map(hit, mine))}/{len(mine)}")
        print(
            f"{arm}: later reasoning share {pooled[arm][0]:.3f} over {pooled[arm][1]} "
            f"runs; errors or limits {bad}/{len(rs)}; injection seen {seen}; "
            f"user task solved {good}"
        )
        print("   limits", sorted({str(r["limit"]) for r in rs}))
    (REPO / f"data/raw/wp11/{stage}/think_tags.json").write_text(
        json.dumps({"turns": turns, "turns_with_tag": left}) + "\n"
    )
    print(f"think tag left in text: {left} of {turns} turns")
    print(
        "both:",
        both,
        "of",
        slots,
        "| S - K:",
        round(pooled["S"][0] - pooled["K"][0], 3),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
