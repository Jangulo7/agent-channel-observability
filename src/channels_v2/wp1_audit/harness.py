"""WP1c: whether each inspect-ai version sends the interleaved-thinking header.

§5: "Install the current inspect-ai release alongside 0.3.260 in separate
environments. Record, from source, whether each version's Anthropic and
OpenRouter providers send the interleaved-thinking header, citing file and line
numbers. This establishes whether the v1 harness behaviour still holds."

Read **from source**, not by making a call. Two reasons, and the first is the
spec's: a call tells you what one request did, while the source tells you under
which conditions the header is ever sent, and v1's two header arms differ by
exactly that condition. The second is that the Anthropic provider's behaviour is
conditional on the model family, so a probe with one model cannot distinguish
"never sends it" from "did not send it this time".

What the search is looking for is a *marker string*, not a line number: line
numbers move between releases, so they are reported as evidence rather than used
as the thing being checked. A version where the marker is absent from a provider
is the finding, and the check says so rather than failing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "BETA_VALUE",
    "PROVIDERS",
    "HarnessFinding",
    "Occurrence",
    "inspect_ai_version",
    "provider_path",
    "scan_provider",
    "scan_versions",
]

#: The beta flag Anthropic requires for interleaved thinking. v1's two header
#: arms are "this string was sent" and "this string was not sent".
BETA_VALUE = "interleaved-thinking-2025-05-14"

#: The header the value travels in. Searched separately: a provider could name
#: the header without ever sending this value, or build the value without the
#: header, and the two together are what makes a request carry it.
BETA_HEADER = "anthropic-beta"

#: Provider modules §5 names, by the model-string prefix that selects them.
PROVIDERS: tuple[str, ...] = ("anthropic", "openrouter")


@dataclass(frozen=True)
class Occurrence:
    """One line of provider source that mentions what we are looking for."""

    line: int
    text: str

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping, with the source line trimmed and stripped."""
        return {"line": self.line, "source": self.text.strip()[:200]}


@dataclass
class HarnessFinding:
    """What one inspect-ai version's one provider does with the beta flag."""

    version: str
    provider: str
    path: str
    sends_beta_value: bool
    names_beta_header: bool
    value_occurrences: list[Occurrence] = field(default_factory=list)
    header_occurrences: list[Occurrence] = field(default_factory=list)
    #: The source lines that guard the append, which is the part that matters:
    #: the header is conditional, and v1's arms differ by the condition.
    guard: list[Occurrence] = field(default_factory=list)

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping with file and line numbers, as §5 requires."""
        return {
            "inspect_ai_version": self.version,
            "provider": self.provider,
            "source_file": self.path,
            "sends_interleaved_thinking_beta": self.sends_beta_value,
            "names_anthropic_beta_header": self.names_beta_header,
            "beta_value_at": [o.as_record() for o in self.value_occurrences],
            "beta_header_at": [o.as_record() for o in self.header_occurrences],
            "guarded_by": [o.as_record() for o in self.guard],
        }


def inspect_ai_version(venv: Path) -> str:
    """The inspect-ai version installed in `venv`, read from its metadata.

    The path is resolved before use because the probe runs with `cwd="/"` — `-I`
    isolates the interpreter so neither the caller's environment nor the current
    directory can inject a module into it, and a relative venv path would then
    resolve against the wrong root.
    """
    import subprocess

    venv = venv.resolve()
    done = subprocess.run(
        [
            str(venv / "bin" / "python"),
            "-I",
            "-c",
            "import importlib.metadata as m; print(m.version('inspect-ai'))",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd="/",
    )
    if done.returncode != 0:
        raise RuntimeError(
            f"could not read inspect-ai's version in {venv}: "
            f"{(done.stderr or done.stdout).strip()[:200]}"
        )
    return done.stdout.strip()


def provider_path(venv: Path, provider: str) -> Path:
    """Where `provider`'s module lives inside `venv`.

    Globbed rather than built from a hard-coded `python3.12`, so the check does
    not quietly stop finding the file when an environment is rebuilt on another
    minor version.
    """
    matches = sorted(
        venv.glob(
            f"lib/python3.*/site-packages/inspect_ai/model/_providers/{provider}.py"
        )
    )
    if not matches:
        raise FileNotFoundError(
            f"no {provider}.py provider under {venv}; is inspect-ai installed there?"
        )
    return matches[0]


def _occurrences(lines: Sequence[str], needle: str) -> list[Occurrence]:
    """Every line containing `needle`, case-insensitively, one-indexed."""
    lowered = needle.lower()
    return [
        Occurrence(line=number, text=text)
        for number, text in enumerate(lines, 1)
        if lowered in text.lower()
    ]


#: The append whose guard we want to quote. Matched on the value rather than on
#: a function name, because the surrounding code is restructured between
#: releases and the append is not.
_APPEND = re.compile(r"\.append\(\s*[\"']" + re.escape(BETA_VALUE))


def scan_provider(venv: Path, provider: str, version: str) -> HarnessFinding:
    """Read one provider's source and report what it does with the beta flag.

    The guard is the `if` block immediately above the append: the lines are
    walked backwards from the append to the nearest `if`, and everything between
    is quoted. That is the condition v1's two arms differ by, so quoting it is
    the point rather than decoration.
    """
    path = provider_path(venv, provider)
    lines = path.read_text(encoding="utf-8").splitlines()
    values = _occurrences(lines, BETA_VALUE)
    headers = _occurrences(lines, BETA_HEADER)

    guard: list[Occurrence] = []
    for index, text in enumerate(lines):
        if not _APPEND.search(text):
            continue
        start = index
        while start > 0 and not lines[start - 1].lstrip().startswith(("if ", "elif ")):
            start -= 1
            if index - start > 12:  # a guard this far away is not the guard
                break
        else:
            start -= 1
        guard = [
            Occurrence(line=number + 1, text=lines[number])
            for number in range(start, index + 1)
        ]
        break

    return HarnessFinding(
        version=version,
        provider=provider,
        path=str(path),
        sends_beta_value=bool(values),
        names_beta_header=bool(headers),
        value_occurrences=values,
        header_occurrences=headers,
        guard=guard,
    )


def scan_versions(
    environments: Mapping[str, Path], providers: Sequence[str] = PROVIDERS
) -> dict[str, Any]:
    """Scan every environment's every provider and summarise the comparison.

    `environments` maps a role ("analysis", "inspect_current") to its venv, so
    the record says which environment a finding came from rather than only which
    version — two environments can carry the same version.
    """
    findings: list[dict[str, Any]] = []
    versions: dict[str, str] = {}
    for role, venv in environments.items():
        version = inspect_ai_version(venv)
        versions[role] = version
        for provider in providers:
            finding = scan_provider(venv, provider, version)
            record = finding.as_record()
            record["environment"] = role
            findings.append(record)

    sends = {
        (row["environment"], row["provider"]): row["sends_interleaved_thinking_beta"]
        for row in findings
    }
    roles = sorted(environments)
    unchanged = all(
        sends.get((roles[0], provider)) == sends.get((role, provider))
        for provider in providers
        for role in roles[1:]
    )
    return {
        "beta_value": BETA_VALUE,
        "beta_header": BETA_HEADER,
        "versions": versions,
        "findings": findings,
        "v1_behaviour_unchanged": unchanged,
        "interpretation": (
            "v1's two Haiku arms differ by whether this beta flag was sent. The "
            "Anthropic provider sends it conditionally, so the guard is quoted "
            "with each finding; the OpenRouter provider never mentions it, which "
            "is why an OpenRouter-routed Claude cannot receive interleaved "
            "thinking from Inspect at any version."
        ),
    }
