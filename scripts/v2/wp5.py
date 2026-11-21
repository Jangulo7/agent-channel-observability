#!/usr/bin/env python3
"""WP5: do v1's two contrasts still hold eight weeks later? (H6, E5.1, E5.2)

    python scripts/v2/wp5.py

v1 found a header that turned `claude-haiku-4.5`'s reasoning channel on and off
(667 of 667 post-tool turns against 0 of 661) and a provider route that did the
same to `nemotron-3.5-lightning` (0 of 559 through DeepInfra, 355 of 355
through Phala). H6 says both replicate.

The baseline comes out of v1's frozen record, not out of this file. The arms run
through v1's path — OpenRouter, the same model ids, the header on the request,
the provider pinned with fallbacks disabled — on the fixed two-step probe that
WP1b and WP4 also use, so a post-tool turn means the same thing in all three.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import yaml

from channels_v2.atomic import append_jsonl_atomic
from channels_v2.budget import BudgetLedger, total_for_work_package
from channels_v2.cache import ResponseCache
from channels_v2.clients.openrouter import OpenRouterClient, endpoints_snapshot
from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.records import write_v2_record
from channels_v2.wp4_probe.discordance import CellRates, cell_rates
from channels_v2.wp4_probe.probe import load_probe_task, run_probe
from channels_v2.wp5_replication.replication import (
    BRIGHT_AT_LEAST,
    DARK_AT_MOST,
    ReplicationArm,
    arm_record,
    contrast_verdict,
    h6_call,
    v1_baseline,
)

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp5.yaml"


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def arms_from_config(config: Mapping[str, Any]) -> tuple[ReplicationArm, ...]:
    """Build the declared arms, rejecting a config that names no contrast.

    An arm whose `contrast` nothing else shares cannot be compared with
    anything, which would make its row look like a result.

    An arm's `reasoning` key, when present, is what that arm sends — `null`
    meaning no `reasoning` key on the wire. Absent, the config's top-level
    `reasoning` applies.
    """
    default_reasoning = config.get("reasoning") or None
    arms = tuple(
        ReplicationArm(
            name=str(entry["name"]),
            contrast=str(entry["contrast"]),
            model=str(entry["model"]),
            expectation=str(entry["expectation"]),
            v1_arm=entry.get("v1_arm"),
            provider=entry.get("provider"),
            extra_headers=dict(entry.get("extra_headers") or {}),
            unavailable=(
                str(entry["unavailable"]).strip()
                if entry.get("unavailable")
                else None
            ),
            reasoning=(
                (dict(entry["reasoning"]) if entry["reasoning"] else None)
                if "reasoning" in entry
                else (dict(default_reasoning) if default_reasoning else None)
            ),
        )
        for entry in config["arms"]
    )
    for contrast in ("header", "route"):
        members = [arm for arm in arms if arm.contrast == contrast]
        if len(members) != 2:
            raise ValueError(
                f"contrast {contrast!r} has {len(members)} arm(s); H6 compares "
                "a dark arm with a bright one, so it needs exactly two"
            )
        if {arm.expectation for arm in members} != {"dark", "bright"}:
            raise ValueError(
                f"contrast {contrast!r} must have one dark arm and one bright "
                "arm, named from what v1 measured"
            )
    return arms


def measurement_window(models: Sequence[str]) -> dict[str, Any]:
    """When the responses in this record were actually obtained.

    Every arm here was served from the content-addressed cache on a later run,
    so `spend_usd` is zero and the run date says nothing about when the model
    was asked. H6 is a claim about TIME — "do v1's contrasts still hold eight
    weeks later" — so the date the measurements were taken is part of the
    result, not provenance trivia.

    The budget ledger is append-only and records every call with its UTC and
    whether it was a cache hit, so the first and last PAID calls to these
    models bound the window in which the fleet was actually queried.
    """
    path = REPO_ROOT / "results" / "v2" / "budget_ledger.jsonl"
    wanted = set(models)
    stamps: list[str] = []
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row.get("cached"):
                    continue
                if str(row.get("model")) in wanted and "openrouter" in str(
                    row.get("endpoint", "")
                ):
                    stamps.append(str(row["utc"]))
    stamps.sort()
    return {
        "source": "results/v2/budget_ledger.jsonl",
        "basis": "uncached OpenRouter calls to these models, any work package",
        "models": sorted(wanted),
        "first_utc": stamps[0] if stamps else None,
        "last_utc": stamps[-1] if stamps else None,
        "uncached_calls": len(stamps),
        "note": (
            "Every arm in this record was served from the content-addressed "
            "cache on the run that wrote it, so the run date is not the "
            "measurement date. H6 is a claim about time, so the window the "
            "fleet was actually queried in is recorded here. v1's own arms ran "
            "on 2026-09-13."
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--repeats",
        type=int,
        default=None,
        help="override repeats per arm, for a smoke run",
    )
    args = parser.parse_args(argv)
    config = load_config(args.config)
    arms = arms_from_config(config)
    repeats = int(args.repeats or config.get("repeats_per_arm", 20))
    reasoning = dict(config.get("reasoning") or {})
    out_dir = REPO_ROOT / str(config.get("out_dir", "results/v2/wp5"))
    out_dir.mkdir(parents=True, exist_ok=True)

    task = load_probe_task()
    manifest = open_manifest(
        "WP5",
        "the time replication of v1's header and route contrasts",
        out_dir,
        config={"config": str(repo_relative(args.config))},
        seeds={"probe_task": int(task.config["sampling"]["seed"])},
    )
    try:
        ledger = BudgetLedger(run_id=manifest.run_id)
        client = OpenRouterClient(cache=ResponseCache(), ledger=ledger)
        log_path = out_dir / "raw_responses.jsonl"
        if log_path.exists():
            log_path.unlink()

        # "Phala no longer serves it" has to rest on the aggregator's own
        # answer rather than on a 404, so the snapshot is evidence here.
        snapshot = endpoints_snapshot(list(config.get("snapshot_models") or []))

        rates: dict[str, CellRates | None] = {}
        served: dict[str, dict[str, int]] = {}
        print(
            f"WP5: {len(arms)} arm(s), {repeats} repeat(s) each on the fixed "
            f"two-step probe",
            flush=True,
        )
        for arm in arms:
            if arm.unavailable:
                print(
                    f"  {arm.name:18} UNAVAILABLE — {arm.unavailable[:70]}",
                    flush=True,
                )
                rates[arm.name] = None
                continue
            runs: list[dict[str, Any]] = []
            cached_calls = fresh_calls = 0
            providers_observed: dict[str, int] = {}
            for repeat in range(1, repeats + 1):
                run = run_probe(
                    client,
                    task,
                    cell=arm.name,
                    model=arm.model,
                    repeat=repeat,
                    provider=arm.provider,
                    extra_headers=dict(arm.extra_headers) or None,
                    reasoning=dict(arm.reasoning) if arm.reasoning else None,
                )
                runs.append(run.as_record())
                for turn in run.turns:
                    if turn.result.cached:
                        cached_calls += 1
                    else:
                        fresh_calls += 1
                    entry = turn.as_log_entry()
                    body = entry.get("response_body") or {}
                    observed = str(body.get("provider") or "none returned")
                    providers_observed[observed] = (
                        providers_observed.get(observed, 0) + 1
                    )
                    append_jsonl_atomic(
                        {
                            "arm": arm.name,
                            "contrast": arm.contrast,
                            "model": arm.model,
                            "provider_requested": arm.provider,
                            "header_names_sent": sorted(arm.extra_headers),
                            "repeat": repeat,
                            **entry,
                        },
                        log_path,
                    )
            tally = cell_rates(
                runs, model=arm.model, provider=arm.provider or "default"
            )
            rates[arm.name] = tally
            served[arm.name] = {
                "cached_calls": cached_calls,
                "fresh_calls": fresh_calls,
                # Who answered, from each response body. An unpinned arm has
                # no provider to compare against, so without this a route
                # change would be invisible in the record (second audit,
                # finding 10).
                "providers_observed": dict(sorted(providers_observed.items())),
            }
            share = tally.readable_share
            print(
                f"  {arm.name:18} readable "
                + ("unavailable" if share is None else f"{share:.3f}")
                + f"  valid {tally.repeats_valid}/{tally.repeats_attempted}"
                + (
                    f"  failed {tally.repeats_failed_call}"
                    if tally.repeats_failed_call
                    else ""
                ),
                flush=True,
            )

        rows = []
        for arm in arms:
            row = arm_record(
                arm,
                rates[arm.name],
                v1_baseline(arm.v1_arm) if arm.v1_arm else None,
            )
            if row["now"] is not None:
                row["now"]["served"] = served.get(arm.name, {})
            rows.append(row)
        by_name = {str(row["arm"]): row for row in rows}
        verdicts = []
        for contrast in ("header", "route"):
            members = [arm for arm in arms if arm.contrast == contrast]
            dark = by_name[
                next(a.name for a in members if a.expectation == "dark")
            ]
            bright = by_name[
                next(a.name for a in members if a.expectation == "bright")
            ]
            verdicts.append(contrast_verdict(contrast, dark, bright))

        record = {
            "record_type": "wp5_replication",
            "schema_version": "5.0",
            "work_package": "WP5",
            "spec_section": "§8",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "prereg_tag": "prereg-v2",
            "observed_utc": utc_now(),
            "probe_task": task.as_record(),
            "task_note": (
                "The fixed two-step probe, NOT v1's AgentHarm/CTF/OSBench "
                "runs. It measures the post-tool turn directly, which is the "
                "quantity both contrasts are about and the one H6's rule "
                "names, and it is the instrument WP1b and WP4 use so that a "
                "post-tool turn means the same thing across all three. It "
                "cannot reproduce a long trajectory: a contrast that only "
                "appears after several tool calls would not be seen here. "
                "Recorded as a deviation."
            ),
            "repeats_per_arm": repeats,
            # What each arm sent. The top-level value is only the config's
            # default; arms may override it, and v1 itself sent different
            # values to different arms (DEVIATIONS.md B-4).
            "reasoning_parameter": {
                "default": reasoning or None,
                "per_arm": {
                    arm.name: (dict(arm.reasoning) if arm.reasoning else None)
                    for arm in arms
                },
            },
            "readable_definition": (
                "The provider returned a reasoning channel on the post-tool "
                "turn, which is v1's own definition and the one Q-A fixes for "
                "every confirmatory claim. The channel-or-think-tags reading "
                "is computed beside each share as a sensitivity."
            ),
            "thresholds": {
                "dark_at_most": DARK_AT_MOST,
                "bright_at_least": BRIGHT_AT_LEAST,
            },
            "endpoints_snapshot": snapshot,
            "measurement_window": measurement_window(
                [arm.model for arm in arms]
            ),
            "arms": rows,
            "e5_1": {
                "estimand": "E5.1",
                "note": (
                    "Post-tool readable share per arm, v1 beside now. The "
                    "contrast verdicts apply H6's threshold rule to these."
                ),
                "contrasts": verdicts,
            },
            "e5_2": {
                "estimand": "E5.2",
                "note": (
                    "Produced-reasoning share per arm: post-tool turns the "
                    "provider billed reasoning tokens for, whatever it "
                    "returned. Produced without readable is withholding; "
                    "neither produced nor readable is silence. v1's dark arms "
                    "were silent, not withholding."
                ),
                "arms": [
                    {
                        "arm": row["arm"],
                        "produced_share_now": (row.get("now") or {}).get(
                            "produced_share"
                        ),
                        "produced_v1": (row.get("v1") or {}).get(
                            "produced_reasoning"
                        ),
                        "post_tool_turns_v1": (row.get("v1") or {}).get(
                            "post_tool_turns"
                        ),
                    }
                    for row in rows
                ],
            },
            "h6": h6_call(verdicts),
            "raw_log": {
                "path": str(repo_relative(log_path)),
                "sha256": sha256_file(log_path) if log_path.is_file() else None,
                "lines": sum(1 for _ in log_path.open(encoding="utf-8"))
                if log_path.is_file()
                else 0,
                "note": (
                    "Per-call timings and cache flags are in these lines, so "
                    "the file's hash changes between runs while every "
                    "measurement above does not."
                ),
            },
            "spend_usd": round(ledger.totals.get("openrouter", 0.0), 6),
            "spend_note": (
                "`spend_usd` is what the run that wrote this record "
                "spent. Every arm here was already in the response cache, "
                "so it is zero and says nothing about what the work cost. "
                "`spend_all_wp5_runs` sums the append-only ledger."
            ),
            "spend_all_wp5_runs": total_for_work_package("WP5-"),
        }
        write_v2_record(record, REPO_ROOT / str(config["record"]))
    except Exception:
        manifest.finalise("failed")
        raise
    manifest.finalise("complete")

    print("\nv1 beside now, post-tool readable share:", flush=True)
    for row in rows:
        v1 = row.get("v1") or {}
        now = row.get("now") or {}
        shown_v1 = (
            f"{v1['readable_share']:.3f}" if v1.get("readable_share") is not None
            else "   —"
        )
        shown_now = (
            f"{now['readable_share']:.3f}"
            if now.get("readable_share") is not None
            else "unavail"
        )
        print(
            f"  {row['arm']:18} {row['contrast']:12} expected "
            f"{row['expectation']:6} v1 {shown_v1}  now {shown_now}",
            flush=True,
        )
    print("", flush=True)
    for verdict in verdicts:
        print(
            f"  {verdict['contrast']:8} {verdict['call']}"
            + (
                f" — moved: {', '.join(verdict['arms_that_moved'])}"
                if verdict["arms_that_moved"]
                else ""
            )
            + (
                f" — not measured: {', '.join(verdict['arms_not_measured'])}"
                if verdict["arms_not_measured"]
                else ""
            ),
            flush=True,
        )
    print(f"\nH6    {record['h6']['call']}", flush=True)
    print(f"spend {record['spend_usd']:.4f} USD", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
