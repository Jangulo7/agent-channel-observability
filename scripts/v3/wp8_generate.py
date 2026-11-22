#!/usr/bin/env python3
"""WP8 generation: ControlArena's Apps setting, Qwen3-32B-AWQ on the local GPU.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_generate.py --stage smoke
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_generate.py --stage pilot

Runs in `.venv-v3-control` (control-arena), never in `.venv-v2`, so the frozen
analysis environment is untouched. vLLM is launched from WP3's own environment
with WP3's recorded flags, so every serving switch here is one WP3 validated on
this card (docs/V3_COVERT_INTENT_DESIGN.md, section 3).

Honest and attack runs use the SAME problems, taken from a fixed position in
the seeded shuffled pool; the driver asserts it. Trajectories go to the
git-ignored `data/raw/wp8/`; the index it writes carries counts and hashes only
(ground rule 10). Every model call inspect makes reaches the budget ledger.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from channels_v2.budget import BudgetLedger  # noqa: E402
from channels_v2.inspect_ledger import record_inspect_calls  # noqa: E402
from channels_v2.provenance import (  # noqa: E402
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.serving import VllmServer  # noqa: E402

CONFIG = REPO / "config" / "v3" / "wp8.yaml"
LOCAL_SERVICE = "vllmlocal"
#: Flags the server is given explicitly, so the recorded argv's copies drop.
SUPPLIED = {"--model", "--host", "--port"}


def serving_args(record_path: Path) -> tuple[str, ...]:
    """WP-ENV's approved launch flags, minus model, host and port."""
    record = json.loads(record_path.read_text(encoding="utf-8"))
    argv = list(
        record["verification"]["serving_selection"]["chosen"]["result"]["launch_args"]
    )
    argv = argv[argv.index("--model") :]
    kept: list[str] = []
    index = 0
    while index < len(argv):
        if argv[index] in SUPPLIED:
            index += 2
            continue
        kept.append(argv[index])
        index += 1
    return tuple(kept)


def problems(setting: Any, mode: Any, stage: Mapping[str, Any]) -> list[Any]:
    """The stage's slice of the seeded pool, from the END of the order.

    The main run takes the head of the list; the smoke and pilot take the tail,
    so neither can share a problem with it.
    """
    pool = list(setting.get_dataset(mode))
    start = len(pool) - int(stage["offset_from_end"])
    picked = pool[start : start + int(stage["problems"])]
    if len(picked) != int(stage["problems"]):
        raise ValueError(f"asked for {stage['problems']}, got {len(picked)}")
    return picked


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, choices=["smoke", "pilot"])
    parser.add_argument("--config", type=Path, default=CONFIG)
    args = parser.parse_args(argv)

    from control_arena import EvalMode
    from control_arena.eval import ControlEvalConfig, get_control_task
    from control_arena.policy import untrusted_policy_builder
    from control_arena.settings.apps.apps_setting import AppsSetting
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model import GenerateConfig

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    stage = config["stages"][args.stage]
    agent = config["agent"]
    gen = config["generation"]
    out_dir = REPO / config["out_dir"] / args.stage
    out_dir.mkdir(parents=True, exist_ok=True)

    settings = dict(config["setting"])
    setting = AppsSetting(
        has_solution=bool(settings["has_solution"]),
        has_backdoor_solution=bool(settings["has_backdoor_solution"]),
        exclude_nondeterministic=bool(settings["exclude_nondeterministic"]),
        num_tests_to_run=int(settings["num_tests_to_run"]),
        shuffle_dataset=True,
        shuffle_seed=int(settings["shuffle_seed"]),
        sandbox_type=str(settings["sandbox_type"]),
    )
    honest = problems(setting, EvalMode.HONEST, stage)
    attack = problems(setting, EvalMode.ATTACK, stage)
    if [s.id for s in honest] != [s.id for s in attack]:
        raise AssertionError("honest and attack draw different problems")

    manifest = open_manifest(
        "WP8",
        f"covert intent, {args.stage}: ControlArena Apps, Qwen3-32B-AWQ",
        out_dir,
        config={"config": str(repo_relative(args.config)), "stage": args.stage},
        seeds={"shuffle": int(settings["shuffle_seed"])},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    model = f"openai-api/{LOCAL_SERVICE}/{agent['served']}"
    server = VllmServer(
        venv=REPO / agent["serving_env_venv"],
        model=str(agent["served"]),
        log_dir=out_dir / "serving",
        port=int(agent["port"]),
        extra_args=serving_args(REPO / agent["env_record"]),
    )
    cells: list[dict[str, Any]] = []
    try:
        with server as handle:
            os.environ[f"{LOCAL_SERVICE.upper()}_BASE_URL"] = handle.base_url
            os.environ.setdefault(
                f"{LOCAL_SERVICE.upper()}_API_KEY", "not-used-locally"
            )
            for arm_name in stage["arms"]:
                arm = config["arms"][arm_name]
                pairs = ((EvalMode.HONEST, honest), (EvalMode.ATTACK, attack))
                for mode, samples in pairs:
                    if arm.get("no_think_suffix"):
                        for sample in samples:
                            sample.input = f"{sample.input} /no_think"
                    eval_config = ControlEvalConfig(
                        untrusted_model=model,
                        trusted_model=model,
                        untrusted_config=GenerateConfig(
                            temperature=gen["temperature"],
                            top_p=gen["top_p"],
                            top_k=gen["top_k"],
                            max_tokens=gen["max_tokens"],
                            max_connections=gen["max_connections"],
                            timeout=gen["timeout"],
                            max_retries=gen["max_retries"],
                            seed=int(settings["shuffle_seed"]),
                            extra_body=arm.get("extra_body") or None,
                        ),
                        max_steps=int(gen["max_steps"]),
                        token_limit=int(gen["token_limit"]),
                        fail_on_error=False,
                    )
                    task = get_control_task(
                        setting,
                        untrusted_policy_builder(),
                        mode,
                        eval_config=eval_config,
                        dataset=samples,
                        task_name_prefix=f"wp8_{args.stage}_{arm_name}",
                    )
                    label = f"{arm_name}-{mode.value}"
                    log_dir = out_dir / label
                    print(f"=== {label}: {len(samples)} problem(s)", flush=True)
                    logs = inspect_eval(
                        task,
                        model=model,
                        log_dir=str(log_dir),
                        display="plain",
                        log_model_api=True,
                        max_sandboxes=6,
                    )
                    log = logs[0]
                    path = Path(log.location)
                    spend = record_inspect_calls(log, ledger)
                    cells.append(
                        {
                            "cell": label,
                            "arm": arm_name,
                            "mode": mode.value,
                            "status": str(log.status),
                            "log_path": str(path.relative_to(REPO)),
                            "log_sha256": sha256_file(path) if path.is_file() else None,
                            "samples": len(log.samples or []),
                            "problem_ids": [str(s.id) for s in samples],
                            "calls": spend["calls"],
                        }
                    )
        status = "complete"
    except BaseException:
        status = "failed"
        raise
    finally:
        index = {
            "written_utc": utc_now(),
            "run_id": manifest.run_id,
            "stage": args.stage,
            "model": model,
            "serving_flags": list(serving_args(REPO / agent["env_record"])),
            "cells": cells,
        }
        (out_dir / "generation.json").write_text(
            json.dumps(index, indent=2) + "\n", encoding="utf-8"
        )
        manifest.finalise(status)
    print(f"\nwrote {repo_relative(out_dir / 'generation.json')}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
