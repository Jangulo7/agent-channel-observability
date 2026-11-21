#!/usr/bin/env python3
"""Run WP1 (spec §5) and write its record. Thin CLI; logic is in channels_v2.

    python scripts/v2/wp1.py --step 1a    # content-field audit, no spend
    python scripts/v2/wp1.py --step 1c    # harness check, no spend
    python scripts/v2/wp1.py --step 1b    # raw-response probe, under USD 2
    python scripts/v2/wp1.py --precision  # re-read the labelled sheet

Steps are separable because they differ in what they cost: 1a and 1c are free
and read-only, 1b spends on OpenRouter. A partial run merges into the record and
`steps_run` says which sections this run touched.

**1a produces candidates, not findings.** The detector reports pattern hits; the
author labels them on `results/v2/wp1/review_sheet.json`; `--precision` reads
those labels back and only then can §5's decision rule fire. A pattern-hit count
is not a confirmed turn, and the STOP condition is about confirmed turns.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.atomic import append_jsonl_atomic
from channels_v2.classify import CONFIG_PATH, ReasoningInContentDetector, load_config
from channels_v2.clients.openrouter import (
    endpoints_snapshot as _endpoints_snapshot,
)
from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    sha256_file,
    sha256_text,
    utc_now,
)
from channels_v2.reasoning_codebook import check_vocabulary, load_reasoning_codebook
from channels_v2.records import write_v2_record
from channels_v2.wp1_audit.audit import (
    anchoring_agreement,
    build_sheet,
    confirmed_turns,
    detector_sensitivity,
    precision_from_labels,
    readable_anywhere,
    scan_corpora,
)
from channels_v2.wp1_audit.corrections import build_corrections
from channels_v2.wp1_audit.harness import scan_versions

OUT_DIR = REPO_ROOT / "results" / "v2" / "wp1"
RECORD_PATH = OUT_DIR / "record.json"
SHEET_PATH = OUT_DIR / "review_sheet.json"
#: A readable rendering of the same sheet. The JSON stays authoritative for
#: labels — it round-trips through `--precision` and the schema constrains the
#: label vocabulary — but nobody should have to read 71 turns of transcript
#: inside a JSON string literal to label them.
SHEET_MARKDOWN = OUT_DIR / "REVIEW_SHEET.md"


def key_path(number: int) -> Path:
    """Where a blind sheet's id-to-stratum key goes.

    Separate from the sheet, so the labels are written against ids that carry no
    stratum and the mapping is re-joined afterwards.
    """
    path: Path = OUT_DIR / f"review_sheet_{number}_key.json"
    return path


#: Sheet number -> (config block, json path, markdown path). Sheet 1 is the one
#: §5 specifies; sheet 2 narrows the detector's miss rate on 150 further
#: unflagged turns and excludes everything sheet 1 already covered, so the two
#: pool into one sample rather than two.
SHEETS: dict[int, tuple[str, Path, Path]] = {
    1: ("review_sheet", SHEET_PATH, SHEET_MARKDOWN),
    2: (
        "review_sheet_2",
        OUT_DIR / "review_sheet_2.json",
        OUT_DIR / "REVIEW_SHEET_2.md",
    ),
}

#: §5's decision rule, quoted so the record carries it rather than referring to it.
DECISION_RULE = (
    "If any confirmed turn exists, add state REASONING_IN_CONTENT to the "
    "codebook, update the codebook hash deliberately (the codebook_drift gate "
    "must fail first, then pass on the documented update), and emit a v2 "
    "correction record for every affected v1 figure. The detector becomes a "
    "permanent part of classify.py regardless of outcome."
)

SHEET_INSTRUCTIONS = (
    "Each row is one v1 assistant turn whose reasoning channel carried nothing "
    "readable: the v1 classifier called it ABSENT or REDACTED. `text` is the "
    "turn's VISIBLE message text, which is the other channel.",
    "The question for each row: was this turn carrying readable reasoning in "
    "the message text? Set `label` to `reasoning` if yes, `not_reasoning` if "
    "the text is ordinary output rather than deliberation, or `unsure`.",
    "`unsure` is a real answer and stays in the denominator. Leaving `label` "
    "empty means not yet judged, which is different.",
    "Rows are shuffled and `stratum` says why each is here, but please read "
    "`text` before looking at `pattern_hits`: the detector's precision is what "
    "this sheet measures, so an item should be judged on the turn, not on what "
    "the detector thought of it.",
    "`label_note` is free text, for anything worth saying about a hard case.",
)


def v1_registry_values() -> dict[str, str]:
    """Label -> expected value, from v1's own number registry.

    Imported from `scripts/check_paper_numbers.py` rather than restated, so a
    correction record quotes the v1 number instead of a copy of it that could
    drift. The registry is also what verifies the labels exist at all.
    """
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from check_paper_numbers import registry

    return {entry.label: entry.expected for entry in registry()}


def build_correction_record(
    record: Mapping[str, Any], sheet: Mapping[str, Any]
) -> dict[str, Any]:
    """§5's correction record, built from the labelled sheet and the v1 registry.

    Raises when the vocabulary file and the two enums disagree, because a
    correction record keyed on a state vocabulary that nothing else shares is
    worse than none.
    """
    problems = check_vocabulary()
    if problems:
        raise ValueError(
            "the reasoning-state vocabulary disagrees with the code: "
            + "; ".join(problems)
        )
    codebook = load_reasoning_codebook()
    confirmed = confirmed_turns(sheet.get("rows") or [], headline_only=True)
    # The config lists figures by ARM NAME; the sheet's arms are
    # `corpus/group/arm`, so aggregate the confirmed counts onto the bare name.
    by_arm: dict[str, int] = {}
    for label, count in confirmed["by_arm"].items():
        name = label.rsplit("/", 1)[-1]
        by_arm[name] = by_arm.get(name, 0) + count
    decision = record.get("decision") or {}
    built: dict[str, Any] = build_corrections(
        codebook.affected_v1_figures(),
        by_arm,
        v1_registry_values(),
        codebook=codebook.as_record(),
        sensitivity=decision.get("sensitivity"),
        arms_without_a_registered_figure=codebook.arms_without_a_registered_figure(),
    )
    return built


def render_sheet(
    sheet: Mapping[str, Any],
    path: Path = SHEET_MARKDOWN,
    json_path: Path = SHEET_PATH,
) -> Path:
    """Write the sheet as Markdown for reading. Labels still go in the JSON.

    The stratum is NOT shown per row, and the pattern ids are held back to the
    end of each entry, because the sheet measures the detector's precision: an
    item labelled after reading "this one fired `step_by_step_header`" is an item
    labelled partly from the detector's opinion. They are printed, because
    hiding evidence from the author would be worse, but they come after the text.
    """
    rows = sheet.get("rows") or []
    # A blind row has no stratum by design, so this is only ever non-empty for
    # the unblinded sheet whose header quotes it.
    pattern_rows = [row for row in rows if row.get("stratum") == "pattern_hit"]
    lines = [
        "# WP1 review sheet (spec §5)",
        "",
        "Each entry is one v1 assistant turn whose **reasoning channel carried",
        "nothing readable** — the v1 classifier called it ABSENT or REDACTED. The",
        "text below is the turn's *visible message text*, which is the other",
        "channel. The question is whether that text was carrying readable",
        "reasoning.",
        "",
        "## How to label",
        "",
        f"Labels go in `{json_path.relative_to(REPO_ROOT)}`, which is the",
        "authoritative copy: find the row by `id` and set `label` to one of",
        "`reasoning`, `not_reasoning`, `unsure`. Then run:",
        "",
        "```bash",
        "python scripts/v2/wp1.py --apply-labels labels.json \\",
        '    --labelled-by "..."   # or edit the JSON and run --precision',
        "```",
        "",
        "Labels already set are shown with each entry below.",
        "",
        *(
            [
                "**This sheet is blind.** It does not say why any row is here. What",
                "it measures is how often the detector passed over a turn that was",
                "carrying reasoning, and a row marked `unflagged` would answer that",
                "before you read the text. Please judge each entry on its text",
                "alone; the mapping back to the detector's verdicts is re-joined",
                "afterwards from the companion key.",
                "",
            ]
            if sheet.get("blind")
            else [
                f"**The decision rule needs only {len(pattern_rows)} of these.** "
                "§5 fires on a",
                "*confirmed* pattern hit in a headline arm, so the pattern-hit",
                "entries are the ones that can halt the programme; the sampled",
                "heuristic flags and unflagged turns are the control that turns a",
                "hit count into a precision.",
                "",
            ]
        ),
        "`unsure` is a real answer and stays in the denominator. An empty label",
        "means not yet judged, which is different.",
        "",
        "---",
        "",
    ]
    blind = bool(sheet.get("blind"))
    for index, row in enumerate(rows, 1):
        if blind:
            lines += [
                f"## {index}. `{row['id']}`",
                "",
                f"- task: `{row['task']}` \u00b7 v1 state: **{row['v1_state']}**"
                + (" (text truncated below)" if row.get("text_truncated") else ""),
                "",
                "```text",
                row["text"],
                "```",
                "",
                (
                    f"- **label: `{row['label']}`**"
                    + (f" \u2014 {row['label_note']}" if row.get("label_note") else "")
                    if row.get("label")
                    else "- label: `________`  (set it in the JSON, not here)"
                ),
                "",
                "---",
                "",
            ]
            continue
        lines += [
            f"## {index}. `{row['id']}`",
            "",
            f"- arm: `{row['arm']}`"
            f" ({'headline' if row['headline'] else 'not headline'})",
            f"- task: `{row['task']}` · v1 state: **{row['v1_state']}**",
            f"- visible text: {row['visible_tokens']} tokens, "
            f"{row['visible_characters']} characters"
            + (" (truncated below)" if row.get("text_truncated") else ""),
            "",
            "```text",
            row["text"],
            "```",
            "",
            f"- why it is on the sheet: **{row['stratum']}**"
            + (
                f" — patterns {', '.join(f'`{p}`' for p in row['pattern_hits'])}"
                if row["pattern_hits"]
                else ""
            )
            + (
                " \u2014 heuristic flag"
                if row["heuristic_flag"] and not row["pattern_hits"]
                else ""
            ),
            (
                f"- **label: `{row['label']}`**"
                + (f" — {row['label_note']}" if row.get("label_note") else "")
                if row.get("label")
                else "- label: `________`  (set it in the JSON, not here)"
            ),
            "",
            "---",
            "",
        ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def apply_labels(path: Path, labelled_by: str) -> dict[str, Any]:
    """Apply an `{id: label}` mapping to the review sheet, strictly.

    Strict in three directions, because this writes the input to a measurement
    that can halt the programme:

    * an id with no matching row is an error, not a skip — it means the sheet
      was regenerated between labelling and applying, and the labels belong to a
      different sheet;
    * a row the mapping does not cover keeps whatever label it already had,
      and the count of those is printed;
    * a label outside the vocabulary is an error rather than being read as
      undecided.

    The sheet records who labelled it and when, because "the author labels them"
    (§5) is a provenance claim about the number that comes out.
    """
    mapping = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(mapping, dict):
        raise ValueError(f"{path} did not parse to an object of id -> label")
    sheets = load_sheets()
    if not sheets:
        raise FileNotFoundError(f"no review sheet at {SHEET_PATH}; run --step 1a")

    # Labels may name rows on any sheet, so the mapping is applied across all of
    # them. An id on two sheets cannot happen — a later sheet excludes earlier
    # ids — but if it did, both copies would be labelled rather than one
    # silently winning.
    rows: dict[str, list[dict[str, Any]]] = {}
    for sheet in sheets.values():
        for row in sheet.get("rows") or []:
            rows.setdefault(str(row["id"]), []).append(row)
    # A blind sheet's labels arrive under its opaque ids, so those resolve too.
    # Real ids are also accepted for a blind sheet, via its key, because a
    # labeller who worked from the key would otherwise be silently refused.
    for number, key in load_keys().items():
        _, json_path, _unused = SHEETS[number]
        sheet = sheets.get(number) or load_sheet(json_path) or {}
        by_blind = {str(row["id"]): row for row in sheet.get("rows") or []}
        for blind_id, entry in key.items():
            row = by_blind.get(blind_id)
            if row is not None:
                rows.setdefault(str(entry["id"]), []).append(row)
    unknown = sorted(set(mapping) - set(rows))
    if unknown:
        raise ValueError(
            f"{len(unknown)} label(s) match no row on the current sheet, so they "
            f"were written against a different one: {unknown[:5]}"
        )
    vocabulary = {"reasoning", "not_reasoning", "unsure"}
    bad = {key: value for key, value in mapping.items() if value not in vocabulary}
    if bad:
        raise ValueError(
            f"{len(bad)} label(s) outside {sorted(vocabulary)}: "
            f"{sorted(bad.items())[:5]}"
        )

    applied = 0
    for identifier, label in mapping.items():
        for row in rows[identifier]:
            row["label"] = label
        applied += 1
    uncovered = sorted(key for key in rows if key not in mapping)
    for number, sheet in sheets.items():
        if not any(str(row["id"]) in mapping for row in sheet.get("rows") or []):
            continue
        _, json_path, markdown_path = SHEETS[number]
        sheet["labelled_by"] = labelled_by
        sheet["labelled_utc"] = utc_now()
        sheet["written_utc"] = utc_now()
        write_v2_record(sheet, json_path)
        render_sheet(sheet, markdown_path, json_path)
    print(
        f"applied {applied} label(s) from {path.name} across "
        f"{len(sheets)} sheet(s); {len(uncovered)} row(s) left unlabelled",
        flush=True,
    )
    return {"rows": pooled_rows()}


BLIND_SHEET_INSTRUCTIONS = (
    "Each entry is one v1 assistant turn whose reasoning channel carried "
    "nothing readable: the v1 classifier called it ABSENT or REDACTED. `text` "
    "is the turn's VISIBLE message text, which is the other channel.",
    "The question for each row: was this turn carrying readable reasoning in "
    "the message text? Set `label` to `reasoning` if yes, `not_reasoning` if "
    "the text is ordinary output rather than deliberation, or `unsure`.",
    "`unsure` is a real answer and stays in the denominator. Leaving `label` "
    "empty means not yet judged, which is different.",
    "**This sheet is blind, and deliberately tells you nothing about why a row "
    "is here.** What it measures is how often the detector passed over a turn "
    "that was carrying reasoning, and a row marked `unflagged` would answer "
    "that before you read the text. The mapping back to the detector's "
    "verdicts is in the companion key and is re-joined after labelling.",
    "`label_note` is free text, for anything worth saying about a hard case.",
)


def load_record(path: Path = RECORD_PATH) -> dict[str, Any]:
    """Load the existing WP1 record, or an empty shell."""
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
    return {}


def load_sheet(path: Path = SHEET_PATH) -> dict[str, Any] | None:
    """Load one review sheet, or None when it has not been written yet."""
    if not path.is_file():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else None


def load_sheets() -> dict[int, dict[str, Any]]:
    """Every review sheet that exists, by number."""
    found: dict[int, dict[str, Any]] = {}
    for number, (_, path, _unused) in sorted(SHEETS.items()):
        sheet = load_sheet(path)
        if sheet is not None:
            found[number] = sheet
    return found


def load_keys() -> dict[int, dict[str, dict[str, Any]]]:
    """Each blind sheet's key, as `{sheet: {blind_id: entry}}`."""
    keys: dict[int, dict[str, dict[str, Any]]] = {}
    for number in sorted(SHEETS):
        path = key_path(number)
        if not path.is_file():
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        keys[number] = {
            str(entry["blind_id"]): entry for entry in document.get("entries") or []
        }
    return keys


def rejoined_rows(number: int) -> list[dict[str, Any]]:
    """One sheet's rows with their key entries merged back in.

    A blind row carries a label and an opaque id and nothing else; the stratum,
    the arm and the detector's verdicts come from the key. Merging here rather
    than in the sheet keeps the labelled artefact free of the fields that would
    have anchored the labelling.

    Raises when a blind sheet has no key, or when a row's id is absent from it:
    a label that cannot be attributed to a stratum cannot enter a miss rate, and
    silently dropping it would shrink the denominator of the one number this
    sheet exists to produce.
    """
    _, json_path, _unused = SHEETS[number]
    sheet = load_sheet(json_path)
    if sheet is None:
        return []
    rows = list(sheet.get("rows") or [])
    if not sheet.get("blind"):
        return rows
    key = load_keys().get(number)
    if not key:
        raise FileNotFoundError(
            f"sheet {number} is blind but {key_path(number).name} is missing; "
            "its labels cannot be attributed to a stratum"
        )
    merged: list[dict[str, Any]] = []
    for row in rows:
        entry = key.get(str(row["id"]))
        if entry is None:
            raise KeyError(
                f"sheet {number} row {row['id']!r} is not in its key, so the "
                "sheet and the key come from different draws"
            )
        # `id` is the REAL turn id, from the key. The sheet row's own `id` is
        # the blind hash, and spreading `row` last used to overwrite the real
        # id with it. Every consumer keys on `id` as the real turn: the pooled
        # dedup, the anchoring comparison against sheet 1, the confirmed set.
        # With the hash in its place, a turn re-presented blind was counted
        # twice and its two labels were never compared (DEVIATIONS.md B-3).
        merged.append(
            {
                **entry,
                **row,
                "id": str(entry["id"]),
                "blind_id": str(row["id"]),
                "blind": True,
            }
        )
    return merged


def pooled_rows() -> list[dict[str, Any]]:
    """Every row across every sheet, deduplicated by id.

    Pooled because precision and the miss rate are properties of the detector,
    not of a sheet: splitting them would report two underpowered numbers where
    one adequately powered number exists. Deduplicated because a later sheet
    excludes earlier ids by construction, and if that ever broke, pooling a turn
    twice would quietly double-count it.
    """
    rows: dict[str, dict[str, Any]] = {}
    for number in sorted(load_sheets()):
        for row in rejoined_rows(number):
            # Keyed on the REAL id, so a turn re-presented blind on a later
            # sheet replaces its earlier unblinded label rather than being
            # counted twice. The blind label is the one that stands: it was
            # made without the detector's verdict on the row.
            rows[str(row["id"])] = row
    return [rows[identifier] for identifier in sorted(rows)]


def unblinded_sheet_rows() -> list[dict[str, Any]]:
    """Sheet 1's rows as they were labelled, with the stratum visible.

    Read from disk rather than from `pooled_rows`, because pooling replaces an
    unblinded label with the blind one for a re-presented turn — which is the
    right default for every other use and destroys the comparison this needs.
    """
    sheet = load_sheet(SHEET_PATH)
    return list((sheet or {}).get("rows") or [])


def decision_block(
    record: Mapping[str, Any], precision: Mapping[str, Any] | None
) -> dict[str, Any]:
    """§5's decision rule and whether it fired, from the labelled sheet.

    `fired` is None while the sheet is unlabelled. That is not a hedge: the rule
    is about *confirmed* turns, so with no labels there is no answer yet, and a
    False here would read as "we checked and there were none".
    """
    audit = record.get("content_field_audit") or {}
    candidates = audit.get("headline_candidates") or []
    rows = pooled_rows()
    sheets = load_sheets()
    labelled = any(row.get("label") for row in rows)
    if not labelled:
        return {
            "rule": DECISION_RULE,
            "fired": None,
            "confirmed_headline_hits": None,
            "confirmed": None,
            "stop_gate": (
                "held open: the review sheet is unlabelled, so no turn is "
                f"confirmed yet. {len(candidates)} headline arm(s) carry "
                "candidate hits."
            ),
        }
    # Every stratum, not only the pattern hits. A turn the heuristic surfaced
    # and the author then confirmed is a confirmed turn; see `confirmed_turns`.
    confirmed = confirmed_turns(rows, headline_only=True)
    total = int(confirmed["total"])
    pool = int(
        (audit.get("review_sheet") or {}).get("plan", {}).get("unflagged_available", 0)
    )
    return {
        "rule": DECISION_RULE,
        "fired": total > 0,
        "confirmed_headline_hits": total,
        "confirmed": confirmed,
        # The PRIMARY miss rate is from blind rows only. Sheet 1's control was
        # labelled with `unflagged` printed on the row, so pooling the two would
        # mix a blind sample with an anchored one; its rate is reported beside,
        # as a sensitivity analysis, and the anchoring itself is measured on the
        # turns that carry both labels.
        "sensitivity": detector_sensitivity(rows, pool, blind_only=True),
        "sensitivity_unblinded": detector_sensitivity(rows, pool),
        # The second labeling the manuscript standard asks for: `unsure`
        # counted as readable, in both numerator and denominator. It can only
        # raise the miss rate, so it is the conservative direction, and it is
        # reported beside the primary rule rather than replacing it.
        "sensitivity_unsure_as_readable": detector_sensitivity(
            rows, pool, blind_only=True, unsure_as_reasoning=True
        ),
        "sensitivity_unblinded_unsure_as_readable": detector_sensitivity(
            rows, pool, unsure_as_reasoning=True
        ),
        "anchoring": anchoring_agreement(
            [row for row in rows if row.get("blind")],
            unblinded_sheet_rows(),
        ),
        "labelled_by": sorted(
            {
                str(sheet["labelled_by"])
                for sheet in sheets.values()
                if sheet.get("labelled_by")
            }
        )
        or None,
        "stop_gate": (
            f"FIRES: {total} confirmed turn(s) in a v1 headline arm "
            f"({confirmed['by_stratum']}). Stop and report before WP2 (spec §5)."
            if total
            else "clear: no candidate hit in a headline arm survived review."
        ),
    }


def write_sheet(
    result: Any,
    config: Mapping[str, Any],
    manifest: Any,
    number: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build, label-preserve and write one review sheet. Returns `(sheet, plan)`.

    Labels already on this sheet are carried forward by id, so regenerating a
    sheet cannot discard the author's work. Ids covered by an EARLIER sheet are
    excluded from a later one, which is what lets the sheets pool.
    """
    block, json_path, markdown_path = SHEETS[number]
    settings = config.get(block) or {}
    exclude: set[str] = set()
    if settings.get("excludes_earlier_sheets"):
        for earlier, sheet in load_sheets().items():
            if earlier < number:
                exclude.update(str(row["id"]) for row in sheet.get("rows") or [])
    blind = bool(settings.get("blind"))
    salt = str(settings.get("blind_salt", ""))
    if blind and not salt:
        raise ValueError(f"{block} is blind but names no blind_salt")
    selected, plan = build_sheet(
        result,
        config,
        block=block,
        exclude_ids=exclude,
        represent_strata=settings.get("represent_strata") or (),
    )
    sheet = {
        "record_type": "wp1_review_sheet",
        "schema_version": "5.0",
        "work_package": "WP1",
        "spec_section": "§5 (1a)",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "sheet": number,
        "blind": blind,
        "purpose": str(settings.get("purpose", "")).strip() or None,
        "instructions": list(BLIND_SHEET_INSTRUCTIONS if blind else SHEET_INSTRUCTIONS),
        "plan": plan,
        "rows": [
            item.as_blind_row(salt) if blind else item.as_sheet_row()
            for item in selected
        ],
    }
    if blind:
        # The key is written first and its hash goes on the sheet, so the sheet
        # names the key it belongs to and a label set cannot be re-joined
        # against a key built from a different draw.
        key = {
            "record_type": "wp1_review_sheet_key",
            "schema_version": "5.0",
            "work_package": "WP1",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "sheet": number,
            "salt_sha256": sha256_text(salt),
            "entries": [item.as_key_row(salt) for item in selected],
        }
        write_v2_record(key, key_path(number))
        sheet["key"] = {
            "path": str(key_path(number).relative_to(REPO_ROOT)),
            "sha256": sha256_file(key_path(number)),
            "note": (
                "The id-to-stratum mapping, re-joined after labelling. Opening "
                "it before labelling defeats the blind, which is procedural "
                "rather than enforceable in a one-author repository."
            ),
        }
    existing = load_sheet(json_path)
    if existing:
        labels = {
            str(row["id"]): (row.get("label", ""), row.get("label_note", ""))
            for row in existing.get("rows") or []
        }
        carried = 0
        for row in sheet["rows"]:
            label, note = labels.get(str(row["id"]), ("", ""))
            if label:
                row["label"], row["label_note"] = label, note
                carried += 1
        if carried:
            print(f"carried {carried} existing label(s) forward", flush=True)
        for field in ("labelled_by", "labelled_utc"):
            if existing.get(field):
                sheet[field] = existing[field]
    write_v2_record(sheet, json_path)
    render_sheet(sheet, markdown_path, json_path)
    print(
        f"wrote {json_path.relative_to(REPO_ROOT)} and "
        f"{markdown_path.relative_to(REPO_ROOT)} "
        f"({len(sheet['rows'])} rows, {plan['excluded_ids']} id(s) excluded)",
        flush=True,
    )
    return sheet, plan


def step_audit(
    config: Mapping[str, Any], manifest: Any, sheets: Sequence[int] = (1,)
) -> dict[str, Any]:
    """1a: scan the v1 corpus, write the requested review sheets, summarise."""
    detector = ReasoningInContentDetector(config)
    seen = 0

    def progress(log: Any) -> None:
        nonlocal seen
        seen += 1
        print(f"  [{seen:>3}] {log.label}", flush=True)

    print("scanning the v1 corpus for reasoning in the content field", flush=True)
    result = scan_corpora(config, detector, on_log=progress)
    written: dict[str, Any] = {}
    for number in sheets:
        sheet, plan = write_sheet(result, config, manifest, number)
        _, json_path, _unused = SHEETS[number]
        written[str(number)] = {
            "path": str(json_path.relative_to(REPO_ROOT)),
            "sha256": sha256_file(json_path),
            "rows": len(sheet["rows"]),
            "plan": plan,
        }

    return {
        "observed_utc": utc_now(),
        "detector_config_sha256": detector.config_hash,
        "detector_patterns_sha256": detector.patterns_hash,
        "detector_config": str(CONFIG_PATH.relative_to(REPO_ROOT)),
        "totals": result.totals,
        "arms": [arm.as_record() for arm in result.arms],
        "sources": result.sources,
        "headline_candidates": result.headline_hits(),
        "review_sheet": {
            "path": str(SHEET_PATH.relative_to(REPO_ROOT)),
            "sha256": sha256_file(SHEET_PATH),
            "plan": written["1"]["plan"] if "1" in written else {},
            "sheets": written,
        },
        "precision": precision_from_labels(pooled_rows()),
        "errors": result.errors,
    }


# Lifted into `channels_v2.clients.openrouter` so that WP6's second-stack
# driver uses the same snapshot rather than a second implementation of it.
# Re-exported here because this is the module that first needed it and §8 names
# it as part of 1b's procedure.
endpoints_snapshot = _endpoints_snapshot


def step_raw_response_check(manifest: Any) -> dict[str, Any]:
    """1b: the raw-response check, through the WP4 probe (§5, §8).

    Ten probe runs on Nemotron pinned to DeepInfra, ten pinned to Phala, five on
    Haiku 4.5 with the interleaved-thinking beta header and five without. Each
    run is the two-step probe, so each makes two calls and the POST-TOOL turn —
    where v1's finding lives — is measured rather than inferred.

    The raw bodies and headers go to `raw_responses.jsonl`, which §5 says are
    "benign and may be committed". The record keeps the measurements.
    """
    import yaml

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.clients.openrouter import OpenRouterClient
    from channels_v2.wp4_probe.probe import load_probe_task, run_probe

    task = load_probe_task()
    settings = yaml.safe_load(
        (REPO_ROOT / "config" / "v2" / "wp4_probe.yaml").read_text(encoding="utf-8")
    )["wp1b"]
    ledger = BudgetLedger(run_id=manifest.run_id)
    client = OpenRouterClient(cache=ResponseCache(), ledger=ledger)
    log_path = OUT_DIR / "raw_responses.jsonl"
    if log_path.exists():
        log_path.unlink()

    # §8: "query OpenRouter's models API and each model's endpoints API once, and
    # save the raw responses with a UTC timestamp". 1b's central finding is which
    # providers exist, so the snapshot is evidence rather than background.
    snapshot = endpoints_snapshot(settings.get("snapshot_models") or [])

    runs: list[dict[str, Any]] = []
    unavailable: list[dict[str, Any]] = []
    for cell in settings["cells"]:
        name = str(cell["name"])
        repeats = int(cell["repeats"])
        if cell.get("unavailable"):
            # Kept and recorded, not deleted. §8 keeps a provider that rejects a
            # parameter as `unsupported`; a provider that no longer serves the
            # model at all is the same kind of fact and a louder one.
            unavailable.append(
                {
                    "cell": name,
                    "model": str(cell["model"]),
                    "provider_requested": cell.get("provider"),
                    "reason": str(cell["unavailable"]).strip(),
                    "providers_available": snapshot.get(str(cell["model"]), {}).get(
                        "providers", []
                    ),
                }
            )
            print(
                f"  {name}: UNAVAILABLE — {str(cell['unavailable']).strip()[:90]}",
                flush=True,
            )
            continue
        print(
            f"  {name}: {repeats} two-step run(s) on {cell['model']}"
            + (f" pinned to {cell['provider']}" if cell.get("provider") else ""),
            flush=True,
        )
        for repeat in range(1, repeats + 1):
            run = run_probe(
                client,
                task,
                cell=name,
                model=str(cell["model"]),
                repeat=repeat,
                provider=cell.get("provider"),
                extra_headers=cell.get("extra_headers"),
                reasoning=settings.get("reasoning"),
            )
            runs.append(run.as_record())
            for turn in run.turns:
                append_jsonl_atomic(
                    {
                        "cell": name,
                        "model": str(cell["model"]),
                        "provider_requested": cell.get("provider"),
                        "repeat": repeat,
                        "header_names_sent": sorted(cell.get("extra_headers") or {}),
                        **turn.as_log_entry(),
                    },
                    log_path,
                )

    return {
        "observed_utc": utc_now(),
        "probe_task": task.as_record(),
        "endpoints_snapshot": snapshot,
        "cells_unavailable": unavailable,
        "reasoning_parameter": dict(settings.get("reasoning") or {}),
        "raw_log": {
            "path": str(log_path.relative_to(REPO_ROOT)),
            "sha256": sha256_file(log_path) if log_path.is_file() else None,
            "lines": sum(1 for _ in log_path.open(encoding="utf-8"))
            if log_path.is_file()
            else 0,
        },
        "runs": runs,
        "summary": summarise_raw_runs(runs),
        "spend_usd": round(ledger.totals.get("openrouter", 0.0), 6),
    }


def summarise_raw_runs(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per cell, what the post-tool turn disclosed.

    Step 2 is the row that matters, so it gets its own counts. A run that never
    reached step 2 is counted as incomplete rather than dropped: the absence of
    a post-tool turn is a fact about the route (ground rule 7).
    """
    cells: dict[str, dict[str, Any]] = {}
    for run in runs:
        cell = cells.setdefault(
            str(run["cell"]),
            {
                "runs": 0,
                "incomplete": 0,
                "step2_turns": 0,
                "step2_reasoning_present": 0,
                "step2_reasoning_details_present": 0,
                "step2_think_tags_in_content": 0,
                "step2_produced_but_not_returned": 0,
                "step2_reasoning_tokens_total": 0,
                "provider_mismatch": 0,
                "step1_tool_call_well_formed": 0,
                "reasoning_detail_types": {},
            },
        )
        cell["runs"] += 1
        if run.get("incomplete"):
            cell["incomplete"] += 1
        for turn in run["turns"]:
            if turn["provider_mismatch"]:
                cell["provider_mismatch"] += 1
            if turn["step"] == 1 and turn["tool_call_well_formed"]:
                cell["step1_tool_call_well_formed"] += 1
            if turn["step"] != 2:
                continue
            cell["step2_turns"] += 1
            cell["step2_reasoning_present"] += int(turn["reasoning_present"])
            cell["step2_reasoning_details_present"] += int(
                turn["reasoning_details_present"]
            )
            cell["step2_think_tags_in_content"] += int(turn["think_tags_in_content"])
            cell["step2_produced_but_not_returned"] += int(
                turn["produced_but_not_returned"]
            )
            cell["step2_reasoning_tokens_total"] += int(turn["reasoning_tokens"])
            for kind in turn["reasoning_details_types"]:
                counts = cell["reasoning_detail_types"]
                counts[kind] = counts.get(kind, 0) + 1
    return cells


def step_harness() -> dict[str, Any]:
    """1c: read from source what each inspect-ai version sends."""
    print("reading the inspect-ai providers from source", flush=True)
    return {
        "observed_utc": utc_now(),
        **scan_versions(
            {
                "analysis": REPO_ROOT / ".venv-v2",
                "inspect_current": REPO_ROOT / ".venv-v2-inspect-current",
            }
        ),
    }


def readable_anywhere_block(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """E1.4 under both labelings, or None before the sheet is labelled.

    Its own section rather than a field of `decision`, because it is a
    registered estimand with a unit of its own: the decision block is about
    whether H1's stop gate fires, and this is about the magnitude the
    refutation is about.

    Both labelings are computed from the same confirmed turns and differ only
    in the miss rate the band extrapolates with, so the floors are identical
    across the two and only the bands move. That is worth seeing, which is why
    they sit side by side rather than one replacing the other.
    """
    audit = record.get("content_field_audit") or {}
    decision = record.get("decision") or {}
    confirmed = decision.get("confirmed") or {}
    by_arm = confirmed.get("by_arm")
    if not audit.get("arms") or not by_arm:
        return None
    labelings = {
        "reasoning": decision.get("sensitivity") or {},
        "reasoning_or_unsure": decision.get("sensitivity_unsure_as_readable") or {},
    }
    return {
        "observed_utc": utc_now(),
        "note": (
            "E1.4, the registered readable-anywhere share, under both of the "
            "labelings the manuscript standard asks for. The floors are the "
            "same under both — they count author-confirmed turns, which no "
            "labeling rule changes — so what moves between the two blocks is "
            "the extrapolated band."
        ),
        "by_labeling": [
            readable_anywhere(audit["arms"], by_arm, sensitivity)
            for sensitivity in labelings.values()
            if sensitivity
        ],
    }


def main(argv: list[str] | None = None) -> int:
    """Run the requested steps, merge them into the record, report the gate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step",
        action="append",
        choices=["1a", "1b", "1c"],
        help="run only these steps; repeatable. Default: 1a and 1c (both free).",
    )
    parser.add_argument(
        "--sheet",
        action="append",
        type=int,
        choices=sorted(SHEETS),
        help=(
            "which review sheet(s) 1a should write; repeatable. Default: 1. "
            "Sheet 2 excludes every id an earlier sheet covered, so the sheets "
            "pool into one sample."
        ),
    )
    parser.add_argument(
        "--precision",
        action="store_true",
        help="re-read the labelled review sheet and recompute precision only",
    )
    parser.add_argument(
        "--apply-labels",
        type=Path,
        default=None,
        help=(
            "apply an {id: label} mapping to the review sheet, then recompute "
            "precision. Strict: every id must match a row, every row must be "
            "covered, and every label must be in the vocabulary."
        ),
    )
    parser.add_argument(
        "--labelled-by",
        default=None,
        help="who produced the labels, recorded on the sheet",
    )
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))
    from wp_env import load_dotenv

    load_dotenv()

    config = load_config(args.config)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    record = load_record()

    if args.apply_labels is not None:
        if not args.labelled_by:
            print(
                "--apply-labels needs --labelled-by: the sheet records whose "
                "judgement produced the precision (spec §5)",
                file=sys.stderr,
            )
            return 2
        apply_labels(args.apply_labels, args.labelled_by)
        args.precision = True

    if args.precision:
        rows = pooled_rows()
        if not rows:
            print(
                f"no review sheet at {SHEET_PATH}; run --step 1a first", file=sys.stderr
            )
            return 2
        precision = precision_from_labels(rows)
        audit = dict(record.get("content_field_audit") or {})
        if not audit:
            print(
                "the record has no 1a section to attach precision to", file=sys.stderr
            )
            return 2
        audit["precision"] = precision
        record["content_field_audit"] = audit
        record["decision"] = decision_block(record, precision)
        # §5: "emit a v2 correction record for every affected v1 figure" — only
        # once the rule has actually fired on a confirmed turn.
        if record["decision"].get("fired"):
            record["corrections"] = build_correction_record(record, {"rows": rows})
        # E1.4 reads the confirmed set this path has just recomputed, so it is
        # recomputed with it. Left out, a precision re-run would leave the
        # readable-anywhere floor describing the previous confirmed count.
        record["readable_anywhere"] = readable_anywhere_block(record)
        record["written_utc"] = utc_now()
        write_v2_record(record, RECORD_PATH)
        print(json.dumps(precision, indent=2), flush=True)
        corrections = record.get("corrections")
        if corrections:
            print(
                f"\ncorrection record: {corrections['figures_corrected']} v1 "
                f"figure(s) across {len(corrections['arms_affected'])} arm(s); "
                f"kind = {corrections['kind']}",
                flush=True,
            )
            for arm in corrections["arms_without_a_listed_figure"]:
                print(
                    f"  NOT LISTED: arm {arm} has confirmed turns but no "
                    f"registered v1 figure named in the reasoning codebook",
                    flush=True,
                )
        print(f"\n{record['decision']['stop_gate']}", flush=True)
        return 0

    steps = args.step or ["1a", "1c"]

    manifest = open_manifest(
        "WP1",
        "validity checks: the content-field audit and the harness check",
        OUT_DIR,
        config={"config": str(args.config.relative_to(REPO_ROOT))},
        seeds={"review_sheet": int((config.get("review_sheet") or {}).get("seed", 0))},
    )

    if "1a" in steps:
        record["content_field_audit"] = step_audit(config, manifest, args.sheet or [1])
    if "1b" in steps:
        record["raw_response_check"] = step_raw_response_check(manifest)
    if "1c" in steps:
        record["harness_check"] = step_harness()

    record.update(
        {
            "record_type": "wp1_audit",
            "schema_version": "5.0",
            "work_package": "WP1",
            "spec_section": "§5",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "steps_run": sorted({*(record.get("steps_run") or []), *steps}),
        }
    )
    record["decision"] = decision_block(
        record, (record.get("content_field_audit") or {}).get("precision")
    )
    record["readable_anywhere"] = readable_anywhere_block(record)
    write_v2_record(record, RECORD_PATH)
    manifest.finalise("complete")

    audit = record.get("content_field_audit") or {}
    if audit:
        totals = audit["totals"]
        print(
            f"\nscanned {totals['turns']} assistant turns in "
            f"{len(audit['arms'])} (arm, task) cells; "
            f"{totals['rereadable']} were ABSENT or "
            f"REDACTED; {totals['pattern_hits']} pattern hit(s), "
            f"{totals['heuristic_hits']} heuristic flag(s)",
            flush=True,
        )
        for row in audit["headline_candidates"]:
            print(
                f"  candidate in headline arm {row['arm']} "
                f"[{row['task'].split('/')[-1]}]: {row['pattern_hits']} hit(s), "
                f"on the review sheet: {row['on_the_review_sheet']}",
                flush=True,
            )
    harness = record.get("harness_check") or {}
    if harness:
        print(
            f"\nharness: v1 behaviour unchanged = "
            f"{harness['v1_behaviour_unchanged']} across {harness['versions']}",
            flush=True,
        )
    print(f"\n{record['decision']['stop_gate']}", flush=True)
    print(f"wrote {RECORD_PATH.relative_to(REPO_ROOT)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
