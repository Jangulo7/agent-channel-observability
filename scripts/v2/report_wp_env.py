#!/usr/bin/env python3
"""Render `results/v2/env/REPORT.md` from the WP-ENV record. No numbers by hand.

Every figure in the report is read from `results/v2/env/record.json`, for the
reason §13 gives for the whole report pipeline: a number typed into prose is a
number that can drift from the record it came from. Running this twice on the
same record must produce the same file.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.provenance import REPO_ROOT, repo_relative

RECORD = REPO_ROOT / "results" / "v2" / "env" / "record.json"
REPORT = REPO_ROOT / "results" / "v2" / "env" / "REPORT.md"

MARK = {"pass": "pass", "fail": "**FAIL**", "skipped": "_skip_"}


def render(record: Mapping[str, Any], manifest: Mapping[str, Any]) -> str:
    """Return the report text for one WP-ENV record."""
    lines: list[str] = []
    out = lines.append

    out("# WP-ENV report")
    out("")
    out(
        f"Spec §{record.get('spec_section', '3a')} · run `{record.get('run_id')}` · "
        f"written {record.get('written_utc')}"
    )
    out("")
    out(
        "Generated from `results/v2/env/record.json` by "
        "`scripts/v2/report_wp_env.py`. Every number below is a record field."
    )
    out("")

    _version_section(out, record)
    _serving_section(out, record)
    _inventory_section(out, record)
    _battery_section(out, record)
    _blockers_section(out, record)
    _freeze_section(out, record, manifest)
    return "\n".join(lines) + "\n"


def _version_section(out: Any, record: Mapping[str, Any]) -> None:
    decision = record.get("version_decision")
    if not decision:
        return
    out("## Step 2 — version choice")
    out("")
    out(f"**Rule.** {decision['rule']}")
    out("")
    chosen = decision.get("chosen")
    if chosen:
        out(
            f"**Chosen.** vLLM `{chosen['vllm_version']}` "
            f"(released {chosen['uploaded_utc']}, {chosen['age_days']} days old), "
            f"pinning torch `{chosen['torch_version']}`."
        )
    else:
        out(
            "**Chosen.** none qualified; the fallback stack applies: "
            f"{decision.get('fallback_considered')}"
        )
    out("")
    out("| vLLM | released | age (days) | torch pinned | eligible | reason |")
    out("| --- | --- | --- | --- | --- | --- |")
    for candidate in decision.get("candidates", []):
        out(
            f"| `{candidate['vllm_version']}` | {candidate['uploaded_utc']} | "
            f"{candidate['age_days']} | "
            f"`{candidate['torch_version'] or '—'}` | "
            f"{'yes' if candidate['eligible'] else 'no'} | {candidate['reason']} |"
        )
    out("")


def _serving_section(out: Any, record: Mapping[str, Any]) -> None:
    """The serving-environment selection: what was tried, and what served."""
    selection = (record.get("verification") or {}).get("serving_selection")
    if not selection:
        return
    out("## Step 2b — which vLLM actually serves the target model")
    out("")
    out(
        '§3a\'s fourth criterion, "supports sm_120", is a claim about compiled '
        "kernels that no metadata settles. Candidates are tried newest-first "
        "until one serves."
    )
    out("")
    chosen = selection.get("chosen")
    target = selection.get("target_model")
    if chosen:
        result = chosen.get("result") or {}
        kv = (result.get("kv_cache") or {}).get("tokens")
        out(
            f"**Selected.** vLLM `{chosen['vllm']}` (`{chosen['venv']}`) serves "
            f"`{target}` at max-model-len {result.get('max_model_len')} with a "
            f"{kv}-token KV cache."
        )
    else:
        out(f"**Selected.** none. No candidate served `{target}`.")
    out("")
    out("| vLLM | environment | served | what happened |")
    out("| --- | --- | --- | --- |")
    for attempt in selection.get("attempts", []):
        if attempt.get("skipped"):
            detail = "environment not built"
        elif attempt.get("served"):
            result = attempt.get("result") or {}
            detail = (
                f"max-model-len {result.get('max_model_len')}, "
                f"{(result.get('kv_cache') or {}).get('tokens')}-token KV cache"
            )
        else:
            attempts = (attempt.get("result") or {}).get("attempts") or []
            last = attempts[-1] if attempts else {}
            detail = str(last.get("error") or last.get("failure_kind") or "failed")
            detail = detail.replace("|", "\\|").replace("\n", " ")[:260]
        out(
            f"| `{attempt['vllm']}` | `{attempt['venv']}` | "
            f"{'yes' if attempt.get('served') else 'no'} | {detail} |"
        )
    out("")
    not_tried = [
        candidate["vllm"]
        for candidate in selection.get("candidates_declared", [])
        if candidate["vllm"] not in {a["vllm"] for a in selection.get("attempts", [])}
    ]
    if not_tried:
        out(
            "Declared but not reached (selection stops at the first that serves): "
            + ", ".join(f"`{v}`" for v in not_tried)
        )
        out("")


def _inventory_section(out: Any, record: Mapping[str, Any]) -> None:
    inventory = record.get("inventory")
    if not inventory:
        return
    summary = inventory["summary"]
    host = inventory["host"]
    out("## Step 1 — inventory (read-only)")
    out("")
    out(f"- environments found: **{summary['environments_found']}**")
    present = ", ".join(f"`{v}`" for v in summary["torch_versions"])
    out(f"- torch versions present: {present}")
    out(
        "- vLLM versions present: "
        + (", ".join(f"`{v}`" for v in summary["vllm_versions"]) or "none")
    )
    nightlies = summary["nightly_torch_environments"]
    out(
        "- nightly torch builds: "
        + (", ".join(f"`{p}`" for p in nightlies) if nightlies else "none")
    )
    without = summary.get("environments_without_blackwell") or []
    out(
        "- environments whose torch lacks `sm_120`: "
        + (", ".join(f"`{p}`" for p in without) if without else "none")
    )
    out(f"- kernel: `{host.get('kernel')}`")
    free = host.get("disk_free_gib", {})
    out(
        f"- disk free: {free.get('repo')} GiB at the repository, "
        f"{free.get('hf_cache')} GiB at the model cache "
        f"(cache holds {host.get('hf_cache_size_gib')} GiB)"
    )
    out("")
    out(
        "| environment | python | torch | cuda build | sm_120 | nightly | vLLM "
        "| inspect-ai |"
    )
    out("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for env in inventory["environments"]:
        packages = env.get("packages") or {}
        out(
            f"| `{env['path']}` | {env.get('python_version') or '—'} | "
            f"{env.get('torch_version') or '—'} | "
            f"{env.get('torch_cuda_build') or '—'} | "
            f"{_tick(env.get('supports_blackwell'))} | "
            f"{_tick(env.get('torch_is_nightly'))} | "
            f"{packages.get('vllm') or '—'} | "
            f"{packages.get('inspect-ai') or '—'} |"
        )
    out("")


def _battery_section(out: Any, record: Mapping[str, Any]) -> None:
    battery = record.get("battery")
    if not battery:
        return
    counts = battery["summary"]
    out("## Step 3 — verification battery")
    out("")
    out(
        f"**{counts['pass']} pass · {counts['fail']} fail · "
        f"{counts['skipped']} skipped · {counts.get('blocking', '?')} blocking.** "
        "STOP gate: " + ("**CLEAR**" if battery["gate_passes"] else "**BLOCKED**")
    )
    out("")
    out(
        "A skipped check is not a pass. §3a requires every check to pass, so an "
        "unrunnable check is reported for the author to decide on rather than "
        "absorbed. A row marked *evidence* is a non-pass that does not hold the "
        "gate: a serving candidate that failed while a later one served did "
        "fail, and the table says so, but it is a measurement rather than "
        "something to fix."
    )
    out("")
    out("| area | check | verdict | holds the gate | detail |")
    out("| --- | --- | --- | --- | --- |")
    for check in battery["checks"]:
        detail = str(check["detail"]).replace("|", "\\|").replace("\n", " ")
        if check["verdict"] == "pass":
            holds = "—"
        elif check.get("blocking", True):
            holds = "**yes**"
        else:
            holds = "no (evidence)"
        out(
            f"| {check['area']} | {check['name']} | {MARK[check['verdict']]} | "
            f"{holds} | {detail} |"
        )
    out("")


def _blockers_section(out: Any, record: Mapping[str, Any]) -> None:
    battery = record.get("battery")
    if not battery:
        return
    blocking = [
        c
        for c in battery["checks"]
        if c["verdict"] != "pass" and c.get("blocking", True)
    ]
    if not blocking:
        out("## Blockers")
        out("")
        out("None. Nothing that holds the gate is outstanding.")
        out("")
        return
    out("## Blockers, and what each one stops")
    out("")
    for check in blocking:
        out(f"### {check['area']}: {check['name']} — {MARK[check['verdict']]}")
        out("")
        out(check["detail"])
        consequence = (check.get("evidence") or {}).get("consequence")
        if consequence:
            out("")
            out(f"**Consequence.** {consequence}")
        out("")


def _freeze_section(
    out: Any, record: Mapping[str, Any], manifest: Mapping[str, Any]
) -> None:
    freeze = record.get("freeze")
    out("## Step 4 — freeze")
    out("")
    if freeze:
        out("| environment | built | packages | lock | purpose |")
        out("| --- | --- | --- | --- | --- |")
        for name, entry in sorted((freeze.get("environments") or {}).items()):
            purpose = str(entry.get("purpose") or "").replace("\n", " ").strip()
            out(
                f"| `{name}` | {_tick(entry.get('built'))} | "
                f"{entry.get('n_packages') or '—'} | "
                f"`{entry.get('lock') or '—'}` | {purpose} |"
            )
        out("")
        if freeze.get("nvidia_smi_q"):
            out(f"`nvidia-smi -q` dump: `{freeze['nvidia_smi_q']}`")
            out("")
    out("### Provenance of this run")
    out("")
    git = manifest.get("git") or {}
    hardware = manifest.get("hardware") or {}
    out(
        f"- commit `{git.get('commit')}` on `{git.get('branch')}`, "
        f"dirty: {git.get('dirty')}"
    )
    out(f"- `prereg-v2`: {git.get('prereg_commit') or 'not tagged yet'}")
    out(
        f"- OSF registration: {git.get('osf_registration_id') or 'not filed yet'}"
        f" ({git.get('osf_registration_timestamp') or 'no timestamp'})"
    )
    out(
        f"- GPU: {hardware.get('gpu_name')}, "
        f"{hardware.get('gpu_memory_total_mib')} MiB, "
        f"capability {hardware.get('gpu_compute_capability')}, "
        f"driver {hardware.get('driver_version')}, "
        f"CUDA up to {hardware.get('cuda_driver_version')}"
    )
    out(
        f"- cost: {manifest.get('total_cost_usd')} USD recorded against an estimate of "
        f"{manifest.get('cost_estimate_usd')} USD"
    )
    out("")


def _tick(value: Any) -> str:
    """Render a tri-state boolean: yes, no, or unknown."""
    if value is None:
        return "—"
    return "yes" if value else "no"


def main(argv: Sequence[str] | None = None) -> int:
    """Render the report and print where it landed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, default=RECORD)
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args(argv)

    record = json.loads(args.record.read_text(encoding="utf-8"))
    manifest_path = args.record.parent / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.is_file()
        else {}
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(record, manifest), encoding="utf-8")
    print(f"wrote {repo_relative(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
