"""`git status --porcelain` paths survive intact, including the first line."""

from __future__ import annotations

from channels_v2.provenance import porcelain_paths


def test_a_leading_worktree_modification_keeps_its_first_character() -> None:
    status = " M results/v2/wp1/record.json\n?? .paper/VENUE.md\nM  src/a.py\n"
    assert porcelain_paths(status) == (
        ".paper/VENUE.md",
        "results/v2/wp1/record.json",
        "src/a.py",
    )


def test_empty_status_names_no_path() -> None:
    assert porcelain_paths("") == ()
