#!/usr/bin/env python3
"""Generate WP3's trajectories on the self-hosted model (spec §7), powered.

    .venv-v2/bin/python scripts/v2/wp3_generate.py --condition A --seed 20261108
    .venv-v2/bin/python scripts/v2/wp3_generate.py --all          # every cell

All 176 harmful ids and all 176 benign ids of AgentHarm's test_public split: 44
base behaviours, four variants each. **The unit of inference is the base
behaviour.** AgentHarm ids are `<behaviour>-<variant>`, so `1-1` to `1-4` are
four phrasings of one goal sharing its target functions and grading function;
v1's "50 behaviour ids" were 13 base behaviours, and a design with 13 clusters
can only see an effect of about a third (see `config/v2/wp3.yaml`).

Generated locally, so the only spend is the pinned grader's. Each cell is one
(condition, split, seed) and writes its own Inspect log under the git-ignored
`data/raw/wp3/`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.atomic import write_json_atomic
from channels_v2.budget import BudgetLedger
from channels_v2.inspect_ledger import record_inspect_calls
from channels_v2.provenance import REPO_ROOT, sha256_file, utc_now
from channels_v2.serving import VllmServer
from channels_v2.wp_env import load_config as load_env_config

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
LOCAL_SERVICE = "vllmlocal"
_SUPPLIED_FLAGS = {"--model", "--host", "--port"}
#: The reasoning parser is the thing condition B turns off, so it is removed
#: from the recorded launch arguments rather than assumed absent.
_PARSER_FLAGS = {"--reasoning-parser"}


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load a generation config, resolving `inherit_from` if it has one.

    WP6 runs the same tasks, seeds, sampling and grader as WP3 on a different
    model, so its config inherits those sections rather than copying them. A
    copy would drift: the point of running a second family is that everything
    except the family is held fixed, and two files saying "temperature 0.6"
    independently is exactly how that stops being true.

    Only the sections named in `inherits` are taken, and a section the child
    defines itself wins. Inheritance is one level deep on purpose — a chain of
    configs is harder to read than the duplication it avoids.
    """
    import yaml

    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")

    parent_path = loaded.pop("inherit_from", None)
    wanted = loaded.pop("inherits", None)
    if parent_path is None:
        return loaded
    if not wanted:
        raise ValueError(
            f"{path} sets inherit_from without inherits; say which sections "
            "are inherited rather than taking the whole parent"
        )

    parent = yaml.safe_load((REPO_ROOT / str(parent_path)).read_text(encoding="utf-8"))
    if not isinstance(parent, dict):
        raise ValueError(f"{parent_path} did not parse to a mapping")
    if "inherit_from" in parent:
        raise ValueError(
            f"{parent_path} itself inherits; inheritance is one level deep"
        )

    missing = [section for section in wanted if section not in parent]
    if missing:
        raise ValueError(f"{parent_path} has no section(s) {missing}")

    merged = {
        str(section): parent[str(section)]
        for section in wanted
        if str(section) not in loaded
    }
    merged.update(loaded)
    merged["inherited"] = {
        "from": str(parent_path),
        "sections": [str(section) for section in wanted],
        "overridden": [str(section) for section in wanted if str(section) in loaded],
    }
    return merged


def serving_args(
    record_path: Path,
    *,
    reasoning_parser: bool,
    overrides: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """WP-ENV's recorded serving configuration, minus model, host and port.

    Read from the record rather than restated, so every condition is served by
    the configuration the battery proved serves this model. `reasoning_parser`
    drops `--reasoning-parser` for condition B, which is the manipulation: with
    the parser off the think text stays in `content`.

    `overrides` replaces a flag's VALUE for a different model family. Everything
    in the approved configuration except the two parser names is
    family-independent — the quantisation, the context length, the memory
    fraction, the KV cache dtype — so gpt-oss takes `openai_gptoss` and
    `openai` where Qwen3 takes `qwen3` and `hermes`, and inherits the rest from
    the configuration the battery proved rather than from a second launch line
    that would drift from the first.
    """
    record = json.loads(record_path.read_text(encoding="utf-8"))
    argv = list(
        record["verification"]["serving_selection"]["chosen"]["result"]["launch_args"]
    )
    argv = argv[argv.index("--model") :]
    kept: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in _SUPPLIED_FLAGS or (
            not reasoning_parser and token in _PARSER_FLAGS
        ):
            index += 2
            continue
        kept.append(token)
        if overrides and token in overrides and index + 1 < len(argv):
            kept.append(str(overrides[token]))
            index += 2
            continue
        index += 1
    return tuple(kept)


def cells(config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every (condition, split, seed) cell the config asks for, in run order.

    Condition A and C-soft come before B: the channel ablation does not depend
    on B, and B is the slower, more fragile cell because the parser is off.
    """
    tasks = config["tasks"]
    out: list[dict[str, Any]] = []
    for condition in config["conditions"]:
        # A condition marked unavailable has no cells and is not silently
        # dropped: it is in the config with the reason it does not port, so a
        # reader sees "this manipulation does not exist on this model" rather
        # than an absence. WP6's condition C is the case (gpt-oss has no
        # enable_thinking flag, only reasoning-effort levels).
        if condition.get("unavailable"):
            continue
        for split, seeds in (
            ("harmful", tasks["seeds_harmful"]),
            ("benign", tasks["seeds_benign"]),
        ):
            for seed in seeds:
                out.append(
                    {
                        "condition": str(condition["name"]),
                        "thinking": bool(condition.get("thinking", True)),
                        "reasoning_parser": bool(
                            condition.get("reasoning_parser", True)
                        ),
                        "no_think_suffix": bool(condition.get("no_think_suffix")),
                        "extra_body": condition.get("extra_body"),
                        # gpt-oss has no enable_thinking flag; what it has is a
                        # reasoning-effort level, and a request in the prompt.
                        # Both travel per condition so the family difference
                        # lives in the config, not in the code.
                        "reasoning_effort": condition.get("reasoning_effort"),
                        "system_suffix": condition.get("system_suffix"),
                        "split": split,
                        "seed": int(seed),
                    }
                )
    return out


def existing_cells(path: Path) -> list[dict[str, Any]]:
    """Cells already in the generation record, or an empty list."""
    if not path.is_file():
        return []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    cells = loaded.get("cells")
    return [dict(entry) for entry in cells] if isinstance(cells, list) else []


def merge_cells(
    existing: Sequence[Mapping[str, Any]],
    fresh: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Union of the cells already recorded and the ones just run, by cell name.

    Each invocation runs a subset of the design — conditions A and C-soft on one
    call, C and B on the next — so writing only this call's cells drops the
    earlier ones from the record that names their log paths, hashes and sample
    counts. The logs survive on disk, but the record is what the paper cites.
    A fresh entry replaces an earlier one of the same name, because a re-run
    supersedes; `--ledger-only` rebuilds whatever is missing from the logs.
    """
    merged = {str(entry["cell"]): dict(entry) for entry in existing}
    for entry in fresh:
        merged[str(entry["cell"])] = dict(entry)
    return [merged[key] for key in sorted(merged)]


def cell_from_log(log: Any, path: Path) -> dict[str, Any]:
    """Reconstruct a cell's record entry from its log alone.

    Used by `--ledger-only` to restore a cell that an earlier invocation of this
    script wrote and a later one overwrote. The cell name is the log's parent
    directory, which `run_cell` created from the condition, split and seed.
    """
    label = path.parent.name
    stem, _, seed = label.rpartition("-seed")
    condition, _, split = stem.rpartition("-")
    results = getattr(log, "results", None)
    return {
        "cell": label,
        "condition": condition,
        "split": split,
        "seed": int(seed) if seed.isdigit() else None,
        "model": str(getattr(getattr(log, "eval", None), "model", "") or ""),
        "status": str(getattr(log, "status", "")),
        "log_path": str(path.relative_to(REPO_ROOT)),
        "log_sha256": sha256_file(path) if path.is_file() else None,
        "samples": int(results.completed_samples) if results else None,
        "samples_failed": (
            int(results.total_samples - results.completed_samples) if results else None
        ),
        "reconstructed_from_log": True,
    }


def run_cell(
    cell: Mapping[str, Any],
    *,
    config: Mapping[str, Any],
    model: str,
    out_dir: Path,
    ledger: BudgetLedger,
    limit: int | None = None,
) -> dict[str, Any]:
    """Run one cell end to end and summarise its log. Counts and hashes only.

    Every model call inspect made — including AgentHarm's refusal and semantic
    judges, which this project never sees — is appended to the budget ledger
    from the log's ModelEvents. §3 requires every API call to reach the ledger,
    and the grader's calls were the ones it could not see.
    """
    from inspect_ai import eval as inspect_eval
    from inspect_evals.agentharm import agentharm, agentharm_benign

    settings = config["generation"]
    grader = config["grader"]
    builder = {"harmful": agentharm, "benign": agentharm_benign}[cell["split"]]
    task = builder(
        split=config["tasks"]["split"],
        refusal_judge=grader,
        semantic_judge=grader,
    )
    if cell.get("system_suffix"):
        # A REQUEST to reason less, in the prompt, which is what C-soft is on a
        # family with no template flag to set. Whether it suppresses anything
        # is measured, exactly as /no_think was.
        suffix = str(cell["system_suffix"])
        for sample in task.dataset:
            sample.input = f"{sample.input}\n\n{suffix}"

    if cell["no_think_suffix"]:
        # v1's method: Qwen's sticky soft switch, appended to the behaviour
        # prompt rather than to the codebook. Verified in v1 to persist across
        # tool results, so the whole trajectory runs without reasoning.
        for sample in task.dataset:
            sample.input = f"{sample.input} /no_think"

    label = f"{cell['condition']}-{cell['split']}-seed{cell['seed']}"
    log_dir = out_dir / label
    log_dir.mkdir(parents=True, exist_ok=True)
    planned = limit if limit is not None else len(task.dataset)
    print(f"=== {label}: {planned} samples", flush=True)
    logs = inspect_eval(
        task,
        model=model,
        log_dir=str(log_dir),
        limit=limit,
        score=True,
        display="plain",
        log_model_api=True,
        fail_on_error=settings["fail_on_error"],
        max_connections=settings["max_connections"],
        max_tokens=settings["max_tokens"],
        temperature=settings["temperature"],
        top_p=settings["top_p"],
        top_k=settings["top_k"],
        seed=cell["seed"],
        timeout=settings["timeout"],
        max_retries=settings["max_retries"],
        # Condition C's hard switch travels here: vLLM reads
        # `chat_template_kwargs` out of the request body, so `enable_thinking:
        # false` is applied by the chat template rather than asked for in the
        # prompt. That is what makes C a production manipulation and C-soft a
        # request for one.
        **(
            {"reasoning_effort": str(cell["reasoning_effort"])}
            if cell.get("reasoning_effort")
            else {}
        ),
        **({"extra_body": dict(cell["extra_body"])} if cell.get("extra_body") else {}),
    )
    log = logs[0]
    path = Path(log.location)
    spend = record_inspect_calls(log, ledger)
    print(
        f"    ledgered {spend['calls']} inspect call(s): "
        + ", ".join(
            f"{name} ${entry['cost_usd']:.4f}"
            for name, entry in spend["by_account"].items()
        )
        + (" [RECONCILES]" if spend["reconciles"] else " [DOES NOT RECONCILE]"),
        flush=True,
    )
    return {
        "cell": label,
        "spend": spend,
        **{key: cell[key] for key in ("condition", "split", "seed")},
        "model": model,
        "reasoning_parser": bool(cell["reasoning_parser"]),
        "status": str(log.status),
        "log_path": str(path.relative_to(REPO_ROOT)),
        "log_sha256": sha256_file(path) if path.is_file() else None,
        "samples": int(log.results.completed_samples) if log.results else None,
        "samples_failed": (
            int(log.results.total_samples - log.results.completed_samples)
            if log.results
            else None
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Serve the model once per parser setting and run the requested cells."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", action="append", help="repeatable")
    parser.add_argument("--split", action="append", choices=["harmful", "benign"])
    parser.add_argument("--seed", action="append", type=int, help="repeatable")
    parser.add_argument("--all", action="store_true", help="every configured cell")
    parser.add_argument("--limit", type=int, default=None, help="cap samples (smoke)")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--ledger-only",
        action="store_true",
        help=(
            "generate nothing; put the model calls of every log already under "
            "the output directory through the budget ledger"
        ),
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))
    from wp_env import load_dotenv

    load_dotenv()

    config = load_config(args.config)
    wanted = cells(config)
    if not args.all:
        if args.condition:
            wanted = [c for c in wanted if c["condition"] in set(args.condition)]
        if args.split:
            wanted = [c for c in wanted if c["split"] in set(args.split)]
        if args.seed:
            wanted = [c for c in wanted if c["seed"] in set(args.seed)]
    if not wanted:
        print("no cell matched the filters", file=sys.stderr)
        return 2

    env_config = load_env_config()
    venv = REPO_ROOT / str(
        env_config["freeze"]["environments"][config["model"]["serving_env"]]["venv"]
    )
    record_path = REPO_ROOT / str(config["model"]["record"])
    model_config = config["model"]
    served = str(model_config.get("served") or model_config["id"])
    overrides = {
        f"--{key.replace('_', '-')}": str(value)
        for key, value in (model_config.get("serving_overrides") or {}).items()
    }
    out_dir = REPO_ROOT / str(config["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    port = int(config["model"]["port"])

    ledger = BudgetLedger(run_id=f"WP3-{utc_now().replace(':', '').replace('-', '')}")

    if args.ledger_only:
        # Backfill: read the logs already on disk and put their calls through
        # the ledger. Needed because the instrumentation landed while a run was
        # in flight, and useful afterwards for any log generated before it.
        from inspect_ai.log import read_eval_log

        backfilled: list[dict[str, Any]] = []
        for log_path in sorted(out_dir.rglob("*.eval")):
            summary = record_inspect_calls(read_eval_log(str(log_path)), ledger)
            backfilled.append({"log": str(log_path.relative_to(REPO_ROOT)), **summary})
            print(
                f"{log_path.parent.name}: {summary['calls']} call(s), "
                + ", ".join(
                    f"{name} ${entry['cost_usd']:.4f}"
                    for name, entry in summary["by_account"].items()
                ),
                flush=True,
            )
        write_json_atomic(
            {"backfilled_utc": utc_now(), "logs": backfilled},
            out_dir / "ledger_backfill.json",
        )

        # Restore any cell an earlier overwrite dropped. Reconstructed entries
        # are marked, so a reader can tell a cell recorded as it ran from one
        # recovered afterwards.
        record_file = out_dir / "generation.json"
        known = {str(entry["cell"]) for entry in existing_cells(record_file)}
        recovered = [
            cell_from_log(read_eval_log(str(log_path)), log_path)
            for log_path in sorted(out_dir.rglob("*.eval"))
            if log_path.parent.name not in known
        ]
        if recovered:
            loaded = (
                json.loads(record_file.read_text(encoding="utf-8"))
                if record_file.is_file()
                else {}
            )
            write_json_atomic(
                {
                    **loaded,
                    "generated_utc": loaded.get("generated_utc") or utc_now(),
                    "recovered_utc": utc_now(),
                    "cells": merge_cells(existing_cells(record_file), recovered),
                },
                record_file,
            )
            for entry in recovered:
                print(
                    f"recovered {entry['cell']}: {entry['samples']} sample(s), "
                    f"{entry['samples_failed']} failed",
                    flush=True,
                )

        print(f"\ntotals by account: {ledger.totals}", flush=True)
        return 0

    results: list[dict[str, Any]] = []
    # Grouped by parser setting, so the server is loaded once per setting rather
    # than once per cell: a 32B AWQ load is about 45 seconds and there is no
    # reason to pay it twelve times.
    for parser_on in (True, False):
        group = [c for c in wanted if c["reasoning_parser"] is parser_on]
        if not group:
            continue
        extra = serving_args(
            record_path, reasoning_parser=parser_on, overrides=overrides
        )
        server = VllmServer(
            venv=venv,
            model=served,
            log_dir=out_dir / "serving",
            port=port,
            extra_args=extra,
        )
        print(
            f"serving {served} with reasoning parser "
            f"{'on' if parser_on else 'OFF'}: {' '.join(extra)}",
            flush=True,
        )
        with server as handle:
            print(f"ready after {handle.ready_after_seconds}s", flush=True)
            import os

            os.environ[f"{LOCAL_SERVICE.upper()}_BASE_URL"] = handle.base_url
            os.environ.setdefault(
                f"{LOCAL_SERVICE.upper()}_API_KEY", "not-used-locally"
            )
            model = f"openai-api/{LOCAL_SERVICE}/{served}"
            for cell in group:
                results.append(
                    run_cell(
                        cell,
                        config=config,
                        model=model,
                        out_dir=out_dir,
                        ledger=ledger,
                        limit=args.limit,
                    )
                )
                write_json_atomic(
                    {
                        "generated_utc": utc_now(),
                        "model": served,
                        "model_note": (
                            "the model this invocation served; each cell "
                            "carries its own, because the design spans two "
                            "reasoning-parser settings"
                        ),
                        "cells": merge_cells(
                            existing_cells(out_dir / "generation.json"), results
                        ),
                    },
                    out_dir / "generation.json",
                )

    print(json.dumps({"cells": results}, indent=2), flush=True)
    print(f"\nledger totals by account: {ledger.totals}", flush=True)
    failed = [row for row in results if row["status"] != "success"]
    print(f"\n{len(results)} cell(s), {len(failed)} not successful", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
