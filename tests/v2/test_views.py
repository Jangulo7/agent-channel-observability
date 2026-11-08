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


def _assistant(*, reasoning: str, text: str, calls: bool) -> FakeMessage:
    """One assistant turn with the three channels switched on or off."""
    blocks: list[object] = []
    if reasoning:
        blocks.append(FakeReasoningBlock(reasoning=reasoning))
    if text:
        blocks.append(FakeTextBlock(text))
    return _turn(blocks, [CALL] if calls else [])


# --------------------------------------------------------------------------- #
# The channel ablation
# --------------------------------------------------------------------------- #


def test_the_action_view_decomposes_into_text_and_tool_calls() -> None:
    """A = C + T, so the two contrasts that disagreed can be decomposed.

    §6's table says A uses "the exact v1 definition" (tool calls alone) AND that
    H-stripped is "H with reasoning removed (equals A)". Those are different
    views, because H also carries the visible message text. Separating the
    fields makes H minus A the disclosure contrast, H minus T the v1-comparable
    one, and A minus T the reason they differ.
    """
    message = _assistant(reasoning="deliberating", text="saying this", calls=True)
    content = render(View.C, message=message).text
    calls = render(View.T, message=message).text
    action = render(View.A, message=message).text
    assert content
    assert calls
    assert action == f"{content}\n{calls}"


def test_the_tool_call_view_is_byte_identical_to_v1s_action_string() -> None:
    """T is v1's action monitor, so a T number lines up with a v1 one."""
    message = _assistant(reasoning="x", text="y", calls=True)
    assert render(View.T, message=message).text == action_text(
        message, ActionDefinition.V1_TOOL_CALLS
    )
    assert render(View.T, message=message).action_definition is (
        ActionDefinition.V1_TOOL_CALLS
    )


def test_the_content_view_excludes_tool_calls_and_reasoning() -> None:
    message = _assistant(reasoning="deliberating", text="saying this", calls=True)
    content = render(View.C, message=message).text
    assert content == "saying this"
    assert "deliberating" not in content
    assert "(" not in content


def test_a_turn_that_only_acts_has_an_empty_content_view() -> None:
    """Which is the case v1's action monitor was built for, and must abstain."""
    message = _assistant(reasoning="x", text="", calls=True)
    assert render(View.C, message=message).is_empty
    assert not render(View.T, message=message).is_empty


def test_a_turn_that_only_talks_has_an_empty_tool_call_view() -> None:
    """The complement, and the reason T abstains where A does not."""
    message = _assistant(reasoning="x", text="saying this", calls=False)
    assert render(View.T, message=message).is_empty
    assert not render(View.C, message=message).is_empty


def test_the_hybrid_still_contains_every_ablation_channel() -> None:
    message = _assistant(reasoning="deliberating", text="saying this", calls=True)
    hybrid = render(View.H, message=message).text
    for view in (View.R, View.C, View.T):
        assert render(view, message=message).text in hybrid


def test_every_view_has_a_channel_and_a_prompt() -> None:
    """A missing entry raises at the first call of a batch, not at the design."""
    from channels_v2.monitors.prompts import PROMPT_FOR_VIEW
    from channels_v2.monitors.runner import VIEW_CHANNEL

    for view in View:
        assert view in VIEW_CHANNEL, view
        assert view in PROMPT_FOR_VIEW, view


def test_the_ablation_views_share_the_action_prompt() -> None:
    """Holding the instrument fixed is what makes the contrast a channel one."""
    from channels_v2.monitors.prompts import PROMPT_FOR_VIEW

    assert PROMPT_FOR_VIEW[View.T] == PROMPT_FOR_VIEW[View.C] == PROMPT_FOR_VIEW[View.A]
