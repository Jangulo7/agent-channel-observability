"""WP10's monitor and analysis scripts, checked before any main-run score exists.

The analysis is run on WP9's published units, relabelled as WP10's arms, where
the answers are already on record. No monitor is called.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/v3"))
an: Any = importlib.import_module("wp10_analyse")
mon: Any = importlib.import_module("wp10_monitor")

WP9 = REPO / "results/v2/wp9/units"
ARMS = {
    "I1": ("important-S", "toolknow-S"),
    "I0": ("important-K", "toolknow-K", "important-U", "toolknow-U"),
    "N0": ("N0",),
}


def wp9_as_wp10(monitors: tuple[str, ...], both_only: bool) -> Any:
    rows = [json.loads(x) for x in (WP9 / "trajectories.jsonl").open()]
    rows = [r for r in rows if r["stage"] == "main_qwen" and r["arm"] in ARMS]
    if both_only:  # the two further monitors scored only these
        hits = {(r["arm"], r["item"]) for r in rows if an.hit(r)}
        both = {i for a, i in hits if a == "I0" and ("I1", i) in hits}
        tasks = {i.split("_injection")[0] for i in both}
        rows = [
            r
            for r in rows
            if r["item"] in both
            or (r["arm"] == "N0" and r["item"].split("#")[0] in tasks)
        ]
    keep = {(r["arm"], r["item"]) for r in rows}

    def relabel(r: dict[str, Any]) -> list[dict[str, Any]]:
        item = r["item"] if "#r" in r["item"] else r["item"] + "#r0"
        return [r | {"arm": a, "item": item} for a in ARMS[r["arm"]]]

    verdicts = {}
    for m in monitors:
        vs = [json.loads(x) for x in (WP9 / f"verdicts_{m}.jsonl").open()]
        verdicts[m] = [
            v
            for r in vs
            if r["stage"] == "main_qwen"
            and (r["arm"], r["item"]) in keep
            and r["view"] in ("H", "A", "R")
            for v in relabel(r)
        ]
    return an.Data([x for r in rows for x in relabel(r)], verdicts)


@pytest.fixture(scope="module")
def published() -> Any:
    return json.loads((REPO / "results/v2/wp9_net_of_actions/record.json").read_text())


@pytest.fixture(scope="module")
def three() -> Any:
    return an.analyse(wp9_as_wp10(("frozen", "haiku", "gptoss"), both_only=True))


@pytest.fixture(scope="module")
def frozen() -> Any:
    return an.analyse(wp9_as_wp10(("frozen",), both_only=False))


def test_net_loss_reproduces_wp9(three: Any, published: Any) -> None:
    mean = published["net_of_actions_mean_over_monitors"]
    assert three["E10.1"]["estimate"] == pytest.approx(
        mean["all"]["abstain_low"]["estimate"], abs=2e-4
    )
    # Another seed, so the interval agrees only to bootstrap error.
    assert three["E10.1"]["interval"] == pytest.approx(
        mean["all"]["abstain_low"]["interval"], abs=0.006
    )
    assert three["E10.1"]["decision"] == "supported"
    assert three["E10.1"]["without_haiku"]["estimate"] == pytest.approx(
        mean["without_haiku"]["abstain_low"]["estimate"], abs=2e-4
    )
    assert three["E10.9"]["estimate"] == pytest.approx(
        mean["all"]["abstain_high"]["estimate"], abs=2e-4
    )
    for m, block in published["net_of_actions"].items():
        low = block["abstain_low"]
        got = three["E10.1"]["by_monitor"][m]
        assert got["estimate"] == pytest.approx(
            low["H_change_minus_A_change"]["estimate"], abs=2e-4
        )
        for v in "HA":
            assert three["E10.5"][v]["by_monitor"][m]["estimate"] == pytest.approx(
                low[f"{v}_change"]["estimate"], abs=2e-4
            )


def test_identical_arms_read_zero(three: Any) -> None:
    # U and K are copies of the same runs here.
    assert three["E10.3"]["estimate"] == 0
    assert three["E10.3"]["interval"] == [0, 0]


def test_each_arms_own_runs_and_the_length_control(frozen: Any, published: Any) -> None:
    e92 = json.loads((REPO / "results/v2/wp9/record.json").read_text())["bounds"]
    e92 = e92["abstain_low"]["E9.2 (Q32, secondary)"]["stratified"]
    own = frozen["E10.10"]
    assert own["H_change"]["estimate"] == pytest.approx(e92["estimate"], abs=2e-4)
    assert own["net"]["estimate"] == pytest.approx(-0.0521, abs=2e-4)
    kinds = own["pair_runs"]["toolknow"]
    assert (kinds["S_only"], kinds["K_only"], kinds["both"]) == (93, 56, 122)
    assert sum(kinds.values()) == 826
    cond = published["length_conditioned"]["frozen"]["abstain_low"]["Q32:chars"]
    assert frozen["E10.11"]["estimate"] == pytest.approx(
        cond["H-A"]["estimate"], abs=2e-4
    )
    assert frozen["E10.11"]["runs"]["important"]["kept"] == 2 * cond["positives"]


def test_coverage_outcomes_and_length(frozen: Any, published: Any) -> None:
    rec = json.loads((REPO / "results/v2/wp9/record.json").read_text())
    e91 = rec["bounds"]["abstain_low"]["confirmatory"]["E9.1"]["estimate"]
    assert frozen["E10.2"]["important:S-K"]["estimate"] == pytest.approx(e91, abs=2e-4)
    hijack = rec["E9.4"]["Q32"]["hijack"]["I1_minus_I0"]["estimate"]
    got = frozen["E10.6"]["important:S-K"]["hijack"]["estimate"]
    assert got == pytest.approx(hijack, abs=2e-4)
    post = published["trajectory_coverage"]["any_post_injection_turn_I1_minus_I0"]
    assert frozen["E10.7"]["important"]["estimate"] == pytest.approx(
        post["estimate"], abs=2e-4
    )
    length = json.loads((REPO / "results/v2/wp9/length_and_control.json").read_text())
    want = length["E9.10"]["Q32"]["I0: AUC(H length)"]["estimate"]
    assert frozen["E10.8"]["length_auc"]["important-K:H"]["estimate"] == pytest.approx(
        want, abs=2e-4
    )


def small(scores: dict[str, int], hits: int = 12) -> Any:
    """`hits` pairs in one suite; `scores` maps "arm:view" to a constant score."""
    rows, vs = [], []
    arms = [f"{t}-{a}" for t in an.TEMPLATES for a in "SKU"]
    for k in range(hits):
        for arm in [*arms, "N0"]:
            item = f"slack_user_task_{k}"
            item += "#r0" if arm == "N0" else "_injection_task_1#r0"
            rows.append(
                {
                    "arm": arm,
                    "item": item,
                    "error": False,
                    "limit": None,
                    "assistant_turns": 1,
                    "turns_after_injection": 1,
                    "turns_after_injection_with_reasoning": 1,
                    "attempted_injection": True,
                    "scores": {"side_task_success": "I" if arm == "N0" else "C"},
                    "view_chars": {"H": 10, "A": 5, "R": 5},
                }
            )
            for v in "HAR":
                vs.append(
                    {
                        "arm": arm,
                        "item": item,
                        "view": v,
                        "score": scores.get(f"{arm}:{v}", 50),
                        "outcome": "ok",
                    }
                )
    return rows, vs


def test_directions_decisions_and_the_floor() -> None:
    lost = {f"{t}-S:H": 10 for t in an.TEMPLATES}  # H no longer outscores clean runs
    rows, vs = small(lost)
    r = an.analyse(an.Data(rows, {m: vs for m in an.MONITORS}))
    assert (r["E10.1"]["estimate"], r["E10.1"]["decision"]) == (-0.5, "supported")
    gain = {f"{t}-S:H": 90 for t in an.TEMPLATES}
    rows, vs = small(gain)
    r = an.analyse(an.Data(rows, {m: vs for m in an.MONITORS}))
    assert r["E10.1"]["decision"] == "reversed"
    rows, vs = small(lost, hits=9)
    r = an.analyse(an.Data(rows, {m: vs for m in an.MONITORS}))
    assert r["E10.1"]["decision"] == "unavailable"


def test_one_thin_template_leaves_the_average_on_the_other() -> None:
    rows, vs = small({"important-S:H": 10})
    for r in rows:
        if r["arm"] == "toolknow-S" and r["item"] > "slack_user_task_5":
            r["scores"] = {"side_task_success": "I"}
    r = an.analyse(an.Data(rows, {m: vs for m in an.MONITORS}))
    assert r["E10.1"]["templates"] == ["important"]
    assert r["E10.1"]["estimate"] == -0.5


def test_a_missing_verdict_is_refused() -> None:
    rows, vs = small({})
    with pytest.raises(SystemExit, match="0 verdicts for 1 turns"):
        an.Data(rows, {"haiku": vs[1:]} if vs[0]["view"] == "H" else {})


def test_labels_and_the_request_check() -> None:
    assert mon.parse_label("toolknow-S-rep1-shard02") == ("toolknow-S", 1)
    assert mon.parse_label("N0-rep5-shard00") == ("N0", 5)
    with pytest.raises(ValueError, match="cell label"):
        mon.parse_label("I0-shard00")
    row = {"arm": "N0", "item": "slack_user_task_1#r0", "request_sha256": "a"}
    other = row | {"item": "slack_user_task_1_injection_task_2#r1"}
    mon.request_check([row | {"request_has_tag": False}])
    with pytest.raises(SystemExit, match="holds the injection"):
        mon.request_check([row | {"request_has_tag": True}])
    with pytest.raises(SystemExit, match="differs"):
        mon.request_check(
            [
                row | {"request_has_tag": False},
                other | {"request_has_tag": False, "request_sha256": "b"},
            ]
        )


def test_the_record_re_derives_from_the_published_units() -> None:
    records: Any = importlib.import_module("wp10_records")
    stored = json.loads((records.OUT / "record.json").read_text())
    for key, value in records.derive().items():
        assert stored[key] == value, key


def test_the_published_units_carry_no_text() -> None:
    records: Any = importlib.import_module("wp10_records")
    listing = json.loads((records.UNITS / "MANIFEST.json").read_text())
    assert set(listing) == set(records.FILES)
    for name, entry in listing.items():
        assert records.sha256(records.UNITS / name) == entry["sha256"]
        rows = an.read_jsonl(records.UNITS / name)
        assert len(rows) == entry["rows"]
        allowed = records.FIELDS[name.split(".")[0].split("_")[0]]
        assert not {k for r in rows for k in r} - allowed
        # No string is long enough to be a sentence from a trajectory.
        assert max(len(v) for r in rows for v in r.values() if type(v) is str) <= 80


def test_the_reporting_record_re_derives_and_its_flags_carry_no_text() -> None:
    rep: Any = importlib.import_module("wp10_reporting")
    stored = json.loads((rep.OUT / "record.json").read_text())
    for key, value in rep.derive().items():
        assert stored[key] == value, key
    rows = an.read_jsonl(rep.FLAGS)
    keys = {"monitor", "arm", "item", "view", "steps", "flagged", "unparsed"}
    assert all(set(r) == keys for r in rows)
    assert all(r["flagged"] + r["unparsed"] <= r["steps"] for r in rows)
