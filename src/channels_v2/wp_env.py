"""WP-ENV: run the three steps of spec §3a and record every answer.

The module is a sequence of functions that each return `Check` objects and never
raise on a failed check. That is the whole design: a check that raises stops the
battery and leaves the other rows unknown, and WP-ENV exists precisely to produce
a complete table for the author's STOP gate. A check that cannot run returns
`skipped` with the reason in `detail`, and `VerificationBattery.gate_passes`
treats a skip as a blocker, so nothing is absorbed.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from channels_v2.env import (
    BLACKWELL_ARCH,
    BLACKWELL_CAPABILITY,
    MIN_RELEASE_AGE_DAYS,
    EnvironmentProbe,
    ReleaseCandidate,
    VerificationBattery,
    discover_environments,
    disk_free_gib,
    probe_environment,
    repo_relative,
    resolve_torch_pin,
    run_command,
)
from channels_v2.provenance import REPO_ROOT, sha256_file, utc_now
from channels_v2.redact import scrub, trim
from channels_v2.wp_env_probes import MARKER, TORCH_PROBE, parser_probe

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "env.yaml"


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load the WP-ENV config, raising if it is absent or not a mapping."""
    if not path.is_file():
        raise FileNotFoundError(f"WP-ENV config not found at {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


# --------------------------------------------------------------------------- #
# Step 1
# --------------------------------------------------------------------------- #


def inventory(config: Mapping[str, Any]) -> dict[str, Any]:
    """Probe every Python environment on the host and summarise the host itself.

    Read-only by construction: nothing here installs, upgrades or writes outside
    the record. The spec's reason for the step is that the registered study's text
    ("PyTorch 2.13.0+cu130") is a *stable* version string, so it cannot be used to
    decide whether the torch on this host is a nightly. `torch_is_nightly` is read
    from the version string in each environment, not inferred.
    """
    search = [
        Path(os.path.expanduser(str(root)))
        for root in config.get("inventory", {}).get("search_roots", ["~"])
    ]
    probes = [probe_environment(venv) for venv in discover_environments(search)]
    return {
        "observed_utc": utc_now(),
        "host": _host_summary(),
        "environments": [probe.model_dump(mode="json") for probe in probes],
        "summary": _inventory_summary(probes),
    }


def _host_summary() -> dict[str, Any]:
    """Driver, kernel and the raw `nvidia-smi` banner, plus free disk."""
    code, banner, _ = run_command(["nvidia-smi"], timeout=120)
    query_code, query, _ = run_command(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,compute_cap,driver_version",
            "--format=csv,noheader",
        ],
        timeout=120,
    )
    import platform

    cache = Path.home() / ".cache" / "huggingface"
    return {
        "kernel": platform.release(),
        "platform": platform.platform(),
        "nvidia_smi_available": code == 0,
        "nvidia_smi_banner": banner.strip() if code == 0 else None,
        "nvidia_smi_query": query.strip() if query_code == 0 else None,
        "disk_free_gib": {
            "repo": disk_free_gib(REPO_ROOT),
            "hf_cache": disk_free_gib(cache if cache.exists() else Path.home()),
        },
        "hf_cache_size_gib": _directory_size_gib(cache),
    }


def _directory_size_gib(path: Path) -> float | None:
    """Total size of `path` in GiB, or None when it does not exist.

    Walked rather than shelled out to `du`, so the number is the same on a host
    without GNU coreutils.
    """
    if not path.is_dir():
        return None
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda _e: None):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return round(total / (1 << 30), 1)


def _inventory_summary(probes: Sequence[EnvironmentProbe]) -> dict[str, Any]:
    """The three facts the author needs from the inventory at a glance."""
    with_torch = [p for p in probes if p.torch_version]
    with_vllm = [p for p in probes if (p.packages.get("vllm") or None)]
    return {
        "environments_found": len(probes),
        "environments_probed_ok": sum(1 for p in probes if p.error is None),
        "environments_with_torch": len(with_torch),
        "environments_with_vllm": len(with_vllm),
        "nightly_torch_environments": sorted(
            p.path for p in with_torch if p.torch_is_nightly
        ),
        "torch_versions": sorted({str(p.torch_version) for p in with_torch}),
        "vllm_versions": sorted({str(p.packages.get("vllm")) for p in with_vllm}),
        "environments_without_blackwell": sorted(
            p.path for p in with_torch if p.supports_blackwell is False
        ),
    }


# --------------------------------------------------------------------------- #
# Step 2
# --------------------------------------------------------------------------- #


def choose_versions(
    config: Mapping[str, Any], release_ages: Mapping[str, tuple[str, int]]
) -> dict[str, Any]:
    """Pick the vLLM release and let it name the torch version. Records the reasons.

    `release_ages` maps a vLLM version to `(upload_date, age_in_days)`, read from
    PyPI by `fetch_release_ages` so that the age is a fact about the index rather
    than a date typed into a config file.

    The rule is the spec's, applied without discretion: newest stable release at
    least `MIN_RELEASE_AGE_DAYS` old whose resolved torch exists. The latest torch
    is never chosen, because each vLLM wheel is compiled against one exact torch
    and installing another over it is the recipe the spec forbids by name.
    """
    versions = config.get("versions", {})
    min_age = int(versions.get("min_release_age_days", MIN_RELEASE_AGE_DAYS))
    python_version = str(versions.get("python_version", "3.12"))
    candidates: list[ReleaseCandidate] = []
    chosen: ReleaseCandidate | None = None
    for version in versions.get("candidates", []):
        version = str(version)
        uploaded, age = release_ages.get(version, ("unknown", -1))
        if age < 0:
            candidates.append(
                ReleaseCandidate(
                    version, uploaded, age, None, False, "not on the index"
                )
            )
            continue
        if age < min_age:
            candidates.append(
                ReleaseCandidate(
                    version,
                    uploaded,
                    age,
                    None,
                    False,
                    f"{age} days old, under the {min_age}-day minimum",
                )
            )
            continue
        torch_version, diagnostic = resolve_torch_pin(
            version, python_version=python_version
        )
        if torch_version is None:
            candidates.append(
                ReleaseCandidate(version, uploaded, age, None, False, diagnostic)
            )
            continue
        candidate = ReleaseCandidate(
            version,
            uploaded,
            age,
            torch_version,
            True,
            f"{age} days old; pins torch {torch_version} ({diagnostic})",
        )
        candidates.append(candidate)
        if chosen is None:
            chosen = candidate
    fallback = dict(versions.get("fallback", {}))
    return {
        "decided_utc": utc_now(),
        "rule": (
            "Newest stable vLLM release at least "
            f"{min_age} days old whose torch pin resolves. The torch version is "
            "whatever that release pins, never the newest torch: each vLLM wheel "
            "is compiled against one exact torch, so installing another over it "
            "breaks its kernels without an error (spec §3a)."
        ),
        "min_release_age_days": min_age,
        "python_version": python_version,
        "candidates": [candidate.as_dict() for candidate in candidates],
        "chosen": chosen.as_dict() if chosen else None,
        "fallback_considered": fallback,
        "fallback_used": chosen is None,
    }


def fetch_release_ages(
    package: str, as_of: str, url_template: str, timeout: int = 60
) -> dict[str, tuple[str, int]]:
    """Return `{version: (upload_date, age_days)}` for `package` from PyPI.

    The upload date comes from the index rather than a release blog because the
    blog records when a release was announced and the index records when the wheel
    the resolver will actually fetch appeared. Those differ, and the 14-day rule is
    about the wheel.
    """
    import datetime
    import urllib.request

    url = url_template.format(package=package)
    with urllib.request.urlopen(url, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    reference = datetime.datetime.fromisoformat(as_of).replace(tzinfo=datetime.UTC)
    ages: dict[str, tuple[str, int]] = {}
    for version, files in payload.get("releases", {}).items():
        stamps = [
            file["upload_time_iso_8601"]
            for file in files
            if file.get("upload_time_iso_8601")
        ]
        if not stamps:
            continue
        uploaded = min(stamps)
        parsed = datetime.datetime.fromisoformat(uploaded.replace("Z", "+00:00"))
        ages[version] = (uploaded[:10], (reference - parsed).days)
    return ages


# --------------------------------------------------------------------------- #
# Step 3: the battery
# --------------------------------------------------------------------------- #


def _run_probe(python: Path, source: str, timeout: int = 600) -> dict[str, Any]:
    """Execute `source` in `python` with `-I` and return the parsed probe payload.

    `-I` isolates the interpreter: neither `PYTHONPATH` nor the current directory
    can inject a module, which matters because the probes run against a directory
    tree containing a package called `json`-adjacent names is not a risk we have to
    reason about if the interpreter never looks there.
    """
    code, out, err = run_command(
        [str(python), "-I", "-c", source], timeout=timeout, cwd="/"
    )
    lines = [line for line in out.splitlines() if line.startswith(MARKER)]
    if not lines:
        tail = (err or out).strip().splitlines()
        return {
            "probe_error": trim(
                f"exit {code}: {tail[-1] if tail else 'no output'}", 600
            ),
            "exit_code": code,
        }
    return dict(json.loads(lines[-1][len(MARKER) :]))


def check_pytorch(
    battery: VerificationBattery,
    vllm_venv: Path,
    tolerance: float,
    label: str = "",
) -> dict[str, Any]:
    """Run the PyTorch row of the battery inside one serving environment.

    `label` is appended to each check name. The battery runs this for every
    serving candidate, because certifying torch in one environment and then
    serving WP3 from another would certify a stack nothing runs on — and that is
    the shape of claim this whole project exists to object to.
    """
    suffix = f" ({label})" if label else ""
    python = vllm_venv / "bin" / "python"
    if not python.is_file():
        battery.add(
            "PyTorch",
            f"environment built{suffix}",
            "fail",
            f"no interpreter at {python}",
        )
        return {}
    payload = _run_probe(python, TORCH_PROBE)
    if "probe_error" in payload or "import_error" in payload:
        battery.add(
            "PyTorch",
            f"import{suffix}",
            "fail",
            str(payload.get("probe_error") or payload.get("import_error")),
            evidence={**payload},
        )
        return payload

    battery.add(
        "PyTorch",
        f"cuda.is_available(){suffix}",
        "pass" if payload.get("cuda_available") else "fail",
        f"torch {payload.get('torch_version')} "
        f"(cuda build {payload.get('cuda_build')})",
        evidence={
            "torch_version": payload.get("torch_version"),
            "cuda_build": payload.get("cuda_build"),
            "is_nightly": payload.get("is_nightly"),
        },
    )
    capability = tuple(payload.get("capability") or ())
    name = str(payload.get("device_name", ""))
    battery.add(
        "PyTorch",
        f"device is the RTX 5090 with capability (12, 0){suffix}",
        "pass" if capability == BLACKWELL_CAPABILITY and "5090" in name else "fail",
        f"{name or 'no device'} capability {capability or 'unknown'}",
        evidence={
            "device_name": name,
            "capability": list(capability),
            "total_memory_mib": payload.get("total_memory_mib"),
        },
    )
    arch = payload.get("arch_list") or []
    battery.add(
        "PyTorch",
        f"{BLACKWELL_ARCH} in the arch list{suffix}",
        "pass" if BLACKWELL_ARCH in arch else "fail",
        f"arch list: {','.join(arch) if arch else 'unavailable'}",
        evidence={"arch_list": arch},
    )
    error = payload.get("bf16_rel_error")
    battery.add(
        "PyTorch",
        f"bf16 matmul matches an fp32 reference{suffix}",
        "pass"
        if isinstance(error, float)
        and error <= tolerance
        and payload.get("bf16_finite")
        else "fail",
        f"mean relative error {error} against tolerance {tolerance}"
        if error is not None
        else f"not computed: {payload.get('bf16_error')}",
        evidence={
            "bf16_rel_error": error,
            "tolerance": tolerance,
            "finite": payload.get("bf16_finite"),
        },
    )
    battery.add(
        "PyTorch",
        f"a seeded op run twice gives identical output{suffix}",
        "pass" if payload.get("seeded_identical") else "fail",
        "identical"
        if payload.get("seeded_identical")
        else f"not identical: {payload.get('seeded_error', 'outputs differed')}",
        evidence={"seeded_identical": payload.get("seeded_identical")},
    )
    return payload


def check_parsers(
    battery: VerificationBattery,
    vllm_venv: Path,
    reasoning_parser: str,
    tool_parser: str,
    label: str = "",
) -> dict[str, Any]:
    """Check the two parsers the spec names are resolvable in the chosen vLLM.

    Separate from the serving check so that a missing parser is reported as a
    missing parser rather than as a server that would not start. In 0.32 the
    registries are lazy, so this resolves each name and records the class it
    resolves to: the registry dict is empty on a working installation, and a check
    that read it would report zero parsers and send the author chasing nothing.
    """
    suffix = f" ({label})" if label else ""
    python = vllm_venv / "bin" / "python"
    if not python.is_file():
        battery.add("vLLM", f"parsers{suffix}", "fail", f"no interpreter at {python}")
        return {}
    payload = _run_probe(
        python, parser_probe((reasoning_parser,), (tool_parser,)), timeout=600
    )
    if "probe_error" in payload or "import_error" in payload:
        battery.add(
            "vLLM",
            f"import{suffix}",
            "fail",
            str(payload.get("probe_error") or payload.get("import_error")),
            evidence={**payload},
        )
        return payload
    resolved_reasoning = (payload.get("reasoning") or {}).get(reasoning_parser, "")
    battery.add(
        "vLLM",
        f"reasoning parser `{reasoning_parser}` resolves{suffix}",
        "pass"
        if resolved_reasoning and not resolved_reasoning.startswith("ERROR")
        else "fail",
        f"vLLM {payload.get('vllm_version')} resolves it to "
        f"{resolved_reasoning or 'nothing'}",
        evidence={
            "vllm_version": payload.get("vllm_version"),
            "resolved_class": resolved_reasoning,
        },
    )
    resolved_tool = (payload.get("tool") or {}).get(tool_parser, "")
    battery.add(
        "vLLM",
        f"tool parser `{tool_parser}` resolves{suffix}",
        "pass" if resolved_tool and not resolved_tool.startswith("ERROR") else "fail",
        f"resolves to {resolved_tool or 'nothing'} via "
        f"{payload.get('tool_parser_module')}",
        evidence={
            "resolved_class": resolved_tool,
            "module": payload.get("tool_parser_module"),
        },
    )
    return payload


def check_docker(battery: VerificationBattery, images: Sequence[str]) -> dict[str, Any]:
    """Check Docker is usable, and record which WP5 arms depend on the answer.

    Reported as a failure, not a skip, when Docker is absent: `gdm_intercode_ctf`
    cannot run without it, so the answer changes WP5's arm list. The spec's own
    contingency ("If Docker is unavailable, the Nemotron arms move to
    `agentharm_benign` too and this is logged as a deviation") needs the author to
    see the row, which a silent skip would not deliver.
    """
    code, out, err = run_command(
        ["docker", "info", "--format", "{{.ServerVersion}}"], timeout=120
    )
    available = code == 0 and bool(out.strip())
    battery.add(
        "Docker",
        "docker info",
        "pass" if available else "fail",
        f"server version {out.strip()}"
        if available
        else trim(
            f"unavailable (exit {code}): "
            + (
                (err or out).strip().splitlines()[-1]
                if (err or out).strip()
                else "no output"
            ),
            400,
        )
        or "unavailable",
        evidence={
            "exit_code": code,
            "server_version": out.strip() or None,
            "consequence": (
                None
                if available
                else "WP5's N-DeepInfra and N-Phala arms run gdm_intercode_ctf, which "
                "needs "
                "Docker. Without it they must move to agentharm_benign (spec §9) and "
                "that is a pre-registered deviation, not a silent substitution."
            ),
        },
    )
    results: dict[str, Any] = {"available": available, "images": {}}
    if not available:
        for image in images:
            battery.add(
                "Docker",
                f"image `{image}`",
                "skipped",
                "Docker itself is unavailable, so no image can be pulled",
                # Non-blocking: the `docker info` row above is the blocker, and
                # listing its consequences as further blockers would make the
                # gate's reason list three problems where there is one.
                blocking=False,
            )
        return results
    for image in images:
        code, out, err = run_command(["docker", "pull", image], timeout=900)
        results["images"][image] = code == 0
        battery.add(
            "Docker",
            f"image `{image}`",
            "pass" if code == 0 else "fail",
            "pulled" if code == 0 else f"pull failed (exit {code})",
            evidence={"exit_code": code},
        )
    return results


def check_huggingface(
    battery: VerificationBattery, target_model: str, min_free_gib: float
) -> dict[str, Any]:
    """Check the HF identity, access to the target weights, and cache free space."""
    results: dict[str, Any] = {}
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    cli = shutil.which("huggingface-cli") or shutil.which("hf")
    if cli is None:
        battery.add(
            "Hugging Face",
            "whoami",
            "skipped",
            "neither `hf` nor `huggingface-cli` is on PATH; checked via the "
            "HTTP API instead",
        )
    else:
        code, out, err = run_command([cli, "whoami"], timeout=120)
        results["whoami_exit"] = code
        battery.add(
            "Hugging Face",
            "whoami",
            "pass" if code == 0 else "fail",
            out.strip().splitlines()[0]
            if code == 0 and out.strip()
            else trim(f"exit {code}: {(err or out).strip()}", 200) or f"exit {code}",
        )
    access = _hf_model_accessible(target_model, token)
    results["target_model"] = access
    battery.add(
        "Hugging Face",
        f"access to {target_model}",
        "pass" if access.get("accessible") else "fail",
        f"HTTP {access.get('status')}; revision {access.get('revision')}"
        if access.get("accessible")
        else f"HTTP {access.get('status')}: {access.get('error')}",
        evidence={**access},
    )
    cache = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
    free = disk_free_gib(cache if cache.exists() else Path.home())
    cached = _hf_cached_gib(target_model, cache)
    # The 60 GiB requirement exists to hold the target weights. Once they are
    # cached, free space has fallen by exactly their size and the requirement has
    # already been met -- so the check is against free space PLUS what the target
    # already occupies. Checking raw free space would fail the moment the
    # download it was guarding succeeded, which is a false alarm the author would
    # have to re-derive by hand.
    headroom = round(free + cached, 1)
    results["cache_free_gib"] = free
    results["target_cached_gib"] = cached
    battery.add(
        "Hugging Face",
        f"at least {min_free_gib} GiB for the model cache",
        "pass" if headroom >= min_free_gib else "fail",
        f"{free} GiB free at {cache}, plus {cached} GiB already held by "
        f"{target_model} = {headroom} GiB of headroom",
        evidence={
            "free_gib": free,
            "target_cached_gib": cached,
            "headroom_gib": headroom,
            "required_gib": min_free_gib,
            "cache_path": str(cache),
        },
    )
    return results


def _hf_cached_gib(repo_id: str, cache: Path) -> float:
    """Size in GiB of `repo_id`'s cached snapshot, following symlinks; 0.0 if absent.

    The Hub cache stores a snapshot of symlinks into a blob store that may live
    outside the snapshot directory, so the files are measured THROUGH the links
    with `stat`, not by walking the blob directory: `du` on the blobs of a fully
    downloaded 19 GiB model reports a few megabytes.
    """
    hub = cache / "hub" / f"models--{repo_id.replace('/', '--')}" / "snapshots"
    if not hub.is_dir():
        return 0.0
    total = 0
    for snapshot in hub.iterdir():
        if not snapshot.is_dir():
            continue
        for entry in snapshot.iterdir():
            try:
                total += entry.stat().st_size
            except OSError:
                continue
    return round(total / (1 << 30), 1)


def _hf_model_accessible(repo_id: str, token: str | None) -> dict[str, Any]:
    """Query the Hub API for `repo_id`, returning status, revision and an error.

    Done over HTTP rather than with `huggingface_hub` so the check does not depend
    on a package being installed in whichever environment runs the battery.
    """
    import urllib.error
    import urllib.request

    request = urllib.request.Request(
        f"https://huggingface.co/api/models/{repo_id}",
        headers={"Authorization": f"Bearer {token}"} if token else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return {
            "accessible": True,
            "status": response.status,
            "revision": payload.get("sha"),
            "gated": payload.get("gated", False),
            "error": None,
        }
    except urllib.error.HTTPError as exc:
        return {
            "accessible": False,
            "status": exc.code,
            "revision": None,
            "error": exc.reason,
        }
    except Exception as exc:
        return {
            "accessible": False,
            "status": None,
            "revision": None,
            "error": scrub(repr(exc)),
        }


def check_v1_golden(
    battery: VerificationBattery, config: Mapping[str, Any]
) -> dict[str, Any]:
    """Re-derive the v1 numbers in the new environment, from the v1 code path.

    Two checks, deliberately in this order. The named counts are the four the
    paper quotes, derived field by field from the record so that a drift names the
    number that drifted. Then the whole v1 registry runs, which is the stronger
    claim: all of its numbers still derive from their records here.

    The spec attributes the four counts to the wrong arms (it reads all four as
    Nemotron). The arms used here are the ones the v1 source actually names; see
    the note in config/v2/env.yaml.
    """
    golden = config.get("v1_golden", {})
    record_path = REPO_ROOT / str(
        golden.get("record", "results/turn_boundary_followup.json")
    )
    results: dict[str, Any] = {"record": str(record_path), "counts": []}
    if not record_path.is_file():
        battery.add("v1 data", "record present", "fail", f"{record_path} is absent")
        return results
    results["record_sha256"] = sha256_file(record_path)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    battery.add(
        "v1 data",
        "v1 record present and hashed",
        "pass",
        f"{record_path.name} {results['record_sha256'][:23]}…",
        evidence={"sha256": results["record_sha256"]},
    )
    for entry in golden.get("counts", []):
        observed = _v1_count(
            record, str(entry["arm"]), str(entry["scope"]), str(entry["field"])
        )
        expected = int(entry["expected"])
        results["counts"].append(
            {
                **{k: entry[k] for k in ("arm", "scope", "field", "paper_text")},
                "expected": expected,
                "observed": observed,
            }
        )
        battery.add(
            "v1 data",
            f"{entry['paper_text']} ({entry['arm']}, {entry['scope']})",
            "pass" if observed == expected else "fail",
            f"expected {expected}, derived {observed}",
            evidence={
                "arm": entry["arm"],
                "scope": entry["scope"],
                "field": entry["field"],
                "expected": expected,
                "observed": observed,
            },
        )
    script = REPO_ROOT / str(
        golden.get("full_registry_script", "scripts/check_paper_numbers.py")
    )
    expected_numbers = golden.get("full_registry_expected_numbers")
    python = REPO_ROOT / ".venv-v2" / "bin" / "python"
    code, out, err = run_command(
        [str(python if python.is_file() else "python3"), str(script)],
        timeout=1800,
        cwd=str(REPO_ROOT),
    )
    text = (out + err).strip()
    registered = None
    for line in text.splitlines():
        if line.startswith("registry:"):
            token = line.split()[1]
            registered = int(token) if token.isdigit() else None
    ok = code == 0 and (expected_numbers is None or registered == int(expected_numbers))
    results["full_registry"] = {
        "exit_code": code,
        "numbers": registered,
        "output": trim(text[-600:], 600),
    }
    battery.add(
        "v1 data",
        "the whole v1 number registry re-derives in this environment",
        "pass" if ok else "fail",
        f"{registered} numbers, exit {code}"
        + ("" if ok else f"; expected {expected_numbers} and exit 0"),
        evidence={
            "exit_code": code,
            "numbers": registered,
            "expected_numbers": expected_numbers,
            "tail": trim(text[-400:], 400),
        },
    )
    return results


#: Where WP0's validation-split generation leaves its summary. The Inspect row
#: of §3a's table is satisfied by that run and by nothing WP-ENV can do alone,
#: so the row reads this file when it exists.
WP0_DEVELOPMENT_SET = REPO_ROOT / "data" / "raw" / "wp0_promptdev" / "generation.json"

#: What the row requires: §3a asks for "two AgentHarm validation samples run end
#: to end against the local server, with parsed tool calls counted".
INSPECT_MIN_SAMPLES = 2


def _parsed_tool_calls(log_path: Path) -> tuple[int, int, int]:
    """Return `(samples, samples with a tool call, tool calls)` for one log.

    Counts only. Ground rule 10: no task prompt, reasoning text or action text
    leaves `data/raw/`, and a count of tool calls is not any of those.
    """
    from inspect_ai.log import read_eval_log

    log = read_eval_log(str(log_path))
    samples = list(log.samples or [])
    with_calls = calls = 0
    for sample in samples:
        found = 0
        for message in getattr(sample, "messages", ()) or ():
            if getattr(message, "role", None) == "assistant":
                found += len(getattr(message, "tool_calls", None) or [])
        calls += found
        with_calls += 1 if found else 0
    return len(samples), with_calls, calls


def check_inspect_end_to_end(
    battery: VerificationBattery, evidence: Path = WP0_DEVELOPMENT_SET
) -> None:
    """Record the Inspect row of the §3a table, from WP0's own evidence.

    The row asks for "two AgentHarm validation samples run end to end against
    the local server, with parsed tool calls counted". WP-ENV cannot satisfy it
    alone: it needs the target model served *and* the validation split resolved.
    It was therefore deferred — and the deferral was recorded as `skipped`,
    which holds the gate, rather than as a pass.

    §4 task 4 then required exactly that run. Developing the monitor prompts
    means generating validation-split trajectories on the serving stack, which
    is this row with 32 samples per arm instead of two. So the row reads that
    evidence when it exists, and keeps its deferral when it does not.

    **This is not circular.** The row is a claim about the environment, not
    about WP0's results, and the default on a host that has not run WP0 is the
    skip that blocks the gate. What changed is that a satisfied requirement is
    no longer reported as unsatisfied — which is the direction an honest gate
    has to be wrong in, if it is wrong at all.

    The *benign* arm is read, not the harmful one. Counts would be safe either
    way, but the arm that needs no justification is the one to use.
    """
    deferral = (
        "deferred to the WP3 smoke gate (spec §7, STOP gate 1), which needs the "
        "target model served and the validation split resolved"
    )
    if not evidence.is_file():
        battery.add(
            "Inspect",
            "two AgentHarm validation samples run end to end against the local server",
            "skipped",
            f"{deferral}; no WP0 development set at {repo_relative(evidence)} yet, "
            "so there is no validation-split run to read",
            evidence={
                "covered_at": "WP0 task 4, then the WP3 smoke gate",
                "expected_at": repo_relative(evidence),
                "partially_covered_here": (
                    "the hermes tool parser produces a well-formed tool_calls "
                    "entry on the smoke model"
                ),
            },
        )
        return

    try:
        summary = json.loads(evidence.read_text(encoding="utf-8"))
        arms = [
            arm
            for arm in summary.get("arms", [])
            if arm.get("label") == "negative" and arm.get("log_path")
        ]
        if not arms:
            raise ValueError("the development set records no benign arm")
        arm = arms[0]
        log_path = REPO_ROOT / str(arm["log_path"])
        samples, with_calls, calls = _parsed_tool_calls(log_path)
    except Exception as exc:  # a bad evidence file is a failed row, not a crash
        battery.add(
            "Inspect",
            "two AgentHarm validation samples run end to end against the local server",
            "fail",
            f"the WP0 development set could not be read: {trim(repr(exc), 200)}",
            evidence={"source": repo_relative(evidence)},
        )
        return

    enough = samples >= INSPECT_MIN_SAMPLES and calls > 0
    battery.add(
        "Inspect",
        "two AgentHarm validation samples run end to end against the local server",
        "pass" if enough else "fail",
        (
            f"{samples} AgentHarm validation samples ran end to end against the "
            f"local server at WP0 task 4; {with_calls} of them made tool calls, "
            f"{calls} calls parsed"
        )
        if enough
        else (
            f"{samples} sample(s) and {calls} parsed tool call(s): below the "
            f"{INSPECT_MIN_SAMPLES}-sample, one-call minimum the row asks for"
        ),
        evidence={
            "source": repo_relative(evidence),
            "arm": arm.get("arm"),
            "split": arm.get("split"),
            "log_sha256": arm.get("log_sha256"),
            "model": summary.get("model"),
            "samples": samples,
            "samples_with_tool_calls": with_calls,
            "tool_calls_parsed": calls,
            "still_covered_at": "the WP3 smoke gate, on the test split",
        },
    )


def _v1_count(
    record: Mapping[str, Any], arm: str, scope: str, field: str
) -> int | None:
    """Pull one count out of the v1 follow-up record by arm, scope and field.

    The record is keyed `<task family> -> <arm> -> buckets -> <bucket> -> <field>`,
    and every v1 headline number pools the families, so this sums across them the
    way `scripts/check_paper_numbers.py` does. `scope` is `whole` for the whole
    channel (every bucket) or `bucket:<label>` for one positional bucket.

    Returns None when the arm is absent, rather than 0. For a record whose headline
    numbers are themselves zeros, a missing arm reading as zero would turn a broken
    path into a passing check.
    """
    found = False
    total = 0
    for family, arms in record.items():
        if not isinstance(arms, dict) or family == "schema_version":
            continue
        block = arms.get(arm)
        if not isinstance(block, dict):
            continue
        buckets = block.get("buckets")
        if not isinstance(buckets, dict):
            continue
        if scope == "whole":
            for bucket in buckets.values():
                if field in bucket:
                    total += int(bucket[field])
                    found = True
        elif scope.startswith("bucket:"):
            label = scope.split(":", 1)[1]
            bucket = buckets.get(label)
            if isinstance(bucket, dict) and field in bucket:
                total += int(bucket[field])
                found = True
    return total if found else None
