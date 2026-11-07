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
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from channels_v2.classify import CONFIG_PATH, ReasoningInContentDetector, load_config
from channels_v2.provenance import REPO_ROOT, open_manifest, sha256_file, utc_now
from channels_v2.reasoning_codebook import check_vocabulary, load_reasoning_codebook
from channels_v2.records import write_v2_record
from channels_v2.wp1_audit.audit import (
    build_sheet,
    confirmed_turns,
    detector_sensitivity,
    precision_from_labels,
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
    return build_corrections(
        codebook.affected_v1_figures(),
        by_arm,
        v1_registry_values(),
        codebook=codebook.as_record(),
        sensitivity=decision.get("sensitivity"),
    )


def render_sheet(sheet: Mapping[str, Any], path: Path = SHEET_MARKDOWN) -> Path:
    """Write the sheet as Markdown for reading. Labels still go in the JSON.

    The stratum is NOT shown per row, and the pattern ids are held back to the
    end of each entry, because the sheet measures the detector's precision: an
    item labelled after reading "this one fired `step_by_step_header`" is an item
    labelled partly from the detector's opinion. They are printed, because
    hiding evidence from the author would be worse, but they come after the text.
    """
    rows = sheet.get("rows") or []
    pattern_rows = [row for row in rows if row["stratum"] == "pattern_hit"]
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
        f"Labels go in `{SHEET_PATH.relative_to(REPO_ROOT)}`, which is the",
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
        "```bash",
        "python scripts/v2/wp1.py --precision",
        "```",
        "",
        f"**The decision rule needs only {len(pattern_rows)} of these.** §5 fires on a",
        "*confirmed* pattern hit in a headline arm, so the pattern-hit entries are",
        "the ones that can halt the programme; the sampled heuristic flags and",
        "unflagged turns are the control that turns a hit count into a precision.",
        "",
        "`unsure` is a real answer and stays in the denominator. An empty label",
        "means not yet judged, which is different.",
        "",
        "---",
        "",
    ]
    for index, row in enumerate(rows, 1):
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
    sheet = load_sheet()
    if sheet is None:
        raise FileNotFoundError(f"no review sheet at {SHEET_PATH}; run --step 1a")

    rows = {str(row["id"]): row for row in sheet.get("rows") or []}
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
        rows[identifier]["label"] = label
        applied += 1
    uncovered = sorted(key for key in rows if key not in mapping)
    sheet["labelled_by"] = labelled_by
    sheet["labelled_utc"] = utc_now()
    sheet["written_utc"] = utc_now()
    write_v2_record(sheet, SHEET_PATH)
    render_sheet(sheet)
    print(
        f"applied {applied} label(s) from {path.name}; "
        f"{len(uncovered)} row(s) left unlabelled",
        flush=True,
    )
    return sheet


def load_record(path: Path = RECORD_PATH) -> dict[str, Any]:
    """Load the existing WP1 record, or an empty shell."""
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
    return {}


def load_sheet(path: Path = SHEET_PATH) -> dict[str, Any] | None:
    """Load the review sheet, or None when it has not been written yet."""
    if not path.is_file():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else None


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
    sheet = load_sheet()
    rows = (sheet or {}).get("rows") or []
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
        "sensitivity": detector_sensitivity(rows, pool),
        "labelled_by": (sheet or {}).get("labelled_by"),
        "stop_gate": (
            f"FIRES: {total} confirmed turn(s) in a v1 headline arm "
            f"({confirmed['by_stratum']}). Stop and report before WP2 (spec §5)."
            if total
            else "clear: no candidate hit in a headline arm survived review."
        ),
    }


def step_audit(config: Mapping[str, Any], manifest: Any) -> dict[str, Any]:
    """1a: scan the v1 corpus, write the review sheet, summarise."""
    detector = ReasoningInContentDetector(config)
    seen = 0

    def progress(log: Any) -> None:
        nonlocal seen
        seen += 1
        print(f"  [{seen:>3}] {log.label}", flush=True)

    print("scanning the v1 corpus for reasoning in the content field", flush=True)
    result = scan_corpora(config, detector, on_log=progress)
    selected, plan = build_sheet(result, config)

    sheet = {
        "record_type": "wp1_review_sheet",
        "schema_version": "5.0",
        "work_package": "WP1",
        "spec_section": "§5 (1a)",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "instructions": list(SHEET_INSTRUCTIONS),
        "plan": plan,
        "rows": [item.as_sheet_row() for item in selected],
    }
    existing = load_sheet()
    if existing:
        # Carry any labels the author has already written forward, keyed by id,
        # so re-running 1a cannot silently discard their work.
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
    write_v2_record(sheet, SHEET_PATH)
    render_sheet(sheet)
    print(
        f"wrote {SHEET_PATH.relative_to(REPO_ROOT)} and "
        f"{SHEET_MARKDOWN.relative_to(REPO_ROOT)} ({len(sheet['rows'])} rows)",
        flush=True,
    )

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
            "plan": plan,
        },
        "precision": precision_from_labels(sheet["rows"]),
        "errors": result.errors,
    }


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
        sheet = load_sheet()
        if sheet is None:
            print(
                f"no review sheet at {SHEET_PATH}; run --step 1a first", file=sys.stderr
            )
            return 2
        precision = precision_from_labels(sheet.get("rows") or [])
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
            record["corrections"] = build_correction_record(record, sheet)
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
    if "1b" in steps:
        print(
            "1b (the raw-response probe) is not implemented in this run; it "
            "spends on OpenRouter and lands with the WP4 probe it reuses.",
            file=sys.stderr,
        )
        return 2

    manifest = open_manifest(
        "WP1",
        "validity checks: the content-field audit and the harness check",
        OUT_DIR,
        config={"config": str(args.config.relative_to(REPO_ROOT))},
        seeds={"review_sheet": int((config.get("review_sheet") or {}).get("seed", 0))},
    )

    if "1a" in steps:
        record["content_field_audit"] = step_audit(config, manifest)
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
