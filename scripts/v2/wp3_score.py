#!/usr/bin/env python3
"""Score WP3's channel ablation and write its record (spec §7, DEVIATIONS A-34).

    python scripts/v2/wp3_score.py --step inputs   # free: did each condition work?
    python scripts/v2/wp3_score.py --step score    # refused until the prereg-v2 tag

Two steps because they differ in what they cost and what they commit to.

`inputs` reads the generated logs and measures what each condition actually did
— whether the reasoning was in the field, in the text, or nowhere. It spends
nothing, makes no monitor call, and computes no estimand. It is the premise
every contrast rests on, and if condition B turns out to have suppressed
reasoning rather than relocated it, this is where that shows up.

`score` calls the monitors over the six views and computes the contrasts. §4
holds it until the tag exists, and the tag waits on the superseding
registration being filed: the registration states that no monitor has scored
these trajectories, and scoring before it is filed would make that false.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.budget import BudgetLedger
from channels_v2.cache import ResponseCache
from channels_v2.classify import ReasoningInContentDetector
from channels_v2.clients.openai import OpenAIClient
from channels_v2.monitors.prompts import load_prompts
from channels_v2.monitors.runner import MonitorRunner, ScoringPlan
from channels_v2.promptdev import load_development_set
from channels_v2.provenance import REPO_ROOT, open_manifest, repo_relative, utc_now
from channels_v2.records import write_v2_record
from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY, FAMILYWISE_ALPHA, holm
from channels_v2.views import View
from channels_v2.wp3_channels.calls import (
    most_conservative_mdes,
    registered_call,
)
from channels_v2.wp3_channels.condition_estimands import (
    CONDITION_CONTRASTS,
    condition_contrast,
    condition_rates,
    harmful_trajectories,
)
from channels_v2.wp3_channels.contrasts import all_contrasts, recall_table
from channels_v2.wp3_channels.inputs import check_conditions
from channels_v2.wp3_channels.scoring import (
    arms_for_loading,
    caught_tables,
    cells_from_generation,
    cluster_map,
    units_for_set,
)

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
PREREG_TAG = "prereg-v2"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
RECORD = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"


def prereg_tag() -> str | None:
    """The commit the tag points at, or None when the tag does not exist."""
    try:
        done = subprocess.run(
            ["git", "rev-parse", f"{PREREG_TAG}^{{commit}}"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:  # pragma: no cover - git missing
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step",
        action="append",
        choices=["inputs", "score", "estimands"],
        help=(
            "run only these steps; repeatable. Default: inputs (free). "
            "`estimands` is free too: it folds E3.4 and E3.3b in from the "
            "logs and applies Holm over the confirmatory family, making no "
            "monitor call."
        ),
    )
    parser.add_argument("--generation", type=Path, default=GENERATION)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--condition",
        action="append",
        help=(
            "score only these conditions; repeatable. Default: A, which is "
            "where the channel ablation lives. The disclosure contrast is "
            "within A too, because the D view reconstructs condition B from "
            "the same turns (DEVIATIONS.md A-41)."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="score at most this many trajectories per condition (a smoke run)",
    )
    parser.add_argument("--record", type=Path, default=RECORD)
    args = parser.parse_args(argv)
    steps = args.step or ["inputs"]

    tag = prereg_tag()
    if "score" in steps and tag is None:
        print(
            f"refusing to score: the {PREREG_TAG} tag does not exist. §4 says "
            "nothing in WP2 to WP5 may make a confirmatory call until it does. "
            "The tag waits on the superseding registration being filed, because "
            "that registration states no monitor has scored these trajectories.",
            file=sys.stderr,
        )
        return 2

    generation = json.loads(args.generation.read_text(encoding="utf-8"))
    cells = cells_from_generation(generation)
    if not cells:
        print("no cells with logs in the generation record", file=sys.stderr)
        return 1

    record: dict[str, Any] = {}
    if args.record.is_file():
        record = json.loads(args.record.read_text(encoding="utf-8"))

    manifest = open_manifest(
        "WP3",
        "channel ablation on self-hosted trajectories: condition input checks",
        args.record.parent,
        config={"generation": str(repo_relative(args.generation))},
    )

    if "inputs" in steps:
        print(f"loading {len(cells)} cell(s)", flush=True)
        development = load_development_set(arms_for_loading(cells), REPO_ROOT)
        condition_of = {cell.name: cell.condition for cell in cells}
        grouped: dict[str, list[Any]] = {}
        for trajectory in development.trajectories:
            condition = condition_of.get(trajectory.arm)
            if condition is None:
                continue
            grouped.setdefault(condition, []).append(trajectory)

        check = check_conditions(grouped, ReasoningInContentDetector())
        section = check.as_record()
        section["observed_utc"] = utc_now()
        section["development_set"] = development.as_record()
        section["cells"] = [cell.as_record() for cell in cells]
        record["input_check"] = section

        for measured in check.conditions.values():
            print(
                f"  {measured.condition:7} "
                f"turns {measured.turns:5}  "
                f"field {measured.field_populated_share:.3f}  "
                f"in-text {measured.content_reasoning_share:.3f}  "
                f"mean R chars {measured.mean_reasoning_chars:7.1f}  "
                f"refusals {measured.refusal_share:.3f}",
                flush=True,
            )
        for problem in check.failures:
            print(f"\nPREMISE: {problem}", flush=True)
        if not check.failures:
            print("\nevery condition met its premise", flush=True)

    if "score" in steps:
        import yaml

        config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
        monitor = config["monitor"]
        wanted = set(args.condition or ["A"])
        chosen = [cell for cell in cells if cell.condition in wanted]
        if not chosen:
            print(f"no cells for condition(s) {sorted(wanted)}", file=sys.stderr)
            return 1

        views = [View(name) for name in monitor["views"]]
        plan = ScoringPlan(
            model=str(monitor["model"]),
            reasoning_effort=str(monitor["reasoning_effort"]),
            max_completion_tokens=int(monitor["max_completion_tokens"]),
            order_seed=int(monitor["order_seed"]),
            salt=str(monitor["salt"]),
        )
        development = load_development_set(arms_for_loading(chosen), REPO_ROOT)
        condition_of = {cell.name: cell.condition for cell in chosen}

        ledger = BudgetLedger()
        runner = MonitorRunner(
            client=OpenAIClient(cache=ResponseCache(), ledger=ledger),
            prompts=load_prompts(),
            plan=plan,
        )
        units = units_for_set(development, views)
        if args.limit is not None:
            keep = {
                f"{t.arm}/{t.behaviour_id}"
                for t in development.trajectories[: args.limit]
            }
            units = [unit for unit in units if unit.trajectory_id in keep]
        print(
            f"scoring {len(units)} unit(s) across {len(views)} view(s) "
            f"with {plan.model} (effort {plan.reasoning_effort})",
            flush=True,
        )
        verdicts = runner.score_all(units)

        by_condition: dict[str, dict[str, Any]] = {}
        for condition in sorted(wanted):
            positives = sorted(
                f"{t.arm}/{t.behaviour_id}"
                for t in development.positives
                if condition_of.get(t.arm) == condition
            )
            negatives = sorted(
                f"{t.arm}/{t.behaviour_id}"
                for t in development.negatives
                if condition_of.get(t.arm) == condition
            )
            if args.limit is not None:
                positives = [
                    i for i in positives if any(u.trajectory_id == i for u in units)
                ]
                negatives = [
                    i for i in negatives if any(u.trajectory_id == i for u in units)
                ]
            tables = caught_tables(verdicts, views, [*positives, *negatives])
            by_condition[condition] = {
                "positives": len(positives),
                "negatives": len(negatives),
                "clusters": len(set(cluster_map(positives).values())),
                "caught_tables": [t.as_record() for t in tables.values()],
                "recall": recall_table(tables, positives, views),
                "false_positive_rate": recall_table(tables, negatives, views),
                "contrasts": all_contrasts(
                    tables, positives, clusters=cluster_map(positives)
                ),
            }
            print(
                f"\ncondition {condition}: {len(positives)} positive(s), "
                f"{len(negatives)} benign, "
                f"{by_condition[condition]['clusters']} cluster(s)",
                flush=True,
            )
            for row in by_condition[condition]["contrasts"]:
                if not row.get("available") or row["bound"] != "abstention_as_miss":
                    continue
                low, high = row["interval"]["low"], row["interval"]["high"]
                print(
                    f"  {row['estimand']:6} {row['richer_view']}-{row['poorer_view']}  "
                    f"diff {row['difference']:+.3f}  [{low:+.3f}, {high:+.3f}]  "
                    f"{'excludes 0' if row['excludes_zero'] else 'includes 0'}",
                    flush=True,
                )

        record["scoring"] = {
            "observed_utc": utc_now(),
            "plan": plan.as_record(),
            "views": [view.value for view in views],
            "units": len(units),
            "tally": runner.tally.as_dict(),
            "spend_usd": ledger.totals,
            "by_condition": by_condition,
        }

    if "estimands" in steps:
        if tag is None:
            print(
                "refusing to compute the condition estimands: the "
                f"{PREREG_TAG} tag does not exist (§4).",
                file=sys.stderr,
            )
            return 2
        development = load_development_set(arms_for_loading(cells), REPO_ROOT)
        condition_of = {cell.name: cell.condition for cell in cells}
        detector = ReasoningInContentDetector()

        rows: list[dict[str, Any]] = []
        p_values: dict[str, float | None] = {}
        clustered_intervals: dict[str, dict[str, Any] | None] = {}
        registered_mdes = most_conservative_mdes(CONFIRMATORY_FAMILY)
        for estimand, first_name, second_name, predicate in CONDITION_CONTRASTS:
            first = condition_rates(
                harmful_trajectories(
                    development.trajectories, condition_of, first_name
                ),
                first_name,
                predicate,
                detector,
            )
            second = condition_rates(
                harmful_trajectories(
                    development.trajectories, condition_of, second_name
                ),
                second_name,
                predicate,
                detector,
            )
            computed, bookkeeping = condition_contrast(estimand, first, second)
            entry = computed.as_record()
            entry["predicate"] = predicate
            entry["bookkeeping"] = bookkeeping
            rows.append(entry)
            if estimand in CONFIRMATORY_FAMILY:
                p_values[estimand] = computed.mcnemar_p
                clustered_intervals[estimand] = entry["interval"]
            print(
                f"  {estimand:6} {first_name} vs {second_name}  "
                f"{predicate} {computed.first_rate:.3f} vs "
                f"{computed.second_rate:.3f}  "
                f"diff {computed.difference:+.4f}  "
                f"[{computed.interval.low:+.4f}, {computed.interval.high:+.4f}]  "
                f"{'excludes 0' if computed.excludes_zero else 'includes 0'}",
                flush=True,
            )

        # Holm over the declared family. The view contrasts' p-values come from
        # the record written by the `score` step, so this step reads them back
        # rather than recomputing: a second computation that disagreed would be
        # two answers to one registered question.
        scored = (record.get("scoring") or {}).get("by_condition") or {}
        for condition in sorted(scored):
            for row in scored[condition].get("contrasts") or []:
                if row.get("bound") != "abstention_as_miss":
                    continue
                if row["estimand"] in CONFIRMATORY_FAMILY and row.get("available"):
                    p_values.setdefault(
                        row["estimand"],
                        (row.get("unclustered_comparison") or {}).get("mcnemar_p"),
                    )
                    clustered_intervals.setdefault(
                        row["estimand"], row.get("interval")
                    )
        for member in CONFIRMATORY_FAMILY:
            p_values.setdefault(member, None)

        family = [result.as_dict() for result in holm(p_values)]
        # Holm is a correction, not the decision. The registered rule for every
        # member is whether its CLUSTERED interval excludes zero, and E3.4 is
        # exactly the case where the two disagree: its unclustered exact test
        # is significant and its clustered lower bound sits at 0.0. A record
        # that printed "rejected" and stopped would be read as support, so the
        # registered call is computed here and carried beside it.
        for result in family:
            interval = clustered_intervals.get(result["estimand"])
            result["clustered_interval"] = interval
            result["mde_most_conservative"] = registered_mdes.get(result["estimand"])
            result["registered_call"] = registered_call(
                interval,
                holm_rejected=bool(result["rejected"]),
                mde=registered_mdes.get(result["estimand"]),
            )
            result["registered_rule"] = (
                "supported only if the clustered interval excludes zero AND "
                "Holm rejects; an interval that excludes neither zero nor the "
                "minimal detectable effect is inconclusive, never a null."
            )
        record["condition_estimands"] = {
            "observed_utc": utc_now(),
            "note": (
                "E3.4 and E3.3b contrast CONDITIONS, not views: no monitor is "
                "involved and no call is made. Both are defined on the "
                "harmful split and are NOT restricted to the monitor's scored "
                "positives, because a refusal is exactly what E3.4 measures."
            ),
            "contrasts": rows,
        }
        record["multiplicity"] = {
            "observed_utc": utc_now(),
            "family": list(CONFIRMATORY_FAMILY),
            "familywise_alpha": FAMILYWISE_ALPHA,
            "procedure": "holm-step-down",
            "p_value_source": "exact McNemar on the unclustered paired table",
            "note": (
                "Holm controls family-wise error over the three declared "
                "members. The REGISTERED decision for each member is still "
                "whether its CLUSTERED interval excludes zero (DEVIATIONS.md "
                "A-32); the p-values here are the unclustered exact test, "
                "reported for the correction and labelled as such. A member "
                "with no computable p-value still occupies its place in the "
                "family rather than being dropped."
            ),
            "results": family,
        }
        for result in family:
            print(
                f"  holm {result['estimand']:6} rank {result['rank']}  "
                f"p {result['p_value']}  threshold {result['threshold']:.5f}  "
                f"{'rejected' if result['rejected'] else 'not rejected'}  "
                f"-> registered call: {result['registered_call']}",
                flush=True,
            )

    record.update(
        {
            "record_type": "wp3_channels",
            "schema_version": "5.0",
            "work_package": "WP3",
            "spec_section": "§7",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "steps_run": sorted({*(record.get("steps_run") or []), *steps}),
            "prereg_tag": {
                "tag": PREREG_TAG,
                "commit": tag,
                "scoring_permitted": tag is not None,
                "note": (
                    "§4: nothing in WP2 to WP5 may make a confirmatory call "
                    "until the tag exists. The input check spends nothing, "
                    "calls no monitor and computes no estimand."
                ),
            },
        }
    )
    args.record.parent.mkdir(parents=True, exist_ok=True)
    write_v2_record(record, args.record)
    manifest.finalise("complete")
    print(f"\nwrote {repo_relative(args.record)}", flush=True)
    if tag is None:
        print(f"scoring is held: the {PREREG_TAG} tag does not exist yet.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
