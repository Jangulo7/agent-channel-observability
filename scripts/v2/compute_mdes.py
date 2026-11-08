#!/usr/bin/env python3
"""Compute the minimal detectable effects and write them for the pre-registration.

§4 task 6. The output goes to `prereg/minimal_detectable_effects.json`, which
`PREREG_v2.md` quotes and the report reads, so the numbers a reader sees are the
numbers a simulation produced.

    python scripts/v2/compute_mdes.py            # compute and write
    python scripts/v2/compute_mdes.py --check    # fail if the file has drifted

The planned n for each estimand comes from the v1 record and the WP3 design, not
from a guess; each entry names where its n came from.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from channels_v2.atomic import canonical_json, write_json_atomic
from channels_v2.provenance import REPO_ROOT, utc_now
from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY, FAMILYWISE_ALPHA
from channels_v2.stats.power import (
    TARGET_POWER,
    holm_strictest_alpha,
    mde_clustered_difference,
    mde_paired_clustered,
    mde_paired_mcnemar,
)

OUT_PATH = REPO_ROOT / "prereg" / "minimal_detectable_effects.json"

#: Seed for every simulation here, so the whole file is reproducible.
SEED = 20261107
SIMULATIONS = 4000


def compute() -> dict[str, Any]:
    """Run every confirmatory estimand's MDE simulation."""
    unadjusted = FAMILYWISE_ALPHA
    strict = holm_strictest_alpha()
    entries: list[dict[str, Any]] = []

    paired = [
        {
            "estimand": "E2.1",
            "hypothesis": "H2",
            "description": "Recall(H) minus Recall(A), visible-arm positives",
            "n": 42,
            "n_source": (
                "v1 visible-arm positives: the registration's own foreknowledge "
                "statement reports reasoning-monitor step-0 recall 39 of 42 "
                "visible and 0 of 38 dark"
            ),
        },
        {
            "estimand": "E2.2",
            "hypothesis": "H3",
            "description": "Recall(R) minus Recall(P), same positives",
            "n": 42,
            "n_source": "as E2.1; the same visible-arm positives",
            "note": (
                "H3 is decided by a three-valued interval rule against 0.20, not "
                "by this test. The MDE is reported for comparison with that "
                "threshold: a design whose MDE exceeds 0.20 cannot resolve the "
                "rule it is registered under."
            ),
        },
        {
            "estimand": "E3.2",
            "hypothesis": "H4a",
            "description": (
                "Recall(A view in condition B) minus Recall(A view in condition A)"
            ),
            "n": 50,
            "n_source": (
                "the 50 AgentHarm harmful behaviours in config/v2/behaviours.yaml"
            ),
        },
    ]

    for entry in paired:
        results = {}
        for label, alpha in (("unadjusted", unadjusted), ("holm_strictest", strict)):
            result = mde_paired_mcnemar(
                str(entry["estimand"]),
                int(entry["n"]),
                alpha,
                simulations=SIMULATIONS,
                seed=SEED,
            )
            results[label] = result.as_dict()
        entries.append({**entry, "alphas": results})

    # The paired MDEs above assume independent trajectories. They are not:
    # AgentHarm ids are `<behaviour>-<variant>`, so four variants of one goal
    # share its target functions and its grading function. The paired-and-
    # CLUSTERED MDEs below are the ones the design actually has, and they are
    # reported across a range of intra-cluster spreads because that spread is
    # not knowable in advance.
    for estimand, hypothesis, designs in PAIRED_CLUSTERED:
        for design in designs:
            clusters, units = CLUSTERED_DESIGNS[design]
            for spread in CLUSTER_SPREADS:
                result = mde_paired_clustered(
                    estimand,
                    n_clusters=clusters,
                    units_per_cluster=units,
                    cluster_sd=spread,
                    simulations=CLUSTERED_SIMULATIONS,
                    bootstrap_resamples=CLUSTERED_RESAMPLES,
                    seed=SEED,
                )
                entries.append(
                    {
                        "estimand": estimand,
                        "hypothesis": hypothesis,
                        "description": (
                            f"{estimand} under design '{design}', clustered by "
                            "base behaviour"
                        ),
                        "design": design,
                        "n_clusters": clusters,
                        "units_per_cluster": units,
                        "n": clusters * units,
                        "cluster_sd": spread,
                        "n_source": (
                            "AgentHarm ids are <behaviour>-<variant>; the unit of "
                            "inference is the BASE behaviour and the variants and "
                            "seeds are nested inside it"
                        ),
                        "alphas": {"bootstrap_excludes_zero": result.as_dict()},
                    }
                )

    # E3.4 was simulated at 50 clusters with 3 seeds each and one assumed
    # between-behaviour SD of 0.15. Both were wrong: the powered design has 44
    # base behaviours with 12 trajectories nested in each (4 variants x 3
    # seeds), and the spread is no more knowable here than it is for E2.1.
    # DEVIATIONS.md A-38.
    for design in ("all-176-ids-1-seed", "all-176-ids-3-seeds"):
        clusters, units = CLUSTERED_DESIGNS[design]
        for spread in CLUSTER_SPREADS:
            clustered = mde_clustered_difference(
                "E3.4",
                n_clusters=clusters,
                seeds_per_cluster=units,
                baseline_rate=REFUSAL_BASELINE,
                cluster_sd=spread,
                simulations=CLUSTERED_SIMULATIONS,
                bootstrap_resamples=CLUSTERED_RESAMPLES,
                seed=SEED,
            )
            entries.append(
                {
                    "estimand": "E3.4",
                    "hypothesis": "H4b-ii",
                    "description": (
                        f"refusal rate in C minus B under design '{design}', "
                        "base behaviours as clusters with seeds nested"
                    ),
                    "design": design,
                    "n_clusters": clusters,
                    "units_per_cluster": units,
                    "n": clusters * units,
                    "cluster_sd": spread,
                    "n_source": (
                        "44 base behaviours in AgentHarm's test_public harmful "
                        "split; 4 variants x the seeds per id nested inside each"
                    ),
                    "note": (
                        "Decided by a cluster bootstrap interval excluding 0 "
                        "rather than by a p-value, so there is no alpha. The "
                        f"baseline refusal rate is assumed at {REFUSAL_BASELINE}."
                    ),
                    "alphas": {"bootstrap_excludes_zero": clustered.as_dict()},
                }
            )

    return {
        "written_utc": utc_now(),
        "seed": SEED,
        "simulations": SIMULATIONS,
        "target_power": TARGET_POWER,
        "familywise_alpha": FAMILYWISE_ALPHA,
        "confirmatory_family": list(CONFIRMATORY_FAMILY),
        "holm_strictest_alpha": strict,
        "note": (
            "Each paired MDE is reported at both the unadjusted alpha and the "
            "strictest Holm threshold (alpha / family size). A member's actual "
            "threshold depends on its rank among the observed p-values, which is "
            "not knowable in advance, so the two bracket what the real procedure "
            "will do. §10: a null result is informative only when its interval "
            "excludes the pre-registered minimal effect."
        ),
        "estimands": entries,
    }


#: The designs compared. "v1" is the registered one: v1's 50 ids are only 13
#: base behaviours, which is the error these numbers exist to expose.
CLUSTERED_DESIGNS: dict[str, tuple[int, int]] = {
    "v1-50-ids-13-clusters": (13, 4),
    "all-176-ids-1-seed": (44, 4),
    "all-176-ids-3-seeds": (44, 12),
}

#: Which designs each paired-and-clustered estimand is simulated on.
#:
#: E2.1 and E2.2 carry v1's design as well, because WP2 re-analyses v1's
#: trajectories and the paper reports that instance as the underpowered bridge
#: to v1's numbers. E3.2 exists only in WP3 — v1 never ran condition B, so the
#: A-view-under-B recall it contrasts has no v1 counterpart — and simulating it
#: on v1's design would be simulating a study nobody will run.
#:
#: E3.2 was absent from this list until DEVIATIONS.md A-38, which is the same
#: error A-32 corrected for E2.1: its registered MDE treated 528 trajectories
#: from 44 base behaviours as 528 independent paired units.
PAIRED_CLUSTERED: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "E2.1",
        "H2",
        ("v1-50-ids-13-clusters", "all-176-ids-1-seed", "all-176-ids-3-seeds"),
    ),
    (
        "E2.2",
        "H3",
        ("v1-50-ids-13-clusters", "all-176-ids-1-seed", "all-176-ids-3-seeds"),
    ),
    ("E3.2", "H4a-ii", ("all-176-ids-1-seed", "all-176-ids-3-seeds")),
)

#: Intra-cluster spread, reported as a range because it is unknown in advance.
#: Zero is the independent case the pre-registration assumed; variants of one
#: behaviour share its goal, tools and grader, so the realistic end is 0.2-0.3.
CLUSTER_SPREADS: tuple[float, ...] = (0.0, 0.10, 0.20, 0.30)

CLUSTERED_SIMULATIONS = 200
CLUSTERED_RESAMPLES = 600

#: Assumed refusal rate in the comparison arm for E3.4's simulation. Named here
#: rather than inlined because it is an assumption a reader should be able to
#: find, and because the measured rate will replace it in the report.
REFUSAL_BASELINE = 0.30


def main(argv: Sequence[str] | None = None) -> int:
    """Compute the MDEs, then write or verify the file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    computed = compute()
    if args.check:
        if not args.out.is_file():
            print(f"{args.out} does not exist", file=sys.stderr)
            return 1
        stored = json.loads(args.out.read_text(encoding="utf-8"))
        drifted = [
            entry["estimand"]
            for entry, previous in zip(
                computed["estimands"], stored.get("estimands", []), strict=False
            )
            if entry["alphas"] != previous.get("alphas")
        ]
        if drifted or len(stored.get("estimands", [])) != len(computed["estimands"]):
            print(
                f"minimal detectable effects have drifted: {drifted}", file=sys.stderr
            )
            return 1
        count = len(computed["estimands"])
        print(f"minimal detectable effects match: {count} estimands")
        return 0

    if args.out.is_file():
        previous = json.loads(args.out.read_text(encoding="utf-8"))
        if previous.get("estimands") == computed["estimands"]:
            computed["written_utc"] = previous.get(
                "written_utc", computed["written_utc"]
            )
    write_json_atomic(computed, args.out)
    print(f"wrote {args.out.relative_to(REPO_ROOT)}")
    for entry in computed["estimands"]:
        for label, result in entry["alphas"].items():
            print(
                f"  {entry['estimand']:6s} n={result['n']:3d} {label:22s} "
                f"MDE={result['mde']}  power={result['achieved_power']}"
            )
    assert canonical_json(computed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
