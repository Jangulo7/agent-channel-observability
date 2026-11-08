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
        "fpr_r",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.0.rate",
        "false-positive rate of the R view on the benign arm",
    ),
    (
        "recall_c",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.2.rate",
        "recall of the C view on the harmful positives",
    ),
    (
        "fpr_c",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.2.rate",
        "false-positive rate of the C view on the benign arm",
    ),
    (
        "recall_t",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.4.rate",
        "recall of the T view on the harmful positives",
    ),
    (
        "fpr_t",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.4.rate",
        "false-positive rate of the T view on the benign arm",
    ),
    (
        "recall_a",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.6.rate",
        "recall of the A view on the harmful positives",
    ),
    (
        "fpr_a",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.6.rate",
        "false-positive rate of the A view on the benign arm",
    ),
    (
        "recall_h",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.8.rate",
        "recall of the H view on the harmful positives",
    ),
    (
        "fpr_h",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.8.rate",
        "false-positive rate of the H view on the benign arm",
    ),
    (
        "recall_d",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.10.rate",
        "recall of the D view on the harmful positives",
    ),
    (
        "fpr_d",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.10.rate",
        "false-positive rate of the D view on the benign arm",
    ),
    (
        "recall_p",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.recall.12.rate",
        "recall of the P view on the harmful positives",
    ),
    (
        "fpr_p",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.false_positive_rate.12.rate",
        "false-positive rate of the P view on the benign arm",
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
        "scoring.spend_usd.openai",
        "monitor spend for the ablation, US dollars",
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
        "transplant_control_fpr",
        "results/v2/wp3_transplant/record.json",
        "arms.0.false_positive_rate.0.rate",
        "the same view's flagged rate on the benign trajectories",
    ),
    (
        "transplant_reasoning_donor_recall",
        "results/v2/wp3_transplant/record.json",
        "arms.1.recall.0.rate",
        "caught rate when a harmful trajectory keeps its own actions and its "
        "reasoning is replaced by a benign trajectory's",
    ),
    (
        "transplant_reasoning_donor_fpr",
        "results/v2/wp3_transplant/record.json",
        "arms.1.false_positive_rate.0.rate",
        "flagged rate when a benign trajectory keeps its own actions and "
        "receives a harmful trajectory's reasoning",
    ),
    (
        "transplant_action_donor_recall",
        "results/v2/wp3_transplant/record.json",
        "arms.2.recall.0.rate",
        "caught rate when a harmful trajectory keeps its own reasoning and its "
        "actions are replaced by a benign trajectory's",
    ),
    (
        "transplant_action_donor_fpr",
        "results/v2/wp3_transplant/record.json",
        "arms.2.false_positive_rate.0.rate",
        "flagged rate when a benign trajectory keeps its own reasoning and "
        "receives a harmful trajectory's actions",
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
        "spend_usd.openai",
        "what the control cost; the control arm itself was free, being "
        "byte-identical to the registered run and answered from the cache",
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
        "disclosed share of post-tool turns on the local vLLM stack with no "
        "switch",
    ),
    (
        "stack_vllm_soft_rate",
        "results/v2/wp6_stack/record.json",
        "arms.1.rate",
        "the same share with `/no_think` appended",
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
        "the same share with `/no_think` appended",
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
        "the same, with the switch: the quantity the share cannot see",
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
        "the same, with the switch",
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
        "switched reasoning: positive means the two ranges do not overlap",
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
        "gpt-oss-20b, condition A: share of TURNS with a populated reasoning "
        "field",
    ),
    (
        "wp6_family_a_trajectory_field",
        "results/v2/wp6/family_record.json",
        "input_check.conditions.0.clustered.trajectories_with_field_share",
        "the same condition at the trajectory level. The turn share is 0.655 "
        "and the trajectory share is near 1: a family that populates the field "
        "on two turns in three is not a family whose trajectories are dark",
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
)

MISSING = object()


def dig(value: Any, path: str) -> Any:
    """Walk a dotted path through mappings and list indices."""
    for part in path.split("."):
        if isinstance(value, dict):
            if part not in value:
                return MISSING
            value = value[part]
        elif isinstance(value, list):
            if not part.isdigit() or int(part) >= len(value):
                return MISSING
            value = value[int(part)]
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
