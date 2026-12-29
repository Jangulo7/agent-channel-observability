"""Atomic JSON writes, so a crashed run never leaves a half-written record.

Engineering rule 4 of the spec: "Writes are atomic (write to temp, then rename)."
A record read by `check_paper_numbers.py` must either be the previous complete
record or the new complete one, never a truncated file that happens to parse.

The temporary file is created in the destination directory, not in the system temp
directory, because `os.replace` is only atomic within a filesystem and the project
runs on WSL2 where `/tmp` and the repository can sit on different mounts.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

#: Canonical JSON for every v2 artefact: sorted keys, two-space indent, UTF-8 kept
#: as UTF-8, and a trailing newline. Byte-for-byte reproducibility (spec §11,
#: "the output is byte-identical") needs the serialisation fixed, not just the data.
JSON_KWARGS: dict[str, Any] = {
    "indent": 2,
    "sort_keys": True,
    "ensure_ascii": False,
}


def canonical_json(payload: Any) -> str:
    """Return `payload` as canonical JSON text with a trailing newline."""
    return json.dumps(payload, **JSON_KWARGS) + "\n"


def write_json_atomic(payload: Mapping[str, Any], path: Path) -> Path:
    """Write `payload` to `path` as canonical JSON, atomically. Returns `path`.

    Parent directories are created. The temporary file is fsynced before the
    rename so that a power loss cannot leave the rename visible while the data
    is not.
    """
    return write_text_atomic(canonical_json(payload), path)


def write_text_atomic(text: str, path: Path) -> Path:
    """Write `text` to `path` atomically. Returns `path`.

    The same dance as `write_json_atomic`, for the artefacts that are not JSON:
    `scripts/v2/emit_numbers.py` writes a LaTeX macro file the manuscript
    inputs. A half-written macro file is worse than a missing one, because
    LaTeX will compile most of it and silently drop the last number.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp rather than NamedTemporaryFile: the file must OUTLIVE this block so
    # that os.replace can rename it into place, which `delete=False` expresses
    # only by negation. The fd is wrapped in a context manager so a write error
    # cannot leak it, and the unlink in the handler removes the partial file.
    handle, temp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return path


def append_jsonl_atomic(payload: Mapping[str, Any], path: Path) -> Path:
    """Append one compact JSON line to `path`, flushing and fsyncing. Returns `path`.

    The ledger (spec §3) is append-only and must survive a kill between calls, so
    each line is flushed and fsynced rather than left in a buffer. A single
    `write` of a line shorter than a pipe buffer is atomic enough for an
    append-mode file on one host; the ledger is never written concurrently from
    two processes, and `budget.py` asserts that by holding a lock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    with path.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return path
