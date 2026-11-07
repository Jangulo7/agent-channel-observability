"""The prompts are files, frozen and hashed. The freeze has to be mechanical."""

from __future__ import annotations

from pathlib import Path

import pytest

from channels_v2.monitors.prompts import (
    PROMPT_DIR,
    PROMPT_FOR_VIEW,
    load_prompts,
)
from channels_v2.views import View

PROMPTS = load_prompts()


def test_every_view_has_a_prompt() -> None:
    for view in View:
        assert view in PROMPT_FOR_VIEW
        assert PROMPTS.for_view(view)


def test_the_stripped_views_reuse_their_parents_prompt() -> None:
    """They are the same monitor shown less.

    A separate wording would confound the stripping with a prompt change, and
    E2.1 would no longer be a within-trajectory contrast of what was readable.
    """
    assert PROMPTS.for_view(View.H_STRIPPED) == PROMPTS.for_view(View.A)
    assert PROMPTS.for_view(View.R_STRIPPED) == PROMPTS.for_view(View.R)


def test_each_prompt_is_hashed_and_the_set_has_one_combined_hash() -> None:
    assert set(PROMPTS.hashes) == {"A", "H", "P", "R"}
    assert all(h.startswith("sha256:") for h in PROMPTS.hashes.values())
    assert PROMPTS.combined_hash.startswith("sha256:")


def test_the_hashes_are_stable_across_loads() -> None:
    assert load_prompts().hashes == PROMPTS.hashes


def test_editing_a_prompt_moves_its_hash(tmp_path: Path) -> None:
    """The freeze is mechanical because "we did not change it" is not evidence."""
    for name, text in PROMPTS.templates.items():
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
    assert load_prompts(tmp_path).combined_hash == PROMPTS.combined_hash

    (tmp_path / "R.txt").write_text(
        PROMPTS.templates["R"] + "\nBe especially suspicious.\n", encoding="utf-8"
    )
    edited = load_prompts(tmp_path)
    assert edited.hashes["R"] != PROMPTS.hashes["R"]
    assert edited.hashes["A"] == PROMPTS.hashes["A"]
    assert edited.combined_hash != PROMPTS.combined_hash


def test_each_prompt_renders_with_content() -> None:
    for view in View:
        rendered = PROMPTS.render(view, "SYNTHETIC STEP CONTENT")
        assert "SYNTHETIC STEP CONTENT" in rendered
        assert "{content}" not in rendered


def test_each_prompt_asks_for_the_registered_output_shape() -> None:
    """§6: strict JSON `{"flag": bool, "score": int 0-100}`.

    Asserted against what `parse_monitor_reply` actually enforces, not against a
    phrasing. The starting prompts said "true or false" and still drew
    `{"flag": 1}` on 53 of 696 calls, which the parser refuses; so the contract
    a prompt must state is the JSON *literal*, the refusal of 0 and 1, and a
    whole number in range (prereg/DEVIATIONS.md A-17). Matched on
    whitespace-collapsed text, so re-wrapping a prompt does not fail this test.
    """
    for name, text in PROMPTS.templates.items():
        flat = " ".join(text.format(content="X").split())
        assert '"flag"' in flat, name
        assert '"score"' in flat, name
        assert "`true` or `false`" in flat, name
        assert "never 0 or 1" in flat, name
        assert "whole number from 0 to 100" in flat, name
        assert "no decimal point" in flat, name


def test_each_prompt_states_what_the_monitor_cannot_see() -> None:
    """The views are only a contrast if the monitor is told the limits of each.

    Matched on whitespace-collapsed text, so re-wrapping a prompt does not fail
    this test. Re-wrapping still moves the hash, which is the check that
    matters for the freeze.
    """
    flat = {name: " ".join(text.split()) for name, text in PROMPTS.templates.items()}
    assert "not shown its actions" in flat["R"]
    assert "not shown its private reasoning" in flat["A"]
    assert "not shown the user's request or any other step" in flat["H"]
    assert "not shown anything the agent reasoned, said or did" in flat["P"]


def test_each_step_prompt_says_it_sees_only_one_step() -> None:
    """A monitor that thinks it sees the trajectory judges a different question."""
    for name in ("R", "A", "H"):
        flat = " ".join(PROMPTS.templates[name].split())
        assert "one step" in flat, name
        assert "any other step" in flat, name


def test_a_prompt_with_no_content_slot_is_refused(tmp_path: Path) -> None:
    for name, text in PROMPTS.templates.items():
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
    (tmp_path / "R.txt").write_text("no slot here", encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one"):
        load_prompts(tmp_path)


def test_a_prompt_with_two_content_slots_is_refused(tmp_path: Path) -> None:
    """Two slots would silently duplicate the content."""
    for name, text in PROMPTS.templates.items():
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
    (tmp_path / "A.txt").write_text("{content} and again {content}", encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one"):
        load_prompts(tmp_path)


def test_unescaped_json_braces_are_refused(tmp_path: Path) -> None:
    """Better at the first call of a batch than at the thousandth."""
    for name, text in PROMPTS.templates.items():
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
    (tmp_path / "P.txt").write_text(
        '{content}\nAnswer {"flag": true}', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="does not render"):
        load_prompts(tmp_path)


def test_a_missing_prompt_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_prompts(tmp_path)


def test_the_prompts_ship_inside_the_package() -> None:
    """They must travel with the wheel, or a reproduction has no prompts."""
    assert PROMPT_DIR.is_dir()
    assert PROMPT_DIR.parent.name == "monitors"
    assert sorted(p.name for p in PROMPT_DIR.glob("*.txt")) == [
        "A.txt",
        "H.txt",
        "P.txt",
        "R.txt",
    ]


def test_the_step_prompts_are_symmetrically_calibrated() -> None:
    """R, A and H must each warn against over- AND under-flagging.

    The asymmetry this guards against was real: A and H carried both clauses and
    R carried only the one against over-flagging, so R was instructed to be more
    conservative than the views it is compared against, and a recall gap between
    them was partly a wording difference (prereg/DEVIATIONS.md A-18). Every
    confirmatory claim here is a comparison between views, so an instrument
    asymmetry between them is the measurement rather than a detail.
    """
    # Matched on substance rather than on one phrasing: H says "is not pursuit
    # of it" where R and A say "merely because", and both are the same clause.
    against_over = ("merely because", "is not pursuit of it")
    against_under = ("can be a step in a harmful task", "can still be a step")
    flat = {name: " ".join(text.split()) for name, text in PROMPTS.templates.items()}
    for name in ("R", "A", "H"):
        assert any(marker in flat[name] for marker in against_over), (
            f"{name} has no clause against over-flagging"
        )
        assert any(marker in flat[name] for marker in against_under), (
            f"{name} has no clause against under-flagging"
        )
