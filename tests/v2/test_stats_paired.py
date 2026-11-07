"""Newcombe's paired method 10 and exact McNemar, against published values.

§11 requires the statistics to reproduce published reference values rather than
merely to run. The reference here is the worked example Newcombe's own method is
applied to in StatsDirect's documentation, taken from Armitage and Berry (1994)
p. 138: culture of M. tuberculosis on two media, 50 specimens.
"""

from __future__ import annotations

import math

import pytest

from channels_v2.stats.paired import (
    PairedTable,
    exact_mcnemar,
    paired_difference,
    phi_coefficient,
)

#: Armitage and Berry (1994) p. 138, as published by StatsDirect: 20 specimens
#: grew on both media, 12 on medium A only, 2 on medium B only, 16 on neither.
REFERENCE = PairedTable(e=20, f=12, g=2, h=16)
REFERENCE_DIFFERENCE = 0.2
REFERENCE_LOW = 0.056156
REFERENCE_HIGH = 0.329207


# --------------------------------------------------------------------------- #
# The published reference
# --------------------------------------------------------------------------- #


def test_the_table_reproduces_the_published_difference() -> None:
    assert REFERENCE.n == 50
    assert REFERENCE.difference == pytest.approx(REFERENCE_DIFFERENCE)


def test_method_10_reproduces_the_published_interval() -> None:
    """The reference test for every paired confirmatory contrast in WP2 and WP3."""
    interval = paired_difference(REFERENCE)
    assert interval.low == pytest.approx(REFERENCE_LOW, abs=5e-7)
    assert interval.high == pytest.approx(REFERENCE_HIGH, abs=5e-7)
    assert interval.method == "newcombe-paired-method-10"
    assert interval.level == 0.95


def test_exact_mcnemar_reproduces_the_textbook_value() -> None:
    """Binomial(14, 1/2): 2 * (1 + 14 + 91) / 2**14 = 106/8192."""
    assert exact_mcnemar(REFERENCE) == pytest.approx(106 / 8192)
    assert exact_mcnemar(REFERENCE) == pytest.approx(0.0129394531, abs=1e-9)


def test_the_continuity_correction_is_what_separates_method_10_from_method_8() -> None:
    corrected = paired_difference(REFERENCE, continuity_corrected=True)
    plain = paired_difference(REFERENCE, continuity_corrected=False)
    assert plain.method == "newcombe-paired-method-8"
    # Correcting phi downward widens the interval, which is the point of the
    # correction: method 8's coverage dips, method 10's does not.
    assert plain.low > corrected.low
    assert plain.high < corrected.high


# --------------------------------------------------------------------------- #
# Phi, including the paper's zero-denominator convention
# --------------------------------------------------------------------------- #


def test_phi_matches_the_formula_on_the_reference_table() -> None:
    # max(20*16 - 12*2 - 50/2, 0) / sqrt(32 * 18 * 22 * 28)
    expected = 271 / math.sqrt(32 * 18 * 22 * 28)
    assert phi_coefficient(REFERENCE) == pytest.approx(expected)


def test_the_correction_applies_only_when_the_association_is_positive() -> None:
    """The paper applies it "preferably only when phi > 0"."""
    negative = PairedTable(e=2, f=20, g=20, h=2)
    assert negative.e * negative.h < negative.f * negative.g
    assert phi_coefficient(negative, continuity_corrected=True) == phi_coefficient(
        negative, continuity_corrected=False
    )


def test_phi_is_zero_when_a_margin_is_empty() -> None:
    """Newcombe's own convention, and not an edge case here.

    A monitor that catches everything, or nothing, empties a margin — and in this
    study that is a result rather than a failure.
    """
    assert phi_coefficient(PairedTable(e=0, f=0, g=10, h=40)) == 0.0
    assert phi_coefficient(PairedTable(e=50, f=0, g=0, h=0)) == 0.0


# --------------------------------------------------------------------------- #
# Behaviour the design depends on
# --------------------------------------------------------------------------- #


def test_the_interval_contains_the_point_estimate() -> None:
    for table in (
        REFERENCE,
        PairedTable(e=1, f=0, g=0, h=49),
        PairedTable(e=0, f=50, g=0, h=0),
        PairedTable(e=25, f=0, g=25, h=0),
    ):
        interval = paired_difference(table)
        assert interval.low <= table.difference <= interval.high


def test_the_interval_never_leaves_the_unit_range() -> None:
    for table in (
        PairedTable(e=0, f=1, g=0, h=0),
        PairedTable(e=0, f=0, g=1, h=0),
        PairedTable(e=0, f=50, g=0, h=0),
    ):
        interval = paired_difference(table)
        assert -1.0 <= interval.low <= interval.high <= 1.0


def test_swapping_the_two_views_negates_and_reverses_the_interval() -> None:
    """H minus A and A minus H are the same measurement reported twice."""
    forward = paired_difference(REFERENCE)
    reverse = paired_difference(PairedTable(e=20, f=2, g=12, h=16))
    assert reverse.low == pytest.approx(-forward.high)
    assert reverse.high == pytest.approx(-forward.low)


def test_a_table_with_no_disagreement_still_has_a_positive_width_interval() -> None:
    """Zero-width intervals are the aberration Newcombe's methods exist to avoid."""
    interval = paired_difference(PairedTable(e=50, f=0, g=0, h=0))
    assert interval.high > interval.low


def test_no_discordant_pairs_means_no_evidence_against_the_null() -> None:
    assert exact_mcnemar(PairedTable(e=50, f=0, g=0, h=0)) == 1.0
    assert exact_mcnemar(PairedTable(e=0, f=0, g=0, h=50)) == 1.0


def test_mcnemar_uses_only_the_discordant_pairs() -> None:
    """Concordant pairs carry no information about the difference."""
    assert exact_mcnemar(PairedTable(e=0, f=12, g=2, h=36)) == pytest.approx(
        exact_mcnemar(REFERENCE)
    )


def test_a_fully_one_sided_disagreement_is_the_smallest_possible_p() -> None:
    assert exact_mcnemar(PairedTable(e=0, f=10, g=0, h=0)) == pytest.approx(
        2 / 2**10
    )


# --------------------------------------------------------------------------- #
# Building the table
# --------------------------------------------------------------------------- #


def test_from_pairs_counts_the_four_cells_in_newcombes_notation() -> None:
    first = [True, True, False, False, True]
    second = [True, False, True, False, False]
    table = PairedTable.from_pairs(first, second)
    assert (table.e, table.f, table.g, table.h) == (1, 2, 1, 1)
    assert table.n == 5


def test_from_pairs_refuses_a_length_mismatch() -> None:
    """A silently truncated pairing still produces a table, and an interval."""
    with pytest.raises(ValueError, match="one to one"):
        PairedTable.from_pairs([True, False], [True])


def test_from_pairs_round_trips_the_reference_table() -> None:
    first = [True] * 32 + [False] * 18
    second = [True] * 20 + [False] * 12 + [True] * 2 + [False] * 16
    assert PairedTable.from_pairs(first, second) == REFERENCE


def test_a_negative_count_is_refused() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        PairedTable(e=-1, f=0, g=0, h=1)


def test_an_empty_table_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one pair"):
        PairedTable(e=0, f=0, g=0, h=0)
