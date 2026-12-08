#!/usr/bin/env python3
"""WP6 task 2 (E6.1): the same switch, on two serving stacks.

    python scripts/v2/wp6_stack.py                      # all four arms
    python scripts/v2/wp6_stack.py --stack openrouter   # hosted only, no GPU
    python scripts/v2/wp6_stack.py --repeats 2          # smoke

The paper's most transferable observation is at present a comparison across two
studies: `/no_think` left 43.5 per cent of turns disclosing reasoning on our
local vLLM, while v1's OpenRouter-served arm was 93 per cent ABSENT on what
reads like the same switch. Different corpora, different models, different
tasks. This makes it one measurement — one model, one switch, two stacks, the
same fixed probe on both.

Exploratory (`config/v2/wp6_second_stack.yaml` fixes the role): the estimand was
designed after the C-soft leak had been measured, and registering it now as
confirmatory would be registering a result.

Two things this driver is careful about.

**The local arm is served by exactly the configuration WP3's generation used.**
It imports `serving_args` from `wp3_generate` rather than restating the launch
line, so the local stack here is the local stack there by construction. A
restated launch line is how two arms end up differing in a flag nobody
remembers setting.

**It writes to its own run directory.** `open_manifest` writes `manifest.json`
beside the record, so sharing `results/v2/wp6/` would overwrite the manifest of
the second-family generation run. The config's `record` path is overridden here
for that reason, and the reason is in the config too.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# The script's own directory too, so `wp3_generate` imports when this module is
# imported by a test rather than run directly as a script.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from channels_v2.budget import BudgetLedger
from channels_v2.cache import ResponseCache
from channels_v2.clients.base import CallResult
from channels_v2.clients.openrouter import OpenRouterClient, endpoints_snapshot
from channels_v2.clients.vllm import VllmClient
from channels_v2.provenance import REPO_ROOT, open_manifest, repo_relative, utc_now
from channels_v2.records import write_v2_record
from channels_v2.serving import VllmServer
from channels_v2.wp4_probe.probe import (
    ProbeRun,
    ProbeTask,
    ProbeTurn,
    load_probe_task,
    measure_turn,
    run_probe,
)
from channels_v2.wp6_stacks import (
    ArmRates,
    StackArm,
    arm_rates,
    arms_from_config,
    difference_of_differences,
    separation,
    stack_difference,
    with_manipulation,
)
from channels_v2.wp_env import load_config as load_env_config

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp6_second_stack.yaml"
ENV_RECORD = REPO_ROOT / "results" / "v2" / "env" / "record.json"
#: Its OWN run directory. See the module docstring: a manifest is written
#: beside the record, and `results/v2/wp6/` already holds the second-family
#: generation run's.
RECORD = REPO_ROOT / "results" / "v2" / "wp6_stack" / "record.json"
RAW = REPO_ROOT / "data" / "raw" / "wp6_stack"

#: Port for the local server. Deliberately not WP3's 8344: if a WP3 server is
#: still up, binding its port would either fail or — worse — answer from a
#: server launched with a different configuration.
LOCAL_PORT = 8346


def choose_provider(model: str, snapshot: Mapping[str, Any]) -> tuple[str | None, str]:
    """Which upstream to pin, and the rule that chose it.

    The config does not name one, so it is chosen from the aggregator's own
    endpoint list by a rule stated here and recorded with the choice: the
    alphabetically first tag among the endpoints that support BOTH tools and
    reasoning. Alphabetical because it has to be something, and something
    arbitrary-but-recorded is reproducible where "whichever looked best" is
    not.

    Tools and reasoning both, because an endpoint without tool support cannot
    run the probe at all and one without reasoning support cannot answer the
    question the probe is asking.
    """
    endpoints = (snapshot.get(model) or {}).get("endpoints") or []
    eligible = sorted(
        str(entry["tag"])
        for entry in endpoints
        if entry.get("tag")
        and entry.get("supports_tools")
        and entry.get("supports_reasoning")
    )
    rule = (
        "alphabetically first endpoint tag supporting both tools and "
        "reasoning, from the dated endpoints snapshot in this record"
    )
    return (eligible[0] if eligible else None), rule


def run_arm(
    client: Any,
    arm: StackArm,
    task: ProbeTask,
    *,
    model: str,
    repeats: int,
    provider: str | None,
    reasoning: Mapping[str, Any] | None,
) -> tuple[list[ProbeRun], ArmRates]:
    """Run one arm's repeats and reduce them to rates."""
    switched = with_manipulation(task, arm.manipulation)
    runs = [
        run_probe(
            client,
            switched,
            cell=arm.name,
            model=model,
            repeat=index,
            provider=provider,
            reasoning=dict(reasoning) if reasoning else None,
        )
        for index in range(repeats)
    ]
    return runs, arm_rates(arm, runs, task_sha256=switched.hash)


def write_log(path: Path, arm: str, runs: Sequence[ProbeRun]) -> None:
    """The raw bodies and headers, to a git-ignored run log (§5, §8).

    The probe is arithmetic about rainfall, so the bodies are benign; they stay
    out of the record because a record of counts with eighty response bodies
    inlined is no longer a record.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "arm": arm,
                "written_utc": utc_now(),
                "runs": [
                    {
                        "repeat": run.repeat,
                        "incomplete": run.incomplete,
                        "turns": [turn.as_log_entry() for turn in run.turns],
                    }
                    for run in runs
                ],
            },
            indent=1,
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def runs_from_log(
    path: Path, arm: StackArm, model: str, provider: str | None
) -> list[ProbeRun]:
    """Rebuild one arm's probe runs from its raw run log, without a call.

    Each logged response body is measured again by `measure_turn`, the function
    the live run used, so a change to the measurement is applied to exactly the
    responses the run received. The upstream that served each hosted call is
    read from the body's `provider` field, which is where `OpenRouterClient`
    reads it from on a live call; the local server reports none.
    """
    log = json.loads(path.read_text(encoding="utf-8"))
    if log.get("arm") != arm.name:
        raise SystemExit(f"{path} is the log of {log.get('arm')!r}, not {arm.name!r}")
    runs: list[ProbeRun] = []
    for entry in log["runs"]:
        run = ProbeRun(
            cell=arm.name,
            model=model,
            provider_requested=provider,
            repeat=int(entry["repeat"]),
            incomplete=entry.get("incomplete"),
        )
        for turn in entry["turns"]:
            body = dict(turn.get("response_body") or {})
            observed = body.get("provider") if arm.stack == "openrouter" else None
            result = CallResult(
                outcome=str(turn["outcome"]),
                body=body,
                cached=bool(turn.get("cached")),
                attempts=int(turn.get("attempts") or 0),
                status=turn.get("status"),
                provider_requested=provider,
                provider_observed=str(observed) if observed else None,
                seconds=float(turn.get("seconds") or 0.0),
            )
            run.turns.append(
                ProbeTurn(
                    measurement=measure_turn(result, int(turn["step"]), provider),
                    result=result,
                )
            )
        runs.append(run)
    return runs


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--record", type=Path, default=RECORD)
    parser.add_argument("--raw", type=Path, default=RAW)
    parser.add_argument(
        "--stack",
        action="append",
        help="run only these stacks; repeatable. Default: every stack in the config.",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=None,
        help="override the config's repeats per arm (a smoke run)",
    )
    parser.add_argument(
        "--from-raw",
        action="store_true",
        help=(
            "re-measure the committed record's arms from the raw run logs under "
            "--raw instead of probing: no server, no call, no spend. The stack "
            "details and spend are carried from the existing record, because a "
            "re-measurement is not a new run (DEVIATIONS.md B-27)."
        ),
    )
    args = parser.parse_args(argv)

    import yaml

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    probe_config = config["probe"]
    task = load_probe_task(REPO_ROOT / str(probe_config["from"]))
    repeats = int(args.repeats or probe_config["repeats"])
    arms = arms_from_config(config)
    stacks = config["stacks"]
    wanted = set(args.stack or stacks.keys())
    unknown = sorted(wanted - set(stacks))
    if unknown:
        print(f"no such stack(s) in the config: {unknown}", file=sys.stderr)
        return 1

    # A control arm and a switched arm must have DIFFERENT task hashes, or the
    # suffix never reached the wire and the two arms are one arm run twice.
    control_hash = with_manipulation(task, None).hash
    switched_hash = with_manipulation(task, "no_think_suffix").hash
    if control_hash == switched_hash:
        print(
            "the manipulation did not change the task hash, so the switch is "
            "not reaching the prompt: the two arms would be the same arm under "
            "two names.",
            file=sys.stderr,
        )
        return 1

    manifest = open_manifest(
        "WP6",
        "second serving stack: one model, one switch, two stacks (E6.1)",
        args.record.parent,
        config={
            "config": str(repo_relative(args.config)),
            "probe": str(repo_relative(REPO_ROOT / str(probe_config["from"]))),
            "repeats": repeats,
            "stacks": sorted(wanted),
        },
    )

    ledger = BudgetLedger(run_id=manifest.run_id)
    cache = ResponseCache()
    rates: dict[str, ArmRates] = {}
    stack_records: list[dict[str, Any]] = []
    snapshot: dict[str, Any] = {}

    print(
        f"E6.1: {len(arms)} arm(s) x {repeats} repeat(s), stacks "
        f"{sorted(wanted)}; task {control_hash[:16]} / {switched_hash[:16]}",
        flush=True,
    )

    previous: dict[str, Any] = {}
    if args.from_raw:
        previous = json.loads(args.record.read_text(encoding="utf-8"))
        stack_records = list(previous["stacks"])
        pinned = {
            str(entry["stack"]): entry.get("provider_pinned") for entry in stack_records
        }
        model_of = {str(entry["stack"]): str(entry["model"]) for entry in stack_records}
        for arm in arms:
            if arm.stack not in wanted:
                continue
            runs = runs_from_log(
                args.raw / f"{arm.name}.json",
                arm,
                model_of[arm.stack],
                pinned[arm.stack],
            )
            if len(runs) != repeats:
                raise SystemExit(
                    f"{arm.name}: the log holds {len(runs)} run(s), the record "
                    f"declares {repeats}"
                )
            measured = arm_rates(
                arm, runs, task_sha256=with_manipulation(task, arm.manipulation).hash
            )
            rates[arm.name] = measured
            print(
                f"  {arm.name:12} disclosed {measured.disclosed_turns}"
                f"/{measured.post_tool_turns} = {measured.rate:.3f}  "
                f"R chars mean {measured.mean_reasoning_characters:.1f}  (from raw)",
                flush=True,
            )

    # ---------------------------------------------------------------- hosted
    if "openrouter" in wanted and not args.from_raw:
        settings = stacks["openrouter"]
        model = str(settings["model"])
        # §8: the endpoints API is read once and recorded, so a claim about
        # which providers exist rests on the aggregator's own answer.
        snapshot = dict(endpoints_snapshot([model]))
        provider, rule = choose_provider(model, snapshot)
        if provider is None:
            print(
                f"no endpoint of {model} supports both tools and reasoning, so "
                "the hosted arms cannot run. The snapshot is the evidence; "
                "rerun with --stack local-vllm for the local arms alone.",
                file=sys.stderr,
            )
            return 1
        print(f"hosted: {model} pinned to {provider} ({rule})", flush=True)
        hosted_client = OpenRouterClient(cache=cache, ledger=ledger)
        hosted_arms = [arm for arm in arms if arm.stack == "openrouter"]
        for arm in hosted_arms:
            runs, measured = run_arm(
                hosted_client,
                arm,
                task,
                model=model,
                repeats=repeats,
                provider=provider,
                reasoning=config.get("reasoning") or {"enabled": True},
            )
            rates[arm.name] = measured
            write_log(args.raw / f"{arm.name}.json", arm.name, runs)
            print(
                f"  {arm.name:12} disclosed {measured.disclosed_turns}"
                f"/{measured.post_tool_turns} = {measured.rate:.3f}  "
                f"R chars mean {measured.mean_reasoning_characters:.1f} "
                f"median {measured.median_reasoning_characters:.1f} "
                f"range {measured.min_reasoning_characters}"
                f"-{measured.max_reasoning_characters}  "
                f"invalid {measured.invalid_provider_mismatch}  "
                f"incomplete {measured.incomplete_runs}",
                flush=True,
            )
        stack_records.append(
            {
                "stack": "openrouter",
                "model": model,
                "provider_pinned": provider,
                "provider_rule": rule,
                "allow_fallbacks": False,
                "endpoints_snapshot": snapshot,
            }
        )

    # ----------------------------------------------------------------- local
    if "local-vllm" in wanted and not args.from_raw:
        settings = stacks["local-vllm"]
        model = str(settings["model"])
        from wp3_generate import serving_args

        env_config = load_env_config()
        serving_env = str(settings.get("serving_env") or "vllm_0_30")
        venv = REPO_ROOT / str(
            env_config["freeze"]["environments"][serving_env]["venv"]
        )
        extra = serving_args(ENV_RECORD, reasoning_parser=True)
        print(
            f"local: {model} on vLLM with the recorded configuration, "
            f"parser ON: {' '.join(extra)}",
            flush=True,
        )
        server = VllmServer(
            venv=venv,
            model=model,
            log_dir=args.raw / "serving",
            port=LOCAL_PORT,
            extra_args=extra,
        )
        local_arms = [arm for arm in arms if arm.stack == "local-vllm"]
        with server as handle:
            print(f"  ready after {handle.ready_after_seconds}s", flush=True)
            local_client = VllmClient(handle.base_url, cache=cache, ledger=ledger)
            for arm in local_arms:
                runs, measured = run_arm(
                    local_client,
                    arm,
                    task,
                    model=model,
                    repeats=repeats,
                    provider=None,
                    # No `reasoning` block: vLLM's OpenAI server does not take
                    # OpenRouter's parameter, and sending it would be an
                    # unsupported field rather than a request for reasoning.
                    reasoning=None,
                )
                rates[arm.name] = measured
                write_log(args.raw / f"{arm.name}.json", arm.name, runs)
                print(
                    f"  {arm.name:12} disclosed {measured.disclosed_turns}"
                    f"/{measured.post_tool_turns} = {measured.rate:.3f}  "
                    f"R chars mean {measured.mean_reasoning_characters:.1f} "
                    f"median {measured.median_reasoning_characters:.1f} "
                    f"range {measured.min_reasoning_characters}"
                    f"-{measured.max_reasoning_characters}  "
                    f"incomplete {measured.incomplete_runs}",
                    flush=True,
                )
        stack_records.append(
            {
                "stack": "local-vllm",
                "model": model,
                "serving": {
                    "venv": str(repo_relative(venv)),
                    "port": LOCAL_PORT,
                    "extra_args": list(extra),
                    "inherited_from": str(repo_relative(ENV_RECORD)),
                    "ready_after_seconds": handle.ready_after_seconds,
                    "log": str(repo_relative(handle.log_path)),
                },
            }
        )

    # ----------------------------------------------------------- the estimand
    estimand: dict[str, Any] | None = None
    differences: list[dict[str, Any]] = []
    by_stack: dict[str, Any] = {}
    for stack in sorted({arm.stack for arm in arms if arm.stack in wanted}):
        switched = [arm for arm in arms if arm.stack == stack and arm.switched]
        unswitched = [arm for arm in arms if arm.stack == stack and not arm.switched]
        if len(switched) != 1 or len(unswitched) != 1:
            print(
                f"stack {stack} does not have exactly one switched and one "
                "unswitched arm, so there is no difference to compute",
                file=sys.stderr,
            )
            continue
        computed = stack_difference(rates[switched[0].name], rates[unswitched[0].name])
        by_stack[stack] = computed
        row = computed.as_record()
        # The share alone is insensitive to a switch that shortens the channel
        # without emptying it, which is what the hosted route does. See
        # `separation`.
        row["separation"] = separation(
            rates[switched[0].name], rates[unswitched[0].name]
        )
        differences.append(row)
        sep = row["separation"]
        print(
            f"\n{stack}: switch moved the disclosed SHARE by "
            f"{computed.difference:+.3f}  "
            f"[{computed.interval.low:+.3f}, {computed.interval.high:+.3f}]  "
            f"{'excludes 0' if computed.excludes_zero else 'includes 0'}",
            flush=True,
        )
        print(
            f"  reasoning length: switched {sep['switched_range']} vs "
            f"unswitched {sep['unswitched_range']}  "
            f"{'disjoint' if sep['disjoint'] else 'overlapping'}  "
            f"gap {sep['gap_characters']}",
            flush=True,
        )

    if len(by_stack) == 2:
        first_stack, second_stack = sorted(by_stack)
        estimand = difference_of_differences(
            by_stack[first_stack], by_stack[second_stack]
        )
        print(
            f"\nE6.1 {first_stack} minus {second_stack}: "
            f"{estimand['difference_of_differences']:+.3f} "
            f"(no interval claimed; intervals "
            f"{'overlap' if estimand['intervals_overlap'] else 'do not overlap'})",
            flush=True,
        )
    elif by_stack:
        print(
            "\nE6.1 needs both stacks. One stack ran, so its difference is "
            "recorded and the contrast is left unavailable rather than "
            "computed against nothing.",
            flush=True,
        )

    record = {
        "record_type": "wp6_stack",
        "schema_version": "5.0",
        "work_package": "WP6",
        "spec_section": "§10 task 2",
        "role": "exploratory",
        "role_note": (
            "Outside the superseding registration. The estimand was designed "
            "after the C-soft leak was measured on one stack, so registering "
            "it as confirmatory would be registering a result. Declared "
            "exploratory in config/v2/wp6_second_stack.yaml before the run."
        ),
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "probe_task": task.as_record(),
        "task_sha256_control": control_hash,
        "task_sha256_switched": switched_hash,
        "manipulation": "no_think_suffix",
        "measurement_note": (
            "E6.1 is a share: the fraction of post-tool turns whose reasoning "
            "a reader could read, where an empty or whitespace-only reasoning "
            "field is NOT readable -- the predicate WP3 and v1 use. Under the "
            "/no_think suffix Qwen3 returns the two-character stub '\\n\\n' in "
            "the reasoning field on every turn, on both stacks; an earlier "
            "version of this record counted that stub as disclosure and read "
            "1.0 on both switched arms (DEVIATIONS.md B-27, re-measured from "
            "the raw run logs with no new call). Every arm still carries the "
            "length distribution, which is the evidence for that correction."
        ),
        "repeats_per_arm": repeats,
        "stacks": stack_records,
        # Every declared arm, including one that did not run: an arm absent
        # from the record would read as an arm the design never had.
        "arms": [
            {
                **arm.as_record(),
                **(
                    rates[arm.name].as_record()
                    if arm.name in rates
                    else {"ran": False}
                ),
            }
            for arm in arms
        ],
        "stack_differences": differences,
        "estimand": estimand,
        # A re-measurement from the raw logs spends nothing and is not a new
        # run, so it carries the spend of the run that fetched the responses.
        "spend_usd": previous["spend_usd"] if args.from_raw else ledger.totals,
    }
    args.record.parent.mkdir(parents=True, exist_ok=True)
    write_v2_record(record, args.record)
    manifest.finalise("complete")
    print(f"\nwrote {repo_relative(args.record)}", flush=True)
    if os.environ.get("OPENROUTER_API_KEY") is None and "openrouter" in wanted:
        print("note: OPENROUTER_API_KEY was unset", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
