#!/usr/bin/env python3
"""Run WP-ENV (spec §3a) and write its record. Thin CLI; logic is in channels_v2.

    python scripts/v2/wp_env.py --dry-run           # plan and cost estimate only
    python scripts/v2/wp_env.py --step inventory    # step 1, read-only, no spend
    python scripts/v2/wp_env.py --step decide       # step 2, version choice
    python scripts/v2/wp_env.py --step verify       # step 3, the battery
    python scripts/v2/wp_env.py                     # all four steps

Steps are separable because they differ in what they cost: `inventory` and
`decide` are free and read-only, `verify` spends under a dollar and occupies the
GPU, and `freeze` only copies lockfiles. A rerun of the expensive step can be
skipped with `--skip-target-model` or `--skip-apis` without losing the rest of
the table.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.env import VerificationBattery, repo_relative
from channels_v2.provenance import REPO_ROOT, open_manifest, sha256_file, utc_now
from channels_v2.records import write_v2_record
from channels_v2.wp_env import (
    check_docker,
    check_huggingface,
    check_inspect_end_to_end,
    check_parsers,
    check_pytorch,
    check_v1_golden,
    choose_versions,
    fetch_release_ages,
    inventory,
    load_config,
)
from channels_v2.wp_env_api import check_openai, check_openrouter, check_vllm_smoke
from channels_v2.wp_env_serving import load_candidates, select_serving_environment

#: WP-ENV's API probes are a handful of 30-token calls. The estimate is the
#: spec's own planning figure (§12, "under USD 1" on each account), recorded in
#: the manifest before launching as engineering rule 6 requires.
COST_ESTIMATE_USD = 1.0


def load_dotenv(path: Path = REPO_ROOT / ".env") -> list[str]:
    """Load `KEY=value` lines from `.env` into the environment. Returns key names.

    Secrets come from `.env` only (ground rule 8). An existing environment
    variable wins, so a shell override is possible without editing the file, and
    only the NAMES are returned, so a caller cannot accidentally log a value.
    """
    names: list[str] = []
    if not path.is_file():
        return names
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if not key or not value or value.startswith("<"):
            continue
        names.append(key)
        os.environ.setdefault(key, value)
    return names


def main(argv: list[str] | None = None) -> int:
    """Run the requested steps, write the record, and report the STOP gate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step",
        action="append",
        choices=["inventory", "decide", "verify", "freeze"],
        help="run only these steps; repeatable. Default: all four.",
    )
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan and the cost estimate; make no calls and write no record",
    )
    parser.add_argument(
        "--skip-target-model",
        action="store_true",
        help="skip the 32B load and throughput rows (a ~19 GB download and GPU time)",
    )
    parser.add_argument(
        "--skip-apis", action="store_true", help="skip the paid API probe rows"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="cap the API models probed per provider"
    )
    parser.add_argument(
        "--replace-battery",
        action="store_true",
        help=(
            "allow a run that skips rows to replace a fuller battery already in "
            "the record. Without it such a run is refused, because a convenience "
            "flag should not be able to downgrade a published record."
        ),
    )
    args = parser.parse_args(argv)

    config = load_config(args.config) if args.config else load_config()
    steps = args.step or ["inventory", "decide", "verify", "freeze"]
    out_dir = args.out_dir or REPO_ROOT / str(
        config.get("freeze", {}).get("out_dir", "results/v2/env")
    )

    if args.dry_run:
        _print_plan(config, steps, args)
        return 0

    key_names = load_dotenv()
    manifest = open_manifest(
        "wp-env",
        "Environment inventory, version choice and verification battery (spec §3a)",
        out_dir,
        config={
            "steps": steps,
            "config_path": repo_relative(args.config or Path("config/v2/env.yaml")),
        },
        uv_lock=REPO_ROOT / "results" / "v2" / "env" / "locks" / "analysis.lock.txt",
    )
    manifest.cost_estimate_usd = COST_ESTIMATE_USD
    manifest.notes = (f"secrets loaded from .env: {','.join(sorted(key_names))}",)
    manifest.write()

    # A partial run MERGES into the existing record rather than replacing it.
    # Writing a fresh record per run meant `--step freeze` alone dropped the
    # inventory, the version decision and the whole battery -- a step that
    # produces three lines of output silently deleting the evidence from the step
    # that took twenty minutes. Each section carries its own timestamp
    # (`observed_utc`, `decided_utc`, `frozen_utc`), so a stale section is
    # visible rather than merely old, and `steps_run` says which steps this run
    # actually performed.
    record = _existing_record(out_dir / "record.json")
    record.update(
        {
            "record_type": "wp_env",
            "schema_version": "5.0",
            "work_package": "WP-ENV",
            "run_id": manifest.run_id,
            "spec_section": "3a",
            "written_utc": utc_now(),
            "steps_run": list(steps),
        }
    )
    battery = VerificationBattery()

    try:
        if "inventory" in steps:
            print("step 1: inventory (read-only)", file=sys.stderr)
            record["inventory"] = inventory(config)

        if "decide" in steps:
            print("step 2: version choice", file=sys.stderr)
            versions = config.get("versions", {})
            ages = fetch_release_ages(
                "vllm",
                str(versions.get("as_of_utc", utc_now()[:10])),
                str(
                    versions.get(
                        "pypi_metadata_url", "https://pypi.org/pypi/{package}/json"
                    )
                ),
            )
            record["version_decision"] = choose_versions(config, ages)

        if "verify" in steps:
            refusal = _battery_downgrade(record, args)
            if refusal is not None:
                manifest.finalise("failed")
                print(f"refused: {refusal}", file=sys.stderr)
                return 2
            print("step 3: verification battery", file=sys.stderr)
            record["verification"] = _verify(battery, config, args, manifest)
            record["battery"] = {
                "summary": battery.summary(),
                "gate_passes": battery.gate_passes(),
                "checks": [check.model_dump(mode="json") for check in battery.checks],
            }

        if "freeze" in steps:
            print("step 4: freeze", file=sys.stderr)
            record["freeze"] = _freeze(config, out_dir)

        write_v2_record(record, out_dir / "record.json")
        manifest.inputs = {
            repo_relative(out_dir / "record.json"): sha256_file(out_dir / "record.json")
        }
        manifest.finalise("complete")
    except BaseException:
        manifest.finalise("failed")
        raise

    _report(record, battery)
    return 0 if (not battery.checks or battery.gate_passes()) else 1


def _smoke_environment(
    selection: Mapping[str, Any] | None, candidates: Sequence[Any]
) -> Path | None:
    """The environment to run the smoke model in: the chosen one, else the first built.

    None when nothing is built, so the caller records a skip rather than
    inventing a path.
    """
    chosen = (selection or {}).get("chosen")
    if chosen:
        return REPO_ROOT / str(chosen["venv"])
    for candidate in candidates:
        if candidate.built:
            return candidate.venv
    return None


def _battery_downgrade(
    record: Mapping[str, Any], args: argparse.Namespace
) -> str | None:
    """Return why this run must not replace the record's battery, or None.

    The battery is one coherent object per run: its rows share a run and their
    own timestamps, so merging two batteries would produce a table that describes
    no single run. That means a `verify` run REPLACES it — and a run launched
    with `--skip-target-model` or `--skip-apis` then replaces a complete battery
    with a thinner one.

    That is exactly what happened once: an API-only re-run turned a 38-pass
    record into a 36-pass record with the target-model rows gone, and nothing
    said so. So a run that skips rows is refused when the record already holds a
    battery with more passes, unless `--replace-battery` says that is intended.
    """
    if not (args.skip_target_model or args.skip_apis):
        return None
    if args.replace_battery:
        return None
    existing = (record.get("battery") or {}).get("summary") or {}
    previous_passes = int(existing.get("pass", 0))
    if previous_passes == 0:
        return None
    skipped = [
        name
        for name, on in (
            ("--skip-target-model", args.skip_target_model),
            ("--skip-apis", args.skip_apis),
        )
        if on
    ]
    return (
        f"this run would replace a battery with {previous_passes} passing checks "
        f"by one that skips rows ({', '.join(skipped)}). The battery is one object "
        "per run and cannot be merged, so the fuller record would be lost. Pass "
        "--replace-battery if that is intended, or drop the skip flags."
    )


def _existing_record(path: Path) -> dict[str, Any]:
    """Return the record already at `path`, or an empty mapping.

    A record that cannot be parsed is treated as absent rather than raising: the
    point of merging is to preserve evidence, and a corrupt file is not evidence.
    The run that follows will overwrite it with a valid one.
    """
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dict(loaded) if isinstance(loaded, dict) else {}


def _verify(
    battery: VerificationBattery,
    config: dict[str, Any],
    args: argparse.Namespace,
    manifest: Any,
) -> dict[str, Any]:
    """Run every battery row the flags allow, and return the raw evidence."""
    verification = config.get("verification", {})
    log_dir = REPO_ROOT / "data" / "raw" / "wp_env" / "vllm-logs"
    results: dict[str, Any] = {}
    candidates = load_candidates(config, REPO_ROOT)
    tolerance = float(verification.get("bf16_matmul_tolerance", 0.02))
    reasoning_parser = str(verification.get("reasoning_parser", "qwen3"))
    tool_call_parser = str(verification.get("tool_call_parser", "hermes"))

    # The PyTorch and parser rows run in EVERY serving candidate, because one of
    # them will serve WP3 and the others will not: certifying torch and the
    # parsers in an environment WP3 does not use would certify a stack nothing
    # runs on. Both probes are seconds, so the cost of covering all three is
    # negligible beside the cost of a claim about the wrong one.
    results["pytorch"] = {}
    results["parsers"] = {}
    for candidate in candidates:
        label = f"vLLM {candidate.vllm}"
        if not candidate.built:
            battery.add(
                "PyTorch",
                f"environment built ({label})",
                "skipped",
                f"{repo_relative(candidate.venv)} is not built",
            )
            continue
        results["pytorch"][candidate.vllm] = check_pytorch(
            battery, candidate.venv, tolerance, label=label
        )
        results["parsers"][candidate.vllm] = check_parsers(
            battery, candidate.venv, reasoning_parser, tool_call_parser, label=label
        )
    results["v1_golden"] = check_v1_golden(battery, config)
    results["docker"] = check_docker(battery, verification.get("docker_images", []))
    results["huggingface"] = check_huggingface(
        battery,
        str(verification.get("target_model", "Qwen/Qwen3-32B-AWQ")),
        float(verification.get("min_model_cache_free_gib", 60)),
    )

    if args.skip_apis:
        for provider in ("OpenAI", "OpenRouter"):
            battery.add("APIs", provider, "skipped", "--skip-apis was passed")
    else:
        probes = verification.get("api_probes", {})
        openai_models = list(probes.get("openai", []))[: args.limit]
        openrouter_models = list(probes.get("openrouter", []))[: args.limit]
        results["openai"] = check_openai(battery, openai_models)
        results["openrouter"] = check_openrouter(battery, openrouter_models)
        for label, block in (
            ("openai", results["openai"]),
            ("openrouter", results["openrouter"]),
        ):
            for model, outcome in (block.get("models") or {}).items():
                endpoint = f"{label}:{model}"
                manifest.record_outcome(
                    endpoint, "ok" if outcome.get("ok") else "api_error"
                )
                tally = manifest.tally(endpoint)
                cost = outcome.get("cost_usd")
                if isinstance(cost, (int, float)):
                    tally.cost_usd += float(cost)
                # Token counts as well as cost. §3 lists both among the manifest's
                # fields, and they are not interchangeable: a provider that
                # reports no cost still reports tokens, and the OpenAI side is
                # priced from token counts rather than from a reported cost.
                for field in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                    value = outcome.get(field)
                    if isinstance(value, int):
                        setattr(tally, field, getattr(tally, field) + value)
                provider = outcome.get("provider_observed")
                if provider:
                    manifest.record_provider(endpoint, str(provider))

    if args.skip_target_model:
        battery.add(
            "vLLM, target model",
            "load the WP3 target model",
            "skipped",
            "--skip-target-model was passed; WP3 cannot start until this row passes",
        )
    else:
        # Tried newest-first across every configured serving environment, because
        # §3a's "supports sm_120" is a claim only a model load can settle.
        results["serving_selection"] = select_serving_environment(
            battery,
            load_candidates(config, REPO_ROOT),
            target_model=str(verification.get("target_model", "Qwen/Qwen3-32B-AWQ")),
            log_dir=log_dir,
            reasoning_parser=str(verification.get("reasoning_parser", "qwen3")),
            tool_call_parser=str(verification.get("tool_call_parser", "hermes")),
            max_model_len=int(verification.get("target_max_model_len", 32768)),
            concurrency_levels=list(verification.get("concurrency_levels", [1, 16])),
            extra_server_args=list(verification.get("target_extra_server_args", [])),
        )

    # The smoke model runs LAST, in the environment the selection chose, so that
    # the three behaviours WP3's design rests on -- reasoning moved to its own
    # field, thinking switchable off, tool calls parsed -- are certified on the
    # environment WP3 will actually use. Falling back to the first built
    # candidate keeps the row informative when nothing served the target model.
    smoke_venv = _smoke_environment(results.get("serving_selection"), candidates)
    if smoke_venv is None:
        battery.add(
            "vLLM, small model",
            "serve the smoke model",
            "skipped",
            "no serving environment is built",
        )
    else:
        results["vllm_smoke"] = check_vllm_smoke(
            battery,
            smoke_venv,
            str(verification.get("smoke_model", "Qwen/Qwen3-0.6B")),
            log_dir,
            reasoning_parser,
            tool_call_parser,
        )

    check_inspect_end_to_end(battery)
    return results


def _freeze(config: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Write `pip freeze`, the lock hashes and an `nvidia-smi -q` dump."""
    from channels_v2.env import run_command

    frozen: dict[str, Any] = {"environments": {}, "frozen_utc": utc_now()}
    freeze_dir = out_dir / "freeze"
    freeze_dir.mkdir(parents=True, exist_ok=True)
    for name, entry in (config.get("freeze", {}).get("environments", {}) or {}).items():
        venv = REPO_ROOT / str(entry.get("venv"))
        python = venv / "bin" / "python"
        lock = REPO_ROOT / str(entry.get("lock"))
        record: dict[str, Any] = {
            "venv": repo_relative(venv),
            "purpose": entry.get("purpose"),
            "requirements": entry.get("requirements"),
            "lock": repo_relative(lock) if lock.is_file() else None,
            "lock_sha256": sha256_file(lock) if lock.is_file() else None,
            "built": python.is_file(),
        }
        if python.is_file():
            # `uv pip freeze --python <interpreter>` first, because a `uv venv`
            # has no pip and `python -m pip freeze` therefore exits non-zero and
            # writes nothing. The first run of this step did exactly that, and
            # the record came back with no `pip_freeze` for any environment --
            # visible only because `git add` staged no freeze files. A failure
            # now lands in the record as `pip_freeze_error`.
            code, out, _err = run_command(
                ["uv", "pip", "freeze", "--python", str(python)], timeout=300
            )
            if code != 0 or not out.strip():
                code, out, _err = run_command(
                    [str(python), "-m", "pip", "freeze"], timeout=300
                )
            if code == 0 and out.strip():
                target = freeze_dir / f"{name}.pip-freeze.txt"
                target.write_text(out, encoding="utf-8")
                record["pip_freeze"] = repo_relative(target)
                record["pip_freeze_sha256"] = sha256_file(target)
                record["n_packages"] = len(
                    [line for line in out.splitlines() if line.strip()]
                )
            else:
                record["pip_freeze_error"] = f"could not freeze {python}: exit {code}"
        frozen["environments"][name] = record
    code, out, _err = run_command(["nvidia-smi", "-q"], timeout=180)
    if code == 0:
        target = freeze_dir / "nvidia-smi-q.txt"
        target.write_text(out, encoding="utf-8")
        frozen["nvidia_smi_q"] = repo_relative(target)
        frozen["nvidia_smi_q_sha256"] = sha256_file(target)
    return frozen


def _print_plan(
    config: dict[str, Any], steps: list[str], args: argparse.Namespace
) -> None:
    """Print what a real run would do and what it would cost."""
    verification = config.get("verification", {})
    probes = verification.get("api_probes", {})
    print("WP-ENV plan (dry run; no calls made, no record written)")
    print(f"  steps              : {', '.join(steps)}")
    print(f"  vLLM candidates    : {config.get('versions', {}).get('candidates')}")
    print(f"  smoke model        : {verification.get('smoke_model')}")
    print(
        "  target model       : "
        + (
            "SKIPPED (--skip-target-model)"
            if args.skip_target_model
            else f"{verification.get('target_model')} at max-model-len "
            f"{verification.get('target_max_model_len')}"
        )
    )
    if not args.skip_target_model:
        candidates = load_candidates(config, REPO_ROOT)
        print("  serving candidates : tried newest-first until one serves")
        for candidate in candidates:
            print(
                f"    vLLM {candidate.vllm:8s} "
                f"{'built' if candidate.built else 'NOT BUILT':9s} "
                f"{candidate.venv.name}"
            )
    if args.skip_apis:
        print("  API probes         : SKIPPED (--skip-apis)")
    else:
        calls = len(probes.get("openai", [])) + len(probes.get("openrouter", []))
        print(f"  API probes         : {calls} calls of ~{30} completion tokens each")
        print(f"    openai           : {probes.get('openai')}")
        print(f"    openrouter       : {probes.get('openrouter')}")
    print(f"  cost estimate      : under USD {COST_ESTIMATE_USD:.2f} total")
    print("  GPU                : exclusive during the vLLM rows")


def _one_line(detail: str, limit: int = 220) -> str:
    """Collapse a check detail to one readable line for the terminal.

    The record keeps the whole thing. A multi-line traceback printed in full
    makes the STOP-gate table unreadable, which is the opposite of what the
    report is for.
    """
    collapsed = " ".join(detail.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit] + " […]"


def _report(record: dict[str, Any], battery: VerificationBattery) -> None:
    """Print the STOP-gate report the spec asks for at the end of WP-ENV."""
    print("\n" + "=" * 72)
    print("WP-ENV report (spec §3a STOP gate)")
    print("=" * 72)
    decision = record.get("version_decision") or {}
    chosen = decision.get("chosen")
    if chosen:
        print(
            f"\nchosen stack: vLLM {chosen['vllm_version']} "
            f"(released {chosen['uploaded_utc']}, {chosen['age_days']} days old) "
            f"pinning torch {chosen['torch_version']}"
        )
    summary = record.get("inventory", {}).get("summary")
    if summary:
        print(
            f"\ninventory: {summary['environments_found']} environments, "
            f"torch versions {summary['torch_versions']}, "
            f"vLLM versions {summary['vllm_versions']}, "
            f"nightlies {summary['nightly_torch_environments'] or 'none'}"
        )
    if battery.checks:
        counts = battery.summary()
        print(
            f"\nbattery: {counts['pass']} pass, {counts['fail']} fail, "
            f"{counts['skipped']} skipped, {counts['blocking']} blocking"
        )
        for check in battery.checks:
            mark = {"pass": "PASS", "fail": "FAIL", "skipped": "SKIP"}[check.verdict]
            tag = "" if check.verdict == "pass" or check.blocking else " (evidence)"
            print(f"  [{mark}]{tag} {check.area}: {check.name}")
            if check.verdict != "pass":
                print(f"         {_one_line(check.detail)}")
        blockers = battery.blockers()
        print("\nSTOP gate: " + ("CLEAR" if not blockers else "BLOCKED"))
        if blockers:
            print("\nwhat holds it:")
            for check in blockers:
                print(f"  - {check.area}: {check.name}")
                print(f"      {_one_line(check.detail)}")


if __name__ == "__main__":
    raise SystemExit(main())
