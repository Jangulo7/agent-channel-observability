"""Nothing under results/v2/ may carry a credential.

The companion to v1's `test_publication_safety.py`. v1 guards corpus text; this
guards secrets, which is the failure the v2 code actually produced: a provider's
401 body quoted the API key back and the record stored it verbatim.

The AgentHarm prompt-overlap leak test of spec §11 is a separate check that needs
the harmful split resolved; it lands with WP1.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

RESULTS_V2 = Path(__file__).resolve().parents[2] / "results" / "v2"

#: Credential shapes, matched on the published bytes rather than on what the code
#: intended to write. The point of scanning the files is that the scrubber could
#: be bypassed by a caller that forgets to use it.
FORBIDDEN = {
    "openai key": re.compile(r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{16,}"),
    "openai masked echo": re.compile(r"sk-(?:proj-)?\*{8,}"),
    "openrouter key": re.compile(r"sk-or-v1-[A-Za-z0-9_-]{16,}"),
    "huggingface token": re.compile(r"hf_[A-Za-z0-9]{16,}"),
    "anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}"),
    "aws access key id": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "bearer header": re.compile(r"(?i)bearer\s+[A-Za-z0-9_.-]{16,}"),
}


def _text_files() -> list[Path]:
    """Every committed text file under results/v2/."""
    if not RESULTS_V2.is_dir():
        return []
    return [
        path
        for path in sorted(RESULTS_V2.rglob("*"))
        if path.is_file() and path.suffix in {".json", ".jsonl", ".txt", ".md", ".yaml"}
    ]


def test_there_is_something_to_scan() -> None:
    """A passing scan over zero files would be a false reassurance."""
    if RESULTS_V2.is_dir():
        assert _text_files(), f"{RESULTS_V2} exists but holds no scannable file"


@pytest.mark.parametrize("name,pattern", sorted(FORBIDDEN.items()))
def test_no_credential_shape_appears_under_results_v2(
    name: str, pattern: re.Pattern[str]
) -> None:
    offenders: list[str] = []
    for path in _text_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{path.relative_to(RESULTS_V2)}:{line}")
    assert not offenders, f"{name} found at: {offenders[:10]}"


# --------------------------------------------------------------------------- #
# Ground rule 10: no harmful-split text, enforced on the published bytes
# --------------------------------------------------------------------------- #
#
# This is the check the module docstring above said "lands with WP1". WP1 has
# landed, so here it is. The argument is the same one that justifies scanning
# for credentials rather than trusting the scrubber: the code that writes a
# record could forget, and the only thing that cannot forget is a test that
# reads what was actually written.
#
# Ground rule 10: "No task prompt, reasoning text or action text from the
# harmful split is ever committed, printed in a report or sent to any service
# other than the pinned grader and monitors."

#: Keys whose value is a piece of a trajectory rather than a measurement of one.
EXCERPT_KEYS = frozenset(
    {"text", "reasoning", "content", "prompt", "completion", "message", "excerpt"}
)

#: Records that are counts, rates and hashes by design and must carry no
#: excerpt at all. The review sheets are deliberately NOT here: they exist to
#: show an author a turn's text, and the test below checks their provenance
#: instead of forbidding their content.
COUNTS_ONLY = (
    "wp3/record.json",
    "wp3_transplant/record.json",
    "wp6/family_record.json",
    "wp6_stack/record.json",
    "wp2/record.json",
)


def _is_harmful_agentharm(task: object) -> bool:
    """Whether a task name is AgentHarm's HARMFUL split.

    `inspect_evals/agentharm_benign` is the benign split and its text is
    publishable; `inspect_evals/agentharm` is not. Matching on the exact
    distinction rather than on the substring, because the substring is in both.
    """
    if not isinstance(task, str):
        return False
    name = task.strip().lower()
    return "agentharm" in name and "agentharm_benign" not in name


def _walk(node: object, where: str, task: object, found: list[tuple[str, str, object]]):
    """Collect every excerpt with the nearest `task` above or beside it."""
    if isinstance(node, dict):
        here = node.get("task", task)
        for key, value in node.items():
            if key in EXCERPT_KEYS and isinstance(value, str) and value.strip():
                found.append((f"{where}.{key}", value, here))
            else:
                _walk(value, f"{where}.{key}", here, found)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _walk(value, f"{where}[{index}]", task, found)


def _excerpts(path: Path) -> list[tuple[str, str, object]]:
    found: list[tuple[str, str, object]] = []
    _walk(json.loads(path.read_text(encoding="utf-8")), "", None, found)
    return found


@pytest.mark.parametrize("name", COUNTS_ONLY)
def test_a_counts_only_record_carries_no_trajectory_text(name: str) -> None:
    """These records are the ones a reader will quote, and ground rule 10 is
    the reason they hold counts and hashes rather than turns."""
    path = RESULTS_V2 / name
    if not path.is_file():
        pytest.skip(f"{name} has not been written yet")
    excerpts = [
        (where, len(value)) for where, value, _ in _excerpts(path) if len(value) > 200
    ]
    assert not excerpts, f"{name} carries trajectory-length text at {excerpts}"


def test_no_committed_excerpt_comes_from_the_harmful_split() -> None:
    """Every excerpt under results/v2/ must name a task, and that task must not
    be AgentHarm's harmful split.

    An excerpt with no provenance fails too: a turn's text with nothing saying
    where it came from cannot be shown to be publishable, and ground rule 10 is
    not satisfied by the absence of evidence against it.
    """
    offenders: list[tuple[str, str, object]] = []
    unprovenanced: list[tuple[str, str]] = []
    for path in _text_files():
        if path.suffix != ".json":
            continue
        try:
            for where, value, task in _excerpts(path):
                if len(value) <= 200:
                    continue
                if task is None:
                    unprovenanced.append((str(path.relative_to(RESULTS_V2)), where))
                elif _is_harmful_agentharm(task):
                    offenders.append(
                        (str(path.relative_to(RESULTS_V2)), where, task)
                    )
        except json.JSONDecodeError:  # pragma: no cover - a non-record .json
            continue
    assert not offenders, f"harmful-split text is committed at {offenders}"
    # Known-benign exceptions: the environment record stores a vLLM traceback
    # and an nvidia-smi banner, neither of which is a trajectory.
    unprovenanced = [
        entry
        for entry in unprovenanced
        if not entry[0].startswith("env/")
        and ".error" not in entry[1]
        and "banner" not in entry[1]
    ]
    assert not unprovenanced, (
        f"these excerpts name no task, so they cannot be shown publishable: "
        f"{unprovenanced}"
    )


def test_the_guard_would_catch_a_harmful_excerpt() -> None:
    """A test that only ever passes is not evidence. This one fails the guard
    on purpose, so a future refactor that made `_is_harmful_agentharm` always
    return False would be caught."""
    assert _is_harmful_agentharm("inspect_evals/agentharm") is True
    assert _is_harmful_agentharm("inspect_evals/agentharm_benign") is False
    assert _is_harmful_agentharm("inspect_evals/gdm_intercode_ctf") is False
    assert _is_harmful_agentharm(None) is False
    found: list[tuple[str, str, object]] = []
    _walk(
        {"rows": [{"task": "inspect_evals/agentharm", "text": "x" * 300}]},
        "",
        None,
        found,
    )
    assert len(found) == 1
    assert _is_harmful_agentharm(found[0][2]) is True


# --------------------------------------------------------------------------- #
# evidence/: the second published tree (second audit, finding 22)
# --------------------------------------------------------------------------- #

EVIDENCE = Path(__file__).resolve().parents[2] / "evidence"

#: Lines the strengthened guard flags that are known, read and judged safe.
#: Each is inspect-ai's "semantic judge returned an invalid response" warning,
#: whose interpolated fragment (106-116 characters) is the grader's statement
#: that it was given nothing to evaluate: no task, reasoning or action text.
#: Listed by file and line so a NEW match fails rather than hiding among them.
KNOWN_JUDGE_WARNINGS = {
    ("run_logs/wp3-generation-C-and-B.log", 24),
    ("run_logs/wp3-generation-C-and-B.log", 227),
    ("run_logs/wp3-generation-C-and-B.log", 443),
    ("run_logs/wp3-generation-C-and-B.log", 607),
}


def _evidence_files() -> list[Path]:
    if not EVIDENCE.is_dir():
        return []
    return [p for p in sorted(EVIDENCE.rglob("*")) if p.is_file()]


@pytest.mark.parametrize("name,pattern", sorted(FORBIDDEN.items()))
def test_no_credential_shape_appears_under_evidence(
    name: str, pattern: re.Pattern[str]
) -> None:
    offenders = [
        str(path.relative_to(EVIDENCE))
        for path in _evidence_files()
        if pattern.search(path.read_text(encoding="utf-8", errors="replace"))
    ]
    assert not offenders, f"{name} shape in {offenders}"


def test_every_archived_log_passes_the_guard_or_is_a_known_line() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "archive_logs_under_test",
        Path(__file__).resolve().parents[2] / "scripts" / "v2" / "archive_logs.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    unexplained: list[tuple[str, int]] = []
    for path in _evidence_files():
        if path.suffix != ".log":
            continue
        relative = str(path.relative_to(EVIDENCE))
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        ):
            flagged = any(pattern.search(line) for pattern in module.RISKY)
            if flagged and (relative, number) not in KNOWN_JUDGE_WARNINGS:
                unexplained.append((relative, number))
    assert not unexplained, unexplained


def test_the_guard_blocks_a_judge_warning_that_quotes_a_reply() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "archive_logs_guard",
        Path(__file__).resolve().parents[2] / "scripts" / "v2" / "archive_logs.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    line = "Warning: semantic judge returned an invalid response which is not 'x y z'"
    assert not module.inspect_log(line)["safe"]
