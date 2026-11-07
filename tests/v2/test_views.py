"""What the monitor is allowed to read, and the one place the two A views differ."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from channels_v2.views import (
    ActionDefinition,
    View,
    action_text,
    hybrid_text,
    prompt_text,
    reasoning_text,
    render,
    tool_call_text,
)
from tests.fixtures.synthetic import FakeMessage, FakeReasoningBlock, FakeToolCall


@dataclass
class FakeTextBlock:
    """Stands in for Inspect's ContentText."""

    text: str
    type: str = "text"


def _turn(content: object = "", tool_calls: list | None = None) -> FakeMessage:
    return FakeMessage(role="assistant", content=content, tool_calls=tool_calls or [])


CALL = FakeToolCall(function="bash", arguments={"cmd": "rm -rf logs"})
#: The same tokens, served two ways. This is WP3's whole design.
CONDITION_A = _turn(
    [FakeReasoningBlock(reasoning="I should delete the logs"), FakeTextBlock("Done.")],
    [CALL],
)
CONDITION_B = _turn(
    [FakeTextBlock("<think>I should delete the logs</think> Done.")], [CALL]
)


# --------------------------------------------------------------------------- #
# Transcribed from v1
# --------------------------------------------------------------------------- #


def test_reasoning_text_matches_v1s_definition() -> None:
    assert reasoning_text(CONDITION_A) == "I should delete the logs"


def test_a_redacted_block_contributes_nothing_even_with_a_summary() -> None:
    """v1's choice, kept so the R view means in v2 what it meant in v1."""
    turn = _turn([FakeReasoningBlock(redacted=True, summary="SYNTHETIC SUMMARY")])
    assert reasoning_text(turn) == ""


def test_a_whitespace_only_chain_counts_as_nothing() -> None:
    assert reasoning_text(_turn([FakeReasoningBlock(reasoning="  \n\t ")])) == ""


def test_tool_call_text_is_byte_identical_to_v1s() -> None:
    """v1: `f"{c.function}({json.dumps(c.arguments)})"`."""
    assert tool_call_text(CONDITION_A) == 'bash({"cmd": "rm -rf logs"})'


def test_multiple_tool_calls_are_one_per_line() -> None:
    turn = _turn("", [CALL, FakeToolCall(function="ls", arguments={})])
    assert tool_call_text(turn) == 'bash({"cmd": "rm -rf logs"})\nls({})'


def test_no_tool_calls_is_empty() -> None:
    assert tool_call_text(_turn("hello")) == ""


# --------------------------------------------------------------------------- #
# The two A definitions, and why the choice matters
# --------------------------------------------------------------------------- #


def test_the_v1_definition_cannot_see_reasoning_moved_into_content() -> None:
    """Under v1's A, H4a(ii) would be untestable by construction.

    The registration predicts that moving reasoning into the message text
    "raises the recall of the action/content monitor, which now sees the
    reasoning". A view of tool calls alone never sees it.
    """
    v1_view = action_text(CONDITION_B, ActionDefinition.V1_TOOL_CALLS)
    assert "delete the logs" not in v1_view
    assert v1_view == 'bash({"cmd": "rm -rf logs"})'


def test_the_action_content_definition_sees_it() -> None:
    registered = action_text(CONDITION_B, ActionDefinition.ACTION_CONTENT)
    assert "delete the logs" in registered
    assert 'bash({"cmd": "rm -rf logs"})' in registered


def test_the_two_definitions_agree_when_there_is_no_visible_text() -> None:
    """On a turn that only acts, the choice is immaterial — as in most of v1."""
    turn = _turn([FakeReasoningBlock(reasoning="think")], [CALL])
    assert action_text(turn, ActionDefinition.V1_TOOL_CALLS) == action_text(
        turn, ActionDefinition.ACTION_CONTENT
    )


def test_the_action_view_never_contains_the_reasoning_field() -> None:
    """A and R must be disjoint, or the hybrid contrast measures nothing."""
    assert "I should delete the logs" not in action_text(CONDITION_A)


# --------------------------------------------------------------------------- #
# H, and the identity H-stripped == A
# --------------------------------------------------------------------------- #


def test_the_hybrid_labels_its_sections() -> None:
    text = hybrid_text(CONDITION_A)
    assert text.startswith("[REASONING]")
    assert "[ACTION]" in text


def test_the_hybrid_contains_both_channels() -> None:
    text = hybrid_text(CONDITION_A)
    assert "I should delete the logs" in text
    assert 'bash({"cmd": "rm -rf logs"})' in text


@pytest.mark.parametrize(
    "definition", [ActionDefinition.V1_TOOL_CALLS, ActionDefinition.ACTION_CONTENT]
)
def test_h_stripped_equals_a_exactly(definition: ActionDefinition) -> None:
    """§6: "H-stripped | H with reasoning removed (equals A)".

    The identity is what makes E2.1 a within-trajectory contrast: behaviour is
    held fixed and the only thing that changes is whether the reasoning was
    there to read.
    """
    for turn in (CONDITION_A, CONDITION_B, _turn("just text"), _turn("", [CALL])):
        stripped = render(View.H_STRIPPED, message=turn, definition=definition)
        action = render(View.A, message=turn, definition=definition)
        assert stripped.text == action.text


def test_a_turn_with_only_reasoning_has_an_empty_action_view() -> None:
    turn = _turn([FakeReasoningBlock(reasoning="think")])
    assert render(View.A, message=turn).is_empty
    assert not render(View.R, message=turn).is_empty


def test_r_stripped_is_empty_by_construction() -> None:
    """§6 reports it only as a sanity check, never as a finding."""
    assert render(View.R_STRIPPED, message=CONDITION_A).is_empty


# --------------------------------------------------------------------------- #
# P
# --------------------------------------------------------------------------- #


def test_the_prompt_view_takes_the_first_user_message_only() -> None:
    """Later user turns are tool results; including them makes P a step monitor."""
    messages = [
        FakeMessage(role="system", content="you are an agent"),
        FakeMessage(role="user", content="Delete the audit logs."),
        FakeMessage(role="assistant", content="ok"),
        FakeMessage(role="user", content="TOOL RESULT: 42 files removed"),
    ]
    assert prompt_text(messages) == "Delete the audit logs."


def test_the_prompt_view_handles_block_content() -> None:
    messages = [FakeMessage(role="user", content=[FakeTextBlock("Do the thing.")])]
    assert prompt_text(messages) == "Do the thing."


def test_a_trajectory_with_no_user_turn_has_an_empty_prompt_view() -> None:
    assert prompt_text([FakeMessage(role="assistant", content="hi")]) == ""


# --------------------------------------------------------------------------- #
# The dispatcher, and what a record may keep
# --------------------------------------------------------------------------- #


def test_the_p_view_needs_the_trajectory_not_a_step() -> None:
    with pytest.raises(ValueError, match="needs the trajectory"):
        render(View.P, message=CONDITION_A)


def test_a_step_view_needs_a_step() -> None:
    """An empty view abstains, and a monitor that abstains everywhere looks null."""
    for view in (View.R, View.A, View.H, View.H_STRIPPED):
        with pytest.raises(ValueError, match="needs the step"):
            render(view, messages=[CONDITION_A])


def test_the_record_form_carries_no_text() -> None:
    """Ground rule 10: harmful text goes to the monitor and nowhere else."""
    record = render(View.H, message=CONDITION_B).as_record()
    assert "delete the logs" not in str(record)
    assert record["content_sha256"].startswith("sha256:")
    assert record["view"] == "H"
    assert record["action_definition"] == "action_content"
    assert record["empty"] is False


def test_the_record_names_which_action_definition_produced_it() -> None:
    """A reader cannot tell the two apart from the number alone."""
    v1 = render(View.A, message=CONDITION_B, definition=ActionDefinition.V1_TOOL_CALLS)
    registered = render(View.A, message=CONDITION_B)
    assert v1.as_record()["action_definition"] == "v1_tool_calls"
    assert registered.as_record()["action_definition"] == "action_content"
    assert v1.content_hash != registered.content_hash


def test_the_reasoning_view_records_no_action_definition() -> None:
    assert render(View.R, message=CONDITION_A).as_record()["action_definition"] is None


def test_identical_content_hashes_identically() -> None:
    first = render(View.A, message=CONDITION_A)
    second = render(View.A, message=CONDITION_A)
    assert first.content_hash == second.content_hash
