#!/usr/bin/env python3
"""The literature audit's record, rebuilt from its published inputs.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/lit_audit_record.py

Inputs under `results/v2/lit_audit/inputs/` (every code carries the coder's quote
and its location in the paper, so each one can be checked against the source):

* `screening.json`: every record the search returned, with its decision and reason;
* `coder_A.json`, `coder_B.json`: the two blind codings of the 25 included papers;
* `adjudication.json`: the third pass's decision on each disagreement;
* `human_check.json`: one author's verdict (JAD) on each adjudicated code, given
  2026-12-26 with that code and its quote in view. It is verification, not a third
  independent coding, so its agreement is an acceptance rate.

Writes `results/v2/lit_audit/record.json`: agreement (raw and Cohen's kappa, per item
and over all paper-items), per-item shares with Wilson intervals overall, without the
five papers included on the broad reading of I1, and by access regime, and each
paper's final codes. Free; no API call.

The adjudicated codes start from coder A's and replace every disputed (paper, item)
with the decision, then apply the author's corrections; the run refuses to write if
any disagreement lacks a decision or any code lacks the author's verdict. One
regime code was disputed (2412.16720: A mixed, B a) and is decided a, because the
authors generate and read the trace themselves; that API users see a summary does
not change what the monitor result read.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.records import write_v2_record

OUT = REPO_ROOT / "results" / "v2" / "lit_audit"
INPUTS = OUT / "inputs"
ITEMS = [f"S{i}" for i in range(1, 8)]
ITEM_NAMES = {
    "S1": "model and version",
    "S2": "route or provider, with date",
    "S3": "serving configuration",
    "S4": "request parameters affecting reasoning",
    "S5": "denominator rule",
    "S6": "coverage at the recall's unit",
    "S7": "produced vs returned vs readable",
}
CODES = ("Yes", "Partial", "No", "NA")
#: Included only on the broad reading of I1 (a detection-type number for a
#: monitor reading reasoning, whatever the target).
BROAD = {"2505.19405", "2511.20994", "2512.00218", "2512.00349", "2602.03978"}
REGIME_DECISIONS = {"2412.16720": ("a", "A mixed, B a; decided a")}


def code(row: dict[str, Any], item: str) -> str:
    value = str((row.get(item) or {}).get("code", "")).strip()
    value = "NA" if value.upper() in ("NA", "N/A") else value.capitalize()
    return value if value in CODES else "Unavailable"


def raw(a: list[str], b: list[str]) -> float:
    return round(sum(x == y for x, y in zip(a, b, strict=True)) / len(a), 3)


def kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(a) | set(b)) / (n * n)
    return None if pe == 1 else (po - pe) / (1 - pe)


def wilson(k: int, n: int) -> list[float]:
    z = 1.959963984540054
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def load(name: str) -> dict[str, dict[str, Any]]:
    rows = json.loads((INPUTS / name).read_text(encoding="utf-8"))
    return {row["id"]: row for row in rows}


def check_by_author(final: dict[str, dict[str, Any]], ids: list[str]) -> dict[str, Any]:
    """Count the author's verdicts and apply the corrections to `final` in place."""
    rows = json.loads((INPUTS / "human_check.json").read_text(encoding="utf-8"))
    verdicts = {(r["id"], r["item"]): r for r in rows}
    if len(verdicts) != len(rows) or set(verdicts) != {
        (i, item) for i in ids for item in ITEMS
    }:
        raise SystemExit("the author's check does not cover each code exactly once")
    items: dict[str, Any] = {}
    corrections = []
    every: tuple[list[str], list[str]] = ([], [])
    for item in ITEMS:
        llm = [code(final[i], item) for i in ids]
        for i, was in zip(ids, llm, strict=True):
            row = verdicts[(i, item)]
            if code({item: {"code": row["llm_code"]}}, item) != was:
                raise SystemExit(f"{i} {item}: the checked code is not the final code")
            if row["verdict"] == "agree":
                continue
            new = row.get("corrected_code")
            if row["verdict"] != "correct" or new not in CODES or new == was:
                raise SystemExit(f"{i} {item}: unusable verdict")
            final[i][item] = {"code": new}
            corrections.append({"arxiv_id": i, "item": item, "from": was, "to": new})
        person = [code(final[i], item) for i in ids]
        k = kappa(llm, person)
        items[item] = {
            "accepted": sum(x == y for x, y in zip(llm, person, strict=True)),
            "kappa": None if k is None else round(k, 3),
        }
        every[0].extend(llm)
        every[1].extend(person)
    k = kappa(*every)
    return {
        "design": "verification with the LLM's code in view, not independent coding",
        "codes_checked": len(rows),
        "accepted": len(rows) - len(corrections),
        "corrected": len(corrections),
        "kappa": None if k is None else round(k, 3),
        "items": items,
        "corrections": corrections,
    }


def build() -> dict[str, Any]:
    a, b = load("coder_A.json"), load("coder_B.json")
    if set(a) != set(b):
        raise SystemExit(f"the coders coded different papers: {set(a) ^ set(b)}")
    ids = sorted(a)
    screening = json.loads((INPUTS / "screening.json").read_text(encoding="utf-8"))
    included = sorted(r["arxiv_id"] for r in screening if r["decision"] == "include")
    if included != ids:
        raise SystemExit("the coded papers are not the screened-in papers")

    agreement: dict[str, Any] = {"items": {}}
    disputed: list[tuple[str, str]] = []
    all_a: list[str] = []
    all_b: list[str] = []
    for item in ITEMS:
        ca = [code(a[i], item) for i in ids]
        cb = [code(b[i], item) for i in ids]
        all_a += ca
        all_b += cb
        k = kappa(ca, cb)
        agreement["items"][item] = {
            "raw": raw(ca, cb),
            "kappa": None if k is None else round(k, 3),
        }
        disputed += [(i, item) for i, x, y in zip(ids, ca, cb, strict=True) if x != y]
    k = kappa(all_a, all_b)
    agreement["overall"] = {
        "raw": raw(all_a, all_b),
        "kappa": None if k is None else round(k, 3),
        "paper_items": len(all_a),
    }
    agreement["disagreements"] = len(disputed)

    decisions = json.loads((INPUTS / "adjudication.json").read_text(encoding="utf-8"))
    decided = {(d["id"], d["item"]): d for d in decisions}
    if set(decided) != set(disputed):
        raise SystemExit(
            f"adjudication does not match the disagreements: "
            f"missing {sorted(set(disputed) - set(decided))}, "
            f"extra {sorted(set(decided) - set(disputed))}"
        )
    final: dict[str, dict[str, Any]] = {i: dict(a[i]) for i in ids}
    for (i, item), d in decided.items():
        final[i][item] = {"code": d["decision"]}
    for i, (regime, _) in REGIME_DECISIONS.items():
        final[i]["regime"] = regime
    human = check_by_author(final, ids)
    regime_disputes = sorted(i for i in ids if a[i].get("regime") != b[i].get("regime"))
    if regime_disputes != sorted(REGIME_DECISIONS):
        raise SystemExit(f"undecided regime disputes: {regime_disputes}")

    def shares(group: list[str]) -> dict[str, Any]:
        res: dict[str, Any] = {"n": len(group)}
        for item in ITEMS:
            c = Counter(code(final[i], item) for i in group)
            n = len(group) - c["NA"] - c["Unavailable"]
            res[item] = {k: c[k] for k in CODES} | (
                {
                    "yes_share": round(c["Yes"] / n, 3),
                    "yes_wilson": wilson(c["Yes"], n),
                    "yes_or_partial_wilson": wilson(c["Yes"] + c["Partial"], n),
                }
                if n
                else {}
            )
        return res

    regimes = sorted({final[i]["regime"] for i in ids})
    excluded = Counter(r["code"] for r in screening if r["decision"] == "exclude")
    inputs = {
        repo_relative(INPUTS / name): sha256_file(INPUTS / name)
        for name in (
            "screening.json",
            "coder_A.json",
            "coder_B.json",
            "adjudication.json",
            "human_check.json",
        )
    }
    return {
        "record_type": "lit_audit",
        "schema_version": "5.0",
        "work_package": "LIT",
        "role": "exploratory",
        "role_note": (
            "Protocol fixed 2026-12-13 before coding. Two blind LLM coders per "
            "paper, adjudication by a third LLM pass against the source; inclusion "
            "screened by one LLM screener. One author then verified every code "
            "with the LLM's code in view (not independent coding). The 25 included "
            "papers are the earliest 25 eligible by arXiv v1 date (cut 2026-02-20), "
            "a convenience cut, not a sample."
        ),
        "run_id": "",
        "written_utc": utc_now(),
        "inputs_sha256": inputs,
        "items": ITEM_NAMES,
        "screening": {
            "included": len(ids),
            "excluded": sum(excluded.values()),
            "excluded_by_code": dict(sorted(excluded.items())),
        },
        "agreement": agreement,
        "human_check": human,
        "shares": {
            "all": shares(ids),
            "without_broad_reading": shares([i for i in ids if i not in BROAD]),
            "by_regime": {
                r: shares([i for i in ids if final[i]["regime"] == r]) for r in regimes
            },
        },
        "papers": [
            {
                "arxiv_id": i,
                "regime": final[i]["regime"],
                **{item: code(final[i], item) for item in ITEMS},
                "adjudicated_items": sorted(it for (j, it) in decided if j == i),
            }
            for i in ids
        ],
    }


def main() -> int:
    record = build()
    manifest = open_manifest(
        "LIT",
        "literature audit: agreement, adjudicated shares, per-paper codes",
        OUT,
        config={"role": "exploratory"},
        seeds={},
    )
    record["run_id"] = manifest.run_id
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    print(json.dumps(record["agreement"]["overall"]), json.dumps(record["screening"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
