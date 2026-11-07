"""WP-ENV: what is installed, what we chose to install, and whether it works.

Three things live here, matching the three steps of spec §3a.

`inventory` is read-only. It answers a question the spec says must be *checked, not
assumed*: the author's OSF registration for a different study records "PyTorch
2.13.0+cu130", which is a stable version string, so whether the torch actually on
this host is a nightly cannot be inferred from that text. The inventory reads every
environment on the host and reports the version string, its CUDA build, its
architecture list and whether the string contains `dev`.

`resolve_vllm_pin` answers the version question the spec poses. The spec's rule is
that the torch version is *whatever the chosen vLLM release pins*, never the latest
torch, because each vLLM wheel is compiled against one exact torch and installing
another over it breaks the kernels silently. So the choice is made by resolving
vLLM's own dependency metadata, not by reading a release blog.

`VerificationBattery` is the table of checks in §3a step 3. Every check records a
verdict and the evidence behind it. A check that cannot run (no GPU, no Docker) is
`skipped` with a reason, never silently passed: the spec's own stop condition is
that an uninspectable thing is a failure, not a removed denominator.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from channels_v2.provenance import REPO_ROOT, utc_now
from channels_v2.redact import scrub, trim

CheckVerdict = Literal["pass", "fail", "skipped"]

#: Compute capability of the RTX 5090 (Blackwell consumer). A torch build whose
#: architecture list lacks `sm_120` will load, allocate and then produce either a
#: kernel launch failure or silently wrong numbers, which is why it is checked by
#: name rather than by `torch.cuda.is_available()`.
BLACKWELL_ARCH = "sm_120"
BLACKWELL_CAPABILITY = (12, 0)

#: Minimum age for a release we are willing to depend on (spec §3a: "Prefer a
#: release at least 14 days old"). A wheel younger than this has not yet had the
#: fortnight in which a broken kernel usually surfaces.
MIN_RELEASE_AGE_DAYS = 14


# --------------------------------------------------------------------------- #
# Step 1: read-only inventory
# --------------------------------------------------------------------------- #

#: The packages whose version decides whether a v2 number is reproducible. Queried
#: in every environment found, so that "absent" is recorded rather than omitted.
INVENTORY_PACKAGES: tuple[str, ...] = (
    "torch",
    "vllm",
    "inspect-ai",
    "inspect-evals",
    "transformers",
    "openai",
    "numpy",
    "pydantic",
)

#: Emitted inside each environment's own interpreter. It must not import anything
#: outside the standard library plus the packages it is probing, because it runs in
#: environments that do not have `channels_v2` installed.
_PROBE = r"""
import importlib.metadata as md, json, sys

out = {"python_version": sys.version.split()[0], "executable": sys.executable,
       "packages": {}}
for name in %(packages)r:
    try:
        out["packages"][name] = md.version(name)
    except Exception:
        out["packages"][name] = None
try:
    import torch
    out["torch"] = {
        "version": torch.__version__,
        "cuda_build": getattr(torch.version, "cuda", None),
        "is_nightly": "dev" in torch.__version__,
        "git_version": getattr(torch.version, "git_version", None),
    }
    try:
        out["torch"]["arch_list"] = list(torch.cuda.get_arch_list())
    except Exception as exc:
        out["torch"]["arch_list"] = None
        out["torch"]["arch_list_error"] = repr(exc)
except Exception as exc:
    out["torch"] = {"import_error": repr(exc)}
print("@@PROBE@@" + json.dumps(out))
"""


class EnvironmentProbe(BaseModel):
    """One Python environment on the host, as its own interpreter reports itself."""

    model_config = ConfigDict(extra="forbid")

    path: str
    python_version: str | None = None
    executable: str | None = None
    packages: dict[str, str | None] = Field(default_factory=dict)
    torch_version: str | None = None
    torch_cuda_build: str | None = None
    torch_arch_list: tuple[str, ...] | None = None
    torch_is_nightly: bool | None = Field(
        default=None,
        description="true when the version string contains `dev`; checked, not assumed",
    )
    supports_blackwell: bool | None = Field(
        default=None, description=f"whether {BLACKWELL_ARCH} is in torch's arch list"
    )
    error: str | None = Field(
        default=None,
        description="why the PROBE failed; the environment is still listed",
    )
    torch_error: str | None = Field(
        default=None,
        description=(
            "why torch could not be inspected. Distinct from `error`: an "
            "environment with no torch is a fact about that environment, not a "
            "failed probe, and merging the two makes a healthy analysis "
            "environment look broken."
        ),
    )


#: Directory-name prefixes that mark a virtual environment nested inside a project
#: directory. `.venv` alone misses this study's own environments, which are
#: `.venv-v2`, `.venv-v2-vllm` and `.venv-v2-inspect-current` — and an inventory
#: that omits the environments the measurements run in is the one omission that
#: would matter.
VENV_PREFIXES: tuple[str, ...] = (".venv", "venv", "env")


def discover_environments(
    roots: Iterable[Path] | None = None,
) -> list[Path]:
    """Return every Python environment found under `roots`, deduplicated.

    Searched rather than configured because the spec asks for "every Python
    environment on the host", and a list in a config file is exactly the thing
    that goes stale and then under-reports. Two shapes are recognised: a
    directory that is itself an environment (`~/vllm-env`), and an environment
    nested one level inside a project directory (`~/ia_jo/<project>/.venv-v2`).
    """
    home = Path.home()
    candidates: list[Path] = []
    search: list[Path] = list(roots) if roots is not None else [home, home / "ia_jo"]
    seen: set[Path] = set()

    def consider(venv: Path) -> None:
        resolved = venv.resolve()
        if (venv / "bin" / "python").is_file() and resolved not in seen:
            seen.add(resolved)
            candidates.append(venv)

    for root in search:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            consider(entry)
            try:
                nested = sorted(entry.iterdir())
            except OSError:
                continue
            for child in nested:
                if child.is_dir() and child.name.startswith(VENV_PREFIXES):
                    consider(child)
    return candidates


def probe_environment(
    venv: Path, packages: Sequence[str] = INVENTORY_PACKAGES, timeout: int = 180
) -> EnvironmentProbe:
    """Run the probe inside `venv`'s interpreter and parse what it reports.

    `-I` isolates the interpreter so that neither the caller's environment
    variables nor the current directory can inject a module into the probe.
    """
    python = venv / "bin" / "python"
    source = _PROBE % {"packages": tuple(packages)}
    try:
        done = subprocess.run(
            [str(python), "-I", "-c", source],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd="/",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return EnvironmentProbe(path=str(venv), error=scrub(repr(exc)))
    marker = [line for line in done.stdout.splitlines() if line.startswith("@@PROBE@@")]
    if not marker:
        tail = (done.stderr or done.stdout or "").strip().splitlines()
        return EnvironmentProbe(
            path=str(venv),
            error=trim(
                f"probe produced no result: {tail[-1] if tail else 'no output'}", 400
            ),
        )
    payload = json.loads(marker[-1][len("@@PROBE@@") :])
    torch_info = payload.get("torch") or {}
    arch = torch_info.get("arch_list")
    return EnvironmentProbe(
        path=str(venv),
        python_version=payload.get("python_version"),
        executable=payload.get("executable"),
        packages=payload.get("packages", {}),
        torch_version=torch_info.get("version"),
        torch_cuda_build=torch_info.get("cuda_build"),
        torch_arch_list=tuple(arch) if arch is not None else None,
        torch_is_nightly=torch_info.get("is_nightly"),
        supports_blackwell=(BLACKWELL_ARCH in arch) if arch is not None else None,
        torch_error=scrub(
            torch_info.get("import_error") or torch_info.get("arch_list_error")
        ),
    )


# --------------------------------------------------------------------------- #
# Step 2: version choice
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ReleaseCandidate:
    """One candidate vLLM release and the torch its metadata pins."""

    vllm_version: str
    uploaded_utc: str
    age_days: int
    torch_version: str | None
    eligible: bool
    reason: str

    def as_dict(self) -> dict[str, Any]:
        """Return the candidate as a JSON-ready mapping."""
        return {
            "vllm_version": self.vllm_version,
            "uploaded_utc": self.uploaded_utc,
            "age_days": self.age_days,
            "torch_version": self.torch_version,
            "eligible": self.eligible,
            "reason": self.reason,
        }


def resolve_torch_pin(
    vllm_version: str, python_version: str = "3.12", timeout: int = 1200
) -> tuple[str | None, str]:
    """Return `(torch_version, diagnostic)` for `vllm==vllm_version`.

    Resolved with `uv pip compile` against vLLM's published metadata rather than
    read from a changelog. This is the authoritative answer to the spec's version
    question, because it is the same resolver that will perform the install: if it
    says torch 2.13.0, then installing torch 2.15.0 afterwards is exactly the
    "generic pip uninstall torch" recipe the spec forbids, dressed up as an upgrade.

    The diagnostic is returned alongside rather than logged because the three ways
    this can come back empty are not interchangeable: the resolver can fail, it can
    succeed and pin no torch at all, or the version can be absent from the index.
    A single None for all three reads as "no torch pin exists", which sent the
    first run of this function to the fallback stack for every candidate.

    `-o` is deliberately absent. `uv pip compile -o -` creates a file named `-` and
    leaves stdout empty, which is the bug that produced that first wrong table.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        requirement = Path(tmp) / "requirements.in"
        requirement.write_text(f"vllm=={vllm_version}\n", encoding="utf-8")
        try:
            done = subprocess.run(
                [
                    "uv",
                    "pip",
                    "compile",
                    str(requirement),
                    "--python-version",
                    python_version,
                    "--quiet",
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                cwd=tmp,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, trim(
                f"resolver did not run: {exc!r}", 300
            ) or "resolver did not run"
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()
        return None, trim(
            f"resolver exited {done.returncode}: {tail[-1] if tail else 'no output'}",
            300,
        ) or f"resolver exited {done.returncode}"
    for line in done.stdout.splitlines():
        if line.startswith("torch=="):
            return line.split("==", 1)[1].split()[
                0
            ].strip(), "resolved from vLLM metadata"
    if not done.stdout.strip():
        return None, "resolver succeeded but produced no output"
    return None, "resolved, but the resolution pins no torch"


# --------------------------------------------------------------------------- #
# Step 3: verification battery
# --------------------------------------------------------------------------- #


class Check(BaseModel):
    """One verification check, its verdict, and the evidence behind the verdict."""

    model_config = ConfigDict(extra="forbid")

    area: str
    name: str
    verdict: CheckVerdict
    detail: str
    blocking: bool = Field(
        default=True,
        description=(
            "Whether a non-pass here blocks the STOP gate. False for a row that is "
            "evidence rather than a requirement: a serving candidate that failed "
            "while a later one succeeded did fail, and saying so is the point, but "
            "it is not a reason to hold the gate. The requirement it belongs to has "
            "its own blocking row."
        ),
    )
    evidence: dict[str, Any] = Field(default_factory=dict)
    checked_utc: str = Field(default_factory=utc_now)

    @property
    def ok(self) -> bool:
        """Whether this check passed. A skip is not a pass."""
        return self.verdict == "pass"


class VerificationBattery(BaseModel):
    """The checks of spec §3a step 3, with the rule that a skip blocks the gate."""

    model_config = ConfigDict(extra="forbid")

    checks: list[Check] = Field(default_factory=list)

    def add(
        self,
        area: str,
        name: str,
        verdict: CheckVerdict,
        detail: str,
        *,
        blocking: bool = True,
        evidence: Mapping[str, Any] | None = None,
    ) -> Check:
        """Append a check and return it.

        `evidence` is an explicit mapping rather than `**kwargs`. Callers pass
        whole result dictionaries, and with `**kwargs` a key named `blocking` in
        one of those would silently become the flag that decides whether the STOP
        gate holds. Making it a parameter removes the possibility rather than
        relying on nobody choosing that key.
        """
        check = Check(
            area=area,
            name=name,
            verdict=verdict,
            detail=detail,
            blocking=blocking,
            evidence=dict(evidence or {}),
        )
        self.checks.append(check)
        return check

    def failures(self) -> list[Check]:
        """Every check whose verdict is `fail`, blocking or not."""
        return [check for check in self.checks if check.verdict == "fail"]

    def skipped(self) -> list[Check]:
        """Every check that could not run, with the reason in `detail`."""
        return [check for check in self.checks if check.verdict == "skipped"]

    def blockers(self) -> list[Check]:
        """The non-passing checks that hold the STOP gate.

        This, not `failures() + skipped()`, is the list the author has to act on.
        The difference is the per-candidate rows of a search: three serving
        environments were tried and two failed, which is the measurement, not a
        problem to fix.
        """
        return [
            check for check in self.checks if check.blocking and check.verdict != "pass"
        ]

    def summary(self) -> dict[str, int]:
        """Counts by verdict, plus the blocker count. The three verdicts sum to all."""
        counts = {"pass": 0, "fail": 0, "skipped": 0}
        for check in self.checks:
            counts[check.verdict] += 1
        counts["blocking"] = len(self.blockers())
        return counts

    def gate_passes(self) -> bool:
        """Whether WP-ENV's STOP gate is clear: nothing blocking is non-passing.

        Spec §3a: "Every check must pass". A skipped check is reported to the
        author as a blocker to decide on, not absorbed as a pass, because the two
        skips this host actually produces (Docker, and anything needing it) change
        which WP5 arms can run at all.

        A non-blocking row is exempt, and only for rows that are evidence rather
        than requirements — see `Check.blocking`.
        """
        return not self.blockers()


def run_command(
    args: Sequence[str],
    timeout: int = 300,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run `args`, returning `(returncode, stdout, stderr)`; 127 when not found.

    Never raises on a missing binary: the Docker row of the battery has to be able
    to record "absent" as evidence rather than crashing the run that records it.
    """
    merged = dict(os.environ)
    if env:
        merged.update(env)
    try:
        done = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd=cwd,
            env=merged,
        )
    except FileNotFoundError as exc:
        return 127, "", scrub(repr(exc)) or ""
    except subprocess.TimeoutExpired as exc:
        return 124, "", scrub(f"timed out after {timeout}s: {exc!r}") or "timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        return 126, "", scrub(repr(exc)) or ""
    return done.returncode, done.stdout, done.stderr


def disk_free_gib(path: Path) -> float:
    """Free space on `path`'s filesystem, in GiB, rounded to one decimal."""
    import shutil

    return round(shutil.disk_usage(str(path)).free / (1 << 30), 1)


def venv_python(venv: Path) -> Path:
    """Return `venv`'s interpreter path, raising if the environment is not built."""
    python = venv / "bin" / "python"
    if not python.is_file():
        raise FileNotFoundError(
            f"no interpreter at {python}; build the environment first"
        )
    return python


def repo_relative(path: Path) -> str:
    """Return `path` relative to the repository root when it is inside it."""
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def this_interpreter_is(venv: Path) -> bool:
    """Whether the running interpreter belongs to `venv`."""
    return Path(sys.prefix).resolve() == venv.resolve()
