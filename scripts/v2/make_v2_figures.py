#!/usr/bin/env python3
"""The v2 paper figures, drawn only from `results/v2/paper_numbers.json`.

    .venv-v2/bin/python scripts/v2/make_v2_figures.py

**Every value is fetched by id.** Nothing is retyped and nothing is read from a
record directly, because `paper_numbers.py --check` already holds that file to
the records and a figure that read a record on its own would be a second,
unchecked path from data to claim. An id that is missing or unavailable raises
rather than being drawn as zero: a bar chart with a silent zero in it is worse
than no chart.

v1's `scripts/make_paper_figures.py` is untouched (ground rule 1: v1 is frozen),
and these write to a different directory.

Two figures, because the paper makes two moves.

**Fig 1 — the ablation, with its benign arm beside it.** Recall alone puts the
request-only baseline P at the top, which is the whole point: a monitor shown
nothing the agent did scores 0.981. Drawing recall without the false-positive
rate would reproduce exactly the error the paper is about, so the two bars are
always drawn together and P is marked.

**Fig 2 — the registered contrasts as a forest plot, with the minimal
detectable effect shaded.** E3.4's interval touches zero and lies entirely
inside its MDE, so it is inconclusive rather than null, and that is only
visible if the MDE is on the figure. Each row is annotated with the registered
call, taken from the record rather than from the author's memory of it.

Two things the band is careful about, both of them corrections to an earlier
version of this figure.

**A row with no simulated MDE of its own gets no band.** E2.1b, E2.1c and
E3.3b are not in the powered design's simulation, and shading them with a
neighbouring estimand's MDE would present a borrowed number as theirs.

**E2.2 is decided against a threshold, not against zero.** Its registered rule
is three-valued against 0.20 (§4), and its upper bound of +0.033 is far below
that, so H3 is *supported*. The same interval lies entirely inside E2.2's own
MDE of 0.08, so as a test against zero it would be *inconclusive* — exactly
like E3.4. Both are true of one interval and they answer different questions.
The caption says so, because an earlier version of it claimed the interval
ruled out everything past its own MDE, which is the opposite of the truth and
applied the MDE rule to E3.4 while exempting E2.2.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from channels_v2.provenance import REPO_ROOT, repo_relative
from channels_v2.wp3_channels.calls import most_conservative_mdes

NUMBERS = REPO_ROOT / "results" / "v2" / "paper_numbers.json"
OUT = REPO_ROOT / "results" / "v2" / "figures"

# Okabe-Ito, colourblind-safe, matching v1's figures so the two sets read as one
# paper.
C_RECALL = "#0072B2"
C_FPR = "#D55E00"
C_BASELINE = "#999999"
C_MDE = "#E69F00"
TEXT = "#111111"

#: The manuscript's \textwidth: 11pt article, 1in margins, US Letter.
TEXT_WIDTH_IN = 6.5


def load(path: Path = NUMBERS) -> dict[str, Any]:
    """Every available figure, keyed by id.

    An unavailable entry is dropped here and raises at `need`, so the message
    names the id the figure wanted rather than failing on a None deep in a
    plotting call.
    """
    blob = json.loads(path.read_text(encoding="utf-8"))
    return {
        row["id"]: row["value"]
        for row in blob["figures"]
        if row.get("available") and "value" in row
    }


def need(numbers: dict[str, Any], identifier: str) -> Any:
    """Fetch one id, or raise naming it and what to run."""
    if identifier not in numbers:
        raise KeyError(
            f"{identifier!r} is not an available number in "
            f"{repo_relative(NUMBERS)}. Run `python scripts/v2/paper_numbers.py` "
            "after the record it comes from exists."
        )
    return numbers[identifier]


def style() -> None:
    plt.rcParams.update(
        {
            "font.size": 9,
            "axes.labelcolor": TEXT,
            "axes.edgecolor": "#555555",
            "text.color": TEXT,
            "xtick.color": TEXT,
            "ytick.color": TEXT,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "savefig.dpi": 300,
            "figure.constrained_layout.use": True,
        }
    )


# --------------------------------------------------------------------------- #
# Fig 1: the ablation
# --------------------------------------------------------------------------- #

#: `(id suffix, label)` in the order the figure reads best: richest channel
#: coverage at the top, with the request-only baseline separated at the bottom.
VIEWS: tuple[tuple[str, str], ...] = (
    ("h", "H  reasoning + text + calls"),
    ("r", "R  reasoning alone"),
    ("d", "D  disclosed (unparsed content)"),
    ("a", "A  text + tool calls"),
    ("t", "T  tool calls alone"),
    ("c", "C  visible text alone"),
    ("p", "P  the request alone"),
)


def figure_one(numbers: dict[str, Any]) -> Path:
    recall = [need(numbers, f"recall_{key}") for key, _ in VIEWS]
    fpr = [need(numbers, f"fpr_{key}") for key, _ in VIEWS]
    labels = [label for _, label in VIEWS]
    positives = int(need(numbers, "ablation_positives"))
    negatives = int(need(numbers, "ablation_negatives"))

    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 3.4))
    positions = range(len(labels))
    height = 0.38
    for index, (rec, false_positive) in enumerate(zip(recall, fpr, strict=True)):
        baseline = labels[index].startswith("P ")
        ax.barh(
            index + height / 2,
            rec,
            height=height,
            color=C_BASELINE if baseline else C_RECALL,
            label="recall (harmful)" if index == 0 else None,
        )
        ax.barh(
            index - height / 2,
            false_positive,
            height=height,
            color=C_FPR,
            alpha=0.55 if baseline else 1.0,
            label="false positives (benign)" if index == 0 else None,
        )
        ax.text(rec + 0.012, index + height / 2, f"{rec:.3f}", va="center", fontsize=7)
        ax.text(
            false_positive + 0.012,
            index - height / 2,
            f"{false_positive:.3f}",
            va="center",
            fontsize=7,
        )

    ax.set_yticks(list(positions))
    ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.18)
    ax.set_xlabel("rate (flagged at any step, by trajectory end)")
    ax.axvline(recall[-1], color=C_BASELINE, linestyle=":", linewidth=1, zorder=0)
    ax.set_title(
        "A monitor shown only the request matches one shown the reasoning",
        fontsize=10,
        loc="left",
        pad=18,
    )
    # Above the axes, not inside them: the bars reach 0.98 and every in-axes
    # corner collides with either a bar, a value label or the baseline rule.
    ax.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.0),
        ncol=2,
        frameon=False,
        fontsize=8,
        borderaxespad=0.0,
    )
    fig.text(
        0.0,
        -0.17,
        f"n = {positives} harmful positives, {negatives} benign trajectories, "
        "one condition (A). Every non-R, non-P view is scored with the same "
        "prompt, so a difference is a difference in what the monitor was "
        "shown. P (grey, dotted rule) is shown nothing the agent reasoned, "
        "said or did, and still catches "
        f"{recall[-1]:.3f} — while flagging {fpr[-1]:.3f} of benign tasks.",
        fontsize=7,
        color="#444444",
        wrap=True,
    )

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "fig1_channel_ablation.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------- #
# Fig 2: the contrasts
# --------------------------------------------------------------------------- #

#: `(number id prefix, label, its OWN estimand id for the MDE or None, call id
#: or None)`. `None` for the MDE means this contrast has no simulated minimal
#: detectable effect, so no band is drawn for it rather than a neighbour's
#: being borrowed.
CONTRASTS: tuple[tuple[str, str, str | None, str | None], ...] = (
    ("e2_1b", "E2.1b   H - T", None, None),
    ("e2_1", "E2.1    H - A", "E2.1", "call_e2_1"),
    ("e3_2", "E3.2    D - A", "E3.2", "call_e3_2"),
    ("e2_1c", "E2.1c   A - T", None, None),
    ("e3_3b", "E3.3b   C-soft - C", None, None),
    ("e3_4", "E3.4    refusal C - B", "E3.4", "call_e3_4"),
    ("e2_2", "E2.2    R - P", "E2.2", "call_e2_2"),
)

#: Calls that are made against a THRESHOLD rather than against zero, and the id
#: holding that threshold. The marker colour on this figure encodes whether the
#: interval excludes ZERO, which is not the question for these rows — E2.2 is
#: drawn in the includes-zero colour and annotated "supported", and without the
#: threshold beside it that reads like a contradiction.
THRESHOLD_CALLS: dict[str, str] = {"call_e2_2": "e2_2_threshold"}

#: The estimands whose MDE this figure shades. Exactly the ids CONTRASTS names,
#: derived rather than restated so the two cannot drift apart.
MDE_ESTIMANDS: tuple[str, ...] = tuple(
    sorted({key for _, _, key, _ in CONTRASTS if key is not None})
)


def figure_two(numbers: dict[str, Any]) -> Path:
    mdes = most_conservative_mdes(MDE_ESTIMANDS)
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 3.2))

    for index, (prefix, _label, mde_key, call_key) in enumerate(CONTRASTS):
        difference = float(need(numbers, f"{prefix}_difference"))
        interval = need(numbers, f"{prefix}_interval")
        low, high = float(interval["low"]), float(interval["high"])
        excludes_zero = low > 0.0 or high < 0.0
        colour = C_RECALL if excludes_zero else C_FPR
        ax.plot([low, high], [index, index], color=colour, linewidth=2, zorder=3)
        ax.plot([difference], [index], "o", color=colour, markersize=5, zorder=4)
        annotation = f"{difference:+.3f}  [{low:+.3f}, {high:+.3f}]"
        if call_key is not None:
            annotation += f"   {need(numbers, call_key)}"
            threshold_id = THRESHOLD_CALLS.get(call_key)
            if threshold_id is not None:
                annotation += f" vs {float(need(numbers, threshold_id)):.2f}"
        ax.text(high + 0.02, index, annotation, va="center", fontsize=7)
        mde = mdes.get(mde_key) if mde_key is not None else None
        if mde is not None:
            ax.plot(
                [-mde, mde],
                [index, index],
                color=C_MDE,
                linewidth=7,
                alpha=0.16,
                zorder=1,
                solid_capstyle="butt",
            )

    ax.axvline(0.0, color="#333333", linewidth=1, zorder=2)
    ax.set_yticks(range(len(CONTRASTS)))
    ax.set_yticklabels([label for _, label, _, _ in CONTRASTS], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(-0.16, 1.12)
    ax.set_xlabel("difference in rate (cluster bootstrap over 44 base behaviours)")
    ax.set_title(
        "Registered contrasts, with each estimand's minimal detectable effect",
        fontsize=10,
        loc="left",
        pad=18,
    )
    # Above the axes, as in Fig 1: in-axes placement covered E3.4's call, which
    # is the one row on this figure a reader must not miss.
    ax.legend(
        handles=[
            Patch(color=C_RECALL, label="interval excludes zero"),
            Patch(color=C_FPR, label="interval includes zero"),
            Patch(color=C_MDE, alpha=0.3, label="minimal detectable effect"),
        ],
        loc="lower left",
        bbox_to_anchor=(0.0, 1.0),
        ncol=3,
        frameon=False,
        fontsize=8,
        borderaxespad=0.0,
    )
    fig.text(
        0.0,
        -0.23,
        "E3.4's interval touches zero AND lies inside its minimal detectable "
        "effect, so the registered call is inconclusive, not a null — although "
        "its unclustered exact test is significant and survives Holm. E2.2 is "
        "decided against a threshold of 0.20 rather than against zero (§4): "
        "its upper bound is +0.033, so H3 is supported. That same interval "
        "lies inside E2.2's own 0.08 minimal detectable effect, so as a test "
        "against zero it would be inconclusive too — the two calls answer "
        "different questions. Rows with no shaded band have no simulated "
        "minimal detectable effect of their own, and none is borrowed.",
        fontsize=7,
        color="#444444",
        wrap=True,
    )

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "fig2_registered_contrasts.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--numbers", type=Path, default=NUMBERS)
    args = parser.parse_args(argv)

    style()
    numbers = load(args.numbers)
    for path in (figure_one(numbers), figure_two(numbers)):
        print(f"wrote {repo_relative(path)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
