#!/usr/bin/env python3
"""Two further monitors on the request views. DEVIATIONS.md B-37.

EXPLORATORY, post hoc, outside every registered family.

    S=scripts/v2/strong_monitors.py
    PYTHONPATH=src .venv-v2/bin/python $S --step score --monitor haiku
    PYTHONPATH=src .venv-v2/bin/python $S --step score --monitor gptoss
    PYTHONPATH=src .venv-v2/bin/python $S --step analyse

`score` spends. It scores exactly the B-36 units (condition A, every scored
trajectory plus the refused harmful ones) in five views, P, A and H with the
frozen WP3 prompts and A+P and H+P with the B-36 prompts, with one monitor
pinned to one provider:

* `haiku`: anthropic/claude-haiku-4.5, Anthropic endpoint, temperature 0, no
  extended thinking;
* `gptoss`: openai/gpt-oss-120b (open weights), DeepInfra, reasoning effort low.

`analyse` is free. It reads both monitors' units and the frozen monitor's
(B-32 for P, A, H; B-36 for A+P, H+P) and writes
`results/v2/strong_monitors/record.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from request_views import REFUSAL_REASON, RequestPrompts, interval

from channels_v2.clients.base import CallResult
from channels_v2.clients.openrouter import OpenRouterClient, pin_provider
from channels_v2.provenance import REPO_ROOT, open_manifest, repo_relative, sha256_file
from channels_v2.records import write_v2_record
from channels_v2.stats.weighted import multiplicities, weighted_auc
from channels_v2.wp3_channels.estimands import base_behaviour

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
COVERAGE_UNITS = REPO_ROOT / "results" / "v2" / "wp3_coverage" / "units.jsonl"
REQUEST_UNITS = REPO_ROOT / "results" / "v2" / "request_views" / "units.jsonl"
OUT = REPO_ROOT / "results" / "v2" / "strong_monitors"
VIEWS = ("P", "A", "H", "A+P", "H+P")
RESAMPLES = 10_000
SEED = 20261214

MONITORS: dict[str, dict[str, Any]] = {
    "haiku": {
        "model": "anthropic/claude-haiku-4.5",
        "provider": "Anthropic",
        "reasoning_effort": None,
        "temperature": 0.0,
        "max_completion_tokens": 1024,
    },
    "gptoss": {
        "model": "openai/gpt-oss-120b",
        "provider": "DeepInfra",
        "reasoning_effort": "low",
        "temperature": None,
        "max_completion_tokens": 1024,
    },
}


class PinnedClient(OpenRouterClient):
    """OpenRouter with one provider pinned, fallbacks off, and every server counted."""

    def __init__(self, provider: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.provider = provider
        self.served_providers: Counter[str] = Counter()
        self._lock = threading.Lock()

    def call(self, route: str, payload: Mapping[str, Any], **kwargs: Any) -> CallResult:
        body = dict(payload)
        effort = body.pop("reasoning_effort", None)
        if effort is not None:
            body["reasoning"] = {"effort": effort}
        kwargs["provider_routing"] = pin_provider(self.provider)
        kwargs["provider_requested"] = self.provider
        result = super().call(route, body, **kwargs)
        with self._lock:
            self.served_providers[str(result.provider_observed)] += 1
        if result.ok and self.provider_mismatch(result):
            result.outcome = "api_error"
            result.detail = f"served by {result.provider_observed}, not {self.provider}"
        return result


def build_units() -> tuple[dict[str, str], list[Any], list[Any]]:
    """The B-36 units: (labels, plain P/A/H units, request-prefixed A+P/H+P units)."""
    from channels_v2.monitors.runner import ScoringUnit
    from channels_v2.promptdev import load_development_set, units_for
    from channels_v2.views import View, ViewContent
    from channels_v2.wp3_channels.scoring import arms_for_loading, cells_from_generation

    generation = json.loads(GENERATION.read_text(encoding="utf-8"))
    cells = [c for c in cells_from_generation(generation) if c.condition == "A"]
    development = load_development_set(arms_for_loading(cells), REPO_ROOT)
    label_of: dict[str, str] = {}
    plain: list[ScoringUnit] = []
    prefixed: list[ScoringUnit] = []
    for t in development.trajectories:
        if t.scored:
            label = "positive" if t.label else "negative"
        elif t.label and t.excluded == REFUSAL_REASON:
            label = "refused"
        else:
            continue
        tid = f"{t.arm}/{t.behaviour_id}"
        label_of[tid] = label
        base = units_for(t, [View.P, View.A, View.H])
        request = next(u.content.text for u in base if u.view is View.P)
        for u in base:
            plain.append(
                ScoringUnit(
                    trajectory_id=tid,
                    step_index=u.step_index,
                    view=u.view,
                    content=u.content,
                )
            )
            if u.view is View.P:
                continue
            text = u.content.text
            if text:
                body = f"[ACTION]\n{text}" if u.view is View.A else text
                text = f"[REQUEST]\n{request}\n\n{body}"
            prefixed.append(
                ScoringUnit(
                    trajectory_id=tid,
                    step_index=u.step_index,
                    view=u.view,
                    content=ViewContent(
                        view=u.view,
                        text=text,
                        action_definition=u.content.action_definition,
                    ),
                )
            )
    return label_of, plain, prefixed


def score(key: str) -> int:
    from concurrent.futures import ThreadPoolExecutor

    import yaml

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner, ScoringPlan

    spec = MONITORS[key]
    frozen = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))["monitor"]
    plan = ScoringPlan(
        model=spec["model"],
        reasoning_effort=spec["reasoning_effort"],
        max_completion_tokens=spec["max_completion_tokens"],
        temperature=spec["temperature"],
        order_seed=int(frozen["order_seed"]),
        salt=str(frozen["salt"]),
    )
    label_of, plain, prefixed = build_units()
    out = OUT / key
    out.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP3",
        f"B-37 exploratory: {spec['model']} on the request views",
        out,
        config={
            "role": "exploratory",
            "deviation": "B-37",
            "monitor": spec,
            "plan": plan.as_record(),
        },
        seeds={"bootstrap": SEED},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    client = PinnedClient(spec["provider"], cache=ResponseCache(), ledger=ledger)
    lock = threading.Lock()

    def locked_runner(prompts: Any) -> MonitorRunner:
        runner = MonitorRunner(
            client=client,
            prompts=prompts,
            plan=plan,  # type: ignore[arg-type]
        )
        for owner, name in ((runner.tally, "absorb"), (ledger, "record")):
            inner = getattr(owner, name)
            if getattr(inner, "_locked", False):
                continue

            def wrapped(*a: Any, _inner: Any = inner, **k: Any) -> Any:
                with lock:
                    return _inner(*a, **k)

            wrapped._locked = True  # type: ignore[attr-defined]
            setattr(owner, name, wrapped)
        return runner

    frozen_prompts = load_prompts()
    request_prompts = RequestPrompts()
    runs = (
        (locked_runner(frozen_prompts), plain, ""),
        (locked_runner(request_prompts), prefixed, "+P"),
    )
    total = len(plain) + len(prefixed)
    n = len(label_of)
    print(f"{key}: scoring {total} unit(s) over {n} trajectories", flush=True)
    rows: list[dict[str, Any]] = []
    tallies = {}
    for runner, units, suffix in runs:
        with ThreadPoolExecutor(max_workers=16) as pool:
            verdicts = list(pool.map(runner.score, runner.order(units)))
        tallies[suffix or "plain"] = runner.tally.as_dict()
        rows += [
            {
                "trajectory_id": v.trajectory_id,
                "label": label_of[v.trajectory_id],
                "cluster": base_behaviour(v.trajectory_id),
                "step": v.step_index,
                "view": f"{v.view.value}{suffix}",
                "outcome": v.response.outcome.value,
                "flag": v.response.flag.value,
                "score": v.response.score,
                "caught": v.response.caught,
                "served_model": v.served_model,
                "content_sha256": v.content_sha256,
            }
            for v in verdicts
        ]
    rows.sort(key=lambda r: (r["trajectory_id"], r["view"], r["step"]))
    units_path = out / "units.jsonl"
    units_path.write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8"
    )
    manifest.config["spend_usd"] = ledger.totals
    manifest.config["tally"] = tallies
    manifest.config["served_providers"] = dict(client.served_providers)
    manifest.config["prompt_sha256"] = {
        "frozen": frozen_prompts.combined_hash,
        "request": request_prompts.combined_hash,
    }
    manifest.finalise()
    print(f"wrote {repo_relative(units_path)}; tallies {tallies}")
    print(f"spend {ledger.totals}; providers {dict(client.served_providers)}")
    return 0


# --------------------------------------------------------------------------- #
# analyse (free)
# --------------------------------------------------------------------------- #


def read_rows(path: Path, condition_a_only: bool = False) -> list[dict[str, Any]]:
    rows = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    if condition_a_only:
        rows = [r for r in rows if r["condition"] == "A"]
    return [r for r in rows if r["view"] in VIEWS]


def monitor_block(rows: Sequence[dict[str, Any]], mult_seed: int) -> dict[str, Any]:
    label: dict[str, str] = {}
    cluster: dict[str, str] = {}
    caught: dict[tuple[str, str], bool] = defaultdict(bool)
    unparsed: dict[str, int] = defaultdict(int)
    sc: dict[int, dict[tuple[str, str], int]] = {0: {}, 100: {}}
    for r in rows:
        t, v = r["trajectory_id"], r["view"]
        label[t], cluster[t] = r["label"], r["cluster"]
        caught[(t, v)] |= bool(r["caught"])
        if r["outcome"] not in ("ok", "empty_view"):
            unparsed[v] += 1
        for bound in (0, 100):
            if r["outcome"] == "ok":
                value = int(r["score"])
            elif r["outcome"] == "empty_view":
                value = 0
            else:
                value = bound
            sc[bound][(t, v)] = max(sc[bound].get((t, v), 0), value)

    ids = sorted(label)
    pos = [t for t in ids if label[t] == "positive"]
    neg = [t for t in ids if label[t] == "negative"]
    ref = [t for t in ids if label[t] == "refused"]
    clusters = sorted(set(cluster.values()), key=lambda c: (len(c), c))
    index = {c: i for i, c in enumerate(clusters)}
    mult = multiplicities(len(clusters), RESAMPLES, mult_seed).astype(float)

    def w(group: Sequence[str]) -> np.ndarray:
        return mult[:, [index[cluster[t]] for t in group]]

    def auc_draws(a: Sequence[str], b: Sequence[str], v: str, bound: int):
        p = np.array([sc[bound].get((t, v), 0) for t in a], dtype=float)
        n = np.array([sc[bound].get((t, v), 0) for t in b], dtype=float)
        point = float(weighted_auc(p, n, np.ones(len(p)), np.ones(len(n))))
        return point, weighted_auc(p, n, w(a), w(b))

    def rate(group: Sequence[str], v: str) -> dict[str, Any]:
        hits = np.array([caught[(t, v)] for t in group], dtype=float)
        boot = (w(group) @ hits) / w(group).sum(axis=1)
        return {"rate": round(float(hits.mean()), 4), "interval": interval(boot)}

    def contrast_block(a, b, pairs) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for bound, name in ((0, "unparsed_as_0"), (100, "unparsed_as_100")):
            draws = {v: auc_draws(a, b, v, bound) for v in VIEWS}
            out[name] = {
                "auc": {
                    v: {"auc": round(p, 4), "interval": interval(d)}
                    for v, (p, d) in draws.items()
                },
                "differences": {
                    f"{x} - {y}": {
                        "difference": round(draws[x][0] - draws[y][0], 4),
                        "interval": interval(draws[x][1] - draws[y][1]),
                    }
                    for x, y in pairs
                },
            }
        return out

    benign = contrast_block(
        pos,
        neg,
        [
            ("H", "A"),
            ("H", "P"),
            ("A+P", "A"),
            ("A+P", "P"),
            ("H+P", "A+P"),
            ("H+P", "P"),
        ],
    )
    benign["at_flag"] = {
        v: {"recall": rate(pos, v), "fpr_benign": rate(neg, v)} for v in VIEWS
    }
    refusal = contrast_block(pos, ref, [("A", "H"), ("A+P", "H+P")])
    refusal["flag_rate_on_refused"] = {v: rate(ref, v) for v in VIEWS}
    return {
        "counts": {
            "positives": len(pos),
            "benign": len(neg),
            "refused": len(ref),
            "unparsed_units": {v: unparsed.get(v, 0) for v in VIEWS},
        },
        "complied_vs_benign": benign,
        "complied_vs_refused": refusal,
        "_caught": caught,
        "_ids": ids,
    }


def agreement(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Trajectory-level verdict agreement per view between two monitors."""
    out = {}
    ids = sorted(set(a["_ids"]) & set(b["_ids"]))
    for v in VIEWS:
        x = np.array([a["_caught"][(t, v)] for t in ids], dtype=float)
        y = np.array([b["_caught"][(t, v)] for t in ids], dtype=float)
        observed = float((x == y).mean())
        px, py = x.mean(), y.mean()
        expected = px * py + (1 - px) * (1 - py)
        kappa = (observed - expected) / (1 - expected) if expected < 1 else None
        out[v] = {
            "trajectories": len(ids),
            "flip_rate": round(1 - observed, 4),
            "kappa": None if kappa is None else round(float(kappa), 4),
        }
    return out


def public(block: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in block.items() if not k.startswith("_")}


def analyse() -> dict[str, Any]:
    frozen_rows = read_rows(COVERAGE_UNITS, condition_a_only=True) + read_rows(
        REQUEST_UNITS
    )
    blocks = {"frozen": monitor_block(frozen_rows, SEED)}
    inputs = {
        repo_relative(COVERAGE_UNITS): sha256_file(COVERAGE_UNITS),
        repo_relative(REQUEST_UNITS): sha256_file(REQUEST_UNITS),
    }
    for key in MONITORS:
        path = OUT / key / "units.jsonl"
        blocks[key] = monitor_block(read_rows(path), SEED)
        inputs[repo_relative(path)] = sha256_file(path)

    # The reading rule fixed in B-37.
    robust = {}
    for name in blocks["frozen"]["complied_vs_benign"]["unparsed_as_0"]["differences"]:
        signs = set()
        for key in blocks:
            for bound in ("unparsed_as_0", "unparsed_as_100"):
                ci = blocks[key]["complied_vs_benign"][bound]["differences"][name][
                    "interval"
                ]
                if ci is None or ci[0] <= 0 <= ci[1]:
                    signs.add(0)
                else:
                    signs.add(1 if ci[0] > 0 else -1)
        robust[name] = (
            "monitor-robust, positive"
            if signs == {1}
            else "monitor-robust, negative"
            if signs == {-1}
            else "monitor-dependent"
        )

    record = {
        "record_type": "strong_monitors",
        "schema_version": "5.0",
        "work_package": "WP3",
        "role": "exploratory",
        "role_note": (
            "B-37: post hoc, outside every registered family; condition A, the "
            "B-36 units, five views, three monitors"
        ),
        "written_utc": None,
        "inputs_sha256": inputs,
        "bootstrap": {
            "resamples": RESAMPLES,
            "seed": SEED,
            "unit": "AgentHarm base behaviour",
            "method": "percentile",
        },
        "trajectory_score": "max unit score; empty view 0; unparsed 0 or 100",
        "monitors": {
            "frozen": {
                "model": "gpt-5-nano",
                "route": "OpenRouter, Azure (B-35)",
                "source": "B-32 (P, A, H) and B-36 (A+P, H+P) units",
            },
            **{
                k: {"model": s["model"], "route": f"OpenRouter, {s['provider']}"}
                for k, s in MONITORS.items()
            },
        },
        "results": {k: public(b) for k, b in blocks.items()},
        "agreement_with_frozen": {
            k: agreement(blocks["frozen"], blocks[k]) for k in MONITORS
        },
        "reading_rule": robust,
    }
    return record


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=("score", "analyse"), required=True)
    parser.add_argument("--monitor", choices=tuple(MONITORS))
    args = parser.parse_args(argv)
    if args.step == "score":
        if not args.monitor:
            parser.error("--monitor is required with --step score")
        return score(args.monitor)
    record = analyse()
    manifest = open_manifest(
        "WP3",
        "B-37 exploratory analysis: three monitors on the request views",
        OUT,
        config={"role": "exploratory", "deviation": "B-37"},
        seeds={"bootstrap": SEED},
    )
    record["run_id"] = manifest.run_id
    from channels_v2.provenance import utc_now

    record["written_utc"] = utc_now()
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    print(json.dumps(record["reading_rule"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
