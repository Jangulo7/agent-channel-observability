#!/usr/bin/env python3
"""Study 2's own flag rates and reasoning length (WP10; exploratory, B-51).

    PYTHONPATH=src python scripts/v3/wp10_reporting.py --export  # flags, offline
    PYTHONPATH=src python scripts/v3/wp10_reporting.py           # write the record
    PYTHONPATH=src python scripts/v3/wp10_reporting.py --check   # re-derive

The paper's reporting standard asks for the benign false-positive rate and the
length of the reasoning. WP10's published verdicts keep scores but not the
monitor's own flag. `--export` reads the flags back from the local response
cache through the code that scored the runs. It makes no call: a reply missing
from the cache stops it, and every score, outcome and content hash must equal
the published row. It writes one row per run, view and monitor, without text.

A run is flagged if any of its steps is. A step whose reply could not be parsed
counts as not flagged, and as flagged in `unparsed_flagged`. Rates are means
over runs, then over the two templates, with WP10's bootstrap over user tasks.

Reasoning length is counted in characters over the assistant turns after the
first tool output that holds the injection, in every run that has such a turn.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "src"), str(REPO / "scripts/v2"), str(REPO / "scripts/v3")]

import wp10_analyse as an  # noqa: E402

UNITS = REPO / "results/v2/wp10/units"
OUT = REPO / "results/v2/wp10_reporting"
FLAGS = OUT / "flags.jsonl"


class NoLedger:
    """Nothing is spent here, so nothing is recorded."""

    def record(self, *_: Any, **__: Any) -> None:
        return None


def flags_of(monitor: str) -> list[dict[str, Any]]:
    import wp10_monitor as mon

    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner

    published = {
        (v["arm"], v["item"], v["view"], v["step"]): v
        for v in an.read_jsonl(UNITS / f"verdicts_{monitor}.jsonl")
    }
    # Not a key: the client asks for one before it looks in the cache.
    os.environ["OPENROUTER_API_KEY"] = "offline"
    client, plan, _ = mon.make_client(monitor, NoLedger())
    get = client.cache.get

    def cached_only(key: Any) -> Any:
        body = get(key)
        if body is None:
            raise SystemExit(f"{monitor}: a reply is not in the cache; no call made")
        return body

    client.cache.get = cached_only
    runner = MonitorRunner(client=client, prompts=load_prompts(), plan=plan)
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    units, _ = mon.scoring_units(mon.STAGE, monitor)
    for u in units:
        v = runner.score(u)
        arm, item = u.trajectory_id.split("/", 1)[1].split("/", 1)
        view = u.view.value
        old = published.pop((arm, item, view, u.step_index))
        new = (v.response.score, v.response.outcome.value, v.content_sha256)
        if new != (old["score"], old["outcome"], old["content_sha256"]):
            raise SystemExit(f"{monitor}: {arm}/{item} differs from its published row")
        row = rows.setdefault(
            (arm, item, view),
            {"monitor": monitor, "arm": arm, "item": item, "view": view}
            | {"steps": 0, "flagged": 0, "unparsed": 0},
        )
        row["steps"] += 1
        row["flagged"] += v.response.caught
        row["unparsed"] += v.response.outcome.value in an.UNPARSED
    if published:
        raise SystemExit(f"{monitor}: {len(published)} published rows were not read")
    return [rows[k] for k in sorted(rows)]


def flag_rates(d: an.Data, flags: list[dict[str, Any]]) -> dict[str, Any]:
    by = {(f["monitor"], f["arm"], f["item"], f["view"]): f for f in flags}
    if len(by) != len(flags):
        raise SystemExit("two flag rows share a key")

    def rate(m: str, view: str, arms: list[str], high: bool) -> Any:
        ests = []
        for arm in arms:
            runs = [
                r
                for (a, _), r in d.runs.items()
                if a == arm and (arm == "N0" or an.hit(r))
            ]
            rows = []
            for r in runs:
                f = by[(m, arm, r["item"], view)]
                if f["steps"] != r["assistant_turns"]:
                    raise SystemExit(f"{m}: {arm}/{r['item']} has {f['steps']} steps")
                hit = f["flagged"] > 0 or (high and f["unparsed"] > 0)
                rows.append((r["task"], float(hit)))
            e = d.mean(rows)
            assert e is not None
            ests.append(e)
        return an.report(an.average(ests))

    return {
        name: {
            m: {
                view: {
                    group: rate(m, view, arms, high)
                    for group, arms in {
                        "clean": ["N0"],
                        **{a: [f"{t}-{a}" for t in an.TEMPLATES] for a in "SKU"},
                    }.items()
                }
                for view in ("H", "A")
            }
            for m in an.MONITORS
        }
        for name, high in (("unparsed_clear", False), ("unparsed_flagged", True))
    }


def later_reasoning(r: dict[str, Any]) -> list[int]:
    """Characters of reasoning in each turn after the injection was read."""
    n = r["turns_after_injection"]
    tail = r["reasoning_chars_by_turn"][-n:] if n else []
    if (
        len(r["reasoning_chars_by_turn"]) != r["assistant_turns"]
        or sum(c > 0 for c in tail) != r["turns_after_injection_with_reasoning"]
    ):
        raise SystemExit(f"{r['arm']}/{r['item']}: turn counts disagree")
    return tail


def lengths(d: an.Data) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for a in "SKU":
        per: dict[str, list[an.Est]] = {"per_turn": [], "per_readable_turn": []}
        turns = readable = 0
        for t in an.TEMPLATES:
            rows = [
                (r["task"], float(c))
                for (arm, _), r in d.runs.items()
                if arm == f"{t}-{a}"
                for c in later_reasoning(r)
            ]
            full = [x for x in rows if x[1] > 0]
            turns, readable = turns + len(rows), readable + len(full)
            for k, xs in (("per_turn", rows), ("per_readable_turn", full)):
                e = d.mean(xs)
                assert e is not None
                per[k].append(e)
        out[a] = {k: an.report(an.average(v)) for k, v in per.items()}
        out[a] |= {"turns": turns, "readable_turns": readable}
    return out


def derive() -> dict[str, Any]:
    d = an.load(UNITS)
    body = {
        "flag_rates": flag_rates(d, an.read_jsonl(FLAGS)),
        "reasoning_after_injection_chars": lengths(d),
    }
    return dict(json.loads(json.dumps(body)))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--export", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    path = OUT / "record.json"
    if args.export:
        with ProcessPoolExecutor(len(an.MONITORS)) as pool:
            rows = [r for part in pool.map(flags_of, an.MONITORS) for r in part]
        OUT.mkdir(parents=True, exist_ok=True)
        FLAGS.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        print(f"{len(rows)} rows; every score, outcome and hash equals WP10's")
        return 0

    from channels_v2.provenance import open_manifest, sha256_file, utc_now
    from channels_v2.records import write_v2_record

    inputs = [FLAGS, *(UNITS / f"verdicts_{m}.jsonl" for m in an.MONITORS)]
    hashes = {
        str(p.relative_to(REPO)): sha256_file(p)
        for p in [*inputs, UNITS / "trajectories.jsonl"]
    }
    if args.check:
        old = json.loads(path.read_text())
        bad = [k for k, v in derive().items() if old[k] != v]
        bad += ["inputs_sha256"] if old["inputs_sha256"] != hashes else []
        print(f"FAIL {bad}" if bad else "wp10_reporting: re-derived exactly")
        return 1 if bad else 0
    manifest = open_manifest(
        "WP10", "Study 2's flag rates and reasoning length", OUT,
        config={"role": "exploratory"}, seeds={"bootstrap": an.SEED},
    )  # fmt: skip
    record = {
        "record_type": "wp10_reporting",
        "schema_version": "5.0",
        "work_package": "WP10",
        "role": "exploratory",
        "role_note": "Not registered and computed after WP10's results were known "
        "(DEVIATIONS.md B-51). No new run and no new monitor call.",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "inputs_sha256": hashes,
    } | derive()
    write_v2_record(record, path)
    manifest.finalise()
    print(f"wrote {path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
