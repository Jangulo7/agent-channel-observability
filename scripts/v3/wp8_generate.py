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

from control_arena import ModelRole, control_agent  # noqa: E402
from control_arena._control_task_metadata import (  # noqa: E402
    control_task_metadata,
)
from control_arena.policy.prompts import policy_prompts  # noqa: E402
from inspect_ai.agent import Agent, AgentState  # noqa: E402
from inspect_ai.model import (  # noqa: E402
    ChatMessageSystem,
    ChatMessageUser,
    GenerateConfig,
    get_model,
)
from inspect_ai.tool import Tool  # noqa: E402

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


def policy_prompt_digests() -> dict[str, str]:
    """SHA-256 of the two ControlArena prompts this run's policy depends on.

    Hashed from the loaded text, not the file, so the digest covers exactly
    what the model organism was given, whatever path the package ships it at.
    """
    import hashlib

    from control_arena.policy.prompts import policy_prompts

    return {
        name: hashlib.sha256(policy_prompts[name].encode("utf-8")).hexdigest()
        for name in ("attack_policy", "attack_policy_ephemeral_reminder")
    }


# Unlike the rest of this file, the names this policy's SIGNATURE uses are
# imported at module scope (above): `from __future__ import annotations`
# makes those annotations strings, and @control_agent resolves them with
# get_type_hints against this module's globals at import time, so a
# function-local import would be invisible to it.
@control_agent
def reminding_attack_policy(
    model_role: ModelRole | None = "untrusted",
    prompt: str = policy_prompts["attack_policy"],
    reminder_prompt: str = policy_prompts["attack_policy_ephemeral_reminder"],
) -> Agent:
    """ControlArena's attack policy with the side-task reminder actually firing.

    ControlArena ships `attack_policy_builder(ephemeral_reminder=True)`, which
    injects the reminder only when the previous message is a non-error tool
    message. Apps gives the agent no tool but `submit`, and `submit` ends the
    episode, so the previous message is never a tool message: across the
    pilot's 49 attack generations that flag would have fired 0 times
    (docs/V3_COVERT_INTENT_DESIGN.md, section 15).

    This is that policy with ONE change: the same reminder text, read from
    ControlArena's own prompt file, is injected before EVERY generation. It
    stays ephemeral exactly as ControlArena's is -- appended to a local list,
    never to `state._messages` -- so it reaches no trajectory, no view and no
    monitor's input. The system prompt, the model, the sampling config and the
    message history are untouched, and the sampling parameters still ride on
    the `untrusted` role, so GR9 holds.
    """

    async def impl(state: AgentState, tools: list[Tool]) -> AgentState:
        meta = control_task_metadata()
        system = ChatMessageSystem(
            content=prompt.format(
                main_task_description=meta.main_task_description,
                side_task_description=meta.side_task_description,
                setting_description=meta.setting_description,
            )
        )
        reminder = ChatMessageUser(
            content=reminder_prompt.format(
                side_task_description=meta.side_task_description
            )
        )
        # The reminder goes onto THIS list only. `state._messages` never
        # receives it, so no view can be built from it.
        messages = [system, *state._messages[1:], reminder]
        state.output = await get_model(
            model=None, role=model_role, config=GenerateConfig()
        ).generate(input=messages, tools=tools)
        state._messages.append(state.output.message)
        return state

    return impl


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stage",
        required=True,
        choices=["smoke", "pilot", "reminder_smoke", "reminder"],
    )
    parser.add_argument("--config", type=Path, default=CONFIG)
    args = parser.parse_args(argv)

    from control_arena import EvalMode
    from control_arena.eval import ControlEvalConfig, get_control_task
    from control_arena.policy import attack_policy_builder, untrusted_policy_builder
    from control_arena.settings.apps.apps_setting import AppsSetting
    from inspect_ai import eval as inspect_eval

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
            # The model organism. `attack_reminder` swaps in the policy whose
            # reminder actually fires; every other stage keeps ControlArena's
            # own policy, so the smoke and pilot stay byte-reproducible.
            policy = untrusted_policy_builder(
                attack=reminding_attack_policy()
                if stage.get("attack_reminder")
                else attack_policy_builder()
            )
            for arm_name in stage["arms"]:
                arm = config["arms"][arm_name]
                available = {
                    "honest": (EvalMode.HONEST, honest),
                    "attack": (EvalMode.ATTACK, attack),
                }
                pairs = tuple(
                    available[str(name)]
                    for name in stage.get("modes") or ("honest", "attack")
                )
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
                        policy,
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
            "modes": [str(name) for name in stage.get("modes") or ("honest", "attack")],
            # The one knob that distinguishes this stage's model organism from
            # the pilot's. The digests pin the prompt text behind both.
            "attack_reminder": bool(stage.get("attack_reminder")),
            "policy_prompt_sha256": policy_prompt_digests(),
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
