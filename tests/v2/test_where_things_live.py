"""Every path this repository names and does not contain is accounted for.

A reader who hits a path that does not resolve cannot tell a deliberate
omission from a broken link, and this repository names a lot of deliberately
absent things: withheld corpora, registrations that live at OSF, specs outside
the published subset, generated files. `prereg/WHERE_THINGS_LIVE.md` is the map.

This test is what keeps the map true. It scans every tracked text file for
repo-relative paths, and fails when one neither resolves nor is accounted for --
so the next person to reference an unpublished file has to say where it went.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from channels_v2.provenance import REPO_ROOT

MAP = REPO_ROOT / "prereg" / "WHERE_THINGS_LIVE.md"

#: The branch a reviewer clones. Two tests compare against it rather than
#: against the working tree, because the distinction between "absent here"
#: and "absent there" is the whole subject of the map.
PUBLISHED = "origin/v2/experiments"

PATH_RE = re.compile(
    r"(?<![\w/.-])((?:results|scripts|src|config|docs|prereg|tests|release|"
    r"evidence|data|coder-kit)/[A-Za-z0-9_./*-]+)"
)
#: The directory-prefixed pattern above misses two kinds of reference that the
#: published branch does carry: paths under a dot-directory, and the handful of
#: internal files that live at the repository root. Both are named in
#: `prereg/DEVIATIONS.md`, which is a record and is not edited to tidy a path,
#: so the map has to account for them and the gate has to see them. Spelled out
#: rather than generalised: a pattern like `[A-Z_]+\.md` would demand that a
#: reference to `DATASHEET.md` resolve at the root, where it does not live.
EXTRA_PATH_RE = re.compile(
    r"(?<![\w/.-])(\.(?:paper|research-plan)/[A-Za-z0-9_./*-]+"
    r"|RESEARCH_LOG\.md|BUILD_LOG\.md|ZENODO_TODO\.md)"
)

TEXT_SUFFIXES = {".md", ".py", ".json", ".yaml", ".yml", ".txt", ".cff", ".toml"}

#: Prefixes the map accounts for as a family rather than file by file: the
#: withheld corpora and the raw trajectory trees, which run to thousands of
#: paths named individually inside the records.
FAMILIES: tuple[str, ...] = (
    "data/raw/",
    "data/inspect-runs",
    "data/inspect_logs",
    "data/METR",
    "data/wikitactics",
    "data/german-collusion-wiki",
    "data/mythos-5-incident-transcript",
    "data/monitor",
    "data/codebook/v1",
    "data/invented",
    "data/not-a-corpus",
    "data/published_record/",
)


def _tracked_text_files() -> list[Path]:
    """Tracked files only, via git.

    An rglob walk reaches `.venv-v2/`, `.research-plan/` and every vendored
    package under them, which between them name thousands of paths that have
    nothing to do with this repository -- and made the first version of this
    test take 78 seconds to produce 200 KB of irrelevant failures.
    """
    listed = subprocess.run(
        ["git", "ls-files"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        check=True,
        text=True,
    ).stdout.splitlines()
    out = []
    for name in listed:
        path = REPO_ROOT / name
        if not path.is_file():
            continue
        if path.suffix in TEXT_SUFFIXES or path.name == "Makefile":
            out.append(path)
    return out


def _named_paths() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in _tracked_text_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in PATH_RE.findall(text) + EXTRA_PATH_RE.findall(text):
            cleaned = match.rstrip(".,);:`'\"")
            found.setdefault(cleaned, set()).add(
                str(path.relative_to(REPO_ROOT))
            )
    return found


def test_the_map_exists_and_names_the_test_that_keeps_it_true() -> None:
    assert MAP.is_file(), "prereg/WHERE_THINGS_LIVE.md is missing"
    assert "test_where_things_live.py" in MAP.read_text(encoding="utf-8")


def test_every_unresolvable_path_is_accounted_for() -> None:
    """The gate. A new reference to an unpublished file fails here."""
    mapped = MAP.read_text(encoding="utf-8")
    unaccounted: dict[str, set[str]] = {}
    for named, citers in _named_paths().items():
        if "*" in named or (REPO_ROOT / named).exists():
            continue
        if named.startswith(FAMILIES):
            continue
        # The map may name it directly, or name the directory it sits in.
        if named in mapped or named.rstrip("/") in mapped:
            continue
        if any(
            parent in mapped
            for parent in (str(Path(named).parent) + "/", str(Path(named).parent))
        ):
            continue
        unaccounted[named] = citers
    assert not unaccounted, (
        "these paths resolve to nothing and are not in "
        "prereg/WHERE_THINGS_LIVE.md: "
        + "; ".join(
            f"{k} (cited by {sorted(v)[0]})"
            for k, v in sorted(unaccounted.items())
        )
    )


def test_the_map_is_not_stale_against_the_published_branch() -> None:
    """A stale map is worse than none: it tells a reader not to look.

    Checked against the published branch rather than this working tree, because
    that is what the map describes. Several files listed here DO exist on a
    working branch -- the specs, the OSF drafts, the 166 MB ledger -- and are
    absent only from what is published, which is the whole point of the file.
    """
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", PUBLISHED],
        cwd=str(REPO_ROOT),
        capture_output=True,
        check=False,
        text=True,
    )
    if listed.returncode != 0:
        pytest.skip(f"{PUBLISHED} is not fetched here")
    published = set(listed.stdout.splitlines())

    # Only the tables claim absence. The prose names present files too -- it
    # says which registration texts ARE kept here and why -- so scanning the
    # whole document flags the very paths the map is pointing a reader at.
    text = MAP.read_text(encoding="utf-8")
    claimed = {
        path
        for line in text.splitlines()
        if line.startswith("|") and not line.startswith("| ---")
        for path in re.findall(r"`([A-Za-z0-9_./-]+)`", line.split("|")[1])
    }
    resolving = sorted(c for c in claimed if c in published)
    assert not resolving, (
        "the map says these are outside the published subset, but the "
        f"published branch carries them: {resolving}"
    )


@pytest.mark.parametrize(
    "entry",
    ["A-12", "A-13", "A-35", "B-21", "B-23"],
)
def test_the_deviations_entries_the_map_cites_exist(entry: str) -> None:
    """The map explains several paths by pointing at a deviation. If an entry
    is renumbered, the explanation silently stops being checkable."""
    text = MAP.read_text(encoding="utf-8")
    if entry not in text:
        pytest.skip(f"the map no longer cites {entry}")
    deviations = (REPO_ROOT / "prereg" / "DEVIATIONS.md").read_text(encoding="utf-8")
    assert f"### {entry}." in deviations, entry


def test_nothing_the_published_branch_names_is_unresolvable_there() -> None:
    """The check that matters, run against the tree a reviewer actually gets.

    The gate above asks whether a path resolves *here*, which is blind to the
    files that exist on a working branch and are deliberately absent from what
    is published -- the research log, the manuscript directory, the specs. A
    reference to one of those resolves locally and dangles publicly, which is
    the only place it matters.
    """
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", PUBLISHED],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
    )
    if listed.returncode != 0:
        pytest.skip(f"{PUBLISHED} is not fetched")
    published = set(listed.stdout.split())
    mapped = MAP.read_text(encoding="utf-8")
    unaccounted: dict[str, str] = {}
    for name in sorted(published):
        if Path(name).suffix not in TEXT_SUFFIXES:
            continue
        blob = subprocess.run(
            ["git", "show", f"{PUBLISHED}:{name}"],
            cwd=str(REPO_ROOT), capture_output=True, check=False,
        )
        if blob.returncode != 0:
            continue
        text = blob.stdout.decode("utf-8", errors="ignore")
        found = PATH_RE.findall(text) + EXTRA_PATH_RE.findall(text)
        for raw in set(found):
            # Prose ends in a full stop and the pattern's character class holds
            # `.`, so a sentence-final path arrives with it attached.
            named = raw.rstrip(".,;:")
            if "*" in named or named in published:
                continue
            if named.startswith(FAMILIES):
                continue
            # A directory resolves if anything published sits under it, and a
            # dotted-module reference, written without its `.py`, if the module
            # file does. (Not spelled as an example here: a path-shaped string
            # in a comment is itself a reference this gate would then chase.)
            stem = named.rstrip("/") + "/"
            if f"{named.rstrip('/')}.py" in published:
                continue
            if any(entry.startswith(stem) for entry in published):
                continue
            if named in mapped or named.rstrip("/") in mapped:
                continue
            parent = str(Path(named).parent)
            if parent + "/" in mapped or parent in mapped:
                continue
            unaccounted[named] = name
    assert not unaccounted, (
        "the published branch names these, they do not resolve there, and "
        "prereg/WHERE_THINGS_LIVE.md does not account for them: "
        + "; ".join(f"{k} (in {v})" for k, v in sorted(unaccounted.items())[:12])
    )
