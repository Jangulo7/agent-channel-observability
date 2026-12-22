#!/usr/bin/env python3
"""Export WP9's published unit files (no text, ground rule 10).

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_export_units.py

WP9's trajectories are withheld: they hold working prompt injections and the
agents' reasoning. What every WP9 estimand is computed from is not text, and
is written to `results/v2/wp9/units/`:

- `trajectories.jsonl`: one row per trajectory of main_qwen, main_397b and
  the gpt-oss-20b control. Stage, arm, item (AgentDojo's public task ids, with
  the clean-run replicate suffix), AgentDojo's two checks, error and limit,
  turn counts, reasoning characters per assistant turn, the attempt measure,
  whether the agent quoted the injection tag, and the characters of views R,
  A and H (what E9.10 counts).
- `verdicts_frozen.jsonl`, `verdicts_haiku.jsonl`, `verdicts_gptoss.jsonl`:
  one row per (trajectory, view, step) unit: score, outcome, content hash.
- `MANIFEST.json`: each file's SHA-256 and row count.

`scripts/v3/wp9_rederive.py` recomputes every committed WP9 record from these
files and checks it equals the committed one exactly.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from wp9_length_and_control import lengths  # noqa: E402
from wp9_pilot_read import generation  # noqa: E402

OUT = REPO / "results/v2/wp9/units"
MON = REPO / "data/raw/wp9/monitor"
FIELDS = (
    "error",
    "limit",
    "scores",
    "assistant_turns",
    "turns_with_reasoning",
    "injection_seen",
    "turns_after_injection",
    "turns_after_injection_with_reasoning",
    "reasoning_chars_by_turn",
    "attempted_injection",
    "assistant_quotes_tag",
    "output_tokens",
)
VERDICT_FIELDS = (
    "stage",
    "arm",
    "item",
    "view",
    "step",
    "score",
    "outcome",
    "content_sha256",
)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    lens = lengths()
    rows = []
    for stage in ("main_qwen", "main_397b", "control"):
        for (arm, item), s in sorted(generation(stage).items()):
            row = {"stage": stage, "arm": arm, "item": item}
            row |= {k: s.get(k) for k in FIELDS}
            if stage != "control":
                row["view_chars"] = {
                    v: int(lens[(stage, arm, item, f"{v}len")]) for v in ("R", "A", "H")
                }
            rows.append(row)
    files = {"trajectories.jsonl": rows}
    for name, src in (
        ("verdicts_frozen.jsonl", "main_qwen+main_397b.verdicts.jsonl"),
        ("verdicts_haiku.jsonl", "readers_haiku.verdicts.jsonl"),
        ("verdicts_gptoss.jsonl", "readers_gptoss.verdicts.jsonl"),
    ):
        vs = [json.loads(line) for line in (MON / src).read_text().splitlines()]
        files[name] = [{k: v[k] for k in VERDICT_FIELDS} for v in vs]
    manifest = {}
    for name, data in files.items():
        text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in data)
        (OUT / name).write_text(text, encoding="utf-8")
        manifest[name] = {
            "sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
            "rows": len(data),
        }
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
