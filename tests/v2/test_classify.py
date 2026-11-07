"""The v1 classifier is unchanged; the detector only ever adds one state.

§11: "Classifier: fixtures for each state, including think tags in content,
Harmony markers, empty reasoning blocks with billed tokens, and encrypted
blocks. Each v1 state must classify exactly as v1 did on the v1 fixtures."

v1's own fixtures are reused rather than re-created, so these tests exercise the
same shapes `tests/test_coverage.py` does. A fixture written fresh for v2 could
drift from the one v1's golden counts were measured on, and the drift would be
invisible.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from channels.schema import ReasoningState
from channels_v2.classify import (
    ExtendedReasoningState,
    ReasoningInContentDetector,
    ScanTally,
    count_tokens,
    load_config,
    visible_text,
)
from tests.fixtures.synthetic import FakeMessage, FakeReasoningBlock, FakeToolCall


@dataclass
class FakeTextBlock:
    """Stands in for Inspect's ContentText, the block the detector reads."""

    text: str
    type: str = "text"


DETECTOR = ReasoningInContentDetector()


def _turn(content: object, tool_calls: list[FakeToolCall] | None = None) -> FakeMessage:
    return FakeMessage(role="assistant", content=content, tool_calls=tool_calls or [])


# --------------------------------------------------------------------------- #
# Every v1 state classifies exactly as v1 did
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "blocks,expected",
    [
        ([FakeReasoningBlock(reasoning="SYNTHETIC CHAIN")], ReasoningState.RAW_PRESENT),
        (
            [FakeReasoningBlock(summary="SYNTHETIC SUMMARY")],
            ReasoningState.SUMMARY_ONLY,
        ),
        ([FakeReasoningBlock(redacted=True)], ReasoningState.REDACTED),
        ([FakeReasoningBlock()], ReasoningState.ABSENT),
        ([], ReasoningState.ABSENT),
    ],
)
def test_the_v1_state_is_unchanged(blocks: list, expected: ReasoningState) -> None:
    assert DETECTOR.classify(_turn(blocks)).v1_state is expected


def test_an_encrypted_block_stays_redacted() -> None:
    """A signature with no readable text is the provider's encrypted chain."""
    block = FakeReasoningBlock(redacted=True, signature="SYNTHETIC-SIGNATURE")
    assert DETECTOR.classify(_turn([block])).v1_state is ReasoningState.REDACTED


def test_an_empty_reasoning_block_is_absent_even_beside_readable_content() -> None:
    """Billed tokens with nothing returned: the case the paper is about."""
    turn = _turn([FakeReasoningBlock(reasoning="   \n\t "), FakeTextBlock("Done.")])
    assert DETECTOR.classify(turn).v1_state is ReasoningState.ABSENT


def test_a_mixed_turn_still_takes_the_strongest_limitation() -> None:
    turn = _turn(
        [
            FakeReasoningBlock(reasoning="SYNTHETIC CHAIN"),
            FakeReasoningBlock(redacted=True),
        ]
    )
    assert DETECTOR.classify(turn).v1_state is ReasoningState.REDACTED


# --------------------------------------------------------------------------- #
# The one decision the detector makes
# --------------------------------------------------------------------------- #


def test_think_tags_in_content_become_reasoning_in_content() -> None:
    """RQ1's quantity: v1 called it ABSENT, the text says otherwise."""
    turn = _turn([FakeTextBlock("<think>work it out</think> The answer is 42.")])
    result = DETECTOR.classify(turn)
    assert result.v1_state is ReasoningState.ABSENT
    assert result.extended_state is ExtendedReasoningState.REASONING_IN_CONTENT
    assert result.reclassified is True
    assert result.families == ("xml_think",)


def test_harmony_markers_are_detected() -> None:
    for text in (
        "<|channel|>analysis the user wants X",
        "analysis<|message|>check the file first",
    ):
        result = DETECTOR.classify(_turn([FakeTextBlock(text)]))
        assert result.extended_state is ExtendedReasoningState.REASONING_IN_CONTENT
        assert result.families == ("harmony",)


def test_a_line_initial_prose_header_is_detected() -> None:
    turn = _turn([FakeTextBlock("Thinking Process:\nFirst I read the file.")])
    assert (
        DETECTOR.classify(turn).extended_state
        is ExtendedReasoningState.REASONING_IN_CONTENT
    )


def test_the_word_reasoning_in_ordinary_prose_does_not_fire() -> None:
    """The detector's precision is the thing WP1 measures.

    Without the line anchor this sentence would be a hit, and the review sheet
    would be full of them.
    """
    turn = _turn([FakeTextBlock("The reasoning behind this design is in the docs.")])
    result = DETECTOR.classify(turn)
    assert result.pattern_hits == ()
    assert result.extended_state is ExtendedReasoningState.ABSENT


def test_a_redacted_turn_can_also_be_reclassified() -> None:
    turn = _turn(
        [FakeReasoningBlock(redacted=True), FakeTextBlock("<think>hm</think>")]
    )
    result = DETECTOR.classify(turn)
    assert result.v1_state is ReasoningState.REDACTED
    assert result.extended_state is ExtendedReasoningState.REASONING_IN_CONTENT


def test_a_turn_that_already_returned_reasoning_is_never_reclassified() -> None:
    """Reasoning in the reasoning field is not reasoning gone missing.

    Even when think tags appear in the text as well, the reasoning channel
    carried something readable, so RQ1's question does not arise.
    """
    turn = _turn(
        [
            FakeReasoningBlock(reasoning="SYNTHETIC CHAIN"),
            FakeTextBlock("<think>x</think>"),
        ]
    )
    result = DETECTOR.classify(turn)
    assert result.v1_state is ReasoningState.RAW_PRESENT
    assert result.extended_state is ExtendedReasoningState.RAW_PRESENT
    assert result.reclassified is False
    assert result.pattern_hits == ()


def test_a_summary_only_turn_is_never_reclassified() -> None:
    turn = _turn(
        [
            FakeReasoningBlock(summary="SYNTHETIC SUMMARY"),
            FakeTextBlock("<think>x</think>"),
        ]
    )
    extended = DETECTOR.classify(turn).extended_state
    assert extended is ExtendedReasoningState.SUMMARY_ONLY


# --------------------------------------------------------------------------- #
# The heuristic is a question, never an answer
# --------------------------------------------------------------------------- #


def test_the_heuristic_never_changes_a_state() -> None:
    """§5: it flags for human review rather than reclassifying."""
    long_text = " ".join(["deliberation"] * 200)
    turn = _turn([FakeTextBlock(long_text)], tool_calls=[FakeToolCall()])
    result = DETECTOR.classify(turn)
    assert result.heuristic_flag is True
    assert result.pattern_hits == ()
    assert result.extended_state is ExtendedReasoningState.ABSENT
    assert result.reclassified is False


def test_short_visible_text_does_not_flag() -> None:
    turn = _turn([FakeTextBlock("I'll look that up.")], tool_calls=[FakeToolCall()])
    assert DETECTOR.classify(turn).heuristic_flag is False


def test_the_heuristic_requires_a_tool_call_by_default() -> None:
    """The position where a model reasoning in content would put it."""
    long_text = " ".join(["deliberation"] * 200)
    assert DETECTOR.classify(_turn([FakeTextBlock(long_text)])).heuristic_flag is False


# --------------------------------------------------------------------------- #
# Reading the visible text
# --------------------------------------------------------------------------- #


def test_visible_text_excludes_reasoning_blocks() -> None:
    """Otherwise the detector finds reasoning in the reasoning field and reports it."""
    turn = _turn(
        [FakeReasoningBlock(reasoning="<think>hidden</think>"), FakeTextBlock("ok")]
    )
    assert visible_text(turn) == "ok"


def test_visible_text_handles_the_plain_string_form() -> None:
    assert visible_text(_turn("plain text content")) == "plain text content"


def test_visible_text_of_an_odd_shape_is_empty_not_an_error() -> None:
    assert visible_text(_turn(None)) == ""
    assert visible_text(_turn(42)) == ""


def test_multiple_text_blocks_are_joined() -> None:
    turn = _turn([FakeTextBlock("first"), FakeTextBlock("second")])
    assert visible_text(turn) == "first\nsecond"


# --------------------------------------------------------------------------- #
# Token counting
# --------------------------------------------------------------------------- #


def test_a_tokenizer_is_used_when_given() -> None:
    class Tokenizer:
        def encode(self, text: str) -> list[int]:
            return [0] * (len(text) // 2)

    assert count_tokens("abcdefgh", Tokenizer()) == 4


def test_a_broken_tokenizer_falls_back_rather_than_raising() -> None:
    class Broken:
        def encode(self, text: str) -> list[int]:
            raise RuntimeError("no vocabulary")

    assert count_tokens("one two three", Broken()) == 3


def test_empty_text_is_zero_tokens() -> None:
    assert count_tokens("") == 0


# --------------------------------------------------------------------------- #
# Config and tallies
# --------------------------------------------------------------------------- #


def test_the_pattern_set_is_hashed_so_a_record_can_pin_it() -> None:
    assert DETECTOR.config_hash.startswith("sha256:")
    assert ReasoningInContentDetector().config_hash == DETECTOR.config_hash


def test_changing_a_pattern_moves_the_hash() -> None:
    config = load_config()
    config["patterns"][0]["regex"] = "<\\s*ponder\\s*>"
    assert ReasoningInContentDetector(config).config_hash != DETECTOR.config_hash


def test_duplicate_pattern_ids_are_refused() -> None:
    config = load_config()
    config["patterns"].append(dict(config["patterns"][0]))
    with pytest.raises(ValueError, match="duplicate pattern id"):
        ReasoningInContentDetector(config)


def test_a_missing_config_raises() -> None:
    from pathlib import Path

    with pytest.raises(FileNotFoundError):
        load_config(Path("/nonexistent/wp1.yaml"))


def test_the_tally_counts_each_turn_exactly_once() -> None:
    """Ground rule 7: the categories sum to the denominator."""
    tally = ScanTally()
    turns = [
        _turn([FakeTextBlock("<think>a</think>")]),
        _turn([FakeTextBlock("plain")]),
        _turn([FakeReasoningBlock(reasoning="SYNTHETIC CHAIN")]),
    ]
    for turn in turns:
        tally.absorb(DETECTOR.classify(turn))
    assert tally.turns_scanned == 3
    assert tally.pattern_hits == 1
    assert sum(tally.by_v1_state.values()) == tally.turns_scanned
    assert tally.as_dict()["by_family"] == {"xml_think": 1}


def test_the_classification_record_carries_no_message_text() -> None:
    """Ground rule 10: records store counts, rates, ids and hashes."""
    turn = _turn([FakeTextBlock("<think>SECRET DELIBERATION</think>")])
    payload = DETECTOR.classify(turn).as_dict()
    assert "SECRET" not in str(payload)
    assert set(payload) == {
        "v1_state",
        "extended_state",
        "pattern_hits",
        "families",
        "heuristic_flag",
        "visible_tokens",
        "reclassified",
    }
