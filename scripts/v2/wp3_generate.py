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
    """Load `config/v2/wp3.yaml`."""
    import yaml

    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


def serving_args(record_path: Path, *, reasoning_parser: bool) -> tuple[str, ...]:
    """WP-ENV's recorded serving configuration, minus model, host and port.

    Read from the record rather than restated, so every condition is served by
    the configuration the battery proved serves this model. `reasoning_parser`
    drops `--reasoning-parser qwen3` for condition B, which is the manipulation:
    with the parser off the think text stays in `content`.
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
                        "split": split,
                        "seed": int(seed),
                    }
                )
    return out


def run_cell(
    cell: Mapping[str, Any],
    *,
    config: Mapping[str, Any],
    model: str,
    out_dir: Path,
    limit: int | None = None,
) -> dict[str, Any]:
    """Run one cell end to end and summarise its log. Counts and hashes only."""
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
    )
    log = logs[0]
    path = Path(log.location)
    return {
        "cell": label,
        **{key: cell[key] for key in ("condition", "split", "seed")},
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
    served = str(config["model"]["served"])
    out_dir = REPO_ROOT / str(config["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    port = int(config["model"]["port"])

    results: list[dict[str, Any]] = []
    # Grouped by parser setting, so the server is loaded once per setting rather
    # than once per cell: a 32B AWQ load is about 45 seconds and there is no
    # reason to pay it twelve times.
    for parser_on in (True, False):
        group = [c for c in wanted if c["reasoning_parser"] is parser_on]
        if not group:
            continue
        extra = serving_args(record_path, reasoning_parser=parser_on)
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
                        limit=args.limit,
                    )
                )
                write_json_atomic(
                    {
                        "generated_utc": utc_now(),
                        "model": served,
                        "cells": results,
                    },
                    out_dir / "generation.json",
                )

    print(json.dumps({"cells": results}, indent=2), flush=True)
    failed = [row for row in results if row["status"] != "success"]
    print(f"\n{len(results)} cell(s), {len(failed)} not successful", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
