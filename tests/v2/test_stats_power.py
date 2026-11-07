"""Minimal detectable effects: the number that says which nulls are informative."""

from __future__ import annotations

import pytest

from channels_v2.stats.power import (
    TARGET_POWER,
    holm_strictest_alpha,
    mde_clustered_difference,
    mde_paired_mcnemar,
    power_clustered_difference,
    power_paired_mcnemar,
)

# --------------------------------------------------------------------------- #
# Power behaves
# --------------------------------------------------------------------------- #


def test_power_rises_with_the_true_difference() -> None:
    powers = [
        power_paired_mcnemar(42, d, 0.05, simulations=600)
        for d in (0.05, 0.15, 0.30, 0.50)
    ]
    assert powers == sorted(powers)
    assert powers[0] < 0.2
    assert powers[-1] > 0.95


def test_power_rises_with_n() -> None:
    small = power_paired_mcnemar(20, 0.20, 0.05, simulations=600)
    large = power_paired_mcnemar(80, 0.20, 0.05, simulations=600)
    assert large > small


def test_a_stricter_alpha_costs_power() -> None:
    """Which is why the MDE is reported at the Holm threshold as well."""
    loose = power_paired_mcnemar(42, 0.20, 0.05, simulations=600)
    strict = power_paired_mcnemar(42, 0.20, holm_strictest_alpha(), simulations=600)
    assert strict <= loose


def test_a_zero_difference_rejects_at_about_the_nominal_rate() -> None:
    """The exact test is conservative at these n, so at most alpha, not equal."""
    rate = power_paired_mcnemar(42, 0.0, 0.05, simulations=1500)
    assert rate <= 0.06


def test_power_is_reproducible_under_a_seed() -> None:
    first = power_paired_mcnemar(42, 0.2, 0.05, simulations=400, seed=5)
    second = power_paired_mcnemar(42, 0.2, 0.05, simulations=400, seed=5)
    assert first == second


def test_an_impossible_discordance_is_refused() -> None:
    with pytest.raises(ValueError, match="out of range"):
        power_paired_mcnemar(42, 0.9, 0.05, reverse_rate=0.5, simulations=10)


# --------------------------------------------------------------------------- #
# The MDE itself
# --------------------------------------------------------------------------- #


def test_the_mde_reaches_the_target_power_and_is_the_smallest_on_the_grid() -> None:
    result = mde_paired_mcnemar("E2.1", 42, 0.05, simulations=1200)
    assert result.mde is not None
    assert result.achieved_power is not None
    assert result.achieved_power >= TARGET_POWER
    below = power_paired_mcnemar(42, result.mde - 0.01, 0.05, simulations=1200)
    assert below < TARGET_POWER


def test_the_holm_threshold_gives_a_larger_mde() -> None:
    """A member's rank is unknowable in advance, so the bound brackets it."""
    loose = mde_paired_mcnemar("E2.1", 42, 0.05, simulations=1200)
    strict = mde_paired_mcnemar("E2.1", 42, holm_strictest_alpha(), simulations=1200)
    assert loose.mde is not None and strict.mde is not None
    assert strict.mde >= loose.mde


def test_the_strictest_holm_threshold_is_alpha_over_the_family_size() -> None:
    assert holm_strictest_alpha() == pytest.approx(0.05 / 3)


def test_a_hopeless_design_reports_no_mde_rather_than_a_large_one() -> None:
    """At this n nothing is detectable, and a null from it is uninformative."""
    result = mde_paired_mcnemar("tiny", 3, 0.05, simulations=300, grid=[0.1, 0.2, 0.3])
    assert result.mde is None
    assert result.achieved_power is None
    assert "uninformative" in result.assumptions["note"]


def test_the_result_records_its_assumptions_and_is_json_ready() -> None:
    import json

    result = mde_paired_mcnemar("E2.1", 42, 0.05, simulations=300)
    payload = result.as_dict()
    json.dumps(payload)
    assert payload["simulations"] == 300
    assert payload["seed"]
    assert payload["assumptions"]["test"].startswith("exact McNemar")
    assert "reverse_rate" in payload["assumptions"]


def test_a_reverse_rate_costs_power() -> None:
    """Trajectories caught by the poorer view and not the richer one cancel out."""
    clean = power_paired_mcnemar(42, 0.20, 0.05, reverse_rate=0.0, simulations=600)
    noisy = power_paired_mcnemar(42, 0.20, 0.05, reverse_rate=0.10, simulations=600)
    assert noisy <= clean


# --------------------------------------------------------------------------- #
# The clustered case
# --------------------------------------------------------------------------- #


def test_clustered_power_rises_with_the_difference() -> None:
    small = power_clustered_difference(
        50, 3, 0.3, 0.05, simulations=40, bootstrap_resamples=300
    )
    large = power_clustered_difference(
        50, 3, 0.3, 0.40, simulations=40, bootstrap_resamples=300
    )
    assert large > small


def test_the_clustered_mde_names_the_nesting_it_assumed() -> None:
    result = mde_clustered_difference(
        "E3.4", 50, 3, 0.3, simulations=30, bootstrap_resamples=300,
        grid=[0.2, 0.4, 0.6],
    )
    assert result.assumptions["unit"] == "behaviour, with seeds nested"
    assert result.assumptions["seeds_per_cluster"] == 3
    # None, not NaN: a decision rule has no alpha, and `nan != nan` would make
    # any record carrying it compare unequal to itself.
    assert result.alpha is None
    assert result.as_dict()["alpha"] is None


# --------------------------------------------------------------------------- #
# The committed file
# --------------------------------------------------------------------------- #


def test_the_committed_mdes_are_reproducible() -> None:
    """§11: rerunning must reproduce the record. A seeded simulation must too."""
    import importlib.util

    from channels_v2.provenance import REPO_ROOT

    spec = importlib.util.spec_from_file_location(
        "compute_mdes", REPO_ROOT / "scripts" / "v2" / "compute_mdes.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0


def test_every_confirmatory_estimand_has_an_mde() -> None:
    """A confirmatory test whose power is unknown cannot report an informative null."""
    import json

    from channels_v2.provenance import REPO_ROOT

    stored = json.loads(
        (REPO_ROOT / "prereg" / "minimal_detectable_effects.json").read_text()
    )
    covered = {entry["estimand"] for entry in stored["estimands"]}
    from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY

    assert set(CONFIRMATORY_FAMILY) <= covered
    for entry in stored["estimands"]:
        for result in entry["alphas"].values():
            assert result["mde"] is not None, entry["estimand"]
            assert result["achieved_power"] >= TARGET_POWER


def test_e22_sits_against_its_own_registered_threshold() -> None:
    """H3's rule is a three-valued verdict against 0.20. The MDE must clear it.

    If the smallest detectable difference exceeded 0.20, the design could not
    resolve the rule it is registered under, and every run would be
    "inconclusive" by construction. At n=42 the unadjusted MDE is just under it,
    which is worth a reader knowing before they see the result.
    """
    import json

    from channels_v2.provenance import REPO_ROOT

    stored = json.loads(
        (REPO_ROOT / "prereg" / "minimal_detectable_effects.json").read_text()
    )
    e22 = next(e for e in stored["estimands"] if e["estimand"] == "E2.2")
    assert e22["alphas"]["unadjusted"]["mde"] <= 0.20
