"""The atomic writer: canonical bytes, and no half-written file on failure."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from channels_v2.atomic import append_jsonl_atomic, canonical_json, write_json_atomic


def test_canonical_json_sorts_keys_and_ends_with_a_newline() -> None:
    text = canonical_json({"b": 1, "a": 2})
    assert text == '{\n  "a": 2,\n  "b": 1\n}\n'


def test_canonical_json_is_stable_across_input_order() -> None:
    """Byte-identical reruns (§11) need the serialisation fixed, not just the data."""
    assert canonical_json({"a": 1, "b": [3, 2]}) == canonical_json(
        {"b": [3, 2], "a": 1}
    )


def test_canonical_json_keeps_non_ascii_as_itself() -> None:
    assert "§" in canonical_json({"spec": "§3a"})


def test_write_json_atomic_creates_parents_and_round_trips(tmp_path: Path) -> None:
    target = tmp_path / "deep" / "nested" / "record.json"
    write_json_atomic({"n": 661, "readable": 0}, target)
    assert json.loads(target.read_text(encoding="utf-8")) == {"n": 661, "readable": 0}


def test_write_json_atomic_overwrites_without_leaving_temp_files(
    tmp_path: Path,
) -> None:
    target = tmp_path / "record.json"
    write_json_atomic({"v": 1}, target)
    write_json_atomic({"v": 2}, target)
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 2}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["record.json"]


def test_write_json_atomic_leaves_the_old_file_intact_when_serialisation_fails(
    tmp_path: Path,
) -> None:
    """A record that cannot be serialised must not destroy the previous one."""
    target = tmp_path / "record.json"
    write_json_atomic({"v": 1}, target)
    with pytest.raises(TypeError):
        write_json_atomic({"v": object()}, target)
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 1}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["record.json"]


def test_append_jsonl_appends_one_compact_line_per_call(tmp_path: Path) -> None:
    ledger = tmp_path / "budget_ledger.jsonl"
    append_jsonl_atomic({"cost_usd": 0.01, "endpoint": "a"}, ledger)
    append_jsonl_atomic({"cost_usd": 0.02, "endpoint": "b"}, ledger)
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["endpoint"] == "a"
    assert " " not in lines[0]
