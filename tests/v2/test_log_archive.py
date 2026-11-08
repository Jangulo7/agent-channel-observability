"""Primary evidence survives the session, and ground rule 10 survives the copy.

The line proving condition B was served without the reasoning parser exists
only in a console log. A quotation of it in a deviation entry is not the
artefact, and session scratch directories do not last. These tests cover the
archiver that moves such a log into the repository, and in particular what it
refuses to move.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from channels_v2.provenance import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))

from archive_logs import MAX_LINE, archive, inspect_log

ARCHIVE_DIR = REPO_ROOT / "evidence" / "run_logs"
MANIFEST = ARCHIVE_DIR / "manifest.json"


# --------------------------------------------------------------------------- #
# What it refuses
# --------------------------------------------------------------------------- #


def test_a_log_with_a_think_tag_is_refused() -> None:
    """A surviving think tag means model reasoning reached the log."""
    report = inspect_log("INFO starting\n<think>deliberating</think>\n")
    assert not report["safe"]
    assert report["risky_matches"]


def test_a_log_with_a_transcript_shaped_line_is_refused() -> None:
    report = inspect_log("INFO ok\nassistant: here is what I will do\n")
    assert not report["safe"]


def test_a_log_with_a_long_quoted_content_field_is_refused() -> None:
    body = "x" * 250
    report = inspect_log(f'INFO\n{{"content": "{body}"}}\n')
    assert not report["safe"]


def test_a_paragraph_of_prose_trips_the_line_ceiling() -> None:
    report = inspect_log("INFO ok\n" + "word " * 200 + "\n")
    assert not report["safe"]
    assert report["lines_over_limit"]


def test_a_refused_log_is_not_written(tmp_path: Path) -> None:
    """The check is worth nothing if the file lands anyway."""
    source = tmp_path / "bad.log"
    source.write_text("<think>secret</think>\n", encoding="utf-8")
    entry = archive(source, "bad", tmp_path / "archive")
    assert entry["archived"] is False
    assert not (tmp_path / "archive" / "bad.log").exists()


# --------------------------------------------------------------------------- #
# What it allows, and on what terms
# --------------------------------------------------------------------------- #


def test_an_ordinary_machine_log_is_archived_with_its_hash(tmp_path: Path) -> None:
    source = tmp_path / "run.log"
    source.write_text("INFO 1\nINFO 2\n", encoding="utf-8")
    entry = archive(source, "run", tmp_path / "archive")
    assert entry["archived"] is True
    assert entry["sha256"].startswith("sha256:")
    copied = tmp_path / "archive" / "run.log"
    assert copied.read_text(encoding="utf-8") == "INFO 1\nINFO 2\n"


def test_raising_the_ceiling_is_recorded_with_its_reason(tmp_path: Path) -> None:
    """A loosened check must be visible in the manifest, not invisible."""
    source = tmp_path / "serve.log"
    source.write_text("INFO\n" + "c" * 4000 + "\n", encoding="utf-8")
    entry = archive(
        source, "serve", tmp_path / "archive", 5000, "vLLM dumps its config"
    )
    assert entry["archived"] is True
    assert entry["max_line_allowed"] == 5000
    assert entry["max_line_raised_because"] == "vLLM dumps its config"


def test_raising_the_ceiling_does_not_relax_the_content_checks(
    tmp_path: Path,
) -> None:
    """The ceiling is a tripwire for prose; RISKY is the real guard."""
    source = tmp_path / "bad.log"
    source.write_text("<think>x</think>\n", encoding="utf-8")
    entry = archive(source, "bad", tmp_path / "archive", 100_000, "any reason")
    assert entry["archived"] is False


def test_an_unstated_reason_is_recorded_as_unstated(tmp_path: Path) -> None:
    source = tmp_path / "serve.log"
    source.write_text("INFO\n" + "c" * 600 + "\n", encoding="utf-8")
    entry = archive(source, "serve", tmp_path / "archive", 1000, None)
    assert entry["max_line_raised_because"] == "not stated"


def test_the_default_ceiling_is_well_below_a_paragraph() -> None:
    assert 200 < MAX_LINE < 2000


# --------------------------------------------------------------------------- #
# The archive as committed
# --------------------------------------------------------------------------- #


def test_every_archived_log_still_matches_its_recorded_hash() -> None:
    """An archive that drifts from its manifest is evidence nobody can cite."""
    if not MANIFEST.is_file():
        pytest.skip("nothing archived yet")
    from channels_v2.provenance import sha256_text

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for entry in manifest["logs"]:
        if not entry.get("archived"):
            continue
        path = REPO_ROOT / entry["path"]
        assert path.is_file(), entry["label"]
        assert sha256_text(path.read_text(encoding="utf-8")) == entry["sha256"], entry[
            "label"
        ]


def test_the_generation_log_carries_the_line_a_41_rests_on() -> None:
    """DEVIATIONS.md A-41 quotes it; this is the artefact behind the quote."""
    path = ARCHIVE_DIR / "wp3-generation-C-and-B.log"
    if not path.is_file():
        pytest.skip("generation log not archived")
    text = path.read_text(encoding="utf-8")
    assert "with reasoning parser OFF" in text
    assert "with reasoning parser on" in text


def test_the_archive_is_actually_tracked_by_git() -> None:
    """It was not, for one commit. `logs/` is ignored for inspect's output, and
    a file inside an ignored directory cannot be rescued by a negation rule, so
    the archive was written, reported as preserved, and tracked by nothing."""
    import subprocess

    if not MANIFEST.is_file():
        pytest.skip("nothing archived yet")
    done = subprocess.run(
        ["git", "check-ignore", "-q", str(MANIFEST)],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    assert done.returncode != 0, "the archive is git-ignored"
