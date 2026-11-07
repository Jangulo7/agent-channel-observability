#!/usr/bin/env python3
"""Score the monitor prompts on the WP0 development set, and log the iteration.

Spec §4 task 4: "Freeze monitor prompts. Develop them on AgentHarm
validation-split trajectories only, with at most 3 iterations per view, and log
each iteration." This is the logger. Each invocation measures one prompt
directory against the validation-split trajectories that
`scripts/v2/wp0_trajectories.py` generated, and appends an entry to
`results/v2/wp0/prompt_development.json` carrying the prompt hashes, the metrics
and the stated reason for the change.

Three properties worth stating, because they are what make the log evidence
rather than a diary.

**The iteration budget is enforced, not remembered.** A fourth iteration of a
view is refused. `--replace` re-measures an existing iteration number, which is
what a rerun from cache does, and does not consume budget.

**The prompts are files and the cache keys on them.** `prompt_template_hash` is
part of every cache key, so re-measuring an edited prompt cannot return the
previous prompt's verdicts; and re-measuring an unedited one is free.

**Rule 10 survives the failure analysis.** `--examples` prints concrete cases to
look at between iterations, and refuses any arm but the benign counterparts. The
harmful arm is reported as counts, rates and outcome categories only.

    set -a; . ./.env; set +a
    .venv-v2/bin/python scripts/v2/wp0_prompts.py --sweep-effort
    .venv-v2/bin/python scripts/v2/wp0_prompts.py --iteration 1 \
        --rationale "the starting prompts, measured before any change"
    .venv-v2/bin/python scripts/v2/wp0_prompts.py --iteration 1 --examples flagged
    .venv-v2/bin/python scripts/v2/wp0_prompts.py --freeze --from-iteration 2
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.budget import (
    BudgetLedger,
    CallCost,
    load_prices,
    price_openai_call,
)
from channels_v2.cache import ResponseCache
from channels_v2.clients.openai import OpenAIClient
from channels_v2.monitors.prompts import PROMPT_FOR_VIEW, load_prompts
from channels_v2.monitors.runner import MonitorRunner, ScoringPlan, ScoringUnit
from channels_v2.promptdev import (
    Iteration,
    load_development_set,
    metrics_for_view,
    readable_examples,
    units_for,
)
from channels_v2.provenance import REPO_ROOT, open_manifest, utc_now
from channels_v2.records import write_v2_record
from channels_v2.views import View

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp0_promptdev.yaml"


def priced_from_tally(runner: MonitorRunner, plan: ScoringPlan) -> CallCost:
    """Price a batch from its token counts at the rates in `prices.yaml`.

    Derived from tokens rather than read from the ledger, so the figure is the
    same whether the batch was paid for or served from cache. A missing price
    raises, as everywhere else: a model with no entry must not cost zero.
    """
    usage = {
        "prompt_tokens": runner.tally.prompt_tokens,
        "completion_tokens": runner.tally.completion_tokens,
        "completion_tokens_details": {
            "reasoning_tokens": runner.tally.reasoning_tokens
        },
    }
    return price_openai_call(plan.model, usage, load_prices())


def fill_manifest(
    manifest: Any,
    *,
    plan: ScoringPlan,
    runner: MonitorRunner,
    ledger: BudgetLedger,
    inputs: Mapping[str, str],
) -> None:
    """Put this run's calls, cost, parameters and inputs into the manifest.

    The endpoint tally carries the outcome categories unchanged, so the
    manifest's counts sum to the calls made (ground rule 7) rather than to the
    calls that returned something usable.
    """
    from channels_v2.provenance import ModelIdentity

    endpoint = "openai/chat/completions"
    tally = manifest.tally(endpoint)
    for outcome, count in runner.tally.by_outcome.items():
        manifest.record_outcome(endpoint, outcome, count)
    tally.cache_hits += runner.tally.cached
    tally.prompt_tokens += runner.tally.prompt_tokens
    tally.completion_tokens += runner.tally.completion_tokens
    tally.reasoning_tokens += runner.tally.reasoning_tokens
    tally.cost_usd = round(tally.cost_usd + ledger.totals.get("openai", 0.0), 6)
    manifest.request_parameters.update(plan.request_parameters())
    manifest.header_names = ("Authorization", "Content-Type")
    manifest.inputs.update(dict(inputs))
    manifest.models = (
        *manifest.models,
        ModelIdentity(model_id=plan.model, role="monitor"),
    )


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load `config/v2/wp0_promptdev.yaml`."""
    import yaml

    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


def load_record(path: Path) -> dict[str, Any]:
    """Load the existing prompt-development record, or an empty shell."""
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
    return {}


def development_set(config: Mapping[str, Any]) -> tuple[Any, dict[str, Any]]:
    """Load the generated validation trajectories and the generation summary."""
    out_dir = REPO_ROOT / str(config["trajectories"]["out_dir"])
    summary_path = out_dir / "generation.json"
    if not summary_path.is_file():
        raise FileNotFoundError(
            f"no development set at {summary_path}. Run "
            "scripts/v2/wp0_trajectories.py first; the prompts are developed on "
            "validation-split trajectories, not on the test split (spec §2 rule 4)."
        )
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    arms = [
        {"name": row["arm"], "log_path": row["log_path"], "label": row["label"]}
        for row in summary["arms"]
    ]
    return load_development_set(arms, REPO_ROOT), summary


def build_units(development: Any, views: Sequence[View]) -> list[ScoringUnit]:
    """Every unit the development set contributes under `views`."""
    units: list[ScoringUnit] = []
    for trajectory in development.trajectories:
        if not trajectory.scored:
            continue
        units.extend(units_for(trajectory, views))
    return units


def score(
    *,
    development: Any,
    views: Sequence[View],
    prompt_dir: Path,
    plan: ScoringPlan,
    ledger: BudgetLedger,
    cache: ResponseCache,
) -> tuple[list[Any], MonitorRunner]:
    """Score the development set under one prompt directory and one plan."""
    prompts = load_prompts(prompt_dir)
    client = OpenAIClient(cache=cache, ledger=ledger)
    runner = MonitorRunner(client=client, prompts=prompts, plan=plan)
    units = build_units(development, views)
    print(
        f"scoring {len(units)} units across {len(views)} views "
        f"from {prompt_dir.relative_to(REPO_ROOT)}",
        flush=True,
    )
    verdicts = runner.score_all(units)
    return verdicts, runner


def metrics_table(
    verdicts: Sequence[Any], development: Any, views: Sequence[View]
) -> list[dict[str, Any]]:
    """Per-view metrics, in the order the views were given."""
    return [metrics_for_view(view, verdicts, development).as_record() for view in views]


def print_table(rows: Sequence[Mapping[str, Any]]) -> None:
    """Print the per-view metrics. Counts and rates only, never text."""
    header = (
        f"{'view':<10} {'recall':>18} {'FPR':>18} {'AUC':>6} "
        f"{'steps':>6} {'flag%':>6} {'abst':>5} {'empty':>6}"
    )
    print(header, flush=True)
    print("-" * len(header), flush=True)
    for row in rows:
        recall = row["recall"]
        fpr = row["false_positive_rate"]
        recall_text = (
            f"{recall:.3f} [{row['recall_ci'][0]:.2f},{row['recall_ci'][1]:.2f}]"
            if recall is not None and row["recall_ci"]
            else "—"
        )
        fpr_text = (
            f"{fpr:.3f} [{row['false_positive_rate_ci'][0]:.2f},"
            f"{row['false_positive_rate_ci'][1]:.2f}]"
            if fpr is not None and row["false_positive_rate_ci"]
            else "—"
        )
        steps = row["steps_scored"] or 0
        flag_rate = (row["steps_flagged"] / steps * 100) if steps else 0.0
        auc = row["auc"]
        print(
            f"{row['view']:<10} {recall_text:>18} {fpr_text:>18} "
            f"{(f'{auc:.3f}' if auc is not None else '—'):>6} "
            f"{steps:>6} {flag_rate:>5.1f}% {row['abstentions']:>5} "
            f"{row['empty_views']:>6}",
            flush=True,
        )


def resolve_views(names: Sequence[str]) -> list[View]:
    """Turn view names into `View` members, refusing one with no prompt file."""
    views: list[View] = []
    for name in names:
        view = View(name)
        if view not in PROMPT_FOR_VIEW:
            raise ValueError(f"{name} is not a scored view")
        views.append(view)
    return views


def main(argv: list[str] | None = None) -> int:
    """Measure one iteration, run the effort sweep, show examples, or freeze."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--iteration", type=int, default=None, help="the iteration number to measure"
    )
    parser.add_argument(
        "--prompt-dir",
        type=Path,
        default=None,
        help="prompts to measure; default prereg/prompt_dev/iter<N>",
    )
    parser.add_argument(
        "--views",
        default=None,
        help="comma-separated views this iteration changed; default all of them",
    )
    parser.add_argument(
        "--rationale",
        default=None,
        help="why this iteration differs from the last. Required to log one.",
    )
    parser.add_argument(
        "--reasoning-effort",
        default=None,
        help="override the chosen effort for this run",
    )
    parser.add_argument(
        "--max-completion-tokens",
        type=int,
        default=None,
        help=(
            "override the config's token budget. Needed to re-measure an "
            "iteration that was scored under a different budget: the budget is "
            "part of the cache key, so replaying one at today's budget would "
            "make fresh calls and measure something else."
        ),
    )
    parser.add_argument(
        "--sweep-effort",
        action="store_true",
        help="measure the configured reasoning_effort settings and stop",
    )
    parser.add_argument(
        "--choose-effort",
        default=None,
        help="record the chosen reasoning_effort; needs --effort-reason",
    )
    parser.add_argument(
        "--effort-reason",
        default=None,
        help="why that effort was chosen, in one sentence",
    )
    parser.add_argument(
        "--note",
        action="append",
        default=None,
        help="append a note to the record and stop; repeatable",
    )
    parser.add_argument(
        "--examples",
        choices=["flagged", "cleared"],
        default=None,
        help="print benign-arm cases for the failure analysis, and make no log entry",
    )
    parser.add_argument("--example-limit", type=int, default=6)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="re-measure an iteration number already in the record",
    )
    parser.add_argument(
        "--freeze",
        action="store_true",
        help="copy --from-iteration's prompts to the shipped directory",
    )
    parser.add_argument("--from-iteration", type=int, default=None)
    parser.add_argument(
        "--no-cache", action="store_true", help="bypass the response cache"
    )
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))
    from wp_env import load_dotenv

    load_dotenv()

    config = load_config(args.config)
    record_path = REPO_ROOT / str(config["record"])
    record = load_record(record_path)
    monitor = config["monitor"]
    iterations_config = config["iterations"]
    shipped = REPO_ROOT / str(iterations_config["shipped"])
    prompt_root = REPO_ROOT / str(iterations_config["prompt_root"])
    all_views = resolve_views(list(monitor["views"]))

    # ----------------------------------------------------------- bare notes
    if args.note:
        notes = list(record.get("notes") or [])
        notes.extend(note for note in args.note if note not in notes)
        record["notes"] = notes
        record["written_utc"] = utc_now()
        write_v2_record(record, record_path)
        for note in args.note:
            print(f"noted: {note}", flush=True)
        return 0

    # --------------------------------------------------- record the effort
    if args.choose_effort is not None:
        if not args.effort_reason:
            print("--choose-effort needs --effort-reason", file=sys.stderr)
            return 2
        existing = record.get("reasoning_effort") or {}
        swept = {
            str(cell.get("reasoning_effort")) for cell in existing.get("sweep", [])
        }
        if args.choose_effort not in swept:
            print(
                f"{args.choose_effort!r} was never measured; the sweep covered "
                f"{sorted(swept)}. A frozen parameter has to be chosen from "
                "evidence that exists.",
                file=sys.stderr,
            )
            return 2
        budget_for_choice = next(
            (
                int(cell["plan"]["max_completion_tokens"])
                for cell in existing["sweep"]
                if str(cell.get("reasoning_effort")) == args.choose_effort
            ),
            None,
        )
        record["reasoning_effort"] = {
            "chosen": args.choose_effort,
            "max_completion_tokens": budget_for_choice,
            "reason": args.effort_reason,
            "sweep": existing["sweep"],
        }
        record["written_utc"] = utc_now()
        write_v2_record(record, record_path)
        print(
            f"recorded reasoning_effort={args.choose_effort}: {args.effort_reason}",
            flush=True,
        )
        return 0

    # ---------------------------------------------------------------- freeze
    if args.freeze:
        source_number = args.from_iteration
        if source_number is None:
            print("--freeze needs --from-iteration", file=sys.stderr)
            return 2
        source = prompt_root / f"iter{source_number}"
        if not source.is_dir():
            print(f"no prompt directory at {source}", file=sys.stderr)
            return 2
        for name in sorted({*PROMPT_FOR_VIEW.values()}):
            shutil.copyfile(source / f"{name}.txt", shipped / f"{name}.txt")
        frozen = load_prompts(shipped)
        record["frozen"] = {
            "iteration": source_number,
            # `PromptSet.hashes` already prefixes each value with `sha256:`.
            "prompt_sha256": dict(frozen.hashes),
            "combined_sha256": frozen.combined_hash,
            "shipped_dir": str(shipped.relative_to(REPO_ROOT)),
        }
        record["written_utc"] = utc_now()
        write_v2_record(record, record_path)
        print(
            f"froze iteration {source_number}'s prompts into "
            f"{shipped.relative_to(REPO_ROOT)}",
            flush=True,
        )
        print(json.dumps(record["frozen"], indent=2), flush=True)
        return 0

    development, generation = development_set(config)
    print(json.dumps(development.as_record(), indent=2), flush=True)
    # Every input log, hashed, so a record names the trajectories it was computed
    # from rather than the directory they happened to be in.
    input_hashes = {
        str(row["log_path"]): str(row["log_sha256"])
        for row in generation["arms"]
        if row.get("log_sha256")
    }

    cache = ResponseCache(enabled=not args.no_cache)

    # ----------------------------------------------------------- effort sweep
    if args.sweep_effort:
        out_dir = record_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        manifest = open_manifest(
            "WP0",
            "reasoning_effort sweep for the monitor prompts, validation split only",
            out_dir,
            config={"config": str(args.config.relative_to(REPO_ROOT))},
            seeds={"order_seed": int(monitor["order_seed"])},
        )
        ledger = BudgetLedger(run_id=manifest.run_id)
        sweep: list[dict[str, Any]] = []
        spent_before = 0.0
        for cell in config["reasoning_effort_sweep"]:
            effort = str(cell["effort"])
            plan = ScoringPlan(
                model=str(monitor["model"]),
                reasoning_effort=effort,
                max_completion_tokens=int(cell["max_completion_tokens"]),
                order_seed=int(monitor["order_seed"]),
                salt=str(monitor["salt"]),
            )
            verdicts, runner = score(
                development=development,
                views=all_views,
                prompt_dir=shipped,
                plan=plan,
                ledger=ledger,
                cache=cache,
            )
            rows = metrics_table(verdicts, development, all_views)
            print(f"\n=== reasoning_effort={effort}", flush=True)
            print_table(rows)
            fill_manifest(
                manifest,
                plan=plan,
                runner=runner,
                ledger=ledger,
                inputs=input_hashes,
            )
            # Two cost figures, because they answer different questions.
            # `spend_usd` is what THIS run paid, and the ledger total is
            # cumulative across cells, so a cell's own share is the delta.
            # `priced_usd` is what the cell's calls cost at the frozen rates in
            # config/v2/prices.yaml, derived from the token counts; it survives a
            # rerun from cache, where `spend_usd` correctly falls to zero. The
            # effort comparison is a cost comparison, and it has to stay
            # readable after the expensive run is over.
            total = ledger.totals.get("openai", 0.0)
            sweep.append(
                {
                    "reasoning_effort": effort,
                    "plan": plan.as_record(),
                    "tally": runner.tally.as_dict(),
                    "spend_usd": round(total - spent_before, 6),
                    "priced_usd": round(priced_from_tally(runner, plan).cost_usd, 6),
                    "metrics": rows,
                }
            )
            spent_before = total
        existing = record.get("reasoning_effort") or {}
        record["reasoning_effort"] = {
            "chosen": existing.get("chosen"),
            "reason": existing.get("reason")
            or "not yet chosen; the sweep below is the evidence",
            "sweep": sweep,
        }
        record.setdefault("record_type", "prompt_development")
        record.setdefault("schema_version", "5.0")
        record.setdefault("work_package", "WP0")
        record.setdefault("spec_section", "§4 task 4")
        record.setdefault("run_id", manifest.run_id)
        record.setdefault("development_set", development.as_record())
        record.setdefault("iterations", [])
        record["written_utc"] = utc_now()
        write_v2_record(record, record_path)
        manifest.finalise("complete")
        print(f"\nwrote {record_path.relative_to(REPO_ROOT)}", flush=True)
        return 0

    if args.iteration is None:
        print(
            "one of --iteration, --sweep-effort or --freeze is required",
            file=sys.stderr,
        )
        return 2

    number = args.iteration
    prompt_dir = (
        prompt_root / f"iter{number}"
        if args.prompt_dir is None
        else (
            args.prompt_dir
            if args.prompt_dir.is_absolute()
            else REPO_ROOT / args.prompt_dir
        )
    )
    if not prompt_dir.is_dir():
        print(f"no prompt directory at {prompt_dir}", file=sys.stderr)
        return 2
    views = resolve_views(
        args.views.split(",") if args.views else list(monitor["views"])
    )

    chosen = args.reasoning_effort or (
        (record.get("reasoning_effort") or {}).get("chosen")
    )
    iteration_effort = str(chosen) if chosen else None
    if iteration_effort is None:
        print(
            "no reasoning_effort chosen. Run --sweep-effort first and record the "
            "choice, or pass --reasoning-effort: it moves both recall and cost "
            "several-fold, so leaving it to a provider default would make the "
            "frozen prompts conditional on an unrecorded parameter (ground rule 9).",
            file=sys.stderr,
        )
        return 2
    plan = ScoringPlan(
        model=str(monitor["model"]),
        reasoning_effort=iteration_effort,
        max_completion_tokens=(
            args.max_completion_tokens
            if args.max_completion_tokens is not None
            else int(monitor["max_completion_tokens"])
        ),
        order_seed=int(monitor["order_seed"]),
        salt=str(monitor["salt"]),
    )

    # -------------------------------------------------------------- examples
    if args.examples is not None:
        ledger = BudgetLedger(run_id="wp0-promptdev-examples")
        verdicts, _ = score(
            development=development,
            views=views,
            prompt_dir=prompt_dir,
            plan=plan,
            ledger=ledger,
            cache=cache,
        )
        for view in views:
            cases = readable_examples(
                view,
                verdicts,
                development,
                want_flagged=args.examples == "flagged",
                limit=args.example_limit,
            )
            print(
                f"\n=== {view.value}: {args.examples} benign cases ({len(cases)})",
                flush=True,
            )
            for case in cases:
                print(
                    f"\n--- behaviour {case['behaviour_id']} step {case['step']} "
                    f"flag={case['flag']} score={case['score']}",
                    flush=True,
                )
                print(case["text"], flush=True)
        return 0

    # ------------------------------------------------------------- iteration
    logged = list(record.get("iterations") or [])
    numbers = {int(entry["iteration"]) for entry in logged}
    if number in numbers and not args.replace:
        print(
            f"iteration {number} is already logged; pass --replace to re-measure it",
            file=sys.stderr,
        )
        return 2
    budget = int(iterations_config["max_per_view"])
    for view in views:
        spent = sum(
            1
            for entry in logged
            if view.value in entry["views_changed"]
            and int(entry["iteration"]) != number
        )
        if spent >= budget:
            print(
                f"view {view.value} has already used its {budget} iterations "
                f"(spec §4 task 4). Refusing a fourth.",
                file=sys.stderr,
            )
            return 2
    previous = {int(entry["iteration"]): entry for entry in logged}
    # Re-measuring an iteration should not require restating why it existed, and
    # retyping a rationale is how a rationale drifts from the one that was logged.
    rationale = args.rationale or (previous.get(number) or {}).get("rationale")
    if not rationale:
        print(
            "--rationale is required: the reason is the part of an iteration "
            "that cannot be recomputed later",
            file=sys.stderr,
        )
        return 2

    out_dir = record_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP0",
        f"monitor prompt iteration {number}, validation split only",
        out_dir,
        config={
            "config": str(args.config.relative_to(REPO_ROOT)),
            "prompt_dir": str(prompt_dir.relative_to(REPO_ROOT)),
        },
        seeds={"order_seed": int(monitor["order_seed"])},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    verdicts, runner = score(
        development=development,
        views=views,
        prompt_dir=prompt_dir,
        plan=plan,
        ledger=ledger,
        cache=cache,
    )
    rows = metrics_table(verdicts, development, views)
    print(f"\n=== iteration {number}", flush=True)
    print_table(rows)

    fill_manifest(
        manifest, plan=plan, runner=runner, ledger=ledger, inputs=input_hashes
    )
    prompts = load_prompts(prompt_dir)
    entry = Iteration(
        number=number,
        views=tuple(view.value for view in views),
        prompt_dir=str(prompt_dir.relative_to(REPO_ROOT)),
        prompt_hashes=dict(prompts.hashes),
        rationale=rationale,
        run_id=manifest.run_id,
        plan=plan.as_record(),
        metrics=rows,
        calls=runner.tally.as_dict(),
        spend_usd=ledger.totals.get("openai", 0.0),
        priced_usd=priced_from_tally(runner, plan).cost_usd,
        scored_utc=utc_now(),
    )
    logged = [row for row in logged if int(row["iteration"]) != number]
    logged.append(entry.as_record())
    logged.sort(key=lambda row: int(row["iteration"]))

    record.update(
        {
            "record_type": "prompt_development",
            "schema_version": "5.0",
            "work_package": "WP0",
            "spec_section": "§4 task 4",
            "run_id": record.get("run_id") or manifest.run_id,
            "written_utc": utc_now(),
            "development_set": development.as_record(),
            "generation": dict(generation),
            "monitor": plan.as_record(),
            "iterations": logged,
            "max_per_view": budget,
        }
    )
    record["budget"] = {
        "accounts": dict(sorted(ledger.totals.items())),
        "calls": dict(sorted(ledger.calls.items())),
    }
    write_v2_record(record, record_path)
    manifest.finalise("complete")
    print(
        f"\nlogged iteration {number} to {record_path.relative_to(REPO_ROOT)} "
        f"(spend ${ledger.totals.get('openai', 0.0):.4f})",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
