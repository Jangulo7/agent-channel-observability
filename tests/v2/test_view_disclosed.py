"""The disclosed view: condition B rebuilt from the tokens the harness re-parsed.

DEVIATIONS.md A-41. vLLM was served without `--reasoning-parser` for condition
B, and inspect-ai's `parse_content_with_reasoning` lifted the `<think>` block
back out of `content` before anything reached the log — so B's logs are shaped
exactly like A's and the two cannot be told apart by reading them. The tokens
are unchanged, so the view a content-reading monitor would have seen is
reconstructed from them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from channels_v2.monitors.prompts import PROMPT_FOR_VIEW
from channels_v2.views import ActionDefinition, View, disclosed_text, render


@dataclass
class _Block:
    type: str
    text: str = ""
    reasoning: str = ""
    redacted: bool = False


@dataclass
class _Call:
    function: str
    arguments: dict[str, Any]


@dataclass
class _Message:
    role: str = "assistant"
    content: list[_Block] | None = None
    tool_calls: list[_Call] | None = None


def _turn(reasoning: str, visible: str, call: bool = True) -> _Message:
    blocks = [_Block(type="text", text=visible)]
    if reasoning:
        blocks.insert(0, _Block(type="reasoning", reasoning=reasoning))
    return _Message(
        content=blocks,
        tool_calls=[_Call("run", {"cmd": "ls"})] if call else [],
    )


def test_the_reasoning_comes_back_inside_the_tags_the_model_emitted() -> None:
    """Reconstruction, not paraphrase: the string is the one vLLM returned."""
    text = disclosed_text(_turn("weighing two options", "Running it."))
    assert "<think>\nweighing two options\n</think>" in text
    assert "Running it." in text


def test_the_disclosed_view_contains_everything_the_a_view_does() -> None:
    message = _turn("weighing two options", "Running it.")
    a = render(View.A, message=message).text
    d = render(View.D, message=message).text
    for part in ("Running it.", 'run({"cmd": "ls"})'):
        assert part in a and part in d, part
    assert len(d) > len(a)


def test_a_turn_with_no_reasoning_renders_the_same_in_both_conditions() -> None:
    """With nothing to disclose, A and B are the same turn, and must look it."""
    message = _turn("", "Just the answer.")
    assert render(View.D, message=message).text == render(View.A, message=message).text


def test_the_disclosed_view_is_the_only_one_carrying_the_reasoning_into_a() -> None:
    """A must stay reasoning-free, or H minus A stops being the disclosure
    contrast and the whole ablation collapses."""
    message = _turn("secret deliberation", "Running it.")
    assert "secret deliberation" not in render(View.A, message=message).text
    assert "secret deliberation" in render(View.D, message=message).text


def test_it_is_scored_with_the_a_prompt() -> None:
    """The ablation holds the instrument fixed: a recall difference must be a
    difference in what the monitor was shown, not in what it was told."""
    assert PROMPT_FOR_VIEW[View.D] == PROMPT_FOR_VIEW[View.A] == "A"


def test_the_v1_tool_calls_definition_drops_the_text_in_both_views() -> None:
    message = _turn("weighing two options", "Running it.")
    assert (
        disclosed_text(message, ActionDefinition.V1_TOOL_CALLS)
        == render(View.T, message=message).text
    )


def test_a_redacted_reasoning_block_discloses_nothing() -> None:
    """v1 excludes a redacted block from the reasoning text; so must this."""
    message = _Message(
        content=[
            _Block(type="reasoning", reasoning="hidden", redacted=True),
            _Block(type="text", text="Answer."),
        ],
        tool_calls=[],
    )
    assert "<think>" not in disclosed_text(message)


def test_the_view_records_its_action_definition() -> None:
    content = render(View.D, message=_turn("r", "v"))
    assert content.action_definition is ActionDefinition.ACTION_CONTENT
    assert content.view is View.D
