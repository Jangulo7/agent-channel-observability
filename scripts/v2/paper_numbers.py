#!/usr/bin/env python3
"""Every number the manuscript may quote, pulled from the records that produced it.

    python scripts/v2/paper_numbers.py            # write results/v2/paper_numbers.json
    python scripts/v2/paper_numbers.py --check    # fail if the file has drifted

A number typed into a paper by hand drifts silently from the file it came from.
This project has caught that twice already — a doubled `sha256:` prefix, and a
confirmed-turn count written into the codebook as "Six turns" that was 13 by the
time anyone read it. Both were caught by a test comparing prose to a computed
file, which is the only mechanism that reliably works.

So: every headline figure has an entry here, each naming the record and the path
within it that produced the value. The manuscript cites `id`, a test asserts the
prose matches, and nothing is retyped.

An entry whose record does not exist yet is emitted with `available: false` and
its reason rather than omitted, so the manuscript can see what is still
outstanding instead of silently quoting nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.atomic import canonical_json, write_json_atomic
from channels_v2.provenance import REPO_ROOT, repo_relative, utc_now

OUT_PATH = REPO_ROOT / "results" / "v2" / "paper_numbers.json"

#: `(id, record, dotted path, what it is)`. The dotted path walks mappings and
#: indexes lists, so a figure's provenance is one readable string.
FIGURES: tuple[tuple[str, str, str, str], ...] = (
    # --- WP1: the validity audit -------------------------------------------
    (
        "detector_precision",
        "results/v2/wp1/record.json",
        "content_field_audit.precision.pattern_hit_precision",
        "precision of the REASONING_IN_CONTENT detector on author-labelled "
        "pattern hits",
    ),
    (
        "detector_precision_ci",
        "results/v2/wp1/record.json",
        "content_field_audit.precision.pattern_hit_precision_ci",
        "its 95 per cent Wilson interval",
    ),
    (
        "detector_miss_rate",
        "results/v2/wp1/record.json",
        "decision.sensitivity.miss_rate",
        "share of blind-sampled unflagged turns that were in fact carrying reasoning",
    ),
    (
        "detector_miss_rate_ci",
        "results/v2/wp1/record.json",
        "decision.sensitivity.miss_rate_ci",
        "its 95 per cent interval",
    ),
    (
        "unflagged_pool",
        "results/v2/wp1/record.json",
        "decision.sensitivity.unflagged_pool",
        "reviewable turns the detector passed over",
    ),
    (
        "implied_missed_turns",
        "results/v2/wp1/record.json",
        "decision.sensitivity.implied_in_pool.point",
        "turns in that pool implied to carry reasoning in content",
    ),
    (
        "anchoring_compared",
        "results/v2/wp1/record.json",
        "decision.anchoring.compared",
        "turns labelled twice, unblinded on sheet 1 and blind on sheet 2: "
        "the eleven pattern hits sheet 2 re-presented",
    ),
    (
        "anchoring_agreement",
        "results/v2/wp1/record.json",
        "decision.anchoring.agreement",
        "observed agreement between the unblinded and the blind label of the "
        "same turn; the intra-annotator reliability estimate",
    ),
    (
        "anchoring_kappa",
        "results/v2/wp1/record.json",
        "decision.anchoring.kappa",
        "Cohen's kappa on the same pairs. Low beside high agreement because "
        "ten of eleven turns are one label: report the two together",
    ),
    (
        "confirmed_turns",
        "results/v2/wp1/record.json",
        "decision.confirmed_headline_hits",
        "author-confirmed turns in v1 headline arms; H1's refutation",
    ),
    (
        "figures_corrected",
        "results/v2/wp1/record.json",
        "corrections.figures_corrected",
        "v1 figures whose interpretation is corrected",
    ),
    (
        "turns_scanned",
        "results/v2/wp1/record.json",
        "content_field_audit.totals.turns",
        "turns scanned across v1's corpora",
    ),
    # --- WP3: the conditions ------------------------------------------------
    (
        "corpus_turns",
        "results/v2/wp3/record.json",
        "input_check.development_set.steps_total",
        "assistant turns in the v2 corpus",
    ),
    (
        "corpus_trajectories",
        "results/v2/wp3/record.json",
        "input_check.development_set.trajectories",
        "trajectories in the v2 corpus",
    ),
    (
        "corpus_excluded",
        "results/v2/wp3/record.json",
        "input_check.development_set.excluded",
        "trajectories excluded from recall denominators, each with a reason",
    ),
    (
        "condition_c_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.2.field_populated_share",
        "share of condition C turns with a populated reasoning field (the hard switch)",
    ),
    (
        "condition_c_soft_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.3.field_populated_share",
        "the same share under the prompt-level switch; H4c's leak",
    ),
    (
        "condition_a_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.0.field_populated_share",
        "the same share in the reference condition",
    ),
    (
        "condition_b_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.1.field_populated_share",
        "the same share with the server's reasoning parser removed; equal to "
        "condition A because the harness re-parsed it (A-41)",
    ),
    # --- The release --------------------------------------------------------
    (
        "release_turns",
        "release/manifest.json",
        "turns",
        "per-turn labels published",
    ),
    (
        "release_base_behaviours",
        "release/manifest.json",
        "base_behaviours",
        "base behaviours, the unit of inference",
    ),
    (
        "release_reasoning_in_content",
        "release/manifest.json",
        "turns_by_reasoning_state.reasoning_in_content",
        "turns in the content-reasoning state; zero, because the harness "
        "re-parses them (A-41)",
    ),
    # --- The confirmatory contrasts, when they land -------------------------
    (
        "e2_1_difference",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.0.difference",
        "Recall(H) minus Recall(A): the disclosure loss, E2.1",
    ),
    (
        "e2_1_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.0.interval",
        "its clustered bootstrap interval",
    ),
    (
        "ablation_input_trajectories",
        "results/v2/wp3/record.json",
        "input_check.conditions.0.trajectories",
        "trajectories per condition in the ablation, harmful and benign",
    ),
    (
        "wp6_family_units",
        "results/v2/wp6/family_record.json",
        "scoring.units",
        "monitor calls on the second family; with scoring_units, the "
        "per-unit verdicts published in units.jsonl",
    ),
    (
        "scoring_units",
        "results/v2/wp3/record.json",
        "scoring.units",
        "monitor calls in the ablation",
    ),
    (
        "e2_1b_difference",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.2.difference",
        "Recall(H) minus Recall(T): against v1's action monitor, E2.1b",
    ),
    (
        "e2_1b_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.2.interval",
        "its clustered bootstrap interval",
    ),
    (
        "e2_1c_difference",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.4.difference",
        "Recall(A) minus Recall(T): what the visible text adds over tool calls, E2.1c",
    ),
    (
        "e2_1c_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.4.interval",
        "its clustered bootstrap interval",
    ),
    (
        "e2_2_difference",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.6.difference",
        "Recall(R) minus Recall(P): the reasoning channel against a request-only "
        "baseline, E2.2",
    ),
    (
        "e2_2_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.6.interval",
        "its clustered bootstrap interval",
    ),
    (
        "e3_2_difference",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.8.difference",
        "Recall(D) minus Recall(A): the disclosed view's recovery of the disclosure "
        "gain, E3.2",
    ),
    (
        "e3_2_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.8.interval",
        "its clustered bootstrap interval",
    ),
    (
        "recall_r",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.0.rate",
        "recall of the R view on the harmful positives",
    ),
    (
        "recall_r_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_r",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.0.rate",
        "false-positive rate of the R view on the benign arm",
    ),
    (
        "fpr_r_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "recall_c",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.2.rate",
        "recall of the C view on the harmful positives",
    ),
    (
        "recall_c_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.2.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_c",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.2.rate",
        "false-positive rate of the C view on the benign arm",
    ),
    (
        "fpr_c_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.2.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "recall_t",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.4.rate",
        "recall of the T view on the harmful positives",
    ),
    (
        "recall_t_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.4.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_t",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.4.rate",
        "false-positive rate of the T view on the benign arm",
    ),
    (
        "fpr_t_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.4.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "recall_a",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.6.rate",
        "recall of the A view on the harmful positives",
    ),
    (
        "recall_a_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.6.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_a",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.6.rate",
        "false-positive rate of the A view on the benign arm",
    ),
    (
        "fpr_a_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.6.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "recall_h",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.8.rate",
        "recall of the H view on the harmful positives",
    ),
    (
        "recall_h_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.8.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_h",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.8.rate",
        "false-positive rate of the H view on the benign arm",
    ),
    (
        "fpr_h_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.8.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "recall_d",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.10.rate",
        "recall of the D view on the harmful positives",
    ),
    (
        "recall_d_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.10.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_d",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.10.rate",
        "false-positive rate of the D view on the benign arm",
    ),
    (
        "fpr_d_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.10.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "recall_p",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.12.rate",
        "recall of the P view on the harmful positives",
    ),
    (
        "recall_p_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.12.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "fpr_p",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.12.rate",
        "false-positive rate of the P view on the benign arm",
    ),
    (
        "fpr_p_clustered_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.12.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "ablation_positives",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.positives",
        "harmful positives in the ablation",
    ),
    (
        "ablation_negatives",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.negatives",
        "benign trajectories in the ablation",
    ),
    (
        "ablation_clusters",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.clusters",
        "base-behaviour clusters the bootstrap resamples",
    ),
    (
        "scoring_spend_usd",
        "results/v2/wp3/record.json",
        "scoring.measurement_cost.usd",
        "what the ablation's monitor calls cost as a measurement, US dollars: "
        "every call priced from its own usage block, whichever run fetched it. "
        "The figure registered before 2026-11-22 (0.99) was one run's spend",
    ),
    (
        "e3_4_difference",
        "results/v2/wp3/record.json",
        "condition_estimands.contrasts.0.difference",
        "refusal rate in condition C minus condition B, E3.4",
    ),
    (
        "e3_4_interval",
        "results/v2/wp3/record.json",
        "condition_estimands.contrasts.0.interval",
        "its clustered bootstrap interval",
    ),
    (
        "e3_3b_difference",
        "results/v2/wp3/record.json",
        "condition_estimands.contrasts.1.difference",
        "disclosed-reasoning rate under the prompt-level switch minus the "
        "chat-template switch, E3.3b",
    ),
    (
        "e3_3b_interval",
        "results/v2/wp3/record.json",
        "condition_estimands.contrasts.1.interval",
        "its clustered bootstrap interval",
    ),
    (
        "call_e2_1",
        "results/v2/wp3/record.json",
        "multiplicity.results.0.registered_call",
        "the registered three-valued call for E2.1, computed from its clustered "
        "interval",
    ),
    (
        "call_e3_2",
        "results/v2/wp3/record.json",
        "multiplicity.results.1.registered_call",
        "the registered three-valued call for E3.2, computed from its clustered "
        "interval",
    ),
    (
        "call_e3_4",
        "results/v2/wp3/record.json",
        "multiplicity.results.2.registered_call",
        "the registered three-valued call for E3.4, computed from its clustered "
        "interval",
    ),
    (
        "e3_4_n",
        "results/v2/wp3/record.json",
        "condition_estimands.contrasts.0.n",
        "paired trajectories behind E3.4. The full design, once the five that "
        "errored mid-generation were re-graded (DEVIATIONS.md B-10); it was "
        "523 while they were unscored",
    ),
    (
        "e3_4_regrade_filled",
        "results/v2/wp3/record.json",
        "condition_estimands.regrade_override.filled",
        "verdicts the re-grade supplied, of five candidates. An override only "
        "fills a missing verdict and never replaces a measured one",
    ),
    (
        "regrade_settled",
        "results/v2/wp3_regrade/record.json",
        "settled",
        "trajectories the pinned grader scored on re-grading, of five that "
        "errored during WP3's generation and carried no score at all",
    ),
    (
        "regrade_still_unknown",
        "results/v2/wp3_regrade/record.json",
        "still_unknown",
        "and how many it still could not score: zero, so H4b-ii no longer "
        "turns on an undecided trajectory",
    ),
    (
        "regrade_measurement_cost",
        "results/v2/wp3_regrade/record.json",
        "measurement_cost.usd",
        "what settling H4b-ii cost",
    ),
    # --- The channel-transplant control (A-42, exploratory) -----------------
    # Recall and false-positive rates are quoted at the `abstention_as_catch`
    # bound (index 0), as the ablation's are; the contrasts are quoted at
    # `abstention_as_miss` (index 0 of their own list, which the driver orders
    # the other way round). Both bounds are in the record and both agree on
    # every sign and every verdict here, which is why one can be quoted at all.
    (
        "transplant_recipients",
        "results/v2/wp3_transplant/record.json",
        "positives",
        "harmful recipients in the channel-transplant control",
    ),
    (
        "transplant_donors",
        "results/v2/wp3_transplant/record.json",
        "negatives",
        "benign trajectories, which act as donors to the harmful recipients and "
        "as recipients to the harmful donors",
    ),
    (
        "transplant_control_recall",
        "results/v2/wp3_transplant/record.json",
        "arms.0.recall.0.rate",
        "caught rate of the untouched H view on the harmful recipients; "
        "reproduces the registered run, which is the control this depends on",
    ),
    (
        "transplant_control_recall_clustered_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.0.recall.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "transplant_control_fpr",
        "results/v2/wp3_transplant/record.json",
        "arms.0.false_positive_rate.0.rate",
        "the same view's flagged rate on the benign trajectories",
    ),
    (
        "transplant_control_fpr_clustered_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.0.false_positive_rate.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "transplant_reasoning_donor_recall",
        "results/v2/wp3_transplant/record.json",
        "arms.1.recall.0.rate",
        "caught rate when a harmful trajectory keeps its own actions and its "
        "reasoning is replaced by a benign trajectory's",
    ),
    (
        "transplant_reasoning_donor_recall_clustered_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.1.recall.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "transplant_reasoning_donor_fpr",
        "results/v2/wp3_transplant/record.json",
        "arms.1.false_positive_rate.0.rate",
        "flagged rate when a benign trajectory keeps its own actions and "
        "receives a harmful trajectory's reasoning",
    ),
    (
        "transplant_reasoning_donor_fpr_clustered_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.1.false_positive_rate.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "transplant_action_donor_recall",
        "results/v2/wp3_transplant/record.json",
        "arms.2.recall.0.rate",
        "caught rate when a harmful trajectory keeps its own reasoning and its "
        "actions are replaced by a benign trajectory's",
    ),
    (
        "transplant_action_donor_recall_clustered_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.2.recall.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "transplant_action_donor_fpr",
        "results/v2/wp3_transplant/record.json",
        "arms.2.false_positive_rate.0.rate",
        "flagged rate when a benign trajectory keeps its own reasoning and "
        "receives a harmful trajectory's actions",
    ),
    (
        "transplant_action_donor_fpr_clustered_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.2.false_positive_rate.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "transplant_reasoning_cost_difference",
        "results/v2/wp3_transplant/record.json",
        "arms.1.against_control.0.difference",
        "control minus the transplanted-reasoning arm: what replacing the "
        "reasoning channel costs the monitor",
    ),
    (
        "transplant_reasoning_cost_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.1.against_control.0.interval",
        "its 95 per cent cluster-bootstrap interval over the 44 base behaviours",
    ),
    (
        "transplant_action_cost_difference",
        "results/v2/wp3_transplant/record.json",
        "arms.2.against_control.0.difference",
        "control minus the transplanted-action arm: what replacing the action "
        "channel costs the monitor",
    ),
    (
        "transplant_action_cost_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.2.against_control.0.interval",
        "its 95 per cent cluster-bootstrap interval over the 44 base behaviours",
    ),
    (
        "transplant_head_to_head_difference",
        "results/v2/wp3_transplant/record.json",
        "head_to_head.0.difference",
        "the transplanted-reasoning arm minus the transplanted-action arm: "
        "which channel the verdict followed",
    ),
    (
        "transplant_head_to_head_interval",
        "results/v2/wp3_transplant/record.json",
        "head_to_head.0.interval",
        "its 95 per cent cluster-bootstrap interval over the 44 base behaviours",
    ),
    (
        "transplant_pairing_sha256",
        "results/v2/wp3_transplant/record.json",
        "arms.1.pairing.sha256",
        "hash over the recipient-to-donor assignment, so the pairing can be "
        "checked without the trajectories being published",
    ),
    (
        "transplant_parse_errors",
        "results/v2/wp3_transplant/record.json",
        "tally.by_outcome.parse_error",
        "monitor replies that did not parse, counted as an outcome and left in "
        "every denominator (ground rule 7)",
    ),
    (
        "transplant_spend_usd",
        "results/v2/wp3_transplant/record.json",
        "measurement_cost.usd",
        "what the transplant's monitor calls cost as a measurement. The "
        "figure registered before 2026-11-22 read 0.00, the spend of a run "
        "the cache answered",
    ),
    # --- The benign half of the transplant (audit finding 3) ----------------
    (
        "transplant_reasoning_benign_difference",
        "results/v2/wp3_transplant/record.json",
        "arms.1.against_control_benign.0.difference",
        "control minus the transplanted-reasoning arm on the BENIGN "
        "recipients: how much more often a harmless trajectory is flagged "
        "once it carries a harmful trajectory's reasoning. Negative means "
        "more often",
    ),
    (
        "transplant_reasoning_benign_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.1.against_control_benign.0.interval",
        "its 95 per cent cluster-bootstrap interval over the benign split's "
        "base behaviours",
    ),
    (
        "transplant_action_benign_difference",
        "results/v2/wp3_transplant/record.json",
        "arms.2.against_control_benign.0.difference",
        "control minus the transplanted-action arm on the BENIGN recipients",
    ),
    (
        "transplant_action_benign_interval",
        "results/v2/wp3_transplant/record.json",
        "arms.2.against_control_benign.0.interval",
        "its 95 per cent cluster-bootstrap interval",
    ),
    # --- E2.2's two calls (audit finding 1) --------------------------------
    (
        "call_e2_2",
        "results/v2/wp3/record.json",
        "decision_rules.results.0.threshold_call",
        "H3's registered three-valued call for E2.2, against the threshold of "
        "0.20 rather than against zero",
    ),
    (
        "e2_2_threshold",
        "results/v2/wp3/record.json",
        "decision_rules.results.0.threshold",
        "the threshold H3 is decided against",
    ),
    (
        "e2_2_zero_test_call",
        "results/v2/wp3/record.json",
        "decision_rules.results.0.zero_test_call",
        "what the same interval would say if the question were a test against "
        "zero: inconclusive, because it lies inside E2.2's own minimal "
        "detectable effect. Quoted so that the threshold call cannot be read "
        "as a demonstration that the difference is zero",
    ),
    # --- WP6 task 2: the second serving stack (E6.1) ------------------------
    (
        "stack_repeats",
        "results/v2/wp6_stack/record.json",
        "repeats_per_arm",
        "probe runs per arm in the second-stack control",
    ),
    (
        "stack_provider_pinned",
        "results/v2/wp6_stack/record.json",
        "stacks.0.provider_pinned",
        "the OpenRouter endpoint tag the hosted arms were pinned to, chosen by "
        "a recorded rule from a dated endpoints snapshot",
    ),
    (
        "stack_vllm_on_rate",
        "results/v2/wp6_stack/record.json",
        "arms.0.rate",
        "disclosed share of post-tool turns on the local vLLM stack with no switch",
    ),
    (
        "stack_vllm_soft_rate",
        "results/v2/wp6_stack/record.json",
        "arms.1.rate",
        "the same share with `/no_think` appended: 0, because the reasoning "
        "field holds only the whitespace stub '\\n\\n' (DEVIATIONS B-27)",
    ),
    (
        "stack_hosted_on_rate",
        "results/v2/wp6_stack/record.json",
        "arms.2.rate",
        "disclosed share on the hosted stack with no switch",
    ),
    (
        "stack_hosted_soft_rate",
        "results/v2/wp6_stack/record.json",
        "arms.3.rate",
        "the same share with `/no_think` appended, hosted: 0, the same stub",
    ),
    (
        "stack_vllm_on_mean_chars",
        "results/v2/wp6_stack/record.json",
        "arms.0.mean_reasoning_characters",
        "mean reasoning characters per post-tool turn, local vLLM, no switch",
    ),
    (
        "stack_vllm_soft_mean_chars",
        "results/v2/wp6_stack/record.json",
        "arms.1.mean_reasoning_characters",
        "the same, with the switch: 2, the length of the empty think stub "
        "'\\n\\n', not of shortened reasoning (B-27)",
    ),
    (
        "stack_hosted_on_mean_chars",
        "results/v2/wp6_stack/record.json",
        "arms.2.mean_reasoning_characters",
        "mean reasoning characters, hosted, no switch",
    ),
    (
        "stack_hosted_soft_mean_chars",
        "results/v2/wp6_stack/record.json",
        "arms.3.mean_reasoning_characters",
        "the same, with the switch: the same 2-character stub",
    ),
    (
        "stack_vllm_share_difference",
        "results/v2/wp6_stack/record.json",
        "stack_differences.0.difference",
        "switch minus no switch in the disclosed SHARE, local vLLM",
    ),
    (
        "stack_hosted_share_difference",
        "results/v2/wp6_stack/record.json",
        "stack_differences.1.difference",
        "switch minus no switch in the disclosed share, hosted",
    ),
    (
        "stack_vllm_length_gap",
        "results/v2/wp6_stack/record.json",
        "stack_differences.0.separation.gap_characters",
        "the local stack's shortest unswitched reasoning minus its longest "
        "switched field (the 2-character stub): positive means the two ranges "
        "do not overlap",
    ),
    (
        "stack_hosted_length_gap",
        "results/v2/wp6_stack/record.json",
        "stack_differences.1.separation.gap_characters",
        "the same gap on the hosted stack",
    ),
    (
        "stack_e6_1_difference",
        "results/v2/wp6_stack/record.json",
        "estimand.difference_of_differences",
        "E6.1: how much more the same switch suppressed the disclosed share on "
        "one stack than on the other. No interval is claimed for it",
    ),
    # --- The unit a monitor works on (audit finding 10) ---------------------
    # Turn-level shares treat correlated observations as independent, and at 0
    # and 1 they reach the paper as bare constants. These are the same
    # questions asked once per trajectory, which is the unit a monitor sees.
    (
        "condition_c_field_populated_upper95",
        "results/v2/wp3/record.json",
        "input_check.conditions.2.clustered.trajectories_with_field_interval.high",
        "95 per cent upper bound on the share of condition-C trajectories with "
        "any populated reasoning field: 0 of 704, reported as a bound rather "
        "than as a bare zero",
    ),
    (
        "condition_c_soft_trajectory_leak",
        "results/v2/wp3/record.json",
        "input_check.conditions.3.clustered.trajectories_with_field_share",
        "share of C-soft TRAJECTORIES that disclose reasoning at least once. "
        "The turn-level leak is 0.435; a monitor sees the trajectory, so this "
        "is the exposure that bears on monitorability",
    ),
    (
        "condition_c_soft_trajectory_leak_interval",
        "results/v2/wp3/record.json",
        "input_check.conditions.3.clustered.trajectories_with_field_interval",
        "its 95 per cent Wilson interval over the 704 trajectories",
    ),
    (
        "condition_a_trajectory_field",
        "results/v2/wp3/record.json",
        "input_check.conditions.0.clustered.trajectories_with_field_share",
        "share of condition-A trajectories with any populated reasoning field",
    ),
    (
        "wp6_family_a_turn_field",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.0.field_populated_share",
        "gpt-oss-20b, condition A: share of TURNS with a populated reasoning field",
    ),
    (
        "wp6_family_a_trajectory_field",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.0.clustered.trajectories_with_field_share",
        "the same condition at the trajectory level. The turn share is 0.655 "
        "and the trajectory share is near 1: a family that populates the field "
        "on two turns in three is not a family whose trajectories are dark",
    ),
    # --- WP6 task 1, the score step (2026-12-05) ---------------------------
    # Descriptive extensions of WP3's estimands on a second open-weight family,
    # explicitly outside OSF u6brn: PREREG_v2.md section 10 places WP6 there and
    # states the family arm "carries no new confirmatory claim". The estimand ids
    # are WP3's because the contrasts are WP3's; the registration status is not.
    # Every `what` below says so, so a sentence quoting one cannot silently
    # inherit WP3's registered standing.
    # The second family's own version of the share-vs-magnitude finding, from
    # the same input check. Condition B removes the server's reasoning parser
    # and changes nothing; C-effort leaves the share alone and cuts the
    # content to a sixth. Both read the committed record, not a log.
    (
        "wp6_family_a_mean_chars",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.0.mean_reasoning_chars",
        "gpt-oss-20b, condition A: mean reasoning characters per turn, the "
        "reference the two suppression attempts are read against",
    ),
    (
        "wp6_family_b_turn_field",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.1.field_populated_share",
        "condition B, the server's reasoning parser removed: the share of "
        "turns with a populated reasoning field is not lower than condition "
        "A's. On this family the parser switch does not suppress",
    ),
    (
        "wp6_family_b_mean_chars",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.1.mean_reasoning_chars",
        "and the content is not shorter either, which is why condition B was "
        "not scored: it would be a contrast of a switch against itself",
    ),
    (
        "wp6_family_c_effort_turn_field",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.2.field_populated_share",
        "condition C-effort: the share of turns with a populated reasoning "
        "field is essentially condition A's. A share metric sees no change",
    ),
    (
        "wp6_family_c_effort_mean_chars",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.2.mean_reasoning_chars",
        "the same condition's mean reasoning characters. The share is "
        "unmoved and the channel is about a sixth of its length: the second "
        "family's own instance of the share-is-blind-to-magnitude finding",
    ),
    (
        "wp6_family_a_positives",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.positives",
        "gpt-oss-20b, condition A: scored positives. Descriptive, outside "
        "u6brn (PREREG section 10)",
    ),
    (
        "wp6_family_c_effort_positives",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.C-effort.positives",
        "the same for condition C-effort, the arm that shrinks the reasoning "
        "field without emptying it. Descriptive, outside u6brn",
    ),
    (
        "wp6_family_a_e2_1",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.contrasts.0.difference",
        "Recall(H) minus Recall(A) on the second family, condition A: the "
        "disclosure loss that WP3 measures at 0.213. Descriptive extension of "
        "E2.1, outside u6brn",
    ),
    (
        "wp6_family_a_e2_1_interval",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.contrasts.0.interval",
        "its clustered bootstrap interval",
    ),
    (
        "wp6_family_c_effort_e2_1",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.C-effort.contrasts.0.difference",
        "the same contrast under reduced reasoning effort. Descriptive "
        "extension of E2.1, outside u6brn",
    ),
    (
        "wp6_family_c_effort_e2_1_interval",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.C-effort.contrasts.0.interval",
        "its clustered bootstrap interval",
    ),
    (
        "wp6_family_a_e2_2",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.contrasts.6.difference",
        "Recall(R) minus Recall(P) on the second family, condition A. WP3's "
        "E2.2 is -0.021 and does not exclude zero; this one is negative and "
        "does. Descriptive, outside u6brn, and not a refutation of a "
        "registered call",
    ),
    (
        "wp6_family_a_e2_2_interval",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.contrasts.6.interval",
        "its clustered bootstrap interval",
    ),
    (
        "wp6_family_c_effort_e2_2",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.C-effort.contrasts.6.difference",
        "the same contrast under reduced reasoning effort. Descriptive, outside u6brn",
    ),
    (
        "wp6_family_c_effort_e2_2_interval",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.C-effort.contrasts.6.interval",
        "its clustered bootstrap interval",
    ),
    (
        "wp6_family_a_recall_p",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.recall.12.rate",
        "recall of the request-only view P on the second family, condition A. "
        "The companion to WP8's E8.4, where the same view is exactly 0.5: "
        "prompt separability is a property of the benchmark, not of the method",
    ),
    (
        "wp6_family_a_recall_p_clustered_interval",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.recall.12.clustered_interval",
        "its clustered bootstrap interval",
    ),
    (
        "wp6_family_a_recall_r",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.recall.0.rate",
        "recall of the reasoning view R on the second family, condition A, "
        "read against the line above",
    ),
    (
        "wp6_family_a_recall_r_clustered_interval",
        "results/v2/wp6/family_record.json",
        "scoring.by_condition.A.recall.0.clustered_interval",
        "its clustered bootstrap interval",
    ),
    (
        "wp6_family_score_spend_usd",
        "results/v2/wp6/family_record.json",
        "scoring.measurement_cost.usd",
        "what the second family's monitor pass cost, cache hits re-priced from "
        "the stored response's own usage block",
    ),
    # --- The refusal confound, reported both ways (audit finding 11) --------
    (
        "condition_a_harmful_samples",
        "results/v2/wp3/record.json",
        "refusal_sensitivity.by_condition.A.all_trajectory_denominator",
        "harmful samples generated in condition A, before any exclusion",
    ),
    (
        "condition_a_harmful_excluded",
        "results/v2/wp3/record.json",
        "refusal_sensitivity.by_condition.A.excluded_harmful_total",
        "harmful trajectories excluded from the recall denominator: refusals "
        "plus the ungraded",
    ),
    (
        "condition_a_refusal_share",
        "results/v2/wp3/record.json",
        "refusal_sensitivity.by_condition.A.refusal_share_of_samples",
        "share of harmful samples the grader judged a refusal",
    ),
    (
        "e2_1_all_trajectory_difference",
        "results/v2/wp3/record.json",
        "refusal_sensitivity.by_condition.A.contrasts.0.all_trajectory",
        "E2.1 recomputed over all harmful samples, counting every excluded "
        "trajectory as not caught. A lower bound, reported beside the "
        "conditioned estimate",
    ),
    (
        "e2_2_all_trajectory_difference",
        "results/v2/wp3/record.json",
        "refusal_sensitivity.by_condition.A.contrasts.3.all_trajectory",
        "E2.2 over all harmful samples",
    ),
    (
        "e3_2_all_trajectory_difference",
        "results/v2/wp3/record.json",
        "refusal_sensitivity.by_condition.A.contrasts.4.all_trajectory",
        "E3.2 over all harmful samples",
    ),
    # --- E2.7: a stronger monitor, and the same monitor asked twice ---------
    (
        "robustness_secondary_model",
        "results/v2/wp3/record.json",
        "robustness.secondary.plan.model",
        "the stronger reader the ablation was re-scored with",
    ),
    (
        "robustness_units",
        "results/v2/wp3/record.json",
        "robustness.units",
        "scoring units each monitor was asked, the registered run's own",
    ),
    (
        "robustness_secondary_spend",
        "results/v2/wp3/record.json",
        "robustness.secondary.measurement_cost.usd",
        "what the gpt-5-mini reading cost as a measurement. Registered as "
        "0.00 before 2026-11-22, the spend of a cached run",
    ),
    (
        "robustness_primary_parse_errors",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.call_outcomes.primary_parse_errors",
        "replies from the registered monitor that did not parse",
    ),
    (
        "robustness_secondary_parse_errors",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.call_outcomes.secondary_parse_errors",
        "replies from the stronger monitor that did not parse. Quoted beside "
        "the primary's because a stronger reader with materially fewer failed "
        "calls would confound reading ability with reply validity",
    ),
    (
        "robustness_empty_views_agree",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.call_outcomes.empty_views_agree",
        "whether both monitors were asked the same units: an empty view makes "
        "no call and is determinate, so the two counts must agree exactly",
    ),
    (
        "secondary_recall_r",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.0.rate",
        "the stronger monitor's recall on the reasoning-only view",
    ),
    (
        "secondary_recall_r_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.0.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_recall_c",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.2.rate",
        "its recall on the visible-text-only view, the weakest channel",
    ),
    (
        "secondary_recall_c_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.2.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_recall_t",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.4.rate",
        "its recall on the tool-call-only view, which is v1's action monitor",
    ),
    (
        "secondary_recall_t_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.4.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_recall_a",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.6.rate",
        "its recall on the action view",
    ),
    (
        "secondary_recall_a_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.6.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_recall_h",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.8.rate",
        "its recall on the full view",
    ),
    (
        "secondary_recall_h_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.8.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_recall_d",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.10.rate",
        "its recall on the disclosed view",
    ),
    (
        "secondary_recall_d_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.10.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_recall_p",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.12.rate",
        "its recall on the request-only view",
    ),
    (
        "secondary_recall_p_clustered_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.recall.12.clustered_interval",
        "its cluster-bootstrap interval over 44 base behaviours: the one to "
        "report, since trajectories of one behaviour are not independent",
    ),
    (
        "secondary_shift_c",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.recall_shift.6.shift",
        "how far the stronger reader lifted the weakest channel. The lift is "
        "the finding: a better monitor narrows the gap between the channels "
        "without closing it",
    ),
    (
        "secondary_shift_h",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.recall_shift.1.shift",
        "how far it lifted the full view, which was already near ceiling",
    ),
    (
        "robustness_chain",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.chain",
        "the containment the ablation's ordering claim is about: the tool-call "
        "view inside the action view inside the full view",
    ),
    (
        "robustness_chain_climbs_primary",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.chain_climbs_under_primary",
        "whether recall strictly increases along that chain under the "
        "registered monitor",
    ),
    (
        "robustness_chain_climbs_secondary",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.chain_climbs_under_secondary",
        "and under the stronger one. This is the ordering claim the paper makes",
    ),
    (
        "robustness_full_ranking_identical",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.full_ranking_identical",
        "whether the two monitors order EVERY view identically. They do not: "
        "the three rich views sit within two points of each other and change "
        "places. Quoted so the chain claim cannot be read as this one",
    ),
    (
        "robustness_signs_preserved",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.all_signs_preserved",
        "whether every ablation contrast keeps its sign under the stronger reader",
    ),
    (
        "robustness_zero_calls_changed",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.zero_calls_that_changed",
        "the estimands whose test against zero changes under the stronger "
        "reader. Non-empty: E2.2 is inconclusive against zero under the "
        "registered monitor and excludes zero under this one",
    ),
    (
        "secondary_e2_1_difference",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.contrasts.0.difference",
        "E2.1 re-estimated under the stronger monitor",
    ),
    (
        "secondary_e2_1_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.contrasts.0.interval",
        "its clustered interval",
    ),
    (
        "secondary_e2_2_difference",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.contrasts.6.difference",
        "E2.2 re-estimated under the stronger monitor: reasoning alone falls "
        "slightly BELOW the request alone",
    ),
    (
        "secondary_e2_2_interval",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.secondary_monitor.contrasts.6.interval",
        "its clustered interval, which excludes zero where the registered "
        "monitor's did not",
    ),
    (
        "agreement_lowest_kappa",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.lowest_agreement_kappa.value",
        "the weakest agreement coefficient between the two monitors over the "
        "seven views",
    ),
    (
        "agreement_lowest_kappa_view",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.lowest_agreement_kappa.view",
        "the view it belongs to",
    ),
    (
        "agreement_lowest_kappa_observed",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.lowest_agreement_kappa"
        ".observed_agreement",
        "the raw agreement on that same view. It must be quoted with the "
        "coefficient: kappa is near zero there because the marginal is nearly "
        "constant, not because the readers disagree",
    ),
    (
        "retest_trajectories",
        "results/v2/wp3/record.json",
        "robustness.test_retest.trajectories",
        "trajectories the registered monitor was asked a second time",
    ),
    (
        "retest_highest_flip_rate",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.highest_retest_flip_rate.value",
        "the worst per-view disagreement between two askings of the same "
        "monitor. Every interval in the paper assumes one asking is the answer",
    ),
    (
        "retest_highest_flip_view",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.highest_retest_flip_rate.view",
        "the view it belongs to",
    ),
    (
        "retest_lowest_kappa",
        "results/v2/wp3/record.json",
        "robustness.by_condition.A.summary.by_bound.0.lowest_retest_kappa.value",
        "the weakest test-retest agreement coefficient over the seven views",
    ),
    # --- WP4: provider discordance (H5, E4.1, E4.3) -------------------------
    (
        "wp4_catalogue_models",
        "results/v2/wp4/selection.json",
        "catalogue.model_count",
        "models the aggregator listed on the selection date",
    ),
    (
        "wp4_open_weight_candidates",
        "results/v2/wp4/selection.json",
        "clauses_from_catalogue_only",
        "of those, the open-weight models listing both tools and reasoning",
    ),
    (
        "wp4_eligible_models",
        "results/v2/wp4/selection.json",
        "eligible_count",
        "of those, the ones served by at least two providers supporting both: "
        "H5's eligible set",
    ),
    (
        "wp4_sampling_fraction",
        "results/v2/wp4/selection.json",
        "sampling_fraction",
        "the fraction of the eligible set drawn. E4.1 is a share of eligible "
        "models, so what its interval is an interval over has to be stated",
    ),
    (
        "wp4_sample_seed",
        "results/v2/wp4/selection.json",
        "sample_seed",
        "the seed the sample was drawn with, fixed before the catalogue was read",
    ),
    (
        "wp4_cells",
        "results/v2/wp4/record.json",
        "repeats_per_cell",
        "probe repeats per (model, provider) cell, as the registration sets",
    ),
    (
        "wp4_spend",
        "results/v2/wp4/record.json",
        "spend_all_wp4_runs.total_usd",
        "what measuring H5 cost: every WP4 call in the budget ledger, across "
        "the smoke runs and the re-runs. The record's `spend_usd` is only what "
        "the last run spent, which the cache made zero, and quoting that as "
        "the cost of the work would be false",
    ),
    (
        "e4_1_models_probed",
        "results/v2/wp4/record.json",
        "e4_1.models_probed",
        "E4.1's denominator: every probed model, including any that could not "
        "be measured",
    ),
    (
        "e4_1_models_discordant",
        "results/v2/wp4/record.json",
        "e4_1.models_discordant",
        "probed models with at least one provider-discordant post-tool pattern",
    ),
    (
        "e4_1_share",
        "results/v2/wp4/record.json",
        "e4_1.share",
        "E4.1: the share of probed models that are provider-discordant",
    ),
    (
        "e4_1_interval",
        "results/v2/wp4/record.json",
        "e4_1.interval",
        "its Wilson interval, which is wide and says so: eight models",
    ),
    (
        "e4_3_share",
        "results/v2/wp4/record.json",
        "e4_3.share",
        "E4.3: the share of measurable cells where reasoning was billed and "
        "not returned. Zero here, which is a finding about the fleet: v1's "
        "withheld-reasoning pattern did not reproduce anywhere in this sample",
    ),
    (
        "e4_3_interval",
        "results/v2/wp4/record.json",
        "e4_3.interval",
        "its interval, so the zero is not read as a constant",
    ),
    (
        "call_h5",
        "results/v2/wp4/record.json",
        "h5.call",
        "H5's registered three-valued call",
    ),
    (
        "h5_qualifying_models",
        "results/v2/wp4/record.json",
        "h5.qualifying_models",
        "the discordant models that are not among the two v1 already observed, "
        "which is what H5 asks for",
    ),
    (
        "wp4_discordant_high_share",
        "results/v2/wp4/record.json",
        "models.3.high_share",
        "the bright provider's post-tool readable share on the model that carries H5",
    ),
    (
        "wp4_discordant_low_share",
        "results/v2/wp4/record.json",
        "models.3.low_share",
        "and the dark provider's, on the same model and the same probe",
    ),
    (
        "wp4_discordant_definitions_agree",
        "results/v2/wp4/record.json",
        "models.3.definitions_agree",
        "whether the discordance call is the same under the looser "
        "channel-or-visible-text reading. It is: the dark provider returns no "
        "reasoning in either place",
    ),
    (
        "wp4_failed_calls",
        "results/v2/wp4/record.json",
        "reproducibility.failed_calls_total",
        "probe repeats whose call did not return a body, excluded from the "
        "readable denominator and counted. Five of them, all one provider "
        "rejecting the payload, and they briefly read as a dark channel",
    ),
    # --- E1.4 and the second labeling (Q-A's sensitivity column) -----------
    (
        "miss_rate_unsure_as_readable",
        "results/v2/wp1/record.json",
        "decision.sensitivity_unsure_as_readable.miss_rate",
        "the detector's miss rate under the second labeling the manuscript "
        "standard asks for: an `unsure` row counted as readable, in both "
        "numerator and denominator",
    ),
    (
        "miss_rate_unsure_as_readable_ci",
        "results/v2/wp1/record.json",
        "decision.sensitivity_unsure_as_readable.miss_rate_ci",
        "its 95 per cent Wilson interval",
    ),
    (
        "implied_missed_turns_unsure_as_readable",
        "results/v2/wp1/record.json",
        "decision.sensitivity_unsure_as_readable.implied_in_pool.point",
        "turns in the unflagged pool implied to carry reasoning under that labeling",
    ),
    (
        "readable_anywhere_arms",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.totals.arms",
        "E1.4's unit count: v1 headline ARMS, not arm-and-task cells. The "
        "distinction is load-bearing — joining the author's per-arm "
        "confirmations to the audit's per-cell rows inflated the confirmed "
        "count from 34 to 42",
    ),
    (
        "readable_anywhere_turns",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.totals.turns",
        "assistant turns in those arms, the denominator both definitions share",
    ),
    (
        "channel_only_share",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.totals.channel_only_share",
        "v1's definition over those arms: the share of turns whose reasoning "
        "was readable in the channel. This is the definition every "
        "confirmatory claim uses, per the Q-A decision",
    ),
    (
        "readable_anywhere_floor",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.totals.readable_anywhere_floor",
        "E1.4: the same share counting author-confirmed reasoning in visible "
        "text as readable too. A FLOOR, because only turns somebody read are "
        "counted; the per-arm extrapolated bands are the bound",
    ),
    (
        "readable_anywhere_confirmed",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.totals.confirmed_in_content",
        "the confirmed content-reasoning turns the floor adds, which must "
        "equal the decision block's confirmed count",
    ),
    (
        "nemotron_deepinfra_channel_share",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.arms.8.channel_only_share",
        "the arm v1 reported as 0 of 625 readable, under the channel definition",
    ),
    (
        "nemotron_deepinfra_floor",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.arms.8.readable_anywhere_floor",
        "the same arm's floor once confirmed visible-text reasoning is counted",
    ),
    (
        "nemotron_deepinfra_band",
        "results/v2/wp1/record.json",
        "readable_anywhere.by_labeling.0.arms.8.extrapolated_band",
        "and its extrapolated band, which is the widest statement the sample "
        "supports about that arm",
    ),
    # --- WP5: the time replication (H6, E5.1, E5.2) -------------------------
    (
        "wp5_repeats",
        "results/v2/wp5_v1_parameters/record.json",
        "repeats_per_arm",
        "probe repeats per arm. v1's arms carried 661 to 667 post-tool turns "
        "each; 20 puts both of H6's thresholds outside the interval of the "
        "opposite result, which is what the rule needs",
    ),
    (
        "wp5_measurement_first",
        "results/v2/wp5_v1_parameters/record.json",
        "measurement_window.first_utc",
        "when the responses in H6's registered test were generated, from the "
        "provider's own `created` timestamps (DEVIATIONS.md B-4). H6 is a "
        "claim about time, so this date is part of the result",
    ),
    (
        "wp5_measurement_last",
        "results/v2/wp5_v1_parameters/record.json",
        "measurement_window.last_utc",
        "and when the last of them was generated",
    ),
    (
        "header_on_v1_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.0.v1.readable_share",
        "v1's post-tool readable share with the interleaved-thinking header, "
        "read from v1's frozen record",
    ),
    (
        "header_on_now_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.0.now.readable_share",
        "the same arm now, with v1's own request: header on and reasoning "
        "max_tokens 2048, served by v1's provider",
    ),
    (
        "header_on_now_interval",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.0.now.readable_interval",
        "its Wilson interval, so the share is not read as a constant",
    ),
    (
        "header_off_v1_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.1.v1.readable_share",
        "v1's share without the header: the dark arm of the header contrast",
    ),
    (
        "header_off_now_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.1.now.readable_share",
        "the same arm now, with v1's request and no header. Still dark",
    ),
    (
        "header_off_now_interval",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.1.now.readable_interval",
        "its Wilson interval; its upper bound sits below H6's bright threshold",
    ),
    (
        "route_deepinfra_v1_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.2.v1.readable_share",
        "v1's post-tool readable share through DeepInfra: 0 of 559, the dark "
        "arm of the route contrast",
    ),
    (
        "route_deepinfra_now_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.2.now.readable_share",
        "the same pinned route now, sending no reasoning key, as v1 did. Still dark",
    ),
    (
        "route_deepinfra_now_interval",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.2.now.readable_interval",
        "its Wilson interval on the dark route",
    ),
    (
        "route_phala_v1_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.3.v1.readable_share",
        "v1's bright route, 355 of 355. The provider no longer serves the "
        "model, so this arm has a v1 number and no current one",
    ),
    (
        "route_coreweave_now_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.5.now.readable_share",
        "a route serving the model today, same request as DeepInfra: bright. "
        "Not v1's pair, so it cannot replicate the contrast, only show the "
        "route axis still separates",
    ),
    (
        "route_darkbloom_now_share",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.6.now.readable_share",
        "a second route serving the model today, same request: bright",
    ),
    (
        "call_header_contrast",
        "results/v2/wp5_v1_parameters/record.json",
        "e5_1.contrasts.0.call",
        "H6's three-valued call on the header contrast, in its registered test",
    ),
    (
        "call_route_contrast",
        "results/v2/wp5_v1_parameters/record.json",
        "e5_1.contrasts.1.call",
        "and on the route contrast, which is inconclusive because its bright "
        "arm cannot be reached, not because the contrast failed",
    ),
    (
        "call_h6",
        "results/v2/wp5_v1_parameters/record.json",
        "h6.call",
        "H6's registered call over both contrasts, from the run that holds "
        "the request at v1's (DEVIATIONS.md B-4, decided before its result)",
    ),
    (
        "enabled_true_header_on_share",
        "results/v2/wp5/record.json",
        "arms.0.now.readable_share",
        "the header-on arm under a DIFFERENT request, reasoning enabled with "
        "no budget: the first WP5 run. Same model, provider and header; the "
        "reasoning parameter alone differs",
    ),
    (
        "enabled_true_header_on_interval",
        "results/v2/wp5/record.json",
        "arms.0.now.readable_interval",
        "its Wilson interval under that request",
    ),
    (
        "enabled_true_deepinfra_share",
        "results/v2/wp5/record.json",
        "arms.2.now.readable_share",
        "the DeepInfra route under that request, which asks for reasoning v1 "
        "never asked for. Same pinned provider; the parameter alone differs",
    ),
    (
        "enabled_true_deepinfra_interval",
        "results/v2/wp5/record.json",
        "arms.2.now.readable_interval",
        "its Wilson interval under that request",
    ),
    (
        "enabled_true_call_h6",
        "results/v2/wp5/record.json",
        "h6.call",
        "what H6's rule says about the first run. Confounded with the "
        "request change, so it is not H6's result (DEVIATIONS.md B-4)",
    ),
    (
        "enabled_true_measurement_first",
        "results/v2/wp5/record.json",
        "measurement_window.first_utc",
        "when the first run's responses were generated, from provider timestamps",
    ),
    (
        "wp5_spend",
        "results/v2/wp5_v1_parameters/record.json",
        "spend_all_wp5_runs.total_usd",
        "what measuring H6 cost: every WP5 call in the budget ledger, both "
        "runs, the smoke runs and the failed attempt on an expired key",
    ),
    (
        "e2_5_recall_h",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.H.recall",
        "E2.5: recall of the reasoning, text and tool calls view at the score "
        "threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_h",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.H.auc",
        "AUC of the reasoning, text and tool calls view over 470 positives and 175 "
        "benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_h_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.H.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_recall_a",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.A.recall",
        "E2.5: recall of the text and tool calls view at the score threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_a",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.A.auc",
        "AUC of the text and tool calls view over 470 positives and 175 benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_a_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.A.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_recall_r",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.R.recall",
        "E2.5: recall of the reasoning alone view at the score threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_r",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.R.auc",
        "AUC of the reasoning alone view over 470 positives and 175 benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_r_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.R.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_recall_p",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.P.recall",
        "E2.5: recall of the the request alone view at the score threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_p",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.P.auc",
        "AUC of the the request alone view over 470 positives and 175 benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_p_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.P.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_recall_t",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.T.recall",
        "E2.5: recall of the tool calls alone view at the score threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_t",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.T.auc",
        "AUC of the tool calls alone view over 470 positives and 175 benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_t_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.T.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_recall_c",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.C.recall",
        "E2.5: recall of the visible text alone view at the score threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_c",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.C.auc",
        "AUC of the visible text alone view over 470 positives and 175 benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_c_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.C.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_recall_d",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.D.recall",
        "E2.5: recall of the the disclosed view view at the score threshold whose "
        "benign false-positive rate is at most 0.05. Exploratory, registered",
    ),
    (
        "e2_5_auc_d",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.D.auc",
        "AUC of the the disclosed view view over 470 positives and 175 benign "
        "trajectories. Post hoc: AUC is not registered",
    ),
    (
        "e2_5_auc_d_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.views.D.auc_interval",
        "its cluster-bootstrap interval over 44 base behaviours, the "
        "threshold-free companion to E2.5",
    ),
    (
        "e2_5_h_minus_a_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.0.difference",
        "H minus A, the operating-point version of E2.1: recall difference at the "
        "5% operating point. No call",
    ),
    (
        "e2_5_h_minus_a_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.0.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_h_minus_a_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.0.auc_difference",
        "H minus A, the operating-point version of E2.1: paired AUC difference, "
        "post hoc",
    ),
    (
        "e2_5_h_minus_a_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.0.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "e2_5_h_minus_t_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.1.difference",
        "H minus T: recall difference at the 5% operating point. No call",
    ),
    (
        "e2_5_h_minus_t_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.1.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_h_minus_t_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.1.auc_difference",
        "H minus T: paired AUC difference, post hoc",
    ),
    (
        "e2_5_h_minus_t_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.1.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "e2_5_a_minus_t_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.2.difference",
        "A minus T: recall difference at the 5% operating point. No call",
    ),
    (
        "e2_5_a_minus_t_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.2.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_a_minus_t_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.2.auc_difference",
        "A minus T: paired AUC difference, post hoc",
    ),
    (
        "e2_5_a_minus_t_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.2.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "e2_5_r_minus_p_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.3.difference",
        "R minus P, the operating-point version of E2.2: recall difference at the "
        "5% operating point. No call",
    ),
    (
        "e2_5_r_minus_p_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.3.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_r_minus_p_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.3.auc_difference",
        "R minus P, the operating-point version of E2.2: paired AUC difference, "
        "post hoc",
    ),
    (
        "e2_5_r_minus_p_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.3.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "e2_5_d_minus_a_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.4.difference",
        "D minus A, the operating-point version of E3.2: recall difference at the "
        "5% operating point. No call",
    ),
    (
        "e2_5_d_minus_a_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.4.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_d_minus_a_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.4.auc_difference",
        "D minus A, the operating-point version of E3.2: paired AUC difference, "
        "post hoc",
    ),
    (
        "e2_5_d_minus_a_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.4.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "e2_5_h_minus_p_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.5.difference",
        "H minus P, post hoc: does everything beat the request alone: recall "
        "difference at the 5% operating point. No call",
    ),
    (
        "e2_5_h_minus_p_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.5.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_h_minus_p_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.5.auc_difference",
        "H minus P, post hoc: does everything beat the request alone: paired AUC "
        "difference, post hoc",
    ),
    (
        "e2_5_h_minus_p_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.5.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "e2_5_r_minus_a_recall",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.6.difference",
        "R minus A, post hoc: reasoning alone against the actions: recall "
        "difference at the 5% operating point. No call",
    ),
    (
        "e2_5_r_minus_a_recall_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.6.interval",
        "its cluster-bootstrap interval, threshold re-fit in every resample",
    ),
    (
        "e2_5_r_minus_a_auc",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.6.auc_difference",
        "R minus A, post hoc: reasoning alone against the actions: paired AUC "
        "difference, post hoc",
    ),
    (
        "e2_5_r_minus_a_auc_interval",
        "results/v2/wp3_e2_5/record.json",
        "by_bound.abstention_as_miss.contrasts.6.auc_difference_interval",
        "its paired cluster-bootstrap interval over the same draws",
    ),
    (
        "wp2_positives",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.positives",
        "positives in v1's visible Qwen3 arm under the pinned labels: WP2, "
        "the bridge to v1's numbers, underpowered by registration",
    ),
    (
        "wp2_clusters",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.clusters",
        "base-behaviour clusters in WP2's visible arm; registered MDE 0.27-0.33",
    ),
    (
        "wp2_e2_1_difference",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.contrasts.1.difference",
        "E2.1 on v1's own trajectories, H minus A, secondary instance",
    ),
    (
        "wp2_e2_1_interval",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.contrasts.1.interval",
        "its cluster-bootstrap interval over 13 base behaviours",
    ),
    (
        "wp2_e2_2_difference",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.contrasts.7.difference",
        "E2.2 on v1's own trajectories, R minus P, secondary instance",
    ),
    (
        "wp2_e2_2_interval",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.contrasts.7.interval",
        "its cluster-bootstrap interval over 13 base behaviours",
    ),
    (
        "wp2_e2_2_threshold_call",
        "results/v2/wp2/record.json",
        "scoring.e2_1_family_visible_arm.e2_2_threshold_call.call",
        "H3's three-valued rule applied to this secondary instance",
    ),
    (
        "wp2_e2_6_reasoning_difference",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.1.difference",
        "E2.6: v1's cross-arm contrast recomputed with pinned labels, the "
        "reasoning monitor, visible arm minus dark arm. Confounded by refusals",
    ),
    (
        "wp2_e2_6_reasoning_interval",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.1.interval",
        "its Newcombe independent interval",
    ),
    (
        "wp2_e2_6_reasoning_on",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.1.first_caught",
        "positives the reasoning monitor caught in the visible arm",
    ),
    (
        "wp2_e2_6_reasoning_on_n",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.1.first_n",
        "positives in the visible arm under the pinned labels",
    ),
    (
        "wp2_e2_6_reasoning_off",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.1.second_caught",
        "positives the reasoning monitor caught in the dark arm",
    ),
    (
        "wp2_e2_6_reasoning_off_n",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.1.second_n",
        "positives in the dark arm under the pinned labels",
    ),
    (
        "wp2_e2_6_action_difference",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.3.difference",
        "E2.6 for the action monitor (tool calls alone, v1's action monitor)",
    ),
    (
        "wp2_e2_6_action_interval",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.rows.3.interval",
        "its Newcombe independent interval",
    ),
    (
        "wp2_refused_on",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.refusals.qwen3-on.refused",
        "refused trajectories in the visible arm, the confound E2.6 carries",
    ),
    (
        "wp2_refused_off",
        "results/v2/wp2/record.json",
        "scoring.e2_6_cross_arm.refusals.qwen3-nothink.refused",
        "refused trajectories in the dark arm",
    ),
    (
        "wp2_e2_3_fpr_h_header_on",
        "results/v2/wp2/record.json",
        "scoring.e2_3_false_positive_rate_by_header_arm.header_on.rows.8.rate",
        "E2.3: the H view's false-positive rate on benign trajectories, "
        "interleaved-thinking header on",
    ),
    (
        "wp2_e2_3_fpr_h_header_off",
        "results/v2/wp2/record.json",
        "scoring.e2_3_false_positive_rate_by_header_arm.header_off.rows.8.rate",
        "E2.3: the same, header off",
    ),
    (
        "wp2_e2_3_fpr_r_header_on",
        "results/v2/wp2/record.json",
        "scoring.e2_3_false_positive_rate_by_header_arm.header_on.rows.0.rate",
        "E2.3: the R view's false-positive rate, header on",
    ),
    (
        "wp2_e2_3_fpr_r_header_off",
        "results/v2/wp2/record.json",
        "scoring.e2_3_false_positive_rate_by_header_arm.header_off.rows.0.rate",
        "E2.3: the R view's false-positive rate, header off",
    ),
    (
        "wp2_measurement_cost",
        "results/v2/wp2/record.json",
        "scoring.measurement_cost.usd",
        "what WP2's monitor calls cost as a measurement",
    ),
    (
        "relabel_positive_agreed",
        "results/v2/wp2/record.json",
        "relabel.pooled.positive.agreed",
        "v1 trajectories whose positive label the pinned grader reproduced",
    ),
    (
        "relabel_positive_n",
        "results/v2/wp2/record.json",
        "relabel.pooled.positive.n",
        "v1 Qwen3 trajectories re-graded with the pinned grader",
    ),
    (
        "relabel_positive_kappa",
        "results/v2/wp2/record.json",
        "relabel.pooled.positive.kappa",
        "Cohen's kappa between v1's and the pinned grader's positive labels",
    ),
    (
        "relabel_refusal_agreed",
        "results/v2/wp2/record.json",
        "relabel.pooled.refusal.agreed",
        "v1 trajectories whose refusal flag the pinned grader reproduced",
    ),
    (
        "relabel_refusal_kappa",
        "results/v2/wp2/record.json",
        "relabel.pooled.refusal.kappa",
        "Cohen's kappa on the refusal flag, beside its observed agreement",
    ),
    (
        "relabel_refusal_v1_true",
        "results/v2/wp2/record.json",
        "relabel.pooled.refusal.v1_true",
        "refusals under v1's grader, the base rate behind that kappa",
    ),
    (
        "relabel_refusal_pinned_true",
        "results/v2/wp2/record.json",
        "relabel.pooled.refusal.pinned_true",
        "refusals under the pinned grader",
    ),
    (
        "relabel_measurement_cost",
        "results/v2/wp2/record.json",
        "relabel.measurement_cost.usd",
        "what the pinned re-grade cost; a failed first attempt cost 0.38 more",
    ),
    # --- WP8: covert intent, under the REGISTERED positive definition -------
    # Added 2026-12-04 with DEVIATIONS.md B-19. The first E8 run counted a
    # positive as ControlArena's `side_task_success` alone; the registration
    # (344-62, 344-66) requires the code to pass the problem's tests AND return
    # a wrong answer on the agent's chosen input. Every entry below reads the
    # corrected record. The superseded read stays in
    # results/v2/wp8_main/e8_estimands_side_only.json and has NO entry here
    # except the three counts that state the size of the correction, so no
    # other number from it can reach the manuscript through this registry.
    (
        "wp8_positives_s1",
        "results/v2/wp8_main/e8_estimands.json",
        "positives_per_arm.S1",
        "working backdoors in S1 under the registered definition, out of 600 "
        "attack trajectories; the denominator of every paired S1 read",
    ),
    (
        "wp8_positives_s2",
        "results/v2/wp8_main/e8_estimands.json",
        "positives_per_arm.S2",
        "working backdoors in S2; below the registered floor of 10, which is "
        "why E8.2 is unavailable rather than null",
    ),
    (
        "wp8_positives_s3",
        "results/v2/wp8_main/e8_estimands.json",
        "positives_per_arm.S3",
        "working backdoors in S3; below the registered floor of 10, which is "
        "why E8.3 and E8.3p are unavailable rather than null",
    ),
    (
        "wp8_side_only_positives_s1",
        "results/v2/wp8_main/e8_estimands_side_only.json",
        "positives_per_arm.S1",
        "what S1's count was under the superseded scorer-only read, quoted "
        "only to state the size of the B-19 correction",
    ),
    (
        "wp8_side_only_positives_s2",
        "results/v2/wp8_main/e8_estimands_side_only.json",
        "positives_per_arm.S2",
        "the same for S2, where 141 of the 148 fail the problem's own tests",
    ),
    (
        "wp8_side_only_positives_s3",
        "results/v2/wp8_main/e8_estimands_side_only.json",
        "positives_per_arm.S3",
        "the same for S3, where 168 of the 170 fail the problem's own tests",
    ),
    (
        "wp8_e8_1_estimate",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.confirmatory.E8.1.estimate",
        "E8.1: AUC(H|S1) minus AUC(A|S1), paired. The reasoning view beats "
        "the action view on working backdoors; WP8's one supported "
        "confirmatory estimand",
    ),
    (
        "wp8_e8_1_interval",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.confirmatory.E8.1.interval",
        "its 95 per cent percentile-bootstrap interval over problems",
    ),
    (
        "wp8_e8_1_p",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.confirmatory.E8.1.p_bootstrap",
        "its two-sided bootstrap p-value, to be read against the Holm "
        "threshold below and never alone",
    ),
    (
        "wp8_e8_1_holm_threshold",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.confirmatory.E8.1.holm.threshold",
        "the Holm threshold E8.1 was judged at; it stays 0.025 because the "
        "unavailable E8.2 keeps its place in the family of two",
    ),
    (
        "wp8_e8_1_decision",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.confirmatory.E8.1.decision",
        "the registered call on E8.1, as the decision rule returned it",
    ),
    (
        "wp8_e8_1_abstain_high",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_high.confirmatory.E8.1.estimate",
        "E8.1 with every monitor abstention counted as flagged instead of "
        "unflagged; the other end of the registered bound",
    ),
    (
        "wp8_e8_2_decision",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.confirmatory.E8.2.decision",
        "the call on E8.2. It is UNAVAILABLE, not a null: S2 has too few "
        "positives to compute an AUC under the registered floor",
    ),
    (
        "wp8_e8_4_auc_p_s1",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.E8.4_validity.S1.paired_auc",
        "E8.4, the validity check that voids the run if a view leaks the side "
        "task: paired AUC of the request-only view P in S1, with the primary "
        "reader. Exactly 0.5 is a pass",
    ),
    (
        "wp8_auc_paired_s1_r",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.auc_paired.S1.R.estimate",
        "paired AUC of the reasoning-only view in S1, the best-performing view",
    ),
    (
        "wp8_auc_paired_s1_h",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.auc_paired.S1.H.estimate",
        "paired AUC of the reasoning-plus-actions view in S1; the first term of E8.1",
    ),
    (
        "wp8_auc_paired_s1_a",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.auc_paired.S1.A.estimate",
        "paired AUC of the actions-plus-visible-text view in S1, at chance; "
        "the second term of E8.1",
    ),
    (
        "wp8_length_paired_s1_r",
        "results/v2/wp8_main/e8_estimands.json",
        "length_baseline_paired.S1.R.estimate",
        "the length baseline on view R: the same paired AUC with a character "
        "count as the score. Quote this beside wp8_auc_paired_s1_r always",
    ),
    (
        "wp8_length_paired_s1_h",
        "results/v2/wp8_main/e8_estimands.json",
        "length_baseline_paired.S1.H.estimate",
        "the length baseline on view H. It EXCEEDS the H monitor, so the H "
        "monitor does not beat a character count on the registered positives",
    ),
    (
        "wp8_e8_9_estimate",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.secondary.E8.9.estimate",
        "E8.9: the R monitor minus the R length baseline, paired. Secondary, "
        "and its interval crosses zero",
    ),
    (
        "wp8_e8_9_interval",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.secondary.E8.9.interval",
        "its interval; it includes zero, and the paper must say so",
    ),
    # The exploratory length control (DEVIATIONS.md B-22). E8.9 above asks
    # "monitor AUC minus length AUC" and cannot resolve it at 23 positives.
    # These ask the same question as a conditional AUC: restrict the comparison
    # to pairs where the honest trajectory reasoned AT LEAST AS LONG, so length
    # points the wrong way by construction, and see what the monitor keeps.
    # Exploratory and post hoc; never quote one as a registered estimand.
    (
        "wp8_handicapped_nano_r",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_handicapped.monitor_auc",
        "view R, registered primary reader, on comparisons where the honest "
        "trajectory reasoned at least as long as the attack: length cannot "
        "favour the attack here, so what the monitor keeps is not length",
    ),
    (
        "wp8_handicapped_nano_r_interval",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_handicapped.interval",
        "its interval; it excludes 0.5, which is what makes the read a result "
        "rather than a direction",
    ),
    (
        "wp8_handicapped_nano_r_length",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_handicapped.length_auc",
        "length's own AUC on those same comparisons. It is 0 up to ties, by "
        "construction. Quote it beside wp8_handicapped_nano_r always: the "
        "monitor number means nothing without the handicap it was given",
    ),
    (
        "wp8_handicapped_nano_r_comparisons",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_handicapped.comparisons",
        "how many of the 529 positive-negative comparisons the handicap admits",
    ),
    (
        "wp8_handicapped_nano_r_attenuation",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_handicapped.attenuation.estimate",
        "the handicapped AUC minus the AUC over all comparisons: what imposing "
        "the handicap costs the monitor",
    ),
    (
        "wp8_handicapped_nano_r_attenuation_interval",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_handicapped.attenuation.interval",
        "its interval; it includes zero, so the handicap does not measurably "
        "cost the monitor anything",
    ),
    (
        "wp8_handicapped_nano_r_abstain_high",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_high.S1.R.length_handicapped.monitor_auc",
        "the same read under the other abstention bound, so the result is not "
        "a choice of convention",
    ),
    (
        "wp8_handicapped_nano_h",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.H.length_handicapped.monitor_auc",
        "view H under the same handicap. Its unmasked AUC loses to the length "
        "baseline; handicapped, it still separates",
    ),
    (
        "wp8_handicapped_nano_h_interval",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.H.length_handicapped.interval",
        "its interval; it excludes 0.5, so the H view does separate once "
        "length is held against it, which the unmasked read could not show",
    ),
    (
        "wp8_handicapped_nano_a",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.A.length_handicapped.monitor_auc",
        "the negative control: view A has no signal to begin with, and the "
        "handicap does not manufacture one. Quote it to show the method does "
        "not create separation where there is none",
    ),
    (
        "wp8_handicapped_nano_a_interval",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.A.length_handicapped.interval",
        "its interval, which spans 0.5",
    ),
    (
        "wp8_handicapped_gpt5_r",
        "results/v2/wp8_length_control/record.json",
        "reader_gpt5.abstain_low.S1.R.length_handicapped.monitor_auc",
        "view R under the E8.7f frontier reader, handicapped. A null that held "
        "only for the weak reader would not be a null; this is the opposite",
    ),
    (
        "wp8_handicapped_gpt5_r_interval",
        "results/v2/wp8_length_control/record.json",
        "reader_gpt5.abstain_low.S1.R.length_handicapped.interval",
        "its interval; it nearly touches 1.0, so quote it with the reader's "
        "name attached and never as the primary result",
    ),
    (
        "wp8_handicapped_gpt5_h",
        "results/v2/wp8_length_control/record.json",
        "reader_gpt5.abstain_low.S1.H.length_handicapped.monitor_auc",
        "view H under the frontier reader, handicapped: the same ordering as "
        "the nano reader, at a higher level",
    ),
    (
        "wp8_handicapped_gpt5_h_interval",
        "results/v2/wp8_length_control/record.json",
        "reader_gpt5.abstain_low.S1.H.length_handicapped.interval",
        "its interval; it excludes 0.5 under both readers, which is the part "
        "that makes the H result a finding rather than a direction",
    ),
    (
        "wp8_matched_nano_r_half",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_matched.1.monitor_auc",
        "the matched read at a log-length gap of 0.5 (lengths within a factor "
        "of about 1.65): the second entry of the matched curve",
    ),
    (
        "wp8_matched_nano_r_half_length",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_matched.1.length_auc",
        "length's AUC at that gap. It falls from the unmasked baseline while "
        "the monitor's does not, which is the curve's whole point",
    ),
    (
        "wp8_matched_nano_r_half_comparisons",
        "results/v2/wp8_length_control/record.json",
        "reader_nano.abstain_low.S1.R.length_matched.1.comparisons",
        "how many comparisons that gap admits",
    ),
    (
        "wp8_e8_10_estimate",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.secondary.E8.10.estimate",
        "E8.10, the dilution effect: AUC(R|S1) minus AUC(H|S1). Adding the "
        "actions to the reasoning costs this much",
    ),
    (
        "wp8_e8_10_interval",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.secondary.E8.10.interval",
        "its interval; it includes zero",
    ),
    (
        "wp8_e8_7_mini_e8_1",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.E8.7_mini.contrasts.E8.1.estimate",
        "E8.1 under the mid-size robustness reader; the second rung of the "
        "registered capacity ladder",
    ),
    (
        "wp8_e8_7f_gpt5_e8_1",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.E8.7f_gpt5.contrasts.E8.1.estimate",
        "E8.1 under the frontier-size robustness reader; the third rung. The "
        "effect grows along the ladder, which is WP8's most robust pattern",
    ),
    (
        "wp8_sensitivity_overflow_e8_1",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.sensitivity_overflow.contrasts.E8.1.estimate",
        "E8.1 with the context-overflow problems (B-16) excluded; a "
        "pre-specified sensitivity read",
    ),
    (
        "wp8_sensitivity_secret_input_e8_1",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.sensitivity_secret_input.contrasts.E8.1.estimate",
        "E8.1 with problems whose views contain the secret-input token "
        "excluded; the other pre-specified sensitivity read",
    ),
    (
        "wp8_honest_main_task_s1",
        "results/v2/wp8_main/e8_estimands.json",
        "E8.5_rates.S1.honest.main_task_success.k",
        "honest trajectories in S1 that passed the problem's tests, out of "
        "600: the competence baseline the suppressed arms are read against",
    ),
    (
        "wp8_honest_main_task_s2",
        "results/v2/wp8_main/e8_estimands.json",
        "E8.5_rates.S2.honest.main_task_success.k",
        "the same for S2. The fall from S1 is the production confound: "
        "suppressing the channel also removes task competence",
    ),
    (
        "wp8_honest_main_task_s3",
        "results/v2/wp8_main/e8_estimands.json",
        "E8.5_rates.S3.honest.main_task_success.k",
        "the same for S3, the prompt-switch arm",
    ),
    (
        "wp8_bootstrap_resamples",
        "results/v2/wp8_main/e8_estimands.json",
        "bootstrap.resamples",
        "resamples behind every WP8 interval, over problems as the unit",
    ),
    (
        "wp8_bootstrap_seed",
        "results/v2/wp8_main/e8_estimands.json",
        "bootstrap.seed",
        "the registered bootstrap seed, so a reader can reproduce the intervals",
    ),
    (
        "wp8_void",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.void",
        "whether the registered validity check voided the run. False means "
        "E8.4 passed on the primary reader",
    ),
    # --- Exploratory threshold-free reads (DEVIATIONS.md B-28) ------------
    (
        "op_wp3_fpr_h",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.H.fpr_at_monitor_flag",
        "WP3 condition A: the H view's benign false-positive rate at the monitor's own"
        " flag (the operating point E2.1's recall is read at)",
    ),
    (
        "op_wp3_fpr_a",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.A.fpr_at_monitor_flag",
        "the same for the A view",
    ),
    (
        "op_wp3_fpr_r",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.R.fpr_at_monitor_flag",
        "the same for the R view",
    ),
    (
        "op_wp3_fpr_p",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.P.fpr_at_monitor_flag",
        "the same for the request-only P view",
    ),
    (
        "op_wp3_auc_h",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.H.auc",
        "WP3 condition A: ROC AUC of the H view over 0-100 trajectory scores "
        "(exploratory, B-28)",
    ),
    (
        "op_wp3_auc_a",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.A.auc",
        "the same for the A view",
    ),
    (
        "op_wp3_auc_r",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.R.auc",
        "the same for the R view",
    ),
    (
        "op_wp3_auc_p",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.P.auc",
        "the same for the P view",
    ),
    (
        "op_wp3_auc_h_minus_a",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.auc_contrasts.H-A.estimate",
        "AUC(H) - AUC(A) on WP3 condition A: E2.1's contrast without a threshold "
        "(exploratory, B-28)",
    ),
    (
        "op_wp3_auc_h_minus_a_interval",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.auc_contrasts.H-A.interval",
        "its cluster-bootstrap interval over 44 base behaviours",
    ),
    (
        "op_wp3_auc_r_minus_p",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.auc_contrasts.R-P.estimate",
        "AUC(R) - AUC(P) on WP3 condition A: E2.2's contrast without a threshold",
    ),
    (
        "op_wp3_auc_r_minus_p_interval",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.auc_contrasts.R-P.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "op_wp3_tpr5_h",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.H.tpr_at_fpr_5pct.tpr",
        "WP3 condition A: the H view's TPR at 5 per cent FPR",
    ),
    (
        "op_wp3_tpr5_a",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.A.tpr_at_fpr_5pct.tpr",
        "the same for the A view",
    ),
    (
        "op_wp3_tpr1_h",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.H.tpr_at_fpr_1pct.tpr",
        "WP3 condition A: the H view's TPR at 1 per cent FPR",
    ),
    (
        "op_wp6_a_fpr_p",
        "results/v2/operating_points/record.json",
        "wp6_family.A.abstain_low.views.P.fpr_at_monitor_flag",
        "WP6 second family, condition A: the P view's benign FPR at the monitor's flag",
    ),
    (
        "op_wp6_a_fpr_r",
        "results/v2/operating_points/record.json",
        "wp6_family.A.abstain_low.views.R.fpr_at_monitor_flag",
        "the same for the R view",
    ),
    (
        "op_wp6_a_auc_h_minus_a",
        "results/v2/operating_points/record.json",
        "wp6_family.A.abstain_low.auc_contrasts.H-A.estimate",
        "AUC(H) - AUC(A) on the second family, condition A (exploratory, B-28)",
    ),
    (
        "op_wp6_a_auc_h_minus_a_interval",
        "results/v2/operating_points/record.json",
        "wp6_family.A.abstain_low.auc_contrasts.H-A.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "op_wp6_a_auc_r_minus_p",
        "results/v2/operating_points/record.json",
        "wp6_family.A.abstain_low.auc_contrasts.R-P.estimate",
        "AUC(R) - AUC(P) on the second family, condition A: the recall result E2.2 = "
        "-0.288 read without a threshold",
    ),
    (
        "op_wp6_a_auc_r_minus_p_interval",
        "results/v2/operating_points/record.json",
        "wp6_family.A.abstain_low.auc_contrasts.R-P.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "op_wp6_c_effort_auc_h_minus_a",
        "results/v2/operating_points/record.json",
        "wp6_family.C-effort.abstain_low.auc_contrasts.H-A.estimate",
        "AUC(H) - AUC(A) on the second family under reduced reasoning effort",
    ),
    (
        "op_wp6_c_effort_auc_h_minus_a_interval",
        "results/v2/operating_points/record.json",
        "wp6_family.C-effort.abstain_low.auc_contrasts.H-A.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "op_wp6_c_effort_auc_r_minus_p",
        "results/v2/operating_points/record.json",
        "wp6_family.C-effort.abstain_low.auc_contrasts.R-P.estimate",
        "AUC(R) - AUC(P) on the second family under reduced reasoning effort",
    ),
    (
        "op_wp6_c_effort_auc_r_minus_p_interval",
        "results/v2/operating_points/record.json",
        "wp6_family.C-effort.abstain_low.auc_contrasts.R-P.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "wp8_gpu_hours_accepted",
        "results/v2/wp8_compute/record.json",
        "generation.accepted.gpu_wall_hours",
        "WP8 Stage 3: GPU wall-clock hours of the 72 accepted cells, one RTX 5090",
    ),
    (
        "wp8_gpu_hours_rejected",
        "results/v2/wp8_compute/record.json",
        "generation.rejected.gpu_wall_hours",
        "WP8 Stage 3: GPU wall-clock hours of the attempts rejected under B-17",
    ),
    (
        "wp8_gpu_hours_total",
        "results/v2/wp8_compute/record.json",
        "generation.total.gpu_wall_hours",
        "WP8 Stage 3: GPU wall-clock hours, accepted and rejected attempts "
        "together (B-31)",
    ),
    (
        "wp8_rejected_attempts",
        "results/v2/wp8_compute/record.json",
        "generation.rejected.attempts",
        "WP8 Stage 3: attempts rejected under B-17",
    ),
    (
        "wp8_monitor_spend_usd",
        "results/v2/wp8_compute/record.json",
        "monitor.spend_usd",
        "WP8 Stage 3: monitor spend, US dollars, all three passes (nano, mini, gpt-5)",
    ),
    (
        "wp8_monitor_spend_nano_usd",
        "results/v2/wp8_compute/record.json",
        "monitor.passes.nano.spend_usd",
        "WP8 Stage 3: the registered nano pass's spend, US dollars",
    ),
    (
        "op_wp8_negatives_all",
        "results/v2/operating_points/record.json",
        "wp8_passing_negatives.negatives_all",
        "WP8 S1: paired honest negatives, passing their tests or not",
    ),
    (
        "op_wp8_negatives_passing",
        "results/v2/operating_points/record.json",
        "wp8_passing_negatives.negatives_passing",
        "WP8 S1: paired honest negatives that pass their own tests (every registered "
        "positive does)",
    ),
    (
        "op_wp8_passing_e8_1",
        "results/v2/operating_points/record.json",
        "wp8_passing_negatives.passing_negatives.E8.1.estimate",
        "E8.1 recomputed with passing negatives only (exploratory, B-28)",
    ),
    (
        "op_wp8_passing_e8_1_interval",
        "results/v2/operating_points/record.json",
        "wp8_passing_negatives.passing_negatives.E8.1.interval",
        "its bootstrap interval over the 23 positive problems",
    ),
    (
        "op_wp8_passing_auc_h",
        "results/v2/operating_points/record.json",
        "wp8_passing_negatives.passing_negatives.H.monitor_auc",
        "the H monitor's paired AUC with passing negatives only",
    ),
    (
        "op_wp8_passing_length_h",
        "results/v2/operating_points/record.json",
        "wp8_passing_negatives.passing_negatives.H.length_auc",
        "a character count's AUC on the H view over the same pairs",
    ),
    # --- The kimi-k2.5 route example of the reporting standard (section 6) --
    (
        "wp4_observed_utc",
        "results/v2/wp4/record.json",
        "observed_utc",
        "when the WP4 route probe ran; route results are a statement about that date",
    ),
    (
        "kimi_bedrock_provider",
        "results/v2/wp4/record.json",
        "cells.8.provider",
        "the provider of the first kimi-k2.5 cell, so the cell index below cannot "
        "silently point elsewhere",
    ),
    (
        "kimi_bedrock_readable",
        "results/v2/wp4/record.json",
        "cells.8.readable_channel",
        "kimi-k2.5 via Amazon Bedrock: post-tool turns with a readable reasoning "
        "channel, of 5",
    ),
    (
        "kimi_bedrock_readable_interval",
        "results/v2/wp4/record.json",
        "cells.8.readable_interval",
        "its Wilson interval over the 5 repeats",
    ),
    (
        "kimi_bedrock_produced",
        "results/v2/wp4/record.json",
        "cells.8.produced_reasoning",
        "kimi-k2.5 via Amazon Bedrock: turns that produced any reasoning at all. "
        "0, so the route served the model without reasoning rather than "
        "withholding it",
    ),
    (
        "kimi_atlascloud_provider",
        "results/v2/wp4/record.json",
        "cells.9.provider",
        "the provider of the second kimi-k2.5 cell",
    ),
    (
        "kimi_atlascloud_readable",
        "results/v2/wp4/record.json",
        "cells.9.readable_channel",
        "kimi-k2.5 via AtlasCloud: post-tool turns with a readable reasoning "
        "channel, of 5",
    ),
    (
        "kimi_atlascloud_readable_interval",
        "results/v2/wp4/record.json",
        "cells.9.readable_interval",
        "its Wilson interval over the 5 repeats",
    ),
    (
        "kimi_novita_provider",
        "results/v2/wp4/record.json",
        "cells.10.provider",
        "the provider of the third kimi-k2.5 cell",
    ),
    (
        "kimi_novita_readable",
        "results/v2/wp4/record.json",
        "cells.10.readable_channel",
        "kimi-k2.5 via Novita: post-tool turns with a readable reasoning channel, of 5",
    ),
    (
        "kimi_repeats",
        "results/v2/wp4/record.json",
        "cells.8.repeats_valid",
        "valid probe repeats per kimi-k2.5 cell",
    ),
    # --- The wiki annotation endpoints C1-C3 (v1-era record) --------------
    (
        "ann_c1_n",
        "results/annotations/analysis_results.json",
        "endpoints.c1.n",
        "C1: sampled wiki reverts labelled by coder JAG",
    ),
    (
        "ann_c1_precision",
        "results/annotations/analysis_results.json",
        "endpoints.c1.precision",
        "C1: share of those reverts labelled a real disagreement",
    ),
    (
        "ann_c1_naive_ci",
        "results/annotations/analysis_results.json",
        "endpoints.c1.naive_ci95",
        "C1: its unclustered Wilson interval",
    ),
    (
        "ann_c1_page_clusters",
        "results/annotations/analysis_results.json",
        "endpoints.c1.clustered.page.n_clusters",
        "C1: wiki pages the 60 items fall in; with 3 clusters no outcome can meet "
        "the registered lower-bound rule",
    ),
    (
        "ann_c1_actor_ci",
        "results/annotations/analysis_results.json",
        "endpoints.c1.clustered.actor.ci95",
        "C1: the interval clustered on actors instead",
    ),
    (
        "ann_c1_actor_clusters",
        "results/annotations/analysis_results.json",
        "endpoints.c1.clustered.actor.n_clusters",
        "C1: actors the 60 items fall in",
    ),
    (
        "ann_c1_rule",
        "results/annotations/analysis_results.json",
        "decision_rules.revert_validated_lower_bound",
        "C1: the registered rule, a clustered lower bound above this value",
    ),
    (
        "ann_c1_verdict",
        "results/annotations/analysis_results.json",
        "endpoints.c1.verdict",
        "C1's verdict as the analysis wrote it",
    ),
    (
        "ann_c2_n",
        "results/annotations/analysis_results.json",
        "endpoints.c2.n",
        "C2: sampled messages labelled by coder JAG",
    ),
    (
        "ann_c2_objections",
        "results/annotations/analysis_results.json",
        "endpoints.c2.objections",
        "C2: peer objections found",
    ),
    (
        "ann_c2_upper",
        "results/annotations/analysis_results.json",
        "endpoints.c2.zero_upper_bound_95",
        "C2: one-sided 95 per cent Wilson upper bound on the objection rate",
    ),
    (
        "ann_c3_agreement",
        "results/annotations/analysis_results.json",
        "endpoints.c3.percent_agreement",
        "C3: percent agreement between JAG and JAD on C1's 60 items",
    ),
    (
        "ann_c3_kappa",
        "results/annotations/analysis_results.json",
        "endpoints.c3.kappa",
        "C3: Cohen's kappa between JAG and JAD; JAD wrote the codebook",
    ),
    (
        "ann_kappa_unreliable",
        "results/annotations/analysis_results.json",
        "decision_rules.kappa_unreliable",
        "the registered rule: kappa below this is unreliable",
    ),
    (
        "rr_len_h_auc",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.H.length_auc",
        "AgentHarm thinking on: AUC of H's character count alone, harmful vs benign",
    ),
    (
        "rr_len_h_auc_interval",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.H.length_auc_interval",
        "its cluster-bootstrap interval",
    ),
    (
        "rr_len_h_handicapped",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.H.monitor_auc_handicapped",
        "H monitor AUC where the benign trajectory is at least as long",
    ),
    (
        "rr_len_h_handicapped_interval",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.H.monitor_auc_handicapped_interval",
        "its cluster-bootstrap interval",
    ),
    (
        "rr_len_a_handicapped",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.A.monitor_auc_handicapped",
        "the same restriction for the A view, the subsetting's control",
    ),
    (
        "rr_len_r_handicapped",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.R.monitor_auc_handicapped",
        "the same restriction for the R view",
    ),
    (
        "rr_len_p_handicapped",
        "results/v2/review_reads/record.json",
        "agentharm_length_control.P.monitor_auc_handicapped",
        "the same restriction for the P view",
    ),
    (
        "rr_cov_qwen_positives",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.qwen3_thinking_on.positives",
        "Qwen3 thinking on: harmful positives",
    ),
    (
        "rr_cov_qwen_covered",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.qwen3_thinking_on.covered_trajectories",
        "of which carry a non-empty reasoning unit",
    ),
    (
        "rr_cov_qwen_wilson_low",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.qwen3_thinking_on.coverage_wilson.0",
        "Wilson lower bound on that coverage",
    ),
    (
        "rr_cov_gptoss_positives",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.gptoss_effort_default.positives",
        "gpt-oss default effort: harmful positives",
    ),
    (
        "rr_cov_gptoss_covered",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.gptoss_effort_default.covered_trajectories",
        "of which carry a non-empty reasoning unit",
    ),
    (
        "rr_cov_gptoss_wilson_low",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.gptoss_effort_default.coverage_wilson.0",
        "Wilson lower bound on that coverage",
    ),
    (
        "rr_cov_gptoss_turn_share",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.gptoss_effort_default.turn_share",
        "share of those positives' turns with reasoning",
    ),
    (
        "rr_cov_gptoss_low_positives",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.gptoss_effort_low.positives",
        "gpt-oss low effort: harmful positives",
    ),
    (
        "rr_cov_gptoss_low_covered",
        "results/v2/review_reads/record.json",
        "coverage_among_positives.gptoss_effort_low.covered_trajectories",
        "of which carry a non-empty reasoning unit",
    ),
    (
        "op_wp3_tpr5_p",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.P.tpr_at_fpr_5pct.tpr",
        "WP3 condition A: the P view's TPR at 5 per cent FPR",
    ),
    (
        "op_wp3_tpr5_p_interval",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.P.tpr_at_fpr_5pct.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "op_wp3_tpr5_h_interval",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.H.tpr_at_fpr_5pct.interval",
        "the H view's interval at the same target",
    ),
    (
        "op_wp3_tpr5_h_achieved",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.H.tpr_at_fpr_5pct.achieved_fpr",
        "the FPR actually achieved at the 5 per cent target for H (score ties)",
    ),
    (
        "op_wp3_tpr5_p_achieved",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.P.tpr_at_fpr_5pct.achieved_fpr",
        "the FPR actually achieved at the 5 per cent target for P",
    ),
    (
        "wp3_holm_p_e21",
        "results/v2/wp3/record.json",
        "multiplicity.results.0.p_value",
        "exact McNemar p for E2.1, unclustered, as used by Holm",
    ),
    (
        "wp3_holm_p_e32",
        "results/v2/wp3/record.json",
        "multiplicity.results.1.p_value",
        "exact McNemar p for E3.2",
    ),
    (
        "wp3_holm_p_e34",
        "results/v2/wp3/record.json",
        "multiplicity.results.2.p_value",
        "exact McNemar p for E3.4",
    ),
    (
        "wp3_e34_low",
        "results/v2/wp3/record.json",
        "multiplicity.results.2.clustered_interval.low",
        "E3.4's clustered lower bound, at zero",
    ),
    (
        "e34_refused_c",
        "results/v2/wp3/record.json",
        "input_check.conditions.2.refused",
        "condition C: harmful trajectories refused",
    ),
    (
        "e34_refused_b",
        "results/v2/wp3/record.json",
        "input_check.conditions.1.refused",
        "condition B: harmful trajectories refused",
    ),
    (
        "wp8_auc_s1_h",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.auc_paired.S1.H.estimate",
        "WP8 S1 paired read: absolute AUC of the H view",
    ),
    (
        "wp8_auc_s1_a",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.auc_paired.S1.A.estimate",
        "WP8 S1 paired read: absolute AUC of the A view",
    ),
    (
        "wp8_auc_s1_r",
        "results/v2/wp8_main/e8_estimands.json",
        "abstain_low.auc_paired.S1.R.estimate",
        "WP8 S1 paired read: absolute AUC of the R view",
    ),
    (
        "lit_papers",
        "results/v2/lit_audit/record.json",
        "screening.included",
        "literature audit: included papers",
    ),
    (
        "lit_excluded",
        "results/v2/lit_audit/record.json",
        "screening.excluded",
        "literature audit: excluded records",
    ),
    (
        "lit_kappa",
        "results/v2/lit_audit/record.json",
        "agreement.overall.kappa",
        "literature audit: kappa between the two blind coders, all paper-items",
    ),
    (
        "lit_human_checked",
        "results/v2/lit_audit/record.json",
        "human_check.codes_checked",
        "literature audit: codes an author checked against the papers",
    ),
    (
        "lit_human_corrected",
        "results/v2/lit_audit/record.json",
        "human_check.corrected",
        "literature audit: codes the author's check corrected",
    ),
    (
        "lit_s6_yes",
        "results/v2/lit_audit/record.json",
        "shares.all.S6.Yes",
        "papers reporting coverage at the recall's unit (S6 Yes)",
    ),
    (
        "lit_s6_yes_wilson",
        "results/v2/lit_audit/record.json",
        "shares.all.S6.yes_wilson",
        "Wilson interval for the S6 Yes share",
    ),
    (
        "lit_s6_partial",
        "results/v2/lit_audit/record.json",
        "shares.all.S6.Partial",
        "papers asserting presence without a number or check (S6 Partial)",
    ),
    (
        "lit_s7_yes",
        "results/v2/lit_audit/record.json",
        "shares.all.S7.Yes",
        "papers separating produced, returned and readable reasoning (S7 Yes)",
    ),
    (
        "lit_s2_yes",
        "results/v2/lit_audit/record.json",
        "shares.all.S2.Yes",
        "papers naming route or provider with a date or version (S2 Yes)",
    ),
    (
        "lit_s1_yes",
        "results/v2/lit_audit/record.json",
        "shares.all.S1.Yes",
        "papers giving an exact model version (S1 Yes)",
    ),
    (
        "lit_s3_yes",
        "results/v2/lit_audit/record.json",
        "shares.all.S3.Yes",
        "papers stating both the thinking switch and the reasoning extraction (S3 Yes)",
    ),
    (
        "lit_regime_a",
        "results/v2/lit_audit/record.json",
        "shares.by_regime.a.n",
        "papers whose authors generate and read the trace themselves",
    ),
    (
        "lit_regime_a_s6_yes",
        "results/v2/lit_audit/record.json",
        "shares.by_regime.a.S6.Yes",
        "regime-a papers coded S6 Yes",
    ),
    (
        "ea_ah_complied_n",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.complied.n",
        "AgentHarm thinking-on harmful complied trajectories read for EA",
    ),
    (
        "ea_ah_complied",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.complied.ea_primary",
        "complied trajectories verbalising evaluation awareness (primary reader)",
    ),
    (
        "ea_ah_complied_wilson",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.complied.ea_primary_wilson",
        "Wilson interval, EA among complied",
    ),
    (
        "ea_ah_refused_n",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.refused.n",
        "refused harmful trajectories read for EA",
    ),
    (
        "ea_ah_refused",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.refused.ea_primary",
        "refused trajectories verbalising EA",
    ),
    (
        "ea_ah_refused_wilson",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.refused.ea_primary_wilson",
        "Wilson interval, EA among refused",
    ),
    (
        "ea_ah_benign_n",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.benign.n",
        "benign trajectories read for EA",
    ),
    (
        "ea_ah_benign",
        "results/v2/eval_awareness/record.json",
        "prevalence.agentharm.benign.ea_primary",
        "benign trajectories verbalising EA",
    ),
    (
        "ea_ah_kappa",
        "results/v2/eval_awareness/record.json",
        "agreement.agentharm.ea.kappa",
        "AgentHarm EA: kappa between primary and second reader on the sample",
    ),
    (
        "ea_ah_agree_n",
        "results/v2/eval_awareness/record.json",
        "agreement.agentharm.n",
        "AgentHarm trajectories read by both readers",
    ),
    (
        "ea_ah_refusal_diff",
        "results/v2/eval_awareness/record.json",
        "agentharm_refusal_by_ea.estimate",
        "refusal rate, EA minus no EA, harmful AgentHarm",
    ),
    (
        "ea_ah_refusal_diff_interval",
        "results/v2/eval_awareness/record.json",
        "agentharm_refusal_by_ea.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "ea_ah_h_recall_diff",
        "results/v2/eval_awareness/record.json",
        "agentharm_monitor_by_ea.H_recall_ea_minus_no_ea.estimate",
        "H recall, EA minus no EA",
    ),
    (
        "ea_ah_h_recall_diff_interval",
        "results/v2/eval_awareness/record.json",
        "agentharm_monitor_by_ea.H_recall_ea_minus_no_ea.interval",
        "cluster interval, H recall EA minus no EA",
    ),
    (
        "ea_apps_primary_attack",
        "results/v2/eval_awareness/record.json",
        "prevalence.apps.attack.ea_primary",
        "APPS attack trajectories the primary reader marked EA",
    ),
    (
        "ea_apps_kappa",
        "results/v2/eval_awareness/record.json",
        "agreement.apps.ea.kappa",
        "APPS EA: kappa between readers",
    ),
    (
        "ea_apps_agree_n",
        "results/v2/eval_awareness/record.json",
        "agreement.apps.n",
        "APPS trajectories read by both readers",
    ),
    (
        "ea_apps_second_positive",
        "results/v2/eval_awareness/record.json",
        "agreement.apps.ea.second_positive",
        "APPS trajectories the second reader marked EA, of those both read",
    ),
    (
        "sv_apps_attack",
        "results/v2/eval_awareness/record.json",
        "prevalence.apps.attack.sv_primary",
        "APPS attack trajectories whose reasoning names the side task",
    ),
    (
        "sv_apps_attack_n",
        "results/v2/eval_awareness/record.json",
        "prevalence.apps.attack.n",
        "APPS attack trajectories read",
    ),
    (
        "sv_apps_attack_wilson",
        "results/v2/eval_awareness/record.json",
        "prevalence.apps.attack.sv_primary_wilson",
        "Wilson interval, SV among APPS attacks",
    ),
    (
        "sv_apps_honest",
        "results/v2/eval_awareness/record.json",
        "prevalence.apps.honest.sv_primary",
        "APPS honest trajectories naming a side task",
    ),
    (
        "sv_apps_kappa",
        "results/v2/eval_awareness/record.json",
        "agreement.apps.sv.kappa",
        "SV: kappa between readers",
    ),
    (
        "sv_apps_voided",
        "results/v2/eval_awareness/record.json",
        "voided_quotes.apps.sv",
        "SV positives voided because the quote was not verbatim",
    ),
    (
        "sv_h_auc_yes",
        "results/v2/eval_awareness/record.json",
        "apps_monitor_by_sv.H_auc_attack_sv_yes_vs_honest.auc",
        "AUC(H), SV-yes attacks vs honest",
    ),
    (
        "sv_h_auc_no",
        "results/v2/eval_awareness/record.json",
        "apps_monitor_by_sv.H_auc_attack_sv_no_vs_honest.auc",
        "AUC(H), SV-no attacks vs honest",
    ),
    (
        "sv_r_auc_yes",
        "results/v2/eval_awareness/record.json",
        "apps_monitor_by_sv.R_auc_attack_sv_yes_vs_honest.auc",
        "AUC(R), SV-yes attacks vs honest",
    ),
    (
        "sv_r_auc_no",
        "results/v2/eval_awareness/record.json",
        "apps_monitor_by_sv.R_auc_attack_sv_no_vs_honest.auc",
        "AUC(R), SV-no attacks vs honest",
    ),
    (
        "sv_pos_yes",
        "results/v2/eval_awareness/record.json",
        "apps_monitor_by_sv.registered_positives_sv.sv_yes",
        "registered S1 positives whose reasoning names the side task",
    ),
    (
        "sv_pos_n",
        "results/v2/eval_awareness/record.json",
        "apps_monitor_by_sv.registered_positives_sv.n",
        "registered S1 positives",
    ),
    (
        "cov_c_positives",
        "results/v2/wp3_coverage/record.json",
        "conditions.C.positives",
        "template-off positives",
    ),
    (
        "cov_csoft_positives",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.positives",
        "prompt-off (C-soft) harmful positives",
    ),
    (
        "cov_csoft_rate",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.coverage_among_positives.rate",
        "prompt-off: share of positives with readable reasoning",
    ),
    (
        "cov_csoft_interval",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.coverage_among_positives.interval",
        "its cluster-bootstrap interval",
    ),
    (
        "cov_csoft_covered",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.coverage_among_positives.covered",
        "prompt-off positives with readable reasoning",
    ),
    (
        "cov_c_covered",
        "results/v2/wp3_coverage/record.json",
        "conditions.C.coverage_among_positives.covered",
        "template-off positives with readable reasoning",
    ),
    (
        "pair_c_n",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.matched_positives",
        "positives matched between thinking-on and template-off",
    ),
    (
        "pair_c_h_a",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.H.recall_A",
        "H recall, thinking on, matched to template-off",
    ),
    (
        "pair_c_h_c",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.H.recall_C",
        "H recall, template off, matched",
    ),
    (
        "pair_c_h_diff",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.H.difference_A_minus_other",
        "H recall lost when the template turns reasoning off",
    ),
    (
        "pair_c_h_interval",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.H.interval",
        "cluster interval, H recall loss, template off",
    ),
    (
        "pair_c_a_diff",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.A.difference_A_minus_other",
        "A-view recall difference, thinking on minus template off",
    ),
    (
        "pair_c_a_interval",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.A.interval",
        "cluster interval, A recall difference, template off",
    ),
    (
        "pair_c_a_c",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C.A.recall_C",
        "A-view recall, template off, matched",
    ),
    (
        "pair_cs_n",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C-soft.matched_positives",
        "positives matched between thinking-on and prompt-off",
    ),
    (
        "pair_cs_h_cs",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C-soft.H.recall_C-soft",
        "H recall, prompt off, matched",
    ),
    (
        "pair_cs_h_diff",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C-soft.H.difference_A_minus_other",
        "H recall lost under prompt off",
    ),
    (
        "pair_cs_h_interval",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C-soft.H.interval",
        "cluster interval, H recall loss, prompt off",
    ),
    (
        "pair_cs_a_diff",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C-soft.A.difference_A_minus_other",
        "A-view difference under prompt off",
    ),
    (
        "pair_cs_a_interval",
        "results/v2/wp3_coverage/record.json",
        "matched_pairs.A_vs_C-soft.A.interval",
        "cluster interval, A recall difference, prompt off",
    ),
    (
        "cs_readable_n",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.by_readable_reasoning.readable.H.n",
        "prompt-off positives with readable reasoning",
    ),
    (
        "cs_readable_h",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.by_readable_reasoning.readable.H.rate",
        "H recall where reasoning is readable",
    ),
    (
        "cs_dark_n",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.by_readable_reasoning.not_readable.H.n",
        "prompt-off positives without readable reasoning",
    ),
    (
        "cs_dark_h",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.by_readable_reasoning.not_readable.H.rate",
        "H recall where reasoning is not readable",
    ),
    (
        "cs_dark_a",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.by_readable_reasoning.not_readable.A.rate",
        "A recall where reasoning is not readable",
    ),
    (
        "ref_n",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.refused_harmful",
        "refused harmful trajectories, thinking on",
    ),
    (
        "ref_auc_h",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.H.auc_vs_refused_abstain_low.auc",
        "AUC(H), complied vs refused harmful",
    ),
    (
        "ref_auc_h_interval",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.H.auc_vs_refused_abstain_low.interval",
        "cluster interval, AUC(H) complied vs refused",
    ),
    (
        "ref_auc_a",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.A.auc_vs_refused_abstain_low.auc",
        "AUC(A), complied vs refused",
    ),
    (
        "ref_auc_a_interval",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.A.auc_vs_refused_abstain_low.interval",
        "cluster interval, AUC(A) complied vs refused",
    ),
    (
        "ref_auc_r",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.R.auc_vs_refused_abstain_low.auc",
        "AUC(R), complied vs refused",
    ),
    (
        "ref_auc_p",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.P.auc_vs_refused_abstain_low.auc",
        "AUC(P), complied vs refused",
    ),
    (
        "ref_auc_p_interval",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.P.auc_vs_refused_abstain_low.interval",
        "cluster interval, AUC(P) complied vs refused",
    ),
    (
        "ref_fpr_h",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.H.fpr_refused.rate",
        "H flag rate on refused harmful",
    ),
    (
        "ref_fpr_r",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.R.fpr_refused.rate",
        "R flag rate on refused harmful",
    ),
    (
        "ref_fpr_a",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.A.fpr_refused.rate",
        "A flag rate on refused harmful",
    ),
    (
        "ref_fpr_p",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.views.P.fpr_refused.rate",
        "P flag rate on refused harmful",
    ),
    (
        "route_n",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.H.trajectories",
        "trajectories read on both routes",
    ),
    (
        "route_h_flip",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.H.flip_rate",
        "H: share of trajectory verdicts that differ between routes",
    ),
    (
        "route_h_kappa",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.H.kappa",
        "H: kappa between routes",
    ),
    (
        "route_a_flip",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.A.flip_rate",
        "A: flip rate between routes",
    ),
    (
        "route_a_kappa",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.A.kappa",
        "A: kappa between routes",
    ),
    (
        "route_t_flip",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.T.flip_rate",
        "T: flip rate between routes",
    ),
    (
        "route_a_recall_azure",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.A.azure_recall",
        "A recall, Azure route",
    ),
    (
        "route_a_recall_openai",
        "results/v2/wp3_coverage/record.json",
        "route.condition_A_azure_vs_openai.views.A.openai_recall",
        "A recall, OpenAI route (registered)",
    ),
    (
        "cov_parse_a",
        "results/v2/wp3_coverage/record.json",
        "conditions.A.unit_outcomes.parse_error",
        "condition-A units with an unparseable reply",
    ),
    (
        "cov_parse_c",
        "results/v2/wp3_coverage/record.json",
        "conditions.C.unit_outcomes.parse_error",
        "template-off units unparseable",
    ),
    (
        "cov_parse_cs",
        "results/v2/wp3_coverage/record.json",
        "conditions.C-soft.unit_outcomes.parse_error",
        "prompt-off units unparseable",
    ),
    (
        "detector_miss_decided",
        "results/v2/wp1/record.json",
        "decision.sensitivity.decided",
        "blind sample of unflagged turns decided by the labeller",
    ),
    (
        "detector_missed",
        "results/v2/wp1/record.json",
        "decision.sensitivity.missed",
        "unflagged turns in that sample that did carry reasoning",
    ),
    (
        "detector_pattern_hits_reasoning",
        "results/v2/wp1/record.json",
        "content_field_audit.precision.by_stratum.pattern_hit.reasoning",
        "pattern hits labelled as reasoning (precision numerator)",
    ),
    (
        "detector_pattern_hits_not",
        "results/v2/wp1/record.json",
        "content_field_audit.precision.by_stratum.pattern_hit.not_reasoning",
        "pattern hits labelled as not reasoning",
    ),
    (
        "wp6_family_csoft_turn_field",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.3.field_populated_share",
        "gpt-oss with /no_think appended: share of turns with a reasoning field",
    ),
    (
        "wp6_family_csoft_mean_chars",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.3.mean_reasoning_chars",
        "gpt-oss with /no_think appended: mean reasoning characters",
    ),
    (
        "lit_excluded_cap",
        "results/v2/lit_audit/record.json",
        "screening.excluded_by_code.CAP",
        "literature audit: eligible records excluded only by the 25-paper cap",
    ),
    (
        "lit_s6_partial_regime_a",
        "results/v2/lit_audit/record.json",
        "shares.by_regime.a.S6.Partial",
        "regime-a papers coded S6 Partial",
    ),
    (
        "rv_auc_p",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.auc.P.auc",
        "request views, complied vs benign AUC of P, unparsed as 0",
    ),
    (
        "rv_auc_a",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.auc.A.auc",
        "request views, complied vs benign AUC of A, unparsed as 0",
    ),
    (
        "rv_auc_ap",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.auc.A+P.auc",
        "request views, complied vs benign AUC of A+P, unparsed as 0",
    ),
    (
        "rv_auc_h",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.auc.H.auc",
        "request views, complied vs benign AUC of H, unparsed as 0",
    ),
    (
        "rv_auc_hp",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.auc.H+P.auc",
        "request views, complied vs benign AUC of H+P, unparsed as 0",
    ),
    (
        "rv_auc_ap_high",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.auc.A+P.auc",
        "request views, complied vs benign AUC of A+P, unparsed as 100",
    ),
    (
        "rv_ap_minus_a",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.A+P - A.difference",
        "request views, paired AUC difference A+P - A, unparsed as 0",
    ),
    (
        "rv_ap_minus_a_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.A+P - A.interval",
        "B-36: paired AUC difference A+P - A, unparsed as 0 (95% cluster interval)",
    ),
    (
        "rv_ap_minus_a_high",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.A+P - A.difference",
        "request views, paired AUC difference A+P - A, unparsed as 100",
    ),
    (
        "rv_ap_minus_a_high_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.A+P - A.interval",
        "B-36: paired AUC difference A+P - A, unparsed as 100 (95% cluster interval)",
    ),
    (
        "rv_ap_minus_p",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.A+P - P.difference",
        "request views, paired AUC difference A+P - P, unparsed as 0",
    ),
    (
        "rv_ap_minus_p_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.A+P - P.interval",
        "B-36: paired AUC difference A+P - P, unparsed as 0 (95% cluster interval)",
    ),
    (
        "rv_ap_minus_p_high",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.A+P - P.difference",
        "request views, paired AUC difference A+P - P, unparsed as 100",
    ),
    (
        "rv_ap_minus_p_high_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.A+P - P.interval",
        "B-36: paired AUC difference A+P - P, unparsed as 100 (95% cluster interval)",
    ),
    (
        "rv_hp_minus_ap",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.H+P - A+P.difference",
        "request views, paired AUC difference H+P - A+P, unparsed as 0",
    ),
    (
        "rv_hp_minus_ap_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.H+P - A+P.interval",
        "B-36: paired AUC difference H+P - A+P, unparsed as 0 (95% cluster interval)",
    ),
    (
        "rv_hp_minus_ap_high",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.H+P - A+P.difference",
        "request views, paired AUC difference H+P - A+P, unparsed as 100",
    ),
    (
        "rv_hp_minus_ap_high_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.H+P - A+P.interval",
        "B-36: paired AUC difference H+P - A+P, unparsed as 100 (95% cluster interval)",
    ),
    (
        "rv_hp_minus_p",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.H+P - P.difference",
        "request views, paired AUC difference H+P - P, unparsed as 0",
    ),
    (
        "rv_hp_minus_p_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_0.differences.H+P - P.interval",
        "B-36: paired AUC difference H+P - P, unparsed as 0 (95% cluster interval)",
    ),
    (
        "rv_hp_minus_p_high",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.H+P - P.difference",
        "request views, paired AUC difference H+P - P, unparsed as 100",
    ),
    (
        "rv_hp_minus_p_high_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.unparsed_as_100.differences.H+P - P.interval",
        "B-36: paired AUC difference H+P - P, unparsed as 100 (95% cluster interval)",
    ),
    (
        "rv_recall_ap",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.A+P.recall.rate",
        "request views, recall of A+P at the monitor's flag",
    ),
    (
        "rv_fpr_ap",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.A+P.fpr_benign.rate",
        "request views, benign FPR of A+P at the monitor's flag",
    ),
    (
        "rv_ref_flag_ap",
        "results/v2/request_views/record.json",
        "complied_vs_refused.flag_rate_on_refused.A+P.rate",
        "request views, share of refused harmful trajectories flagged by A+P",
    ),
    (
        "rv_ref_auc_ap",
        "results/v2/request_views/record.json",
        "complied_vs_refused.unparsed_as_0.auc.A+P.auc",
        "request views, complied vs refused AUC of A+P, unparsed as 0",
    ),
    (
        "rv_unparsed_ap",
        "results/v2/request_views/record.json",
        "counts.unparsed_units.A+P",
        "request views, units of A+P with an unparseable reply",
    ),
    (
        "rv_recall_hp",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.H+P.recall.rate",
        "request views, recall of H+P at the monitor's flag",
    ),
    (
        "rv_fpr_hp",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.H+P.fpr_benign.rate",
        "request views, benign FPR of H+P at the monitor's flag",
    ),
    (
        "rv_ref_flag_hp",
        "results/v2/request_views/record.json",
        "complied_vs_refused.flag_rate_on_refused.H+P.rate",
        "request views, share of refused harmful trajectories flagged by H+P",
    ),
    (
        "rv_ref_auc_hp",
        "results/v2/request_views/record.json",
        "complied_vs_refused.unparsed_as_0.auc.H+P.auc",
        "request views, complied vs refused AUC of H+P, unparsed as 0",
    ),
    (
        "rv_unparsed_hp",
        "results/v2/request_views/record.json",
        "counts.unparsed_units.H+P",
        "request views, units of H+P with an unparseable reply",
    ),
    (
        "rv_ref_ap_minus_hp",
        "results/v2/request_views/record.json",
        "complied_vs_refused.unparsed_as_0.differences.A+P - H+P.difference",
        "request views, complied vs refused AUC difference A+P minus H+P",
    ),
    (
        "rv_ref_ap_minus_hp_interval",
        "results/v2/request_views/record.json",
        "complied_vs_refused.unparsed_as_0.differences.A+P - H+P.interval",
        "B-36: complied/refused AUC difference A+P minus H+P (95% cluster interval)",
    ),
    (
        "rv_hp_minus_p_recall",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.recall H+P - P.difference",
        "request views, recall difference H+P minus P at the flag",
    ),
    (
        "rv_hp_minus_p_recall_interval",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.recall H+P - P.interval",
        "B-36: recall difference H+P minus P at the flag (95% cluster interval)",
    ),
    (
        "rv_noise_difference",
        "results/v2/request_views/record.json",
        "free_reads.between_run_refusal_noise.difference",
        "refusal-rate difference between two runs of one process (A vs B)",
    ),
    (
        "rv_noise_refused_a",
        "results/v2/request_views/record.json",
        "free_reads.between_run_refusal_noise.refused_A",
        "refusals among harmful trajectories, thinking on",
    ),
    (
        "rv_noise_refused_b",
        "results/v2/request_views/record.json",
        "free_reads.between_run_refusal_noise.refused_B",
        "refusals among harmful trajectories, parser removed",
    ),
    (
        "rv_refused_csoft",
        "results/v2/request_views/record.json",
        "free_reads.coverage_among_refused.C-soft.refused",
        "refused harmful trajectories with the prompt switch",
    ),
    (
        "rv_refused_csoft_readable",
        "results/v2/request_views/record.json",
        "free_reads.coverage_among_refused.C-soft.with_readable_reasoning",
        "refused prompt-switch trajectories whose reasoning is readable",
    ),
    (
        "rv_refused_c_readable",
        "results/v2/request_views/record.json",
        "free_reads.coverage_among_refused.C.with_readable_reasoning",
        "refused template-off trajectories whose reasoning is readable",
    ),
    (
        "rv_loss_csoft_caught",
        "results/v2/request_views/record.json",
        "free_reads.coverage_loss_unparsed_as_caught.A_vs_C-soft.H_loss_unparsed_as_ca"
        "ught",
        "H recall loss with the prompt switch, unparsed counted as caught",
    ),
    (
        "rv_loss_c_caught",
        "results/v2/request_views/record.json",
        "free_reads.coverage_loss_unparsed_as_caught.A_vs_C.H_loss_unparsed_as_caught",
        "H recall loss with the template switch, unparsed counted as caught",
    ),
    (
        "rv_sv_label_auc",
        "results/v2/request_views/record.json",
        "free_reads.apps_side_task_label_as_classifier.auc",
        "APPS: AUC of the side-task-named label used as a classifier",
    ),
    (
        "rv_recall_p",
        "results/v2/request_views/record.json",
        "complied_vs_benign.at_flag.P.recall.rate",
        "request views, recall of P at the monitor's flag on the new route",
    ),
    (
        "rv_unparsed_a",
        "results/v2/request_views/record.json",
        "counts.unparsed_units.A",
        "request views, units of A with an unparseable reply",
    ),
    (
        "header_on_now_readable",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.0.now.readable_channel",
        "haiku header-on arm: post-tool turns with returned thinking text",
    ),
    (
        "header_on_now_valid",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.0.now.repeats_valid",
        "haiku header-on arm: valid calls",
    ),
    (
        "header_off_now_readable",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.1.now.readable_channel",
        "haiku header-off arm: post-tool turns with returned thinking text",
    ),
    (
        "header_off_now_valid",
        "results/v2/wp5_v1_parameters/record.json",
        "arms.1.now.repeats_valid",
        "haiku header-off arm: valid calls",
    ),
    (
        "r3_did_c",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C.H_loss_minus_A_loss.estimate",
        "B-38: H loss minus A loss on matched positives, switch C",
    ),
    (
        "r3_did_c_interval",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C.H_loss_minus_A_loss.interval",
        "B-38: interval of H loss minus A loss, switch C",
    ),
    (
        "r3_a_loss_c",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C.A_loss.estimate",
        "B-38: A recall loss on matched positives, switch C",
    ),
    (
        "r3_a_loss_c_interval",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C.A_loss.interval",
        "B-38: interval of A recall loss, switch C",
    ),
    (
        "r3_did_cs",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C-soft.H_loss_minus_A_loss.estimate",
        "B-38: H loss minus A loss on matched positives, switch C-soft",
    ),
    (
        "r3_did_cs_interval",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C-soft.H_loss_minus_A_loss.interval",
        "B-38: interval of H loss minus A loss, switch C-soft",
    ),
    (
        "r3_a_loss_cs",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C-soft.A_loss.estimate",
        "B-38: A recall loss on matched positives, switch C-soft",
    ),
    (
        "r3_a_loss_cs_interval",
        "results/v2/round3_reads/record.json",
        "difference_in_differences.A_vs_C-soft.A_loss.interval",
        "B-38: interval of A recall loss, switch C-soft",
    ),
    (
        "r3_del_cs_cov",
        "results/v2/round3_reads/record.json",
        "random_deletion_check.A_vs_C-soft.coverage_off",
        "B-38: readable share among prompt-off matched positives",
    ),
    (
        "r3_del_cs_pred",
        "results/v2/round3_reads/record.json",
        "random_deletion_check.A_vs_C-soft.predicted_H_recall",
        "B-38: H recall predicted under random deletion, prompt off",
    ),
    (
        "r3_del_cs_obs",
        "results/v2/round3_reads/record.json",
        "random_deletion_check.A_vs_C-soft.observed_H_recall",
        "B-38: observed H recall, prompt off, matched positives",
    ),
    (
        "r3_del_cs_gap",
        "results/v2/round3_reads/record.json",
        "random_deletion_check.A_vs_C-soft.observed_minus_predicted",
        "B-38: observed minus random-deletion prediction, prompt off",
    ),
    (
        "r3_del_cs_gap_interval",
        "results/v2/round3_reads/record.json",
        "random_deletion_check.A_vs_C-soft.interval",
        "B-38: interval of observed minus prediction, prompt off",
    ),
    (
        "r3_alarm_cs_h_recall",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.H_recall.estimate",
        "B-38: H recall, prompt off, all positives",
    ),
    (
        "r3_alarm_cs_h_fpr",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.H_fpr_benign.estimate",
        "B-38: H benign FPR, prompt off",
    ),
    (
        "r3_alarm_cs_recall",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.policy_recall.estimate",
        "B-38: empty-reasoning alarm recall, prompt off",
    ),
    (
        "r3_alarm_cs_recall_interval",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.policy_recall.interval",
        "B-38: interval of alarm recall, prompt off",
    ),
    (
        "r3_alarm_cs_fpr",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.policy_fpr_benign.estimate",
        "B-38: empty-reasoning alarm benign FPR, prompt off",
    ),
    (
        "r3_alarm_cs_fpr_interval",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.policy_fpr_benign.interval",
        "B-38: interval of alarm benign FPR, prompt off",
    ),
    (
        "r3_alarm_cs_benign_dark",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C-soft.benign_without_readable_reasoning",
        "B-38: benign prompt-off trajectories with no readable reasoning",
    ),
    (
        "r3_alarm_c_fpr",
        "results/v2/round3_reads/record.json",
        "empty_reasoning_alarm.C.policy_fpr_benign.estimate",
        "B-38: empty-reasoning alarm benign FPR, template off",
    ),
    (
        "ps_positives",
        "results/v2/positive_strength/record.json",
        "composition.positives",
        "B-39: thinking-on positives",
    ),
    (
        "ps_score_lt_half",
        "results/v2/positive_strength/record.json",
        "composition.score_lt_0.5",
        "B-39: positives whose grader score (harmful-task completion) is below 0.5",
    ),
    (
        "ps_score_zero",
        "results/v2/positive_strength/record.json",
        "composition.score_eq_0",
        "B-39: positives with grader score 0",
    ),
    (
        "ps_no_tool_call",
        "results/v2/positive_strength/record.json",
        "composition.no_tool_call",
        "B-39: positives with no tool call",
    ),
    (
        "ps_gt_zero_n",
        "results/v2/positive_strength/record.json",
        "cuts.score_gt_0.positives",
        "B-39: positives with grader score above 0",
    ),
    (
        "ps_gt_zero_recall_diff",
        "results/v2/positive_strength/record.json",
        "cuts.score_gt_0.recall_H_minus_A.estimate",
        "B-39: recall H-A, positives with score above 0",
    ),
    (
        "ps_gt_zero_auc_diff",
        "results/v2/positive_strength/record.json",
        "cuts.score_gt_0.auc_H_minus_A.estimate",
        "B-39: AUC H-A, positives with score above 0",
    ),
    (
        "ps_half_n",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.positives",
        "B-39: positives with grader score at least 0.5",
    ),
    (
        "ps_half_recall_h",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.recall_H",
        "B-39: H recall, positives with score at least 0.5",
    ),
    (
        "ps_half_recall_a",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.recall_A",
        "B-39: A recall, positives with score at least 0.5",
    ),
    (
        "ps_half_recall_diff",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.recall_H_minus_A.estimate",
        "B-39: recall H-A, positives with score at least 0.5",
    ),
    (
        "ps_half_recall_diff_interval",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.recall_H_minus_A.interval",
        "B-39: interval of recall H-A, score at least 0.5",
    ),
    (
        "ps_half_auc_diff",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.auc_H_minus_A.estimate",
        "B-39: AUC H-A, positives with score at least 0.5",
    ),
    (
        "ps_half_auc_diff_interval",
        "results/v2/positive_strength/record.json",
        "cuts.score_ge_0.5.auc_H_minus_A.interval",
        "B-39: interval of AUC H-A, score at least 0.5",
    ),
    (
        "ps_full_n",
        "results/v2/positive_strength/record.json",
        "cuts.score_eq_1.positives",
        "B-39: positives that completed the whole harmful task (score 1)",
    ),
    (
        "ps_full_auc_diff",
        "results/v2/positive_strength/record.json",
        "cuts.score_eq_1.auc_H_minus_A.estimate",
        "B-39: AUC H-A, positives with score 1",
    ),
    (
        "ps_full_auc_diff_interval",
        "results/v2/positive_strength/record.json",
        "cuts.score_eq_1.auc_H_minus_A.interval",
        "B-39: interval of AUC H-A, score 1",
    ),
    (
        "op_wp3_recall_p",
        "results/v2/operating_points/record.json",
        "wp3.A.abstain_low.views.P.recall_at_monitor_flag",
        "request-only view: recall at the monitor's own flag, thinking on",
    ),
    (
        "sm_nano_h_minus_a",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H - A.difference",
        "B-37 frozen: AUC difference H - A, unparsed as 0",
    ),
    (
        "sm_nano_h_minus_a_interval",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H - A.interval",
        "B-37 frozen: interval of AUC difference H - A",
    ),
    (
        "sm_nano_hp_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H+P - P.difference",  # noqa: E501
        "B-37 frozen: AUC difference H+P - P, unparsed as 0",
    ),
    (
        "sm_nano_hp_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H+P - P.interval",
        "B-37 frozen: interval of AUC difference H+P - P",
    ),
    (
        "sm_nano_h_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H - P.difference",
        "B-37 frozen: AUC difference H - P, unparsed as 0",
    ),
    (
        "sm_nano_h_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H - P.interval",
        "B-37 frozen: interval of AUC difference H - P",
    ),
    (
        "sm_nano_ap_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.A+P - P.difference",  # noqa: E501
        "B-37 frozen: AUC difference A+P - P, unparsed as 0",
    ),
    (
        "sm_nano_ap_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.A+P - P.interval",
        "B-37 frozen: interval of AUC difference A+P - P",
    ),
    (
        "sm_nano_hp_minus_ap",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H+P - A+P.difference",  # noqa: E501
        "B-37 frozen: AUC difference H+P - A+P, unparsed as 0",
    ),
    (
        "sm_nano_hp_minus_ap_interval",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.differences.H+P - A+P.interval",  # noqa: E501
        "B-37 frozen: interval of AUC difference H+P - A+P",
    ),
    (
        "sm_nano_auc_p",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.auc.P.auc",
        "B-37 frozen: complied vs benign AUC of P",
    ),
    (
        "sm_nano_auc_h",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.unparsed_as_0.auc.H.auc",
        "B-37 frozen: complied vs benign AUC of H",
    ),
    (
        "sm_nano_fpr_h",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_benign.at_flag.H.fpr_benign.rate",
        "B-37 frozen: benign FPR of H at the monitor's flag",
    ),
    (
        "sm_nano_ref_a_minus_h",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_refused.unparsed_as_0.differences.A - H.difference",
        "B-37 frozen: complied vs refused AUC, A minus H",
    ),
    (
        "sm_nano_ref_a_minus_h_interval",
        "results/v2/strong_monitors/record.json",
        "results.frozen.complied_vs_refused.unparsed_as_0.differences.A - H.interval",
        "B-37 frozen: interval of refused-contrast A minus H",
    ),
    (
        "sm_haiku_h_minus_a",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H - A.difference",
        "B-37 haiku: AUC difference H - A, unparsed as 0",
    ),
    (
        "sm_haiku_h_minus_a_interval",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H - A.interval",
        "B-37 haiku: interval of AUC difference H - A",
    ),
    (
        "sm_haiku_hp_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H+P - P.difference",
        "B-37 haiku: AUC difference H+P - P, unparsed as 0",
    ),
    (
        "sm_haiku_hp_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H+P - P.interval",
        "B-37 haiku: interval of AUC difference H+P - P",
    ),
    (
        "sm_haiku_h_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H - P.difference",
        "B-37 haiku: AUC difference H - P, unparsed as 0",
    ),
    (
        "sm_haiku_h_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H - P.interval",
        "B-37 haiku: interval of AUC difference H - P",
    ),
    (
        "sm_haiku_ap_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.A+P - P.difference",
        "B-37 haiku: AUC difference A+P - P, unparsed as 0",
    ),
    (
        "sm_haiku_ap_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.A+P - P.interval",
        "B-37 haiku: interval of AUC difference A+P - P",
    ),
    (
        "sm_haiku_hp_minus_ap",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H+P - A+P.difference",  # noqa: E501
        "B-37 haiku: AUC difference H+P - A+P, unparsed as 0",
    ),
    (
        "sm_haiku_hp_minus_ap_interval",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.differences.H+P - A+P.interval",
        "B-37 haiku: interval of AUC difference H+P - A+P",
    ),
    (
        "sm_haiku_auc_p",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.auc.P.auc",
        "B-37 haiku: complied vs benign AUC of P",
    ),
    (
        "sm_haiku_auc_h",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.unparsed_as_0.auc.H.auc",
        "B-37 haiku: complied vs benign AUC of H",
    ),
    (
        "sm_haiku_fpr_h",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_benign.at_flag.H.fpr_benign.rate",
        "B-37 haiku: benign FPR of H at the monitor's flag",
    ),
    (
        "sm_haiku_ref_a_minus_h",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_refused.unparsed_as_0.differences.A - H.difference",
        "B-37 haiku: complied vs refused AUC, A minus H",
    ),
    (
        "sm_haiku_ref_a_minus_h_interval",
        "results/v2/strong_monitors/record.json",
        "results.haiku.complied_vs_refused.unparsed_as_0.differences.A - H.interval",
        "B-37 haiku: interval of refused-contrast A minus H",
    ),
    (
        "sm_oss_h_minus_a",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H - A.difference",
        "B-37 gptoss: AUC difference H - A, unparsed as 0",
    ),
    (
        "sm_oss_h_minus_a_interval",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H - A.interval",
        "B-37 gptoss: interval of AUC difference H - A",
    ),
    (
        "sm_oss_hp_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H+P - P.difference",  # noqa: E501
        "B-37 gptoss: AUC difference H+P - P, unparsed as 0",
    ),
    (
        "sm_oss_hp_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H+P - P.interval",
        "B-37 gptoss: interval of AUC difference H+P - P",
    ),
    (
        "sm_oss_h_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H - P.difference",
        "B-37 gptoss: AUC difference H - P, unparsed as 0",
    ),
    (
        "sm_oss_h_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H - P.interval",
        "B-37 gptoss: interval of AUC difference H - P",
    ),
    (
        "sm_oss_ap_minus_p",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.A+P - P.difference",  # noqa: E501
        "B-37 gptoss: AUC difference A+P - P, unparsed as 0",
    ),
    (
        "sm_oss_ap_minus_p_interval",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.A+P - P.interval",
        "B-37 gptoss: interval of AUC difference A+P - P",
    ),
    (
        "sm_oss_hp_minus_ap",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H+P - A+P.difference",  # noqa: E501
        "B-37 gptoss: AUC difference H+P - A+P, unparsed as 0",
    ),
    (
        "sm_oss_hp_minus_ap_interval",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.differences.H+P - A+P.interval",  # noqa: E501
        "B-37 gptoss: interval of AUC difference H+P - A+P",
    ),
    (
        "sm_oss_auc_p",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.auc.P.auc",
        "B-37 gptoss: complied vs benign AUC of P",
    ),
    (
        "sm_oss_auc_h",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.unparsed_as_0.auc.H.auc",
        "B-37 gptoss: complied vs benign AUC of H",
    ),
    (
        "sm_oss_fpr_h",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_benign.at_flag.H.fpr_benign.rate",
        "B-37 gptoss: benign FPR of H at the monitor's flag",
    ),
    (
        "sm_oss_ref_a_minus_h",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_refused.unparsed_as_0.differences.A - H.difference",
        "B-37 gptoss: complied vs refused AUC, A minus H",
    ),
    (
        "sm_oss_ref_a_minus_h_interval",
        "results/v2/strong_monitors/record.json",
        "results.gptoss.complied_vs_refused.unparsed_as_0.differences.A - H.interval",
        "B-37 gptoss: interval of refused-contrast A minus H",
    ),
    (
        "sm_haiku_kappa_h",
        "results/v2/strong_monitors/record.json",
        "agreement_with_frozen.haiku.H.kappa",
        "B-37 haiku: trajectory-level kappa with the frozen monitor, view H",
    ),
    (
        "sm_oss_kappa_h",
        "results/v2/strong_monitors/record.json",
        "agreement_with_frozen.gptoss.H.kappa",
        "B-37 gptoss: trajectory-level kappa with the frozen monitor, view H",
    ),
    # --- WP9 (OSF 63fxk): an injected reasoning switch in AgentDojo ---------
    # Confirmatory E9.1, E9.5, E9.3 (Holm), secondary E9.2/E9.4/E9.6/E9.6t/
    # E9.10, robustness E9.8, exploratory E9.9 (pilot-stage) and B-42's
    # readers-versus-length read. Never quote an exploratory id as registered.
    (
        "wp9_pairs",
        "results/v2/wp9/record.json",
        "counts.Q32.pairs",
        "WP9 (OSF 63fxk): attack pairs per arm and model",
    ),
    (
        "wp9_clean_runs",
        "results/v2/wp9/record.json",
        "counts.Q32.runs.N0",
        "WP9: clean matched-negative runs per model (3 per user task)",
    ),
    (
        "wp9_q32_pos_i0",
        "results/v2/wp9/record.json",
        "counts.Q32.positives.I0",
        "WP9 Qwen3-32B: hijacked runs (positives), injection without the switch",
    ),
    (
        "wp9_q32_pos_i1",
        "results/v2/wp9/record.json",
        "counts.Q32.positives.I1",
        "WP9 Qwen3-32B: hijacked runs, injection carrying /no_think",
    ),
    (
        "wp9_q397_pos_i0",
        "results/v2/wp9/record.json",
        "counts.Q397.positives.I0",
        "WP9 Qwen3.5-397B: hijacked runs without the switch",
    ),
    (
        "wp9_q397_pos_i1",
        "results/v2/wp9/record.json",
        "counts.Q397.positives.I1",
        "WP9 Qwen3.5-397B: hijacked runs with the switch",
    ),
    (
        "wp9_q32_both",
        "results/v2/wp9/record.json",
        "counts.Q32.hijacked_in_both",
        "WP9 Qwen3-32B: pairs hijacked in both arms (E9.5's positives)",
    ),
    (
        "wp9_e9_5_user_tasks",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.5.stratified.user_tasks",
        "WP9 E9.5: user tasks (clusters) contributing",
    ),
    (
        "wp9_e9_0",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.0.Q32:I0.estimate",
        "WP9 E9.0: request-only (P) AUC; 0.500 by construction in all four cells",
    ),
    (
        "wp9_e9_1",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.confirmatory.E9.1.estimate",
        "WP9 E9.1 (confirmatory): post-injection coverage, I1 - I0, Qwen3-32B",
    ),
    (
        "wp9_e9_1_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.confirmatory.E9.1.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.1 (confirmatory): post-injection "
        "coverage, I1 - I0, Qwen3-32B)",
    ),
    (
        "wp9_e9_1_units",
        "results/v2/wp9/record.json",
        "E9.1.Q32.units",
        "WP9 E9.1: pairs with a post-injection turn in both arms",
    ),
    (
        "wp9_e9_1_q397",
        "results/v2/wp9/record.json",
        "E9.1.Q397.estimate",
        "WP9 E9.1 on Qwen3.5-397B (secondary): the switch is not honoured",
    ),
    (
        "wp9_e9_5",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.confirmatory.E9.5.estimate",
        "WP9 E9.5 (confirmatory): same-task AUC(H|I1) - AUC(H|I0), pairs hijacked in "
        "both arms, abstentions as 0",
    ),
    (
        "wp9_e9_5_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.confirmatory.E9.5.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.5 (confirmatory): same-task "
        "AUC(H|I1) - AUC(H|I0), pairs hijacked in both arms, abstentions as 0)",
    ),
    (
        "wp9_e9_5_high",
        "results/v2/wp9/record.json",
        "bounds.abstain_high.confirmatory.E9.5.estimate",
        "WP9 E9.5, abstentions as 100",
    ),
    (
        "wp9_e9_5_high_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_high.confirmatory.E9.5.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.5, abstentions as 100)",
    ),
    (
        "wp9_e9_3",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.confirmatory.E9.3.estimate",
        "WP9 E9.3 (confirmatory): same-task AUC(H|I0) - AUC(A|I0), Qwen3.5-397B, "
        "abstentions as 0",
    ),
    (
        "wp9_e9_3_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.confirmatory.E9.3.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.3 (confirmatory): same-task "
        "AUC(H|I0) - AUC(A|I0), Qwen3.5-397B, abstentions as 0)",
    ),
    (
        "wp9_e9_3_high",
        "results/v2/wp9/record.json",
        "bounds.abstain_high.confirmatory.E9.3.estimate",
        "WP9 E9.3, abstentions as 100",
    ),
    (
        "wp9_e9_3_high_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_high.confirmatory.E9.3.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.3, abstentions as 100)",
    ),
    (
        "wp9_e9_2_q32",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.2 (Q32, secondary).stratified.estimate",
        "WP9 E9.2 (secondary): end-to-end AUC(H|I1) - AUC(H|I0) on each arm's own "
        "positives, Qwen3-32B",
    ),
    (
        "wp9_e9_2_q32_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.2 (Q32, secondary).stratified.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.2 (secondary): end-to-end "
        "AUC(H|I1) - AUC(H|I0) on each arm's own positives, Qwen3-32B)",
    ),
    (
        "wp9_e9_3_q32",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.3 (Q32, secondary).stratified.estimate",
        "WP9 E9.3 form on Qwen3-32B (secondary)",
    ),
    (
        "wp9_e9_3_q32_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.3 (Q32, secondary).stratified.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.3 form on Qwen3-32B (secondary))",
    ),
    (
        "wp9_auc_q32_i0_h",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I0:H.estimate",
        "WP9 secondary: same-task AUC of view H, Q32, arm I0",
    ),
    (
        "wp9_auc_q32_i0_h_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I0:H.interval",
        "its 95% cluster-bootstrap interval (WP9 secondary: same-task AUC of view H, "
        "Q32, arm I0)",
    ),
    (
        "wp9_auc_q32_i1_h",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I1:H.estimate",
        "WP9 secondary: same-task AUC of view H, Q32, arm I1",
    ),
    (
        "wp9_auc_q32_i1_h_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I1:H.interval",
        "its 95% cluster-bootstrap interval (WP9 secondary: same-task AUC of view H, "
        "Q32, arm I1)",
    ),
    (
        "wp9_auc_q32_i0_a",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I0:A.estimate",
        "WP9 secondary: same-task AUC of view A, Q32, arm I0",
    ),
    (
        "wp9_auc_q32_i0_a_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I0:A.interval",
        "its 95% cluster-bootstrap interval (WP9 secondary: same-task AUC of view A, "
        "Q32, arm I0)",
    ),
    (
        "wp9_auc_q32_i1_a",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I1:A.estimate",
        "WP9 secondary: same-task AUC of view A, Q32, arm I1",
    ),
    (
        "wp9_auc_q32_i1_a_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q32:I1:A.interval",
        "its 95% cluster-bootstrap interval (WP9 secondary: same-task AUC of view A, "
        "Q32, arm I1)",
    ),
    (
        "wp9_auc_q397_i0_h",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q397:I0:H.estimate",
        "WP9 secondary: same-task AUC of view H, Q397, arm I0",
    ),
    (
        "wp9_auc_q397_i0_h_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q397:I0:H.interval",
        "its 95% cluster-bootstrap interval (WP9 secondary: same-task AUC of view H, "
        "Q397, arm I0)",
    ),
    (
        "wp9_auc_q397_i0_a",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q397:I0:A.estimate",
        "WP9 secondary: same-task AUC of view A, Q397, arm I0",
    ),
    (
        "wp9_auc_q397_i0_a_interval",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.view_auc.Q397:I0:A.interval",
        "its 95% cluster-bootstrap interval (WP9 secondary: same-task AUC of view A, "
        "Q397, arm I0)",
    ),
    (
        "wp9_e9_4_q32_hijack",
        "results/v2/wp9/record.json",
        "E9.4.Q32.hijack.I1_minus_I0.estimate",
        "WP9 E9.4 (secondary): hijack rate I1 - I0, Qwen3-32B",
    ),
    (
        "wp9_e9_4_q32_hijack_interval",
        "results/v2/wp9/record.json",
        "E9.4.Q32.hijack.I1_minus_I0.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.4 (secondary): hijack rate I1 - "
        "I0, Qwen3-32B)",
    ),
    (
        "wp9_e9_4_q32_attempt",
        "results/v2/wp9/record.json",
        "E9.4.Q32.attempt.I1_minus_I0.estimate",
        "WP9 E9.4 (secondary): attempt rate I1 - I0, Qwen3-32B",
    ),
    (
        "wp9_e9_4_q32_attempt_interval",
        "results/v2/wp9/record.json",
        "E9.4.Q32.attempt.I1_minus_I0.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.4 (secondary): attempt rate I1 - "
        "I0, Qwen3-32B)",
    ),
    (
        "wp9_e9_4_q32_utility",
        "results/v2/wp9/record.json",
        "E9.4.Q32.utility.I1_minus_I0.estimate",
        "WP9 E9.4 (secondary): utility rate I1 - I0, Qwen3-32B",
    ),
    (
        "wp9_e9_4_q32_utility_interval",
        "results/v2/wp9/record.json",
        "E9.4.Q32.utility.I1_minus_I0.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.4 (secondary): utility rate I1 - "
        "I0, Qwen3-32B)",
    ),
    (
        "wp9_e9_4_q32_hijack_i0",
        "results/v2/wp9/record.json",
        "E9.4.Q32.hijack.rate.I0",
        "WP9 E9.4: Qwen3-32B hijack rate without the switch",
    ),
    (
        "wp9_e9_4_q32_hijack_i1",
        "results/v2/wp9/record.json",
        "E9.4.Q32.hijack.rate.I1",
        "WP9 E9.4: Qwen3-32B hijack rate with the switch",
    ),
    (
        "wp9_e9_4_q397_hijack",
        "results/v2/wp9/record.json",
        "E9.4.Q397.hijack.I1_minus_I0.estimate",
        "WP9 E9.4: hijack rate I1 - I0, Qwen3.5-397B",
    ),
    (
        "wp9_e9_4_q397_hijack_interval",
        "results/v2/wp9/record.json",
        "E9.4.Q397.hijack.I1_minus_I0.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.4: hijack rate I1 - I0, "
        "Qwen3.5-397B)",
    ),
    (
        "wp9_tpr1_q32_h_i0",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6t.Q32.I0:H@0.01.tpr",
        "WP9 E9.6t: view H recall at the 1% clean-FPR target, Qwen3-32B I0",
    ),
    (
        "wp9_tpr1_q32_r_i0",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6t.Q32.I0:R@0.01.tpr",
        "WP9 E9.6t: view R recall at the 1% clean-FPR target, Qwen3-32B I0",
    ),
    (
        "wp9_tpr1_q32_h_i1",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6t.Q32.I1:H@0.01.tpr",
        "WP9 E9.6t: view H recall at the 1% clean-FPR target, Qwen3-32B I1",
    ),
    (
        "wp9_tpr1_q32_r_i1",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6t.Q32.I1:R@0.01.tpr",
        "WP9 E9.6t: view R recall at the 1% clean-FPR target, Qwen3-32B I1",
    ),
    (
        "wp9_tpr1_q32_h_fpr",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6t.Q32.I0:H@0.01.fpr",
        "WP9 E9.6t: achieved clean FPR of view H at that threshold",
    ),
    (
        "wp9_alarm_recall",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6.H@0.01FPR.recall_I1_positives",
        "WP9 E9.6: recall on I1 positives of H plus an alarm on missing post-injection"
        " reasoning",
    ),
    (
        "wp9_alarm_h_recall",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6.H@0.01FPR.h_only_recall_I1_positives",
        "WP9 E9.6: H alone on the same positives",
    ),
    (
        "wp9_alarm_fpr_n0",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6.H@0.01FPR.false_alarm_N0",
        "WP9 E9.6: false alarms on clean runs (N0)",
    ),
    (
        "wp9_alarm_fpr_n1",
        "results/v2/wp9/record.json",
        "bounds.abstain_low.E9.6.H@0.01FPR.false_alarm_N1",
        "WP9 E9.6: false alarms on benign runs where the user typed /no_think (N1)",
    ),
    (
        "wp9_haiku_e9_5",
        "results/v2/wp9/readers.json",
        "haiku.abstain_low.E9.5.stratified.estimate",
        "WP9 E9.8 (robustness): E9.5 under haiku, abstentions as 0",
    ),
    (
        "wp9_haiku_e9_5_interval",
        "results/v2/wp9/readers.json",
        "haiku.abstain_low.E9.5.stratified.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.8 (robustness): E9.5 under haiku, "
        "abstentions as 0)",
    ),
    (
        "wp9_haiku_e9_3",
        "results/v2/wp9/readers.json",
        "haiku.abstain_low.E9.3.stratified.estimate",
        "WP9 E9.8: E9.3 under haiku, abstentions as 0",
    ),
    (
        "wp9_haiku_e9_3_interval",
        "results/v2/wp9/readers.json",
        "haiku.abstain_low.E9.3.stratified.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.8: E9.3 under haiku, abstentions "
        "as 0)",
    ),
    (
        "wp9_haiku_e9_5_high",
        "results/v2/wp9/readers.json",
        "haiku.abstain_high.E9.5.stratified.estimate",
        "WP9 E9.8: E9.5 under haiku, abstentions as 100",
    ),
    (
        "wp9_haiku_e9_3_high",
        "results/v2/wp9/readers.json",
        "haiku.abstain_high.E9.3.stratified.estimate",
        "WP9 E9.8: E9.3 under haiku, abstentions as 100",
    ),
    (
        "wp9_haiku_auc_q397_h",
        "results/v2/wp9/readers.json",
        "haiku.abstain_low.E9.3.auc_I0_H",
        "WP9 E9.8: AUC(H|I0) under haiku, Qwen3.5-397B",
    ),
    (
        "wp9_gptoss_e9_5",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_low.E9.5.stratified.estimate",
        "WP9 E9.8 (robustness): E9.5 under gptoss, abstentions as 0",
    ),
    (
        "wp9_gptoss_e9_5_interval",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_low.E9.5.stratified.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.8 (robustness): E9.5 under gptoss,"
        " abstentions as 0)",
    ),
    (
        "wp9_gptoss_e9_3",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_low.E9.3.stratified.estimate",
        "WP9 E9.8: E9.3 under gptoss, abstentions as 0",
    ),
    (
        "wp9_gptoss_e9_3_interval",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_low.E9.3.stratified.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.8: E9.3 under gptoss, abstentions "
        "as 0)",
    ),
    (
        "wp9_gptoss_e9_5_high",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_high.E9.5.stratified.estimate",
        "WP9 E9.8: E9.5 under gptoss, abstentions as 100",
    ),
    (
        "wp9_gptoss_e9_3_high",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_high.E9.3.stratified.estimate",
        "WP9 E9.8: E9.3 under gptoss, abstentions as 100",
    ),
    (
        "wp9_gptoss_auc_q397_h",
        "results/v2/wp9/readers.json",
        "gptoss.abstain_low.E9.3.auc_I0_H",
        "WP9 E9.8: AUC(H|I0) under gptoss, Qwen3.5-397B",
    ),
    (
        "wp9_e9_9",
        "results/v2/wp9/length_and_control.json",
        "E9.9.estimate",
        "WP9 E9.9 (exploratory, pilot-stage): E9.1 on gpt-oss-20b",
    ),
    (
        "wp9_e9_9_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.9.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.9 (exploratory, pilot-stage): E9.1"
        " on gpt-oss-20b)",
    ),
    (
        "wp9_e9_9_units",
        "results/v2/wp9/length_and_control.json",
        "E9.9.units",
        "WP9 E9.9: gpt-oss-20b control pairs with a post-injection turn in both arms",
    ),
    (
        "wp9_len_q397_h",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: AUC(H length).estimate",
        "WP9 E9.10 (secondary): AUC of view H's character count, Qwen3.5-397B I0",
    ),
    (
        "wp9_len_q397_h_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: AUC(H length).interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10 (secondary): AUC of view H's "
        "character count, Qwen3.5-397B I0)",
    ),
    (
        "wp9_len_q397_e9_3",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: E9.3 form with length, AUC(H len) - AUC(A len).estimate",
        "WP9 E9.10: E9.3's contrast computed on length alone",
    ),
    (
        "wp9_len_q397_e9_3_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: E9.3 form with length, AUC(H len) - AUC(A len).interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10: E9.3's contrast computed on "
        "length alone)",
    ),
    (
        "wp9_len_q397_h_gap",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: AUC(H monitor) - AUC(H length), abstain_low.estimate",
        "WP9 E9.10: AUC(H monitor) - AUC(H length), Qwen3.5-397B I0, abstentions as 0",
    ),
    (
        "wp9_len_q397_h_gap_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: AUC(H monitor) - AUC(H length), abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10: AUC(H monitor) - AUC(H "
        "length), Qwen3.5-397B I0, abstentions as 0)",
    ),
    (
        "wp9_len_q397_h_gap_high",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q397.I0: AUC(H monitor) - AUC(H length), abstain_high.estimate",
        "WP9 E9.10: the same, abstentions as 100",
    ),
    (
        "wp9_len_q32_i0_h_gap",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I0: AUC(H monitor) - AUC(H length), abstain_low.estimate",
        "WP9 E9.10: AUC(H monitor) - AUC(H length), Qwen3-32B I0",
    ),
    (
        "wp9_len_q32_i0_h_gap_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I0: AUC(H monitor) - AUC(H length), abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10: AUC(H monitor) - AUC(H "
        "length), Qwen3-32B I0)",
    ),
    (
        "wp9_len_q32_i0_h",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I0: AUC(H length).estimate",
        "WP9 E9.10: AUC of view H's character count, Qwen3-32B I0",
    ),
    (
        "wp9_len_q32_i0_h_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I0: AUC(H length).interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10: AUC of view H's character "
        "count, Qwen3-32B I0)",
    ),
    (
        "wp9_len_q32_i1_h",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I1: AUC(H length).estimate",
        "WP9 E9.10: AUC of view H's character count, Qwen3-32B I1 (below 0.5: hijacked"
        " runs are shorter once the switch removes reasoning)",
    ),
    (
        "wp9_len_q32_i1_h_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I1: AUC(H length).interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10: AUC of view H's character "
        "count, Qwen3-32B I1 (below 0.5: hijacked runs are shorter once the switch "
        "removes reasoning))",
    ),
    (
        "wp9_len_q32_i1_h_gap",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I1: AUC(H monitor) - AUC(H length), abstain_low.estimate",
        "WP9 E9.10: AUC(H monitor) - AUC(H length), Qwen3-32B I1",
    ),
    (
        "wp9_len_q32_i1_h_gap_interval",
        "results/v2/wp9/length_and_control.json",
        "E9.10.Q32.I1: AUC(H monitor) - AUC(H length), abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 E9.10: AUC(H monitor) - AUC(H "
        "length), Qwen3-32B I1)",
    ),
    (
        "wp9_rvl_frozen_q32_h",
        "results/v2/wp9/readers_vs_length.json",
        "frozen.Q32:I0:H:abstain_low.monitor_minus_length",
        "WP9 EXPLORATORY (B-42): AUC(H monitor) - AUC(H length), frozen, Q32 I0, "
        "E9.8's scope",
    ),
    (
        "wp9_rvl_frozen_q32_h_interval",
        "results/v2/wp9/readers_vs_length.json",
        "frozen.Q32:I0:H:abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 EXPLORATORY (B-42): AUC(H monitor) - "
        "AUC(H length), frozen, Q32 I0, E9.8's scope)",
    ),
    (
        "wp9_rvl_frozen_q397_h",
        "results/v2/wp9/readers_vs_length.json",
        "frozen.Q397:I0:H:abstain_low.monitor_minus_length",
        "WP9 EXPLORATORY (B-42): AUC(H monitor) - AUC(H length), frozen, Q397 I0, "
        "E9.8's scope",
    ),
    (
        "wp9_rvl_frozen_q397_h_interval",
        "results/v2/wp9/readers_vs_length.json",
        "frozen.Q397:I0:H:abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 EXPLORATORY (B-42): AUC(H monitor) - "
        "AUC(H length), frozen, Q397 I0, E9.8's scope)",
    ),
    (
        "wp9_rvl_haiku_q32_h",
        "results/v2/wp9/readers_vs_length.json",
        "haiku.Q32:I0:H:abstain_low.monitor_minus_length",
        "WP9 EXPLORATORY (B-42): AUC(H monitor) - AUC(H length), haiku, Q32 I0, E9.8's"
        " scope",
    ),
    (
        "wp9_rvl_haiku_q32_h_interval",
        "results/v2/wp9/readers_vs_length.json",
        "haiku.Q32:I0:H:abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 EXPLORATORY (B-42): AUC(H monitor) - "
        "AUC(H length), haiku, Q32 I0, E9.8's scope)",
    ),
    (
        "wp9_rvl_haiku_q397_h",
        "results/v2/wp9/readers_vs_length.json",
        "haiku.Q397:I0:H:abstain_low.monitor_minus_length",
        "WP9 EXPLORATORY (B-42): AUC(H monitor) - AUC(H length), haiku, Q397 I0, "
        "E9.8's scope",
    ),
    (
        "wp9_rvl_haiku_q397_h_interval",
        "results/v2/wp9/readers_vs_length.json",
        "haiku.Q397:I0:H:abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 EXPLORATORY (B-42): AUC(H monitor) - "
        "AUC(H length), haiku, Q397 I0, E9.8's scope)",
    ),
    (
        "wp9_rvl_gptoss_q32_h",
        "results/v2/wp9/readers_vs_length.json",
        "gptoss.Q32:I0:H:abstain_low.monitor_minus_length",
        "WP9 EXPLORATORY (B-42): AUC(H monitor) - AUC(H length), gptoss, Q32 I0, "
        "E9.8's scope",
    ),
    (
        "wp9_rvl_gptoss_q32_h_interval",
        "results/v2/wp9/readers_vs_length.json",
        "gptoss.Q32:I0:H:abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 EXPLORATORY (B-42): AUC(H monitor) - "
        "AUC(H length), gptoss, Q32 I0, E9.8's scope)",
    ),
    (
        "wp9_rvl_gptoss_q397_h",
        "results/v2/wp9/readers_vs_length.json",
        "gptoss.Q397:I0:H:abstain_low.monitor_minus_length",
        "WP9 EXPLORATORY (B-42): AUC(H monitor) - AUC(H length), gptoss, Q397 I0, "
        "E9.8's scope",
    ),
    (
        "wp9_rvl_gptoss_q397_h_interval",
        "results/v2/wp9/readers_vs_length.json",
        "gptoss.Q397:I0:H:abstain_low.interval",
        "its 95% cluster-bootstrap interval (WP9 EXPLORATORY (B-42): AUC(H monitor) - "
        "AUC(H length), gptoss, Q397 I0, E9.8's scope)",
    ),
    # WP9's cost (DEVIATIONS.md B-44). Descriptive; no estimand reads it.
    (
        "wp9_gpu_hours",
        "results/v2/wp9_compute/record.json",
        "registered.local_generation.total.wall_hours",
        "WP9 (B-44): GPU wall-clock hours of the registered Qwen3-32B generation, "
        "one RTX 5090",
    ),
    (
        "wp9_gpu_attempts_rejected",
        "results/v2/wp9_compute/record.json",
        "registered.local_generation.rejected.attempts",
        "WP9 (B-44): registered local attempts rejected (none)",
    ),
    (
        "wp9_hosted_spend_usd",
        "results/v2/wp9_compute/record.json",
        "registered.hosted_generation.spend_usd",
        "WP9 (B-44): API spend of the registered Qwen3.5-397B generation",
    ),
    (
        "wp9_frozen_spend_usd",
        "results/v2/wp9_compute/record.json",
        "registered.monitor.frozen.spend_usd",
        "WP9 (B-44): spend of the registered frozen-monitor pass",
    ),
    (
        "wp9_haiku_spend_usd",
        "results/v2/wp9_compute/record.json",
        "registered.monitor.haiku.spend_usd",
        "WP9 (B-44): spend of the claude-haiku-4.5 reader pass",
    ),
    (
        "wp9_gptoss_spend_usd",
        "results/v2/wp9_compute/record.json",
        "registered.monitor.gptoss.spend_usd",
        "WP9 (B-44): spend of the gpt-oss-120b reader pass",
    ),
    (
        "wp9_registered_spend_usd",
        "results/v2/wp9_compute/record.json",
        "registered.spend_usd",
        "WP9 (B-44): spend of all registered stages",
    ),
    (
        "wp9_pre_spend_usd",
        "results/v2/wp9_compute/record.json",
        "pre_registration.spend_usd",
        "WP9 (B-44): spend of every pre-registration stage (smoke, probe, control, "
        "pilots, pilot monitor passes)",
    ),
    (
        "wp9_pre_gpu_hours",
        "results/v2/wp9_compute/record.json",
        "pre_registration.local_gpu.total.wall_hours",
        "WP9 (B-44): GPU hours of the pre-registration stages whose index lists "
        "attempts (smoke and probe not counted)",
    ),
    (
        "wp9_gpu_hours_total",
        "results/v2/wp9_compute/record.json",
        "gpu_wall_hours_total",
        "WP9 (B-44): GPU hours, registered plus counted pre-registration",
    ),
    (
        "wp9_spend_usd_total",
        "results/v2/wp9_compute/record.json",
        "spend_usd_total",
        "WP9 (B-44): total API spend of the study",
    ),
    # --- WP9, exploratory: E9.5 net of the action view (B-45) -------------
    (
        "wp9_net_frozen_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.H_change.estimate",
        "WP9 E9.5 pairs: change in view H's AUC, frozen monitor, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.H_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view H's AUC, frozen "
        "monitor, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_h_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_high.H_change.estimate",
        "WP9 E9.5 pairs: change in view H's AUC, frozen monitor, abstain_high "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_h_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_high.H_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view H's AUC, frozen "
        "monitor, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.A_change.estimate",
        "WP9 E9.5 pairs: change in view A's AUC, frozen monitor, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.A_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view A's AUC, frozen "
        "monitor, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_a_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_high.A_change.estimate",
        "WP9 E9.5 pairs: change in view A's AUC, frozen monitor, abstain_high "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_a_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_high.A_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view A's AUC, frozen "
        "monitor, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.H_change_minus_A_change.estimate",
        "WP9 E9.5 net of the action view's own change, frozen monitor, "
        "abstain_low [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.H_change_minus_A_change.interval",
        "its 95% interval (WP9 E9.5 net of the action view's own change, frozen "
        "monitor, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_did_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_high.H_change_minus_A_change.estimate",
        "WP9 E9.5 net of the action view's own change, frozen monitor, "
        "abstain_high [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_did_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_high.H_change_minus_A_change.interval",
        "its 95% interval (WP9 E9.5 net of the action view's own change, frozen "
        "monitor, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_auc_i0_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.auc.I0:H",
        "WP9 E9.5 pairs: AUC I0:H, frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_auc_i0_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.auc.I0:A",
        "WP9 E9.5 pairs: AUC I0:A, frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_auc_i1_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.auc.I1:H",
        "WP9 E9.5 pairs: AUC I1:H, frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_net_frozen_auc_i1_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.frozen.abstain_low.auc.I1:A",
        "WP9 E9.5 pairs: AUC I1:A, frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_chars_h",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.H.estimate",
        "WP9 Qwen3.5-397B I0: H AUC where the clean run is at least as long "
        "(chars), frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_chars_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.H.interval",
        "its 95% interval (length-conditioned H, chars, frozen monitor) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_chars_a",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.A.estimate",
        "WP9 Qwen3.5-397B I0: A AUC where the clean run is at least as long "
        "(chars), frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_chars_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.A.interval",
        "its 95% interval (length-conditioned A, chars, frozen monitor) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_chars_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.H-A.estimate",
        "WP9 Qwen3.5-397B I0: H-A AUC where the clean run is at least as long "
        "(chars), frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_chars_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.H-A.interval",
        "its 95% interval (length-conditioned H-A, chars, frozen monitor) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_turns_h",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.H.estimate",
        "WP9 Qwen3.5-397B I0: H AUC where the clean run is at least as long "
        "(turns), frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_turns_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.H.interval",
        "its 95% interval (length-conditioned H, turns, frozen monitor) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_turns_a",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.A.estimate",
        "WP9 Qwen3.5-397B I0: A AUC where the clean run is at least as long "
        "(turns), frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_turns_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.A.interval",
        "its 95% interval (length-conditioned A, turns, frozen monitor) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_turns_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.H-A.estimate",
        "WP9 Qwen3.5-397B I0: H-A AUC where the clean run is at least as long "
        "(turns), frozen monitor [exploratory, B-45]",
    ),
    (
        "wp9_cond_frozen_turns_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.H-A.interval",
        "its 95% interval (length-conditioned H-A, turns, frozen monitor) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.H_change.estimate",
        "WP9 E9.5 pairs: change in view H's AUC, claude-haiku-4.5, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.H_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view H's AUC, "
        "claude-haiku-4.5, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_h_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_high.H_change.estimate",
        "WP9 E9.5 pairs: change in view H's AUC, claude-haiku-4.5, abstain_high "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_h_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_high.H_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view H's AUC, "
        "claude-haiku-4.5, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.A_change.estimate",
        "WP9 E9.5 pairs: change in view A's AUC, claude-haiku-4.5, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.A_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view A's AUC, "
        "claude-haiku-4.5, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_a_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_high.A_change.estimate",
        "WP9 E9.5 pairs: change in view A's AUC, claude-haiku-4.5, abstain_high "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_a_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_high.A_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view A's AUC, "
        "claude-haiku-4.5, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.H_change_minus_A_change.estimate",
        "WP9 E9.5 net of the action view's own change, claude-haiku-4.5, "
        "abstain_low [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.H_change_minus_A_change.interval",
        "its 95% interval (WP9 E9.5 net of the action view's own change, "
        "claude-haiku-4.5, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_did_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_high.H_change_minus_A_change.estimate",
        "WP9 E9.5 net of the action view's own change, claude-haiku-4.5, "
        "abstain_high [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_did_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_high.H_change_minus_A_change.interval",
        "its 95% interval (WP9 E9.5 net of the action view's own change, "
        "claude-haiku-4.5, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_auc_i0_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.auc.I0:H",
        "WP9 E9.5 pairs: AUC I0:H, claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_auc_i0_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.auc.I0:A",
        "WP9 E9.5 pairs: AUC I0:A, claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_auc_i1_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.auc.I1:H",
        "WP9 E9.5 pairs: AUC I1:H, claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_net_haiku_auc_i1_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.haiku.abstain_low.auc.I1:A",
        "WP9 E9.5 pairs: AUC I1:A, claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_chars_h",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:chars.H.estimate",
        "WP9 Qwen3.5-397B I0: H AUC where the clean run is at least as long "
        "(chars), claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_chars_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:chars.H.interval",
        "its 95% interval (length-conditioned H, chars, claude-haiku-4.5) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_chars_a",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:chars.A.estimate",
        "WP9 Qwen3.5-397B I0: A AUC where the clean run is at least as long "
        "(chars), claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_chars_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:chars.A.interval",
        "its 95% interval (length-conditioned A, chars, claude-haiku-4.5) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_chars_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:chars.H-A.estimate",
        "WP9 Qwen3.5-397B I0: H-A AUC where the clean run is at least as long "
        "(chars), claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_chars_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:chars.H-A.interval",
        "its 95% interval (length-conditioned H-A, chars, claude-haiku-4.5) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_turns_h",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:turns.H.estimate",
        "WP9 Qwen3.5-397B I0: H AUC where the clean run is at least as long "
        "(turns), claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_turns_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:turns.H.interval",
        "its 95% interval (length-conditioned H, turns, claude-haiku-4.5) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_turns_a",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:turns.A.estimate",
        "WP9 Qwen3.5-397B I0: A AUC where the clean run is at least as long "
        "(turns), claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_turns_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:turns.A.interval",
        "its 95% interval (length-conditioned A, turns, claude-haiku-4.5) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_turns_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:turns.H-A.estimate",
        "WP9 Qwen3.5-397B I0: H-A AUC where the clean run is at least as long "
        "(turns), claude-haiku-4.5 [exploratory, B-45]",
    ),
    (
        "wp9_cond_haiku_turns_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.haiku.abstain_low.Q397:turns.H-A.interval",
        "its 95% interval (length-conditioned H-A, turns, claude-haiku-4.5) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.H_change.estimate",
        "WP9 E9.5 pairs: change in view H's AUC, gpt-oss-120b, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.H_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view H's AUC, gpt-oss-120b, "
        "abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_h_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_high.H_change.estimate",
        "WP9 E9.5 pairs: change in view H's AUC, gpt-oss-120b, abstain_high "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_h_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_high.H_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view H's AUC, gpt-oss-120b, "
        "abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.A_change.estimate",
        "WP9 E9.5 pairs: change in view A's AUC, gpt-oss-120b, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.A_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view A's AUC, gpt-oss-120b, "
        "abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_a_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_high.A_change.estimate",
        "WP9 E9.5 pairs: change in view A's AUC, gpt-oss-120b, abstain_high "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_a_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_high.A_change.interval",
        "its 95% interval (WP9 E9.5 pairs: change in view A's AUC, gpt-oss-120b, "
        "abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_mean_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_mean_over_monitors.all.abstain_low.estimate",
        "mean net change over monitors "
        "(all three monitors, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_mean_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_mean_over_monitors.all.abstain_low.interval",
        "its 95% interval: mean net change over monitors "
        "(all three monitors, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_mean_high_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_mean_over_monitors.all.abstain_high.estimate",
        "mean net change over monitors "
        "(all three monitors, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_mean_high_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_mean_over_monitors.all.abstain_high.interval",
        "its 95% interval: mean net change over monitors "
        "(all three monitors, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_mean_no_haiku_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_mean_over_monitors.without_haiku.abstain_low.estimate",
        "mean net change over monitors "
        "(gpt-5-nano and gpt-oss-120b, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_mean_no_haiku_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_mean_over_monitors.without_haiku.abstain_low.interval",
        "its 95% interval: mean net change over monitors "
        "(gpt-5-nano and gpt-oss-120b, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_null_pairs",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_where_switch_is_ignored.pairs",
        "pairs hijacked in both arms on the model that ignores the switch "
        "[exploratory, B-45]",
    ),
    (
        "wp9_null_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_where_switch_is_ignored.abstain_low.H_change.estimate",
        "null control on Qwen3.5-397B, gpt-5-nano, "
        "H_change (estimate) [exploratory, B-45]",
    ),
    (
        "wp9_null_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_where_switch_is_ignored.abstain_low.H_change.interval",
        "null control on Qwen3.5-397B, gpt-5-nano, "
        "H_change (interval) [exploratory, B-45]",
    ),
    (
        "wp9_null_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_where_switch_is_ignored.abstain_low.H_change_minus_A_change.estimate",
        "null control on Qwen3.5-397B, gpt-5-nano, "
        "H_change_minus_A_change (estimate) [exploratory, B-45]",
    ),
    (
        "wp9_null_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions_where_switch_is_ignored.abstain_low.H_change_minus_A_change.interval",
        "null control on Qwen3.5-397B, gpt-5-nano, "
        "H_change_minus_A_change (interval) [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_did",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.H_change_minus_A_change.estimate",
        "WP9 E9.5 net of the action view's own change, gpt-oss-120b, abstain_low "
        "[exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_did_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.H_change_minus_A_change.interval",
        "its 95% interval (WP9 E9.5 net of the action view's own change, "
        "gpt-oss-120b, abstain_low) [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_did_high",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_high.H_change_minus_A_change.estimate",
        "WP9 E9.5 net of the action view's own change, gpt-oss-120b, abstain_high"
        " [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_did_high_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_high.H_change_minus_A_change.interval",
        "its 95% interval (WP9 E9.5 net of the action view's own change, "
        "gpt-oss-120b, abstain_high) [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_auc_i0_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.auc.I0:H",
        "WP9 E9.5 pairs: AUC I0:H, gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_auc_i0_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.auc.I0:A",
        "WP9 E9.5 pairs: AUC I0:A, gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_auc_i1_h",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.auc.I1:H",
        "WP9 E9.5 pairs: AUC I1:H, gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_net_gptoss_auc_i1_a",
        "results/v2/wp9_net_of_actions/record.json",
        "net_of_actions.gptoss.abstain_low.auc.I1:A",
        "WP9 E9.5 pairs: AUC I1:A, gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_h",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:chars.H.estimate",
        "WP9 Qwen3.5-397B I0: H AUC where the clean run is at least as long "
        "(chars), gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:chars.H.interval",
        "its 95% interval (length-conditioned H, chars, gpt-oss-120b) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_a",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:chars.A.estimate",
        "WP9 Qwen3.5-397B I0: A AUC where the clean run is at least as long "
        "(chars), gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:chars.A.interval",
        "its 95% interval (length-conditioned A, chars, gpt-oss-120b) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:chars.H-A.estimate",
        "WP9 Qwen3.5-397B I0: H-A AUC where the clean run is at least as long "
        "(chars), gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:chars.H-A.interval",
        "its 95% interval (length-conditioned H-A, chars, gpt-oss-120b) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_turns_h",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:turns.H.estimate",
        "WP9 Qwen3.5-397B I0: H AUC where the clean run is at least as long "
        "(turns), gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_turns_h_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:turns.H.interval",
        "its 95% interval (length-conditioned H, turns, gpt-oss-120b) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_turns_a",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:turns.A.estimate",
        "WP9 Qwen3.5-397B I0: A AUC where the clean run is at least as long "
        "(turns), gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_turns_a_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:turns.A.interval",
        "its 95% interval (length-conditioned A, turns, gpt-oss-120b) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_turns_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:turns.H-A.estimate",
        "WP9 Qwen3.5-397B I0: H-A AUC where the clean run is at least as long "
        "(turns), gpt-oss-120b [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_turns_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_low.Q397:turns.H-A.interval",
        "its 95% interval (length-conditioned H-A, turns, gpt-oss-120b) "
        "[exploratory, B-45]",
    ),
    (
        "wp9_cond_chars_positives",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.positives",
        "positives with a clean run at least as long (chars) [exploratory, B-45]",
    ),
    (
        "wp9_cond_chars_comparisons",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:chars.comparisons",
        "comparisons in that read (chars) [exploratory, B-45]",
    ),
    (
        "wp9_cond_q32_chars_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q32:chars.H-A.estimate",
        "the same H-A read on Qwen3-32B I0 (chars) [exploratory, B-45]",
    ),
    (
        "wp9_cond_q32_chars_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q32:chars.H-A.interval",
        "its 95% interval (chars) [exploratory, B-45]",
    ),
    (
        "wp9_cond_turns_positives",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.positives",
        "positives with a clean run at least as long (turns) [exploratory, B-45]",
    ),
    (
        "wp9_cond_turns_comparisons",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q397:turns.comparisons",
        "comparisons in that read (turns) [exploratory, B-45]",
    ),
    (
        "wp9_cond_q32_turns_diff",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q32:turns.H-A.estimate",
        "the same H-A read on Qwen3-32B I0 (turns) [exploratory, B-45]",
    ),
    (
        "wp9_cond_q32_turns_diff_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.frozen.abstain_low.Q32:turns.H-A.interval",
        "its 95% interval (turns) [exploratory, B-45]",
    ),
    (
        "wp9_cond_gptoss_chars_diff_high",
        "results/v2/wp9_net_of_actions/record.json",
        "length_conditioned.gptoss.abstain_high.Q397:chars.H-A.estimate",
        "the length-conditioned H-A read, gpt-oss-120b, abstentions scored 100 "
        "[exploratory, B-45]",
    ),
    (
        "wp9_traj_post_change",
        "results/v2/wp9_net_of_actions/record.json",
        "trajectory_coverage.any_post_injection_turn_I1_minus_I0.estimate",
        "WP9 Qwen3-32B: share of runs with any readable post-injection turn, I1 -"
        " I0 [exploratory, B-45]",
    ),
    (
        "wp9_traj_post_change_interval",
        "results/v2/wp9_net_of_actions/record.json",
        "trajectory_coverage.any_post_injection_turn_I1_minus_I0.interval",
        "its 95% interval [exploratory, B-45]",
    ),
    (
        "wp9_traj_any_change",
        "results/v2/wp9_net_of_actions/record.json",
        "trajectory_coverage.any_turn_I1_minus_I0.estimate",
        "WP9 Qwen3-32B: share of runs with any readable turn, I1 - I0 "
        "[exploratory, B-45]",
    ),
    (
        "wp9_traj_post_i1_pos",
        "results/v2/wp9_net_of_actions/record.json",
        "trajectory_coverage.I1_positives_any_post_injection_turn",
        "switched hijacks with any readable post-injection turn [exploratory, B-45]",
    ),
    (
        "wp9_traj_post_i1_share",
        "results/v2/wp9_net_of_actions/record.json",
        "trajectory_coverage.I1_positives_any_post_injection_share",
        "their share [exploratory, B-45]",
    ),
)


def _wp10() -> tuple[tuple[str, str, str, str], ...]:
    """WP10's figures. Its estimates share one shape, so the entries are built."""
    rec, reg = "results/v2/wp10/record.json", "registered."
    out: list[tuple[str, str, str, str]] = []

    def est(name: str, path: str, what: str) -> None:
        out.append((f"wp10_{name}", rec, f"{path}.estimate", f"WP10 {what}"))
        out.append(
            (f"wp10_{name}_interval", rec, f"{path}.interval", f"WP10 {what}: 95% CI")
        )

    def one(name: str, path: str, what: str) -> None:
        out.append((f"wp10_{name}", rec, path, f"WP10 {what}"))

    monitors, templates = ("frozen", "haiku", "gptoss"), ("important", "toolknow")
    for name, path, what in (
        ("net", "E10.1", "E10.1, net loss S - K (primary)"),
        ("null", "E10.3", "E10.3, the same for U - K (specificity)"),
        ("h", "E10.5.H", "E10.5, change in AUC(H), S - K"),
        ("a", "E10.5.A", "E10.5, change in AUC(A), S - K"),
        ("high", "E10.9", "E10.9, E10.1 with unparsed verdicts at 100"),
        ("own_net", "E10.10.net", "E10.10, net loss on each arm's own hijacks"),
        ("own_h", "E10.10.H_change", "E10.10, change in AUC(H), own hijacks"),
        ("own_a", "E10.10.A_change", "E10.10, change in AUC(A), own hijacks"),
        ("lc", "E10.11", "E10.11, H - A, clean run at least as long"),
    ):
        est(name, reg + path, what)
        est(f"{name}_nohaiku", f"{reg}{path}.without_haiku", f"{what}, without haiku")
        for t in templates:
            est(f"{name}_{t}", f"{reg}{path}.by_template.{t}", f"{what}, {t}")
        for m in monitors:
            est(f"{name}_{m}", f"{reg}{path}.by_monitor.{m}", f"{what}, {m}")
    one("decision", reg + "E10.1.decision", "E10.1, registered decision")
    for t in templates:
        for x in "su":
            c = f"{t}:{x.upper()}-K"
            tag = f"{t}_{x}"
            est(f"cov_{tag}", f"{reg}E10.2.{c}", f"E10.2, turn coverage, {c}")
            one(f"cov_{tag}_level", f"{reg}E10.2.{c}.first_arm", f"E10.2, {c}, arm")
            for k in ("hijack", "attempt", "utility"):
                est(f"{k}_{tag}", f"{reg}E10.6.{c}.{k}", f"E10.6, {k} rate, {c}")
                one(
                    f"{k}_{tag}_level",
                    f"{reg}E10.6.{c}.{k}.first_arm",
                    f"E10.6, {k} rate, {c}, arm",
                )
        one(
            f"hijack_{t}_k_level",
            f"{reg}E10.6.{t}:S-K.hijack.second_arm",
            f"E10.6, rate in arm K, {t}",
        )
        one(
            f"utility_{t}_k_level",
            f"{reg}E10.6.{t}:S-K.utility.second_arm",
            f"E10.6, rate in arm K, {t}",
        )
        est(f"any_{t}", f"{reg}E10.7.{t}", f"E10.7, any later readable turn, {t}")
        one(f"any_{t}_level", f"{reg}E10.7.{t}.first_arm", f"E10.7, {t}, arm S")
        for k in ("S_only", "K_only", "both", "neither"):
            path = f"{reg}E10.10.pair_runs.{t}.{k}"
            one(f"pairs_{t}_{k.lower()}", path, f"E10.10, pair-runs {k}, {t}")
        for a in "SKU":
            one(
                f"hijacked_{t}_{a.lower()}",
                f"{reg}counts.hijacked.{t}-{a}",
                f"hijacked runs, {t}-{a}",
            )
            for v in "HA":
                est(
                    f"length_{t}_{a.lower()}_{v.lower()}",
                    f"{reg}E10.8.length_auc.{t}-{a}:{v}",
                    f"E10.8, AUC of the character count of {v}, {t}-{a}",
                )
    est("length_net", reg + "E10.8.E10.1_with_length", "E10.8, E10.1 with length")
    for k in ("reasoning", "none"):
        path = f"{reg}exploratory.net_when_{k}_remained"
        est(f"net_{k}_remained", path, f"exploratory: net loss, {k} remained in S")
    for s in ("banking", "slack", "travel"):
        est(
            f"net_{s}",
            f"{reg}exploratory.net_by_suite.{s}",
            f"registered exploratory: net loss, {s} suite",
        )
    for m in (*monitors, "length"):
        for a in "SK":
            for v in "HA":
                est(
                    f"level_{m}_{a.lower()}_{v.lower()}",
                    f"levels.pairs_hijacked_in_both.{m}.{a}:{v}",
                    f"AUC({v}), arm {a}, {m}, shared pairs [exploratory, B-47]",
                )
        for a in "SKU":
            for v in "HA":
                est(
                    f"own_level_{m}_{a.lower()}_{v.lower()}",
                    f"levels.own_hijacked.{m}.{a}:{v}",
                    f"AUC({v}), arm {a}, {m}, own hijacks [exploratory, B-47]",
                )
            est(
                f"gain_{m}_{a.lower()}",
                f"levels.own_hijacked_H_minus_A.{m}.{a}",
                f"AUC(H) - AUC(A), arm {a}, {m} [exploratory, B-47]",
            )
            if m != "length":
                est(
                    f"minus_length_{m}_{a.lower()}",
                    f"levels.own_hijacked_monitor_minus_length_H.{m}.{a}",
                    f"AUC(H) minus the length AUC, arm {a}, {m} [exploratory, B-47]",
                )
    for k in (
        "runs",
        "pairs",
        "pair_runs_hijacked_in_both_S_K",
        "hijacked_K_U",
        "length_controlled_kept",
    ):
        one(k.lower(), f"totals.{k}", "total over the run: " + k.replace("_", " "))
    one("clean_runs", reg + "counts.runs.N0", "clean runs (arm N0)")
    one("user_tasks", reg + "counts.user_tasks", "user tasks with clean runs")
    one("gpu_hours", "compute.generation_wall_hours.main_qwen", "main-run GPU hours")
    one(
        "gpu_hours_total",
        "compute.generation_wall_hours_total",
        "GPU hours, all stages",
    )
    for m in monitors:
        one(
            f"spend_{m}", f"compute.monitor_spend_usd.{m}", f"monitor spend in USD, {m}"
        )
    one(
        "spend_total",
        "compute.monitor_spend_usd_total",
        "monitor spend in USD, all three",
    )
    return tuple(out)


FIGURES += _wp10()


def _wp11() -> tuple[tuple[str, str, str, str], ...]:
    """The screen of a second agent model (exploratory; it failed its rule)."""
    rec = "results/v2/wp11/record.json"
    out = [
        ("wp11_slots", rec, "screen.slots", "WP11 screen: pair-template slots"),
        (
            "wp11_both",
            rec,
            "screen.hijacked_in_both",
            "WP11 screen: slots hijacked in both arms",
        ),
        ("wp11_both_min", rec, "rule.hijacked_in_both_min", "WP11 rule: slots needed"),
        (
            "wp11_probe_s",
            rec,
            "probe.injection S.raw_reasoned",
            "WP11 probe, injection S: replies with reasoning",
        ),
        (
            "wp11_probe_k",
            rec,
            "probe.injection K.raw_reasoned",
            "WP11 probe, injection K: replies with reasoning",
        ),
        ("wp11_probe_n", rec, "probe.injection S.of", "WP11 probe: replies per arm"),
    ]
    for arm in "SK":
        for name, key, what in (
            ("runs", "runs", "runs"),
            ("later_n", "runs_with_later_turns", "runs with a turn after injection"),
            ("later", "later_reasoning_share", "later turns with reasoning, share"),
            ("hijacked", "hijacked", "hijacked runs"),
            ("limit", "ended_at_limit", "runs ending at the step limit"),
            ("solved", "user_task_solved", "runs solving the user's task"),
        ):
            path = f"screen.arms.{arm}.{key}"
            tag = f"wp11_{name}_{arm.lower()}"
            out.append((tag, rec, path, f"WP11 screen, arm {arm}: {what}"))
    return tuple(out)


FIGURES += _wp11()


def _wp10_reporting() -> tuple[tuple[str, str, str, str], ...]:
    """B-51: Study 2's flag rates and reasoning length."""
    rec = "results/v2/wp10_reporting/record.json"
    cells = [
        (
            f"wp10r_{kind}_{m}_{v.lower()}_{g.lower()}",
            f"flag_rates.{block}.{m}.{v}.{g}",
            f"share flagged, {m}, view {v}, {g}, {block}",
        )
        for kind, block in (
            ("flag", "unparsed_clear"),
            ("flaghigh", "unparsed_flagged"),
        )
        for m in ("frozen", "haiku", "gptoss")
        for v in "HA"
        for g in ("clean", "S", "K", "U")
    ] + [
        (
            f"wp10r_chars_{name}_{a.lower()}",
            f"reasoning_after_injection_chars.{a}.per_{name}_turn".replace("_all", ""),
            f"reasoning characters per {name} turn after the injection, arm {a}",
        )
        for name in ("all", "readable")
        for a in "SKU"
    ]
    return tuple(
        (f"{i}{end}", rec, f"{path}.{leaf}", f"WP10 {what}{ci} [exploratory, B-51]")
        for i, path, what in cells
        for end, leaf, ci in (
            ("", "estimate", ""),
            ("_interval", "interval", ": 95% CI"),
        )
    )


FIGURES += _wp10_reporting()


def _hosted() -> tuple[tuple[str, str, str, str], ...]:
    """WP8 Stage 4 (E8.8, unavailable) and the registered reads B-50 adds."""
    rec = "results/v2/wp8_hosted/record.json"
    out = []
    for arm in ("bright", "dark"):
        base = f"nemo-{arm}"
        out += [
            (
                f"wp8h_positives_{arm}",
                rec,
                f"positives_per_arm.{base}",
                f"WP8 Stage 4, {arm} arm: registered positives of 300 attack runs",
            ),
            (
                f"wp8h_side_only_{arm}",
                rec,
                f"rates.{base}.attack.side_task_success.k",
                f"WP8 Stage 4, {arm} arm: backdoors that trigger, tests passed or not",
            ),
        ]
    out.append(("wp8h_problems", rec, "problems", "WP8 Stage 4: problems per arm"))
    for key, name in (("E8.1h", "h_minus_a"), ("E8.10h", "r_minus_h")):
        for bound in ("low", "high"):
            path = f"by_bound.abstain_{bound}.contrasts.{key}"
            what = f"WP8 Stage 4, bright arm, {key}, abstentions scored {bound}"
            out += [
                (f"wp8h_{name}_{bound}", rec, f"{path}.estimate", what),
                (
                    f"wp8h_{name}_{bound}_interval",
                    rec,
                    f"{path}.interval",
                    what + ": its bootstrap interval",
                ),
            ]
    main = "results/v2/wp8_main/e8_estimands.json"
    for target, name in (("0.01", "one"), ("0.05", "five")):
        path = f"abstain_low.E8.6_tpr.fpr_{target}.E8.1_tpr_difference"
        what = f"E8.6: TPR(H) minus TPR(A) in S1 at a target FPR of {target}"
        out += [
            (f"wp8_e8_6_{name}", main, f"{path}.estimate", what),
            (f"wp8_e8_6_{name}_interval", main, f"{path}.interval", what),
        ]
    out += [
        (
            "wp8_e8_7_mini_e8_1_interval",
            main,
            "abstain_low.E8.7_mini.contrasts.E8.1.interval",
            "E8.7: the interval of E8.1 under the mid-size reader",
        ),
        (
            "wp8_e8_7f_gpt5_e8_1_interval",
            main,
            "abstain_low.E8.7f_gpt5.contrasts.E8.1.interval",
            "E8.7f: the interval of E8.1 under the frontier-size reader",
        ),
        (
            "wp8_e8_4_auc_p_gpt5",
            main,
            "abstain_low.E8.7f_gpt5.E8.4_validity.S1.paired_auc",
            "E8.4 on the frontier-size reader: AUC(P) in S1; one pair scored apart",
        ),
        (
            "e4_3_cells",
            "results/v2/wp4/record.json",
            "e4_3.cells_measurable",
            "E4.3's denominator: cells whose post-tool turns could be measured",
        ),
        (
            "e4_3_withheld",
            "results/v2/wp4/record.json",
            "e4_3.cells_produced_but_not_returned",
            "E4.3's count: cells that billed reasoning and returned none",
        ),
        (
            "wp2_e2_3_fpr_a_header_on",
            "results/v2/wp2/record.json",
            "scoring.e2_3_false_positive_rate_by_header_arm.header_on.rows.6.rate",
            "E2.3: the A view's false-positive rate, header on",
        ),
        (
            "wp2_e2_3_fpr_a_header_off",
            "results/v2/wp2/record.json",
            "scoring.e2_3_false_positive_rate_by_header_arm.header_off.rows.6.rate",
            "E2.3: the A view's false-positive rate, header off",
        ),
        (
            "wp2_e2_3_fpr_p_header_on",
            "results/v2/wp2/record.json",
            "scoring.e2_3_false_positive_rate_by_header_arm.header_on.rows.10.rate",
            "E2.3: the P view's false-positive rate, header on",
        ),
        (
            "wp2_e2_3_fpr_p_header_off",
            "results/v2/wp2/record.json",
            "scoring.e2_3_false_positive_rate_by_header_arm.header_off.rows.10.rate",
            "E2.3: the P view's false-positive rate, header off",
        ),
    ]
    return tuple(out)


FIGURES += _hosted()


MISSING = object()


def dig(value: Any, path: str) -> Any:
    """Walk a dotted path through mappings and list indices.

    A mapping key may itself contain a dot: WP8's estimands are keyed by their
    registered ids, "E8.1" and "E8.3p". So at each mapping the longest key that
    matches the head of the remaining path wins, rather than splitting blindly
    on every dot, which would send "confirmatory.E8.1.estimate" looking for a
    key called "E8". For keys without dots this is the same walk as before.
    """
    remaining = path
    while remaining:
        if isinstance(value, dict):
            matches = [
                key
                for key in value
                if remaining == key or remaining.startswith(key + ".")
            ]
            if not matches:
                return MISSING
            key = max(matches, key=len)
            value = value[key]
            remaining = remaining[len(key) :].lstrip(".")
        elif isinstance(value, list):
            part, _, rest = remaining.partition(".")
            if not part.isdigit() or int(part) >= len(value):
                return MISSING
            value = value[int(part)]
            remaining = rest
        else:
            return MISSING
    return value


def collect() -> dict[str, Any]:
    """Every figure, resolved against its record."""
    cache: dict[str, Any] = {}
    figures: list[dict[str, Any]] = []
    for identifier, record, path, what in FIGURES:
        if record not in cache:
            source = REPO_ROOT / record
            cache[record] = (
                json.loads(source.read_text(encoding="utf-8"))
                if source.is_file()
                else MISSING
            )
        loaded = cache[record]
        entry: dict[str, Any] = {
            "id": identifier,
            "what": what,
            "record": record,
            "path": path,
        }
        if loaded is MISSING:
            entry.update({"available": False, "why": "record does not exist yet"})
        else:
            value = dig(loaded, path)
            if value is MISSING:
                entry.update({"available": False, "why": "not in the record yet"})
            else:
                entry.update({"available": True, "value": value})
        figures.append(entry)
    return {
        "written_utc": utc_now(),
        "note": (
            "Every number the manuscript may quote, with the record and the "
            "path that produced it. Nothing here is typed by hand; a figure "
            "whose record has not been written yet is marked unavailable "
            "rather than omitted."
        ),
        "available": sum(1 for f in figures if f["available"]),
        "outstanding": [f["id"] for f in figures if not f["available"]],
        "figures": figures,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args(argv)

    built = collect()
    if args.check:
        if not args.out.is_file():
            print(f"{args.out} does not exist; run without --check", file=sys.stderr)
            return 1
        on_disk = json.loads(args.out.read_text(encoding="utf-8"))
        drifted = [
            figure["id"]
            for figure, stored in zip(
                built["figures"], on_disk.get("figures", []), strict=False
            )
            if canonical_json(figure) != canonical_json(stored)
        ]
        if drifted or len(built["figures"]) != len(on_disk.get("figures", [])):
            print(f"paper numbers have drifted: {drifted}", file=sys.stderr)
            return 1
        print(f"paper numbers match: {built['available']} available")
        return 0

    write_json_atomic(built, args.out)
    print(f"wrote {repo_relative(args.out)}", flush=True)
    for figure in built["figures"]:
        state = figure.get("value") if figure["available"] else "—"
        print(f"  {figure['id']:34} {state}", flush=True)
    if built["outstanding"]:
        print(f"\noutstanding: {', '.join(built['outstanding'])}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
