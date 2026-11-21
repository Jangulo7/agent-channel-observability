"""Run manifests: what the machine was when a number was produced.

Spec §3 lists the fields. The point of the list is that a v2 record must answer,
without the author's memory, the question v1 could not always answer: *which served
system produced this?* A manifest that records the model id but not the provider
OpenRouter actually routed to, or the vLLM version but not the torch it was compiled
against, cannot support the paper's own thesis that availability is a property of a
served configuration.

A manifest is written twice. `open_manifest` writes it at the start with
`status="running"`, so a run that is killed leaves evidence that it started and what
it intended. `Manifest.finalise` rewrites it with the outcome counts and
`status="complete"` or `"failed"`. CI refuses a record whose sibling manifest is
missing or still `running` (spec §3, engineering rule 7).
"""

from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from channels_v2.atomic import write_json_atomic

#: Repository root, found from this file rather than the working directory, so a
#: script run from anywhere writes to the same place (engineering rule: no
#: hard-coded paths).
REPO_ROOT = Path(__file__).resolve().parents[2]

#: Manifest schema version. Bumped when a field is added or its meaning changes;
#: the reader checks it rather than guessing from the keys present.
MANIFEST_VERSION = "1.0"

ManifestStatus = Literal["running", "complete", "failed", "budget_stopped"]


def repo_relative(path: Path | str) -> Path:
    """`path` as a repository-relative path, or unchanged if it is outside.

    `Path.relative_to` raises on a path that is not under the repository, and
    it also raises on a RELATIVE path, which is the case that keeps biting: a
    path typed on a command line — `--out release`, `--generation
    data/raw/wp6_family/generation.json` — is already relative, and asking it
    to be made relative throws. This has broken three scripts after their work
    was done, which is the worst moment for it.

    So: resolve first, then relativise, and fall back to the path as given
    rather than raising. A scratch directory outside the tree is a legitimate
    place to write, and printing its absolute path is the right answer there.
    """
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPO_ROOT)
    except ValueError:
        return Path(path)


def utc_now() -> str:
    """Return the current instant as an ISO 8601 UTC string with a `Z` suffix.

    Every timestamp in v2 is UTC with an explicit zone. A naive local timestamp is
    what makes two runs on the same host impossible to order after a clock change,
    and the OSF ordering claim (spec §4) rests on timestamps being comparable.
    """
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    """Return `sha256:<hex>` for a file's bytes, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def sha256_text(text: str) -> str:
    """Return `sha256:<hex>` for a string's UTF-8 bytes."""
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def porcelain_paths(status: str) -> tuple[str, ...]:
    """The paths named by `git status --porcelain` output, sorted.

    Every line is `XY PATH`: two status columns and a space, either of which
    may itself be a space. So the path starts at column 3 of the UNSTRIPPED
    line; stripping first shifts it.
    """
    return tuple(
        sorted(line[3:].strip() for line in status.splitlines() if line.strip())
    )


def _git(*args: str) -> str | None:
    """Run a git command in the repository, returning stdout or None on failure.

    None rather than a raise: a manifest is still worth writing from a source tree
    that is not a git checkout (a Zenodo download, say), and the absent SHA is
    itself the honest record of that.
    """
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    # rstrip, never strip: `git status --porcelain` begins a worktree-modified
    # line with a SPACE (" M path"), and stripping the whole output removed it
    # from the first line only, so `line[3:]` then cut the path's first
    # character ("esults/v2/..."). Eleven committed manifests carry such paths.
    return done.stdout.rstrip()


class GitState(BaseModel):
    """The commit a run was launched from, and whether the tree was clean."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    commit: str | None = Field(description="full SHA of HEAD, or null outside git")
    branch: str | None = None
    dirty: bool | None = Field(
        default=None,
        description="true when tracked files differ from HEAD; null when unknown",
    )
    dirty_paths: tuple[str, ...] = Field(
        default=(),
        description="paths that make the tree dirty, so the deviation is nameable",
    )
    prereg_commit: str | None = Field(
        default=None, description="SHA the `prereg-v2` tag points at, or null before it"
    )
    prereg_tag: str | None = None
    osf_registration_id: str | None = Field(
        default=None,
        description="OSF registration the ordering claim rests on (spec §4)",
    )
    osf_registration_timestamp: str | None = Field(
        default=None,
        description=(
            "When the registration was created, ISO 8601 UTC. The ordering claim "
            "— no confirmatory call before the registration existed — is a "
            "comparison against this value, so it is recorded per run rather "
            "than asserted once in prose."
        ),
    )
    osf_registration_url: str | None = None
    osf_registration_timestamp_source: str | None = Field(
        default=None,
        description=(
            "How the timestamp was obtained. It matters: while a registration is "
            "pending approval the OSF API returns 401, so the only available "
            "value is the web display in the viewer's timezone, and a derived "
            "timestamp must say that it was derived."
        ),
    )

    @classmethod
    def observe(cls, prereg_tag: str = "prereg-v2") -> GitState:
        """Read the current git state. Never raises; unknowns become None."""
        status = _git("status", "--porcelain")
        paths: tuple[str, ...] = ()
        dirty: bool | None = None
        if status is not None:
            lines = [line for line in status.splitlines() if line.strip()]
            dirty = bool(lines)
            paths = porcelain_paths(status)
        branch = _git("rev-parse", "--abbrev-ref", "HEAD")
        return cls(
            commit=_git("rev-parse", "HEAD"),
            branch=branch if branch != "HEAD" else None,
            dirty=dirty,
            dirty_paths=paths,
            prereg_commit=_git("rev-list", "-n", "1", prereg_tag),
            prereg_tag=prereg_tag,
            osf_registration_id=os.environ.get("OSF_REGISTRATION_ID") or None,
            osf_registration_timestamp=(
                os.environ.get("OSF_REGISTRATION_TIMESTAMP") or None
            ),
            osf_registration_url=os.environ.get("OSF_REGISTRATION_URL") or None,
            osf_registration_timestamp_source=(
                os.environ.get("OSF_REGISTRATION_TIMESTAMP_SOURCE") or None
            ),
        )


class EnvironmentState(BaseModel):
    """Interpreter, lockfile and the versions of the packages that decide numbers."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    python_version: str
    python_executable: str
    platform: str
    uv_lock_hash: str | None = Field(
        default=None,
        description="sha256 of the uv.lock this environment was built from",
    )
    uv_lock_path: str | None = None
    packages: dict[str, str] = Field(
        default_factory=dict,
        description="package name -> version, for every version-sensitive dependency",
    )
    env_record: str | None = Field(
        default=None,
        description="path of the WP-ENV record this environment was frozen in",
    )

    @classmethod
    def observe(
        cls,
        #: The packages whose version can change a v2 number. Listed by name so that
        #: a manifest from a machine missing one says "absent" rather than being
        #: silently shorter than a manifest from a machine that has it.
        tracked: Iterable[str] = (
            "inspect-ai",
            "inspect-evals",
            "vllm",
            "torch",
            "transformers",
            "openai",
            "numpy",
            "scipy",
            "pydantic",
            "jsonschema",
            "pyyaml",
            "matplotlib",
        ),
        uv_lock: Path | None = None,
    ) -> EnvironmentState:
        """Read the running interpreter's state and the versions of `tracked`."""
        from importlib.metadata import PackageNotFoundError, version

        packages: dict[str, str] = {}
        for name in tracked:
            try:
                packages[name] = version(name)
            except PackageNotFoundError:
                packages[name] = "absent"
        packages.update(_torch_build_versions())
        lock = uv_lock if uv_lock is not None else REPO_ROOT / "uv.lock"
        return cls(
            python_version=sys.version.split()[0],
            python_executable=sys.executable,
            platform=platform.platform(),
            uv_lock_hash=sha256_file(lock) if lock.is_file() else None,
            uv_lock_path=_repo_relative(lock) if lock.is_file() else None,
            packages=packages,
        )


def _repo_relative(path: Path) -> str:
    """`path` relative to the repository root, or absolute when it sits outside."""
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _torch_build_versions() -> dict[str, str]:
    """Return torch's CUDA build and the GPU architectures it was compiled for.

    Recorded separately from the torch version because `torch 2.13.0+cu128` and
    `torch 2.13.0+cu130` are different binaries with different kernels, and the
    spec's whole WP-ENV argument is that the kernels are what break. Absent torch
    is recorded as absent rather than omitted.
    """
    try:
        import torch
    except Exception:
        return {"torch.version.cuda": "absent", "torch.cuda.arch_list": "absent"}
    cuda = getattr(torch.version, "cuda", None)
    try:
        arch = ",".join(torch.cuda.get_arch_list())
    except Exception:
        arch = "unavailable"
    return {
        "torch.version.cuda": str(cuda),
        "torch.cuda.arch_list": arch,
    }


class HardwareState(BaseModel):
    """The accelerator a run used, as the driver reports it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    gpu_name: str | None = None
    gpu_memory_total_mib: int | None = None
    gpu_compute_capability: str | None = None
    driver_version: str | None = None
    cuda_driver_version: str | None = Field(
        default=None, description="maximum CUDA version the installed driver supports"
    )
    kernel: str | None = None

    @classmethod
    def observe(cls) -> HardwareState:
        """Read GPU identity from `nvidia-smi`; all fields None without a GPU."""
        kernel = platform.release()
        query = _nvidia_smi(
            "--query-gpu=name,memory.total,compute_cap,driver_version",
            "--format=csv,noheader,nounits",
        )
        if query is None:
            return cls(kernel=kernel)
        first = query.splitlines()[0]
        parts = [part.strip() for part in first.split(",")]
        if len(parts) < 4:
            return cls(kernel=kernel)
        name, memory, capability, driver = parts[:4]
        return cls(
            gpu_name=name,
            gpu_memory_total_mib=int(memory) if memory.isdigit() else None,
            gpu_compute_capability=capability,
            driver_version=driver,
            cuda_driver_version=_cuda_driver_version(),
            kernel=kernel,
        )


def _nvidia_smi(*args: str) -> str | None:
    """Run `nvidia-smi` with `args`, returning stdout or None when unavailable."""
    try:
        done = subprocess.run(
            ["nvidia-smi", *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0 or not done.stdout.strip():
        return None
    return done.stdout.strip()


def _cuda_driver_version() -> str | None:
    """Return the maximum CUDA version the driver supports, parsed from the banner.

    `nvidia-smi --query-gpu` has no field for it, and on WSL2 the banner calls it
    "CUDA UMD Version" rather than "CUDA Version", so both spellings are matched.
    """
    banner = _nvidia_smi()
    if banner is None:
        return None
    for line in banner.splitlines():
        for label in ("CUDA UMD Version", "CUDA Version"):
            if label in line:
                tail = line.split(label, 1)[1]
                token = tail.strip(" :|").split()[0] if tail.strip(" :|") else ""
                if token:
                    return token
    return None


class ModelIdentity(BaseModel):
    """One model a run used, pinned as tightly as its host allows.

    `revision` is a Hugging Face commit SHA for a local model and a provider
    snapshot id for an API model. `fingerprint` holds OpenAI's
    `system_fingerprint`, which is the only handle on the served build behind a
    snapshot id and is what rule 6 of §2 requires for the pinned grader.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str
    role: str = Field(description="grader | monitor | agent | probe")
    revision: str | None = None
    provider_requested: str | None = None
    fingerprints: tuple[str, ...] = ()


class CallTally(BaseModel):
    """Counts and cost for one endpoint a run called."""

    model_config = ConfigDict(extra="forbid")

    calls: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    #: Outcome category -> count. Every call lands in exactly one category, and the
    #: categories sum to `calls` (property-tested). Ground rule 7: nothing is
    #: dropped silently, so `api_error`, `parse_error` and `refusal` are counts
    #: here rather than absences from a denominator.
    outcomes: dict[str, int] = Field(default_factory=dict)
    #: Provider actually observed serving the call -> count. The spec's "provider
    #: requested and provider observed per call (counts)". A requested provider
    #: that never served is the finding, not a nuisance.
    providers_observed: dict[str, int] = Field(default_factory=dict)


class Manifest(BaseModel):
    """Everything about a run except its results. Written at start, rewritten at end."""

    model_config = ConfigDict(extra="forbid")

    manifest_version: str = MANIFEST_VERSION
    run_id: str = Field(description="work package and a UTC stamp, unique per run")
    work_package: str
    description: str
    status: ManifestStatus = "running"
    started_utc: str
    finished_utc: str | None = None
    dry_run: bool = False

    git: GitState
    environment: EnvironmentState
    hardware: HardwareState

    models: tuple[ModelIdentity, ...] = ()
    #: Request parameters exactly as sent, so a reader can reconstruct the call.
    #: Ground rule 9: every sampling parameter is explicit and recorded, never a
    #: provider default.
    request_parameters: dict[str, Any] = Field(default_factory=dict)
    #: Header NAMES only. The interleaved-thinking header is the independent
    #: variable of two v1 arms, so its presence must be recorded; a header VALUE
    #: can carry a key, so values never enter a manifest (ground rule 8).
    header_names: tuple[str, ...] = ()
    seeds: dict[str, int] = Field(default_factory=dict)
    config: dict[str, Any] = Field(
        default_factory=dict, description="the resolved WP config, inlined"
    )
    inputs: dict[str, str] = Field(
        default_factory=dict,
        description="input path -> sha256, verified before use (spec §6, inputs)",
    )
    tallies: dict[str, CallTally] = Field(
        default_factory=dict, description="endpoint label -> counts and cost"
    )
    cost_estimate_usd: float | None = Field(
        default=None, description="the --dry-run estimate, recorded before launching"
    )
    notes: tuple[str, ...] = ()
    path: Path | None = Field(default=None, exclude=True)

    def tally(self, endpoint: str) -> CallTally:
        """Return the tally for `endpoint`, creating it on first use."""
        return self.tallies.setdefault(endpoint, CallTally())

    def record_outcome(self, endpoint: str, outcome: str, count: int = 1) -> None:
        """Add `count` calls to `endpoint` under outcome category `outcome`."""
        tally = self.tally(endpoint)
        tally.calls += count
        tally.outcomes[outcome] = tally.outcomes.get(outcome, 0) + count

    def record_provider(self, endpoint: str, provider: str, count: int = 1) -> None:
        """Note that `provider` was observed serving `count` calls on `endpoint`."""
        tally = self.tally(endpoint)
        tally.providers_observed[provider] = (
            tally.providers_observed.get(provider, 0) + count
        )

    def total_cost_usd(self) -> float:
        """Sum the recorded cost across endpoints."""
        return round(sum(tally.cost_usd for tally in self.tallies.values()), 6)

    def payload(self) -> dict[str, Any]:
        """Return the manifest as a JSON-ready mapping."""
        data = self.model_dump(mode="json", exclude={"path"})
        data["total_cost_usd"] = self.total_cost_usd()
        return data

    def write(self) -> Path:
        """Scrub, validate and atomically write the manifest. Raises without a path.

        Validated on every write, including the `running` one, because a manifest
        that only becomes valid at the end would let a killed run leave an
        unvalidatable file — and the whole reason for writing early is that a
        killed run must leave usable evidence.
        """
        if self.path is None:
            raise ValueError("manifest has no path; build it with open_manifest()")
        from channels_v2.redact import scrub_payload
        from channels_v2.schema import validate_record

        payload = scrub_payload(self.payload())
        validate_record(payload)
        return write_json_atomic(payload, self.path)

    def finalise(self, status: ManifestStatus = "complete") -> Path:
        """Stamp the end time and status, then rewrite. Returns the path written."""
        self.finished_utc = utc_now()
        self.status = status
        return self.write()


def open_manifest(
    work_package: str,
    description: str,
    out_dir: Path,
    *,
    dry_run: bool = False,
    config: Mapping[str, Any] | None = None,
    seeds: Mapping[str, int] | None = None,
    run_id: str | None = None,
    uv_lock: Path | None = None,
) -> Manifest:
    """Create, write and return a `running` manifest for a run about to start.

    Writing before the work begins is deliberate: a killed run leaves a `running`
    manifest, which CI treats as a failure rather than as an absence. The
    alternative — writing only on success — makes an abandoned run invisible, and
    an invisible abandoned run is how a reported denominator stops matching the
    calls that were actually made.
    """
    started = utc_now()
    manifest = Manifest(
        run_id=run_id or f"{work_package}-{started.replace(':', '').replace('-', '')}",
        work_package=work_package,
        description=description,
        started_utc=started,
        dry_run=dry_run,
        git=GitState.observe(),
        environment=EnvironmentState.observe(uv_lock=uv_lock),
        hardware=HardwareState.observe(),
        config=dict(config or {}),
        seeds=dict(seeds or {}),
        path=out_dir / "manifest.json",
    )
    manifest.write()
    return manifest
