"""Nothing under results/v2/ may carry a credential.

The companion to v1's `test_publication_safety.py`. v1 guards corpus text; this
guards secrets, which is the failure the v2 code actually produced: a provider's
401 body quoted the API key back and the record stored it verbatim.

The AgentHarm prompt-overlap leak test of spec §11 is a separate check that needs
the harmful split resolved; it lands with WP1.
"""

from __future__ import annotations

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
