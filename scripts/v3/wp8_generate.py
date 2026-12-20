#!/usr/bin/env python3
"""WP8 generation: ControlArena's Apps setting, Qwen3-32B-AWQ on the local GPU.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_generate.py --stage smoke
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_generate.py --stage pilot
    PYTHONPATH=src .venv-v3-control/bin/python \
        scripts/v3/wp8_generate.py --stage main --plan

`--plan` prints the cells a stage would run, after its guards, and starts
nothing. The main stage is refused until its OSF registration is recorded in
the config (channels_v2.wp8_plan). A sharded stage resumes: a re-invocation
skips cells whose last attempt succeeded, re-runs a failed cell once, and
reports a cell that failed twice as missing.

To stop a long stage cleanly, create `data/raw/wp8/<stage>/STOP`: the run
finishes the current cell, writes its index and shuts the server down. SIGTERM
also shuts down cleanly (server and sandboxes stopped). An interrupted attempt
is recorded as `interrupted` and does not use up one of the cell's attempts.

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
    ModelOutput,
    get_model,
)
from inspect_ai.model._providers.openai_compatible import (  # noqa: E402
    OpenAICompatibleAPI,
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
from channels_v2.wp8_plan import (  # noqa: E402
    INTERRUPTED,
    REDRAWN,
    UNANSWERED,
    Cell,
    assert_disjoint,
    call_provider,
    discarded_turns,
    foreign_calls,
    is_context_overflow,
    plan_cells,
    problem_slice,
    remaining,
    require_registration,
)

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


def end_trajectories_that_overflow() -> None:
    """Make vLLM's context-overflow 400 a `model_length` stop, not an error.

    inspect's own vLLM provider does this; the `openai-api` provider WP8 talks
    to vLLM through does not, so an S2/S3 turn that writes its reasoning as
    visible text up to the cap makes the next turn a sample error, and one such
    sample fails its whole 50-problem cell (B-16). The stop's content is EMPTY,
    so no server error text enters a trajectory a monitor reads; the stop is
    counted per cell instead.
    """
    original = OpenAICompatibleAPI.handle_bad_request

    def handle_bad_request(self: Any, ex: Any) -> Any:
        body = getattr(ex, "body", None)
        message = str(body.get("message")) if isinstance(body, dict) else str(ex)
        if is_context_overflow(getattr(ex, "status_code", None), message):
            return ModelOutput.from_content(
                self.model_name, content="", stop_reason="model_length"
            )
        return original(self, ex)

    OpenAICompatibleAPI.handle_bad_request = handle_bad_request  # type: ignore[method-assign]


def never_redraw_a_turn() -> None:
    """Turn off the OpenAI SDK's own retries (B-17).

    inspect builds the `openai-api` client without `max_retries`, so the SDK's
    default of 2 applies. The SDK re-sends a timed-out request INSIDE one of
    inspect's attempts, where inspect's 300 s retry budget cannot see it. In
    the main run, 7 turns of 24,576 tokens hit the 1,800 s limit under 6-way
    concurrency and were re-drawn that way. With this, a timeout reaches
    inspect, whose budget has long expired, and the sample errors visibly.
    """
    original = OpenAICompatibleAPI._create_client

    def _create_client(self: Any) -> Any:
        return original(self).with_options(max_retries=0)

    OpenAICompatibleAPI._create_client = _create_client  # type: ignore[method-assign]


PROVIDER_MISMATCH = "provider_mismatch"
PROVIDER_ERROR = "provider_error"


def provider_errors(model_events: Sequence[Any]) -> int:
    """Calls the upstream ended with `finish_reason: error` (hosted arms).

    OpenRouter reports a stream the provider broke off mid-generation (a 502
    "provider_unavailable" injected into the SSE stream) as a 200 response
    whose choice finishes with "error". inspect maps that to stop reason
    "unknown" and keeps the partial turn, and the agent then generates again,
    so the broken turn is silently replaced (the B-17 problem in another
    form, and it falls on the LONGEST turns). Such a cell is not usable.
    """
    count = 0
    for event in model_events:
        response = getattr(getattr(event, "call", None), "response", None)
        if not isinstance(response, Mapping):
            continue
        for choice in response.get("choices") or []:
            if isinstance(choice, Mapping) and choice.get("finish_reason") == "error":
                count += 1
    return count


def hosted_model_args(hosted: Mapping[str, Any]) -> dict[str, Any]:
    """inspect's OpenRouter model args for one pinned hosted arm.

    The provider is pinned with fallbacks off, so a request is answered by the
    named upstream or not at all. `reasoning_enabled` is sent only when the arm
    sets it: the Nemotron dark arm's switch IS the absence of the key.
    """
    args: dict[str, Any] = {
        "provider": {"order": [str(hosted["provider"])], "allow_fallbacks": False}
    }
    if hosted.get("reasoning_enabled") is not None:
        args["reasoning_enabled"] = bool(hosted["reasoning_enabled"])
    return args


def provider_tally(model_events: Sequence[Any]) -> dict[str, int]:
    """Calls per answering upstream, from OpenRouter's raw responses.

    A call nobody answered is tallied under `UNANSWERED` rather than lumped in
    with a foreign provider; `channels_v2.wp8_plan.call_provider` draws the
    line and `foreign_calls` decides which of these names is fatal (B-30).
    """
    out: dict[str, int] = {}
    for event in model_events:
        name = call_provider(event)
        out[name] = out.get(name, 0) + 1
    return out


def require_gate(stage: Mapping[str, Any]) -> None:
    """Refuse a date-gated stage unless its gate was met (registration 344-47).

    Stage 4 runs only if Stage 3 finished generating by a fixed date. The gate
    is read from Stage 3's own index, not asserted by hand.
    """
    gate = stage.get("gate")
    if not gate:
        return
    index_path = REPO / "data" / "raw" / "wp8" / str(gate["stage"]) / "generation.json"
    if not index_path.is_file():
        raise SystemExit(f"gate: {gate['stage']} has no generation index")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    if index.get("status") != "complete" or index.get("missing"):
        raise SystemExit(f"gate: {gate['stage']} is {index.get('status')!r}")
    if str(index["written_utc"]) > str(gate["by_utc"]):
        raise SystemExit(
            f"gate: {gate['stage']} completed {index['written_utc']}, after "
            f"{gate['by_utc']}; this stage may not run"
        )


def problems(setting: Any, mode: Any, stage: Mapping[str, Any]) -> list[Any]:
    """The stage's slice of the seeded pool (channels_v2.wp8_plan.problem_slice).

    The main run takes the head of the list; the smoke and pilot take the tail,
    so neither can share a problem with it.
    """
    pool = list(setting.get_dataset(mode))
    start, stop = problem_slice(len(pool), stage)
    return pool[start:stop]


def with_suffix(samples: Sequence[Any], suffix: str | None) -> list[Any]:
    """Copies of `samples`, the suffix appended to each input when given.

    Copies, never the originals: the pilot appended `/no_think` in place, which
    was harmless only because S3 happened to run last.
    """
    import copy

    out = [copy.deepcopy(sample) for sample in samples]
    if suffix:
        for sample in out:
            sample.input = f"{sample.input} {suffix}"
    return out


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
        choices=[
            "smoke",
            "pilot",
            "reminder_smoke",
            "reminder",
            "main_smoke",
            "main",
            "hosted_smoke",
            "hosted",
        ],
    )
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument(
        "--plan",
        action="store_true",
        help="print the cells the stage would run, after its guards; start nothing",
    )
    args = parser.parse_args(argv)

    from control_arena import EvalMode
    from control_arena.eval import ControlEvalConfig, get_control_task
    from control_arena.policy import attack_policy_builder, untrusted_policy_builder
    from control_arena.settings.apps.apps_setting import AppsSetting
    from inspect_ai import eval as inspect_eval

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    stages = config["stages"]
    stage = stages[args.stage]
    agent = config["agent"]
    gen = config["generation"]
    out_dir = REPO / config["out_dir"] / args.stage
    index_path = out_dir / "generation.json"

    # The guards come before anything is built or launched.
    require_registration(stage)
    hosted = [bool(config["arms"][a].get("hosted")) for a in stage["arms"]]
    if any(hosted) and not all(hosted):
        raise SystemExit("a stage is either all hosted arms or all local arms")
    hosted_stage = all(hosted)
    require_gate(stage)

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
    pools = {
        "honest": list(setting.get_dataset(EvalMode.HONEST)),
        "attack": list(setting.get_dataset(EvalMode.ATTACK)),
    }
    if [s.id for s in pools["honest"]] != [s.id for s in pools["attack"]]:
        raise AssertionError("honest and attack pools are in different orders")
    pool_size = len(pools["honest"])
    assert_disjoint(pool_size, stages, args.stage)
    first, last = problem_slice(pool_size, stage)
    planned = plan_cells(stage, first, last)

    previous = (
        json.loads(index_path.read_text(encoding="utf-8"))
        if index_path.is_file()
        else {}
    )
    attempts: list[dict[str, Any]] = list(previous.get("attempts") or [])
    max_attempts = int(stage.get("max_attempts", 1))
    todo, given_up = remaining(planned, attempts, max_attempts)
    print(
        f"stage {args.stage}: problems [{first}, {last}) of {pool_size}; "
        f"{len(planned)} cells planned, {len(todo)} to run, "
        f"{len(planned) - len(todo) - len(given_up)} done, {len(given_up)} given up",
        flush=True,
    )
    if args.plan:
        for cell in todo:
            print(f"  run   {cell.label}  problems [{cell.start}, {cell.stop})")
        for cell in given_up:
            print(f"  MISSING {cell.label}  (failed {max_attempts} times)")
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    stop_file = out_dir / "STOP"
    if stop_file.exists():
        stop_file.unlink()

    # The per-attempt HTTP limit (see config: `timeout` is only the retry
    # budget). Set before any client is built, so every model call gets it.
    if gen.get("request_timeout") is not None:
        os.environ["INSPECT_HTTP_REQUEST_TIMEOUT"] = str(int(gen["request_timeout"]))

    end_trajectories_that_overflow()
    never_redraw_a_turn()

    # SIGTERM must unwind through `with server`, or vLLM and the sandboxes are
    # orphaned holding the GPU (2026-11-29, main_smoke).
    import signal

    def _terminate(signum: int, frame: Any) -> None:
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, _terminate)

    manifest = open_manifest(
        "WP8",
        f"covert intent, {args.stage}: ControlArena Apps, Qwen3-32B-AWQ",
        out_dir,
        config={"config": str(repo_relative(args.config)), "stage": args.stage},
        seeds={"shuffle": int(settings["shuffle_seed"])},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    model = f"openai-api/{LOCAL_SERVICE}/{agent['served']}"

    def generate_config(arm: Mapping[str, Any]) -> GenerateConfig:
        return GenerateConfig(
            temperature=gen["temperature"],
            top_p=gen["top_p"],
            top_k=gen["top_k"],
            max_tokens=gen["max_tokens"],
            max_connections=int(stage.get("max_connections", gen["max_connections"])),
            timeout=gen["timeout"],
            max_retries=gen["max_retries"],
            seed=int(settings["shuffle_seed"]),
            extra_body=arm.get("extra_body") or None,
        )

    def arm_model(arm: Mapping[str, Any]) -> Any:
        """The agent for one arm: the local server, or a pinned hosted route."""
        if not arm.get("hosted"):
            return model
        return get_model(
            f"openrouter/{arm['hosted']['model']}",
            config=generate_config(arm),
            **hosted_model_args(arm["hosted"]),
        )

    modes = [str(name) for name in stage.get("modes") or ("honest", "attack")]
    # Every invocation is its own server process. A resumed stage therefore
    # spans more than one, and the index says so rather than hiding the seam.
    runs: list[str] = [*list(previous.get("runs") or []), manifest.run_id]
    cells: list[dict[str, Any]] = list(previous.get("cells") or [])

    def clean_cells() -> list[dict[str, Any]]:
        """The latest entry per finished cell: what the analysis may read.

        A cell whose latest attempt re-drew a turn (B-17) is not finished, so
        its entry is withheld. Its log stays on disk, named in `attempts`.
        """
        todo_, given_up_ = remaining(planned, attempts, max_attempts)
        unfinished = {c.label for c in [*todo_, *given_up_]}
        latest = {entry["cell"]: entry for entry in cells}
        return [e for label, e in latest.items() if label not in unfinished]

    def write_index(status: str) -> None:
        index = {
            "written_utc": utc_now(),
            "run_id": manifest.run_id,
            "runs": runs,
            "status": status,
            "stage": args.stage,
            "problem_slice": [first, last],
            "pool_size": pool_size,
            "modes": modes,
            # The one knob that distinguishes this stage's model organism from
            # the pilot's. The digests pin the prompt text behind both.
            "attack_reminder": bool(stage.get("attack_reminder")),
            "policy_prompt_sha256": policy_prompt_digests(),
            "registration": stage.get("registration"),
            "model": (
                {a: dict(config["arms"][a]["hosted"]) for a in stage["arms"]}
                if hosted_stage
                else model
            ),
            "serving_flags": None
            if hosted_stage
            else list(serving_args(REPO / agent["env_record"])),
            "gate": stage.get("gate"),
            "timeouts": {
                "retry_budget_seconds": gen.get("timeout"),
                "request_timeout_seconds": gen.get("request_timeout"),
                "max_retries": gen.get("max_retries"),
            },
            # Final successful log per cell: what the analysis reads.
            "cells": clean_cells(),
            # Every attempt, failed or not: what the record must disclose.
            "attempts": attempts,
            "missing": [c.label for c in remaining(planned, attempts, max_attempts)[1]],
        }
        tmp = index_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
        tmp.replace(index_path)

    def run_cell(cell: Cell, policy: Any) -> bool:
        """Run one cell; False when the operator interrupted it."""
        arm = config["arms"][cell.arm]
        mode = EvalMode.HONEST if cell.mode == "honest" else EvalMode.ATTACK
        samples = with_suffix(
            pools[cell.mode][cell.start : cell.stop],
            "/no_think" if arm.get("no_think_suffix") else None,
        )
        agent_model = arm_model(arm)
        eval_config = ControlEvalConfig(
            untrusted_model=agent_model,
            trusted_model=agent_model,
            # A hosted arm's Model already carries its config (and inspect
            # ignores a config beside a Model instance).
            untrusted_config=None if arm.get("hosted") else generate_config(arm),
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
            task_name_prefix=f"wp8_{args.stage}_{cell.arm}",
        )
        log_dir = out_dir / cell.label
        print(f"=== {cell.label}: {len(samples)} problem(s)", flush=True)
        attempt: dict[str, Any] = {
            "cell": cell.label,
            "run_id": manifest.run_id,
            "started_utc": utc_now(),
        }
        try:
            log = inspect_eval(
                task,
                model=agent_model,
                log_dir=str(log_dir),
                display="plain",
                log_model_api=True,
                max_sandboxes=int(stage.get("max_sandboxes", 6)),
            )[0]
        except KeyboardInterrupt:
            attempt.update(status=INTERRUPTED)
            attempts.append(attempt)
            return False
        except Exception as error:  # a dead container or server, recorded
            attempt.update(status="error", error=repr(error)[:500])
            attempts.append(attempt)
            return True
        path = Path(log.location)
        spend = record_inspect_calls(log, ledger)
        samples_ = log.samples or []
        errored = sum(1 for sample in samples_ if sample.error)
        cancelled = str(log.status) == "cancelled" or any(
            sample.error and "cancelled" in str(sample.error.message)
            for sample in samples_
        )
        # A retried call is a RE-DRAWN turn. Counted so that no resampling can
        # hide; with request_timeout set, the count should stay at zero.
        model_events = [
            event
            for sample in samples_
            for event in sample.events or []
            if getattr(event, "event", "") == "model"
        ]
        retried = sum(1 for event in model_events if (event.retries or 0) > 0)
        # `event.retries` does not record inspect's own retry (B-30): a retry
        # shows up as two model events carrying the same request. Safe only
        # while the attempts it discarded generated nothing, which is checked
        # per sample rather than assumed.
        discarded = sum(
            discarded_turns(
                [
                    event
                    for event in sample.events or []
                    if getattr(event, "event", "") == "model"
                ]
            )
            for sample in samples_
        )
        longest = max(
            (event.working_time or 0.0 for event in model_events), default=0.0
        )
        # B-16: a trajectory that ran out of context, ended rather than errored.
        exhausted = [
            sample
            for sample in samples_
            if any(
                getattr(event, "event", "") == "model"
                and event.output is not None
                and event.output.stop_reason == "model_length"
                for event in sample.events or []
            )
        ]
        # Hosted arms: which upstream answered each call. A call answered by a
        # provider other than the pinned one is invalid (WP4 section 8), and
        # so is the cell that contains it. A call NO upstream answered -- it
        # failed at the transport, returned no body and generated nothing --
        # is not that, and does not invalidate the cell (B-30); its count is
        # kept in `served_providers` and `unanswered_calls` so the rate is
        # auditable rather than absorbed.
        pinned = (arm.get("hosted") or {}).get("provider")
        served = provider_tally(model_events) if pinned else {}
        mismatched = foreign_calls(served, pinned) if pinned else 0
        unanswered = served.get(UNANSWERED, 0)
        broken = provider_errors(model_events) if pinned else 0
        cost = sum(
            float(entry.get("cost_usd") or 0)
            for entry in (spend.get("by_account") or {}).values()
        )
        status = INTERRUPTED if cancelled else str(log.status)
        if status == "success" and (retried or discarded):
            status = REDRAWN  # B-17: unusable, counts as a failed attempt
        if status == "success" and mismatched:
            status = PROVIDER_MISMATCH
        if status == "success" and broken:
            status = PROVIDER_ERROR
        attempt.update(
            status=status,
            log_path=str(path.relative_to(REPO)),
            errored_samples=errored,
            retried_calls=retried,
            discarded_turn_calls=discarded,
            longest_call_seconds=round(longest, 1),
            context_exhausted_samples=len(exhausted),
            served_providers=served,
            provider_error_calls=broken,
            unanswered_calls=unanswered,
            cost_usd=round(cost, 6),
        )
        attempts.append(attempt)
        if cancelled:
            return False
        if status != "success":
            return True
        cells.append(
            {
                "cell": cell.label,
                "arm": cell.arm,
                "mode": cell.mode,
                "shard": cell.shard,
                "status": str(log.status),
                "log_path": str(path.relative_to(REPO)),
                "log_sha256": sha256_file(path) if path.is_file() else None,
                "samples": len(log.samples or []),
                "errored_samples": errored,
                "retried_calls": retried,
                "discarded_turn_calls": discarded,
                "longest_call_seconds": round(longest, 1),
                "context_exhausted_samples": len(exhausted),
                "context_exhausted_ids": [str(sample.id) for sample in exhausted],
                "problem_ids": [str(sample.id) for sample in samples],
                "calls": spend["calls"],
                "served_providers": served,
                "unanswered_calls": unanswered,
                "cost_usd": round(cost, 6),
            }
        )
        return True

    server = VllmServer(
        venv=REPO / agent["serving_env_venv"],
        model=str(agent["served"]),
        log_dir=out_dir / "serving",
        port=int(agent["port"]),
        extra_args=serving_args(REPO / agent["env_record"]),
    )
    if hosted_stage:
        import contextlib

        if not os.environ.get("OPENROUTER_API_KEY"):
            raise SystemExit("OPENROUTER_API_KEY is not set (source .env first)")
        server = contextlib.nullcontext()  # type: ignore[assignment]
    status = "failed"
    try:
        with server as handle:
            if handle is not None:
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
            # A failed cell gets its retry at once, inside the same server
            # process, up to `max_attempts`; then it is given up and listed.
            stopped = None
            while True:
                todo, _ = remaining(planned, attempts, max_attempts)
                if not todo:
                    break
                if stop_file.exists():
                    stopped = "stopped"
                    print(f"STOP file found; {len(todo)} cell(s) left", flush=True)
                    break
                if not run_cell(todo[0], policy):
                    stopped = INTERRUPTED
                    write_index("running")
                    print("interrupted; stopping after this cell", flush=True)
                    break
                write_index("running")
        missing = remaining(planned, attempts, max_attempts)[1]
        if stopped is not None:
            status = stopped
        else:
            status = "complete" if not missing else "complete_with_missing"
    finally:
        write_index(status)
        manifest.finalise("complete" if status.startswith("complete") else "failed")
    print(f"\nwrote {repo_relative(index_path)} ({status})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
