"""The research log is tracked, so what is in it has to stay publishable.

It was untracked for most of the programme and became tracked on 2026-11-08.
The things that made that safe — no credentials, no corpus text, no absolute
paths from this machine — were true when it was first committed, and this file
is what keeps them true as it grows.
"""

from __future__ import annotations

import re

import pytest

from channels_v2.provenance import REPO_ROOT

LOG = REPO_ROOT / "RESEARCH_LOG.md"


def _text() -> str:
    if not LOG.is_file():
        pytest.skip("no research log")
    return LOG.read_text(encoding="utf-8")


def test_it_is_tracked_and_not_ignored() -> None:
    """The decision this file records. An ignore rule would silently undo it."""
    ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "RESEARCH_LOG.md" not in ignore


def test_it_carries_no_credentials() -> None:
    patterns = (
        r"sk-[A-Za-z0-9_-]{20,}",
        r"sk-or-v1-[A-Za-z0-9]{20,}",
        r"hf_[A-Za-z0-9]{20,}",
        r"(?i)(authorization|bearer)\s*[:=]\s*\S",
    )
    text = _text()
    for pattern in patterns:
        assert not re.search(pattern, text), pattern


def test_it_carries_no_corpus_text() -> None:
    """Ground rule 10 applies to the log like anything else. A `<think>` tag in
    backticks is this project describing a format; one outside them would be a
    transcript."""
    text = _text()
    bare_think = re.findall(r"(?<!`)<\s*think\s*>(?!`)", text)
    assert not bare_think
    assert not re.search(r"^(user|assistant|system)\s*:", text, re.I | re.M)


def test_it_carries_no_absolute_paths_from_this_machine() -> None:
    """A home path is not secret, but it is noise in a public artefact and it
    leaks a username."""
    assert not re.search(r"/home/[a-z0-9_]+/", _text())


def test_it_says_when_and_why_it_became_tracked() -> None:
    """A reader meeting a log that starts mid-programme should not have to
    wonder whether earlier entries were edited."""
    text = _text()
    assert "Tracked from" in text
    assert "unchanged" in text


def test_the_lines_are_a_readable_width() -> None:
    """Not cosmetic: a 2,000-character line in a Markdown log usually means
    pasted output that should have been a file."""
    long_lines = [
        index + 1 for index, line in enumerate(_text().splitlines()) if len(line) > 400
    ]
    assert not long_lines, long_lines
