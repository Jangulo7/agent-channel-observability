"""Choose the WP3 serving environment by what actually serves the target model.

§3a step 2 asks for "the newest vLLM stable release that is at least 14 days old,
**supports sm_120**, and ships the `qwen3` reasoning parser and the `hermes` tool
parser". Three of those four are facts about metadata, and `wp_env.choose_versions`
settles them from the index. The fourth is not.

vLLM 0.32.0 resolves, installs, reports `sm_120` in its torch architecture list,
passes every PyTorch check on this card, serves an unquantized model, and then
dies loading a quantized one: its AWQ-Marlin GEMM cannot reach `aten::empty`
through torch's stable ABI. "Supports sm_120" is therefore a claim that only a
model load can settle, which is why the chooser proposes and this module
confirms. Candidates are tried newest-first and every attempt is recorded, so the
record answers "which vLLM serves this model on this GPU" with evidence rather
than with a version someone remembers trying.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.env import Check, VerificationBattery, repo_relative
from channels_v2.redact import trim
from channels_v2.wp_env_api import check_vllm_target


class ServingCandidate:
    """One candidate serving environment, as `config/v2/env.yaml` declares it."""

    __slots__ = ("lock", "note", "requirements", "venv", "vllm")

    def __init__(self, entry: Mapping[str, Any], repo_root: Path) -> None:
        self.vllm = str(entry["vllm"])
        self.venv = repo_root / str(entry["venv"])
        self.requirements = str(entry.get("requirements") or "")
        self.lock = str(entry.get("lock") or "")
        self.note = str(entry.get("note") or "")

    @property
    def built(self) -> bool:
        """Whether the environment exists on disk."""
        return (self.venv / "bin" / "python").is_file()

    def as_dict(self) -> dict[str, Any]:
        """Return the candidate as a JSON-ready mapping."""
        return {
            "vllm": self.vllm,
            "venv": repo_relative(self.venv),
            "requirements": self.requirements,
            "lock": self.lock,
            "note": self.note,
            "built": self.built,
        }


def load_candidates(
    config: Mapping[str, Any], repo_root: Path
) -> list[ServingCandidate]:
    """Return the configured serving candidates in the order they are declared."""
    entries = (config.get("serving") or {}).get("candidates") or []
    return [ServingCandidate(entry, repo_root) for entry in entries]


def select_serving_environment(
    battery: VerificationBattery,
    candidates: Sequence[ServingCandidate],
    *,
    target_model: str,
    log_dir: Path,
    reasoning_parser: str,
    tool_call_parser: str,
    max_model_len: int,
    concurrency_levels: Sequence[int],
    extra_server_args: Sequence[str] = (),
    base_port: int = 8320,
) -> dict[str, Any]:
    """Try each candidate on `target_model` until one serves. Record every attempt.

    Returns a mapping with `chosen` (the candidate that served, or None) and
    `attempts` (one entry per candidate tried, in order). Adds one battery check
    per candidate plus a single summary check, so the author sees both the
    outcome and the sequence that produced it.

    Each candidate gets its own port. Reusing one port means a candidate that
    failed while still holding the socket makes the next candidate fail for a
    reason that has nothing to do with its kernels — and the first manual pass at
    this comparison produced exactly that artefact: vLLM 0.31.0 reported "CUDA
    driver error: device not ready" immediately after a killed 0.32.0 process.
    """
    attempts: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None

    for index, candidate in enumerate(candidates):
        if not candidate.built:
            attempts.append({**candidate.as_dict(), "served": False, "skipped": True})
            battery.add(
                "vLLM, target model",
                f"serve {target_model} under vLLM {candidate.vllm}",
                "skipped",
                f"environment {repo_relative(candidate.venv)} is not built; "
                f"build it from {candidate.lock or candidate.requirements}",
                blocking=False,
                evidence=candidate.as_dict(),
            )
            continue

        before = len(battery.checks)
        result = check_vllm_target(
            battery,
            candidate.venv,
            target_model,
            log_dir / f"vllm-{candidate.vllm}",
            reasoning_parser,
            tool_call_parser,
            max_model_len,
            concurrency_levels,
            port=base_port + index,
            extra_server_args=extra_server_args,
        )
        # `check_vllm_target` names its own check after the model, which would
        # collide across candidates and leave three identically named rows in the
        # table. Retitle by position, not by searching for the object: `.index()`
        # on a list of models compares by value, and two candidates that failed
        # the same way produce equal checks.
        # Each per-candidate row is marked NON-BLOCKING. A candidate that failed
        # while a later one served did fail, and the table says so -- but holding
        # the STOP gate for it would report a search as a problem. The one
        # blocking row is the summary added below, which asks the question the
        # author actually has: does a serving environment exist?
        for position in range(before, len(battery.checks)):
            check = battery.checks[position]
            battery.checks[position] = Check(
                area=check.area,
                name=f"{check.name} under vLLM {candidate.vllm}",
                verdict=check.verdict,
                detail=check.detail,
                blocking=False,
                evidence={**check.evidence, "vllm": candidate.vllm},
                checked_utc=check.checked_utc,
            )

        served = "max_model_len" in result
        attempts.append({**candidate.as_dict(), "served": served, "result": result})
        if served:
            chosen = {**candidate.as_dict(), "result": result}
            break

    _summarise(battery, chosen, attempts, target_model)
    return {
        "chosen": chosen,
        "attempts": attempts,
        "target_model": target_model,
        "candidates_declared": [candidate.as_dict() for candidate in candidates],
    }


def _summarise(
    battery: VerificationBattery,
    chosen: dict[str, Any] | None,
    attempts: Sequence[Mapping[str, Any]],
    target_model: str,
) -> None:
    """Add the one row that answers the question the author actually asked."""
    tried = ", ".join(str(attempt["vllm"]) for attempt in attempts) or "none"
    if chosen is None:
        battery.add(
            "vLLM, target model",
            f"a serving environment exists for {target_model}",
            "fail",
            trim(
                f"no candidate served it. Tried, newest first: {tried}. WP3 cannot "
                "start until one serves or the author approves a different model.",
                600,
            )
            or "no candidate served it",
            evidence={"candidates_tried": [attempt["vllm"] for attempt in attempts]},
        )
        return
    result = chosen["result"]
    battery.add(
        "vLLM, target model",
        f"a serving environment exists for {target_model}",
        "pass",
        f"vLLM {chosen['vllm']} serves it at max-model-len "
        f"{result.get('max_model_len')} with a "
        f"{(result.get('kv_cache') or {}).get('tokens')}-token KV cache. "
        f"Tried, newest first: {tried}.",
        evidence={
            "chosen_vllm": chosen["vllm"],
            "chosen_venv": chosen["venv"],
            "candidates_tried": [attempt["vllm"] for attempt in attempts],
        },
    )
