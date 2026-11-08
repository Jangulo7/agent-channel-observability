"""The Update text says what changed, and no more than what changed.

An Update that revises fields the anomaly did not touch makes the registration
harder to compare against its original, which is the only thing a registration
is for. These tests hold it to the anomaly.
"""

from __future__ import annotations

import pytest

from channels_v2.provenance import REPO_ROOT

UPDATE = REPO_ROOT / "prereg" / "OSF_UPDATE_1_HARNESS.md"
REGISTRATION = REPO_ROOT / "prereg" / "OSF_SUPERSEDING_REGISTRATION.md"


def _text() -> str:
    if not UPDATE.is_file():
        pytest.skip("no update drafted")
    return UPDATE.read_text(encoding="utf-8")


def _flat() -> str:
    """The text with whitespace collapsed.

    The document is hard-wrapped, so a phrase that reads as one line may be
    split across two. Matching raw text would fail on a reflow, which is noise.
    """
    return " ".join(_text().split())


def test_it_names_the_registration_and_the_estimand_it_affects() -> None:
    text = _text()
    assert "u6brn" in text
    assert "E3.2" in text
    assert "H4a-ii" in text


def test_it_names_the_mechanism_precisely_enough_to_check() -> None:
    """ "The harness interfered" is a claim; the file and function are evidence."""
    text = _text()
    assert "parse_content_with_reasoning" in text
    assert "inspect_ai/model/_reasoning.py" in text


def test_it_points_at_the_archived_evidence() -> None:
    text = _text()
    assert "evidence/run_logs/wp3-generation-C-and-B.log" in text
    assert "probe_message_shape.py" in text
    assert "A-41" in text


def test_it_states_that_no_estimand_had_been_computed() -> None:
    """Whether results had been seen is the question every deviation turns on."""
    text = _flat()
    assert "before any estimand" in text or "before any monitor" in text
    assert "no monitor had scored" in text.lower()


def test_it_does_not_rewrite_the_hypothesis() -> None:
    """Rewriting a hypothesis after data collection is the thing registration
    exists to prevent. Only the measurement route changed."""
    text = _text()
    assert "Hypotheses" in text
    section = text.split("Fields deliberately left alone", 1)[1]
    assert "unchanged" in section
    assert "Sample size" in section
    assert "Inference criteria" in section


def test_it_refuses_to_carry_wp6_or_wp7() -> None:
    """Folding a separate study into an Update would make it appear registered
    at u6brn's date, which is backdating by implication."""
    text = _flat()
    assert "not a registration of WP6 or WP7" in text
    assert "own registration before it is run" in text


def test_it_says_what_is_not_evaluable_rather_than_claiming_a_result() -> None:
    """H4a-i is a prediction about the server, and the apparatus sits between
    the server and the record. Not evaluable is not the same as refuted."""
    text = _flat()
    assert "H4a-i" in text
    assert "not evaluable" in text.lower()
    assert "rather than as refuted" in text


def test_the_registration_it_updates_exists_and_is_the_filed_one() -> None:
    assert REGISTRATION.is_file()
    assert "u6brn" in _text()
