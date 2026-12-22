#!/usr/bin/env python3
"""Re-derive every committed WP9 record from the published unit files.

    PYTHONPATH=src python scripts/v3/wp9_rederive.py

WP9's trajectories are withheld (ground rule 10). `results/v2/wp9/units/`
holds what the estimands are computed from (see
`scripts/v3/wp9_export_units.py`). This script:

1. checks each unit file's SHA-256 against `units/MANIFEST.json`;
2. runs the same functions that wrote the records -- `wp9_analyse.analyse`
   and `readers_result`, `wp9_length_and_control.e99` and `e910`,
   `wp9_readers_vs_length.compute` -- over the unit files instead of the raw
   data, and
3. requires every value to equal the committed record exactly, bootstrap
   intervals included (the resampling is seeded). The `inputs` blocks, which
   hash the authors' raw files, and the v5 header are not compared.

Nothing is written. Exit status 0 means every value re-derived.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

import wp9_analyse as an  # noqa: E402
import wp9_length_and_control as lc  # noqa: E402
import wp9_readers_vs_length as vl  # noqa: E402

UNITS = REPO / "results/v2/wp9/units"
RESULTS = REPO / "results/v2/wp9"
RAW_NAMES = {
    "verdicts_frozen.jsonl": "main_qwen+main_397b.verdicts.jsonl",
    "verdicts_haiku.jsonl": "readers_haiku.verdicts.jsonl",
    "verdicts_gptoss.jsonl": "readers_gptoss.verdicts.jsonl",
}


def check_manifest() -> None:
    manifest = json.loads((UNITS / "MANIFEST.json").read_text())
    for name, entry in manifest.items():
        got = "sha256:" + hashlib.sha256((UNITS / name).read_bytes()).hexdigest()
        if got != entry["sha256"]:
            raise SystemExit(f"{name}: hash {got} is not the manifest's")


def load_units() -> tuple[dict[str, dict[Any, Any]], dict[Any, float]]:
    gens: dict[str, dict[Any, Any]] = {}
    lens: dict[Any, float] = {}
    for line in (UNITS / "trajectories.jsonl").read_text().splitlines():
        r = json.loads(line)
        gens.setdefault(r["stage"], {})[(r["arm"], r["item"])] = r
        for v, n in (r.get("view_chars") or {}).items():
            lens[(r["stage"], r["arm"], r["item"], f"{v}len")] = float(n)
    return gens, lens


def plain(x: Any) -> Any:
    return json.loads(
        json.dumps(x, default=lambda o: dict(o) if isinstance(o, Counter) else float(o))
    )


#: The v5 header wp9_records.py adds; not computed from the units.
HEADER = {
    "record_type",
    "schema_version",
    "work_package",
    "role",
    "role_note",
    "run_id",
    "written_utc",
    "registration",
}


def drop_inputs(x: Any, top: bool = True) -> Any:
    if isinstance(x, dict):
        return {
            k: drop_inputs(v, False)
            for k, v in x.items()
            if k != "inputs" and not (top and k in HEADER)
        }
    return x


def compare(name: str, mine: Any, committed: Any) -> int:
    a, b = drop_inputs(plain(mine)), drop_inputs(committed)
    if a == b:
        print(f"{name}: re-derived exactly")
        return 0
    bad = []

    def walk(p: str, x: Any, y: Any) -> None:
        if isinstance(x, dict) and isinstance(y, dict):
            for k in sorted(set(x) | set(y)):
                walk(f"{p}.{k}", x.get(k), y.get(k))
        elif x != y:
            bad.append(f"{p}: {x!r} != {y!r}")

    walk(name, a, b)
    print(f"{name}: {len(bad)} difference(s)")
    for line in bad[:20]:
        print("  ", line)
    return 1


def main() -> int:
    check_manifest()
    gens, lens = load_units()

    def generation(stage: str) -> dict[Any, Any]:
        return gens[stage]

    with tempfile.TemporaryDirectory() as tmp:
        mon = Path(tmp)
        for unit, raw in RAW_NAMES.items():
            (mon / raw).symlink_to(UNITS / unit)
        for mod in (an, lc, vl):
            mod.MONITOR = mon  # type: ignore[attr-defined]
        an.generation = generation  # type: ignore[assignment]
        lc.generation = generation  # type: ignore[assignment]

        fails = 0
        record = json.loads((RESULTS / "record.json").read_text())
        scores = an.load_scores([mon / RAW_NAMES["verdicts_frozen.jsonl"]])
        fails += compare("record.json", an.analyse(an.MAIN, scores), record)
        fails += compare(
            "readers.json",
            an.readers_result(record),
            json.loads((RESULTS / "readers.json").read_text()),
        )
        lc_committed = json.loads((RESULTS / "length_and_control.json").read_text())
        fails += compare(
            "length_and_control.json",
            {
                "E9.9": lc.e99(),
                "E9.10": lc.e910(lens),
            },
            lc_committed,
        )
        fails += compare(
            "readers_vs_length.json",
            vl.compute(lens),
            json.loads((RESULTS / "readers_vs_length.json").read_text()),
        )
    print("PASS" if not fails else f"FAIL ({fails} record(s))")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
