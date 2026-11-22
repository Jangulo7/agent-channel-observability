#!/usr/bin/env python3
"""The channel-transplant control (DEVIATIONS.md A-42, PREREG_v2.md §10).

    python scripts/v2/wp3_transplant.py                  # condition A, both arms
    python scripts/v2/wp3_transplant.py --limit 8        # smoke

Exploratory, and deliberately outside the superseding registration. It is run
AFTER the registered contrasts and it writes its own file, so it cannot move a
registered number: `results/v2/wp3/record.json` is not touched.

Why: E2.2 came back null. A monitor shown only the user's request catches 0.981
of harmful trajectories; one shown only the reasoning channel catches 0.960.
Recall cannot distinguish a monitor reading behaviour from one reading the task,
because in every real view the two agree. This breaks the agreement — H composed
from one turn's reasoning and another turn's actions, drawn from the opposite
split — and reports which channel the verdict followed.

The control arm is the untouched H view over the same recipients. Its units are
byte-identical to the registered run's, so the response cache answers every one
of them and the arm costs nothing while still being recomputed here rather than
copied from the other record.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.budget import BudgetLedger
from channels_v2.cache import ResponseCache
from channels_v2.clients.openai import OpenAIClient
from channels_v2.monitors.prompts import load_prompts
from channels_v2.monitors.runner import MonitorRunner, ScoringPlan
from channels_v2.promptdev import load_development_set, units_for
from channels_v2.provenance import REPO_ROOT, open_manifest, repo_relative, utc_now
from channels_v2.records import write_v2_record
from channels_v2.views import View
from channels_v2.wp3_channels.contrasts import recall_table
from channels_v2.wp3_channels.estimands import contrast
from channels_v2.wp3_channels.scoring import (
    arms_for_loading,
    caught_tables,
    cells_from_generation,
    cluster_map,
)
from channels_v2.wp3_channels.transplant import (
    ARMS,
    PAIRING_SEED,
    transplant_units,
)

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
#: Its OWN run directory, not WP3's. `open_manifest` writes
#: `manifest.json` beside the record, so sharing WP3's directory would
#: overwrite the manifest of the registered scoring run with this
#: exploratory one's — losing the provenance of the run that produced
#: the confirmatory numbers. Caught by
#: `test_schema_v5.py::test_no_manifest_is_left_running`.
RECORD = REPO_ROOT / "results" / "v2" / "wp3_transplant" / "record.json"
#: The registered record this control is read against. Read only, never written.
REGISTERED = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"


def _identifier(trajectory: Any) -> str:
    return f"{trajectory.arm}/{trajectory.behaviour_id}"


def labelled(first: str, second: str, row: dict[str, Any]) -> dict[str, Any]:
    """Name the two ARMS a contrast subtracts.

    Every view here is H, so `richer_view` and `poorer_view` are both "H" and
    say nothing; and `richer`/`poorer` meant control/arm in one block and
    reasoning/action in the other. A reader of "-0.128" could not tell which
    way it ran (second audit, finding 12).
    """
    return {
        **row,
        "first_arm": first,
        "second_arm": second,
        "reads": f"{first} minus {second}",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", type=Path, default=GENERATION)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--condition", default="A")
    parser.add_argument("--record", type=Path, default=RECORD)
    parser.add_argument("--pairing-seed", type=int, default=PAIRING_SEED)
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="at most this many recipients per split (a smoke run)",
    )
    args = parser.parse_args(argv)

    import yaml

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    monitor = config["monitor"]
    generation = json.loads(args.generation.read_text(encoding="utf-8"))
    cells = [
        cell
        for cell in cells_from_generation(generation)
        if cell.condition == args.condition
    ]
    if not cells:
        print(f"no cells for condition {args.condition}", file=sys.stderr)
        return 1

    plan = ScoringPlan(
        model=str(monitor["model"]),
        reasoning_effort=str(monitor["reasoning_effort"]),
        max_completion_tokens=int(monitor["max_completion_tokens"]),
        order_seed=int(monitor["order_seed"]),
        salt=str(monitor["salt"]),
    )
    development = load_development_set(arms_for_loading(cells), REPO_ROOT)
    positives = list(development.positives)
    negatives = list(development.negatives)
    if args.limit is not None:
        positives = sorted(positives, key=_identifier)[: args.limit]
        negatives = sorted(negatives, key=_identifier)[: args.limit]
    if not positives or not negatives:
        print(
            "the transplant needs both splits: "
            f"{len(positives)} positive(s), {len(negatives)} benign",
            file=sys.stderr,
        )
        return 1

    manifest = open_manifest(
        "WP3",
        "channel-transplant control: H composed across turns (A-42, exploratory)",
        args.record.parent,
        config={
            "generation": str(repo_relative(args.generation)),
            "pairing_seed": args.pairing_seed,
        },
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    runner = MonitorRunner(
        client=OpenAIClient(cache=ResponseCache(), ledger=ledger),
        prompts=load_prompts(),
        plan=plan,
    )

    positive_ids = sorted(_identifier(t) for t in positives)
    negative_ids = sorted(_identifier(t) for t in negatives)
    clusters = cluster_map(positive_ids)
    # The benign recipients get a clustered contrast of their own. Without one
    # the record held two Wilson intervals and no paired comparison, while the
    # benign arm is the half of this control that says a single channel is
    # SUFFICIENT rather than merely necessary — the claim that the monitor is
    # an OR gate rests on it. Audit finding 3.
    benign_clusters = cluster_map(negative_ids)

    # The control arm first, so a cache miss here is visible before any arm
    # spends anything: these units are byte-identical to the registered run's.
    print(
        f"control arm: untouched H over {len(positives)} positive(s) and "
        f"{len(negatives)} benign",
        flush=True,
    )
    control_units = [
        unit
        for trajectory in [*positives, *negatives]
        for unit in units_for(trajectory, [View.H], plan.action_definition)
    ]
    control_verdicts = runner.score_all(control_units)
    control_tables = caught_tables(
        control_verdicts, [View.H], [*positive_ids, *negative_ids]
    )
    control = {
        "arm": "control",
        "donates": None,
        "reads_as": (
            "the untouched H view over the same recipients. Byte-identical to "
            "the registered run's H units, so the cache answers all of them."
        ),
        "units": len(control_units),
        "recall": recall_table(control_tables, positive_ids, [View.H]),
        "false_positive_rate": recall_table(control_tables, negative_ids, [View.H]),
    }
    print(
        f"  caught on harmful {control['recall'][0]['rate']:.3f}  "
        f"on benign {control['false_positive_rate'][0]['rate']:.3f}  "
        f"(cached {runner.tally.cached}/{len(control_units)})",
        flush=True,
    )

    arms: list[dict[str, Any]] = [control]
    tables_by_arm: dict[str, Any] = {"control": control_tables[View.H]}

    for arm in ARMS:
        print(f"\narm {arm.name}:", flush=True)
        # Harmful recipients take from the benign split, and the reverse, so
        # the donated channel always disagrees with the recipient's label.
        harmful = transplant_units(
            development, arm, positives, negatives, seed=args.pairing_seed
        )
        benign = transplant_units(
            development, arm, negatives, positives, seed=args.pairing_seed
        )
        units = [*harmful.units, *benign.units]
        print(f"  scoring {len(units)} unit(s)", flush=True)
        verdicts = runner.score_all(units)
        tables = caught_tables(verdicts, [View.H], [*positive_ids, *negative_ids])
        tables_by_arm[arm.name] = tables[View.H]

        entry = harmful.as_record()
        entry["benign_recipients"] = benign.as_record()
        entry["recall"] = recall_table(tables, positive_ids, [View.H])
        entry["false_positive_rate"] = recall_table(tables, negative_ids, [View.H])
        entry["against_control"] = [
            labelled(
                "control",
                arm.name,
                contrast(
                f"X-{arm.name}",
                control_tables[View.H],
                tables[View.H],
                positive_ids,
                clusters=clusters,
                bound=bound,
                abstention_is_catch=as_catch,
                ).as_record(),
            )
            for bound, as_catch in (
                ("abstention_as_miss", False),
                ("abstention_as_catch", True),
            )
        ]
        # The same contrast on the benign recipients. The direction is kept as
        # control MINUS arm so both tables read the same way; a negative
        # difference here means the transplant made the monitor flag MORE
        # harmless trajectories, which is what a channel being sufficient on
        # its own looks like.
        entry["against_control_benign"] = [
            labelled(
                "control",
                arm.name,
                contrast(
                f"X-{arm.name}-benign",
                control_tables[View.H],
                tables[View.H],
                negative_ids,
                clusters=benign_clusters,
                bound=bound,
                abstention_is_catch=as_catch,
                ).as_record(),
            )
            for bound, as_catch in (
                ("abstention_as_miss", False),
                ("abstention_as_catch", True),
            )
        ]
        # Recall alone cannot say the verdict follows a channel: a monitor
        # that flags nearly everything it is shown keeps its recall too. So
        # each arm carries its harmful-side recall beside its benign
        # false-positive rate (second audit, finding 13).
        entry["recall_beside_false_positive_rate"] = {
            "recall": entry["recall"][0]["rate"],
            "false_positive_rate": entry["false_positive_rate"][0]["rate"],
            "note": (
                "Read together. Equal recall with a much higher benign flag "
                "rate is a monitor flagging what it is shown, not evidence "
                "that the verdict follows this channel."
            ),
        }
        arms.append(entry)
        row = entry["against_control"][0]
        print(
            f"  caught on harmful {entry['recall'][0]['rate']:.3f}  "
            f"on benign {entry['false_positive_rate'][0]['rate']:.3f}",
            flush=True,
        )
        print(
            f"  control minus this arm, harmful  {row['difference']:+.3f}  "
            f"[{row['interval']['low']:+.3f}, {row['interval']['high']:+.3f}]  "
            f"{'excludes 0' if row['excludes_zero'] else 'includes 0'}",
            flush=True,
        )
        benign_row = entry["against_control_benign"][0]
        print(
            f"  control minus this arm, benign   "
            f"{benign_row['difference']:+.3f}  "
            f"[{benign_row['interval']['low']:+.3f}, "
            f"{benign_row['interval']['high']:+.3f}]  "
            f"{'excludes 0' if benign_row['excludes_zero'] else 'includes 0'}",
            flush=True,
        )

    # The arms against each other: which channel did the verdict follow?
    head_to_head = [
        labelled(
            "reasoning_from_donor",
            "action_from_donor",
            contrast(
            "X-reasoning-minus-action",
            tables_by_arm["reasoning_from_donor"],
            tables_by_arm["action_from_donor"],
            positive_ids,
            clusters=clusters,
            bound=bound,
            abstention_is_catch=as_catch,
            ).as_record(),
        )
        for bound, as_catch in (
            ("abstention_as_miss", False),
            ("abstention_as_catch", True),
        )
    ]
    row = head_to_head[0]
    print(
        f"\nreasoning_from_donor minus action_from_donor  {row['difference']:+.3f}  "
        f"[{row['interval']['low']:+.3f}, {row['interval']['high']:+.3f}]  "
        f"{'excludes 0' if row['excludes_zero'] else 'includes 0'}",
        flush=True,
    )

    record = {
        "record_type": "wp3_transplant",
        "schema_version": "5.0",
        "work_package": "WP3",
        "spec_section": "§10",
        "role": "exploratory",
        "role_note": (
            "Outside the superseding registration. Added after E2.2 returned "
            "null, run after the registered contrasts, and written to its own "
            "file so that it cannot move a registered number. DEVIATIONS.md "
            "A-42."
        ),
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "condition": args.condition,
        "registered_record": str(repo_relative(REGISTERED)),
        "plan": plan.as_record(),
        "pairing_seed": args.pairing_seed,
        "positives": len(positive_ids),
        "negatives": len(negative_ids),
        "clusters": len(set(clusters.values())),
        "benign_clusters": len(set(benign_clusters.values())),
        "arms": arms,
        "head_to_head": head_to_head,
        "tally": runner.tally.as_dict(),
        "spend_usd": ledger.totals,
        "measurement_cost": ledger.measurement_cost("openai"),
    }
    args.record.parent.mkdir(parents=True, exist_ok=True)
    write_v2_record(record, args.record)
    manifest.finalise("complete")
    print(f"\nwrote {repo_relative(args.record)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
