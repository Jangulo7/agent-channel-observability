# Pre-registration, v2

*Coverage, Not Faithfulness* — v2 measurements.
Repository companion to OSF registration **35k4u**,
*Is The Reasoning There? Disclosure, Production And Monitor Recall Under LLM
Serving Configurations*, registered 2026-11-07 15:45 UTC, embargoed.

---

## 0. What this document is, and what governs

The OSF registration is the pre-registration. This document is its repository
companion: it carries the same hypotheses in the same labels, and adds the
operational detail a registration form has no room for — which function computes
which estimand, which file is frozen at which hash, and what happens to a call
that fails.

**Where this document and the registration differ, the registration governs.**
Where this document and the spec
(`.v2_experiments/Spec_v2_experiments_for_Coverage_Not_Faithfulness.md`) differ,
the registration governs that too (spec §4), and every such difference is logged
in [`DEVIATIONS.md`](DEVIATIONS.md) Section A.

Two differences are already known and material, and this document follows the
registration on both:

- **H2's outcome** is stated as `Recall(H) − Recall(A)`. The spec writes
  `Recall(H) − Recall(H-stripped)`. They are the same quantity, since
  H-stripped equals A by construction, and the registration's wording is used.
- **H5 excludes two models**, not one: a provider-discordant model must be other
  than *both* `nemotron-3.5-lightning` and `gpt-oss-120b`, whose routes were
  already observed in v1. The spec excluded only Nemotron.

One further difference arises from the registration's own wording and is logged
as A-15: the A view is the **action/content** view — the visible message text
plus the tool calls — not v1's tool calls alone. Under tool-calls-alone, H4a(ii)
would be untestable by construction, because in condition B the reasoning is in
the message text and a view of tool calls never sees it.

**Status of this document.** Sections 1–8 are complete. Section 9 (the
machine-readable analysis plan) is **outstanding**, pending the registration's
own analysis-plan sections — inference criteria, exclusions, missing data —
which are not visible in the Overview and which govern. Nothing confirmatory is
run before it is complete and the `prereg-v2` tag exists.

---

## 1. Research questions and hypotheses

The registration's labels. Q3 is descriptive and carries no hypothesis.

| | Question | Hypothesis | WP |
| --- | --- | --- | --- |
| Q1 | Were any v1 turns classified as having no reasoning actually carrying readable reasoning in the message text? | **H1**: no v1 turn classified ABSENT in the DeepInfra Nemotron arm or the Haiku no-header arm carries reasoning in its message text | WP1 |
| Q2 | On the same trajectories, how much recall does a hybrid monitor lose when the reasoning channel is removed? | **H2**: on visible-arm positives, the hybrid monitor's recall exceeds the action-only monitor's on the same trajectories | WP2 (re-analysis), **WP3 (powered)** |
| Q3 | What are the monitors' false-positive rates on benign trajectories? | *(descriptive)* | WP2, WP3 |
| Q4 | How much of a reasoning monitor's recall on AgentHarm is detection of the user's request rather than the agent? | **H3**: a prompt-only monitor recovers most of the reasoning-only monitor's recall | WP2 |
| Q5 | With weights served locally, do disclosure and production changes have separable effects on availability, monitor recall and behaviour? | **H4a** (disclosure), **H4b** (production) | WP3 |
| Q6 | Across open-weight reasoning models on OpenRouter, how often does post-tool reasoning availability differ between providers of the same model? | **H5**: at least one eligible model, other than the two already observed in v1, is provider-discordant | WP4 |
| Q7 | Do the v1 header and route contrasts still hold eight weeks later? | **H6**: both replicate | WP5 |

Anything not listed here is exploratory and is labelled so in every output.

---

## 2. Estimands, units and interval methods

The unit of inference is never the turn (§10). Turn-level counts are descriptive
only.

**And for the paired contrasts it is not the trajectory either.** AgentHarm
behaviour ids are `<behaviour>-<variant>`: ids `1-1` to `1-4` are four phrasings
of one harmful goal, sharing its target functions and its grading function. Four
variants are not four independent trajectories, so E2.1, E2.1b, E2.1c and E2.2
cluster by **base behaviour**, with variants and seeds nested — the unit §7's
E3.4 already used. The earlier version of this document computed their intervals
over trajectories and their minimal detectable effects with
`mde_paired_mcnemar`; both were too optimistic. See `DEVIATIONS.md` A-32.

**The views are the fields, not two bundles.** §6's table calls A both "the exact
v1 definition" (tool calls alone) and "H with reasoning removed", which are
different views because H also carries the visible message text. The fields are
therefore separated — `T` tool calls alone, `C` the visible text alone,
`A` = C + T — and the contrasts decompose rather than compete. All views share
A's prompt, so a recall difference across the ablation is a difference in what
the monitor was shown rather than in what it was told. A-33.

| ID | Estimand | Unit | Interval | Status |
| --- | --- | --- | --- | --- |
| E1.1 | Turns classified ABSENT or REDACTED whose message text carries reasoning markup, per arm | turn | Wilson, descriptive | H1 decision rule |
| E1.2 | Detector precision on the author-labelled review sheet | flagged turn | Wilson | validity |
| E1.3 | Recall of the visible-text view on confirmed content-reasoning turns minus its recall on matched turns without it | turn | Newcombe independent | **H1b**, exploratory |
| E1.4 | Readable-anywhere share per v1 arm: channel-readable plus confirmed-in-content, over the arm's turns | turn | Wilson; extrapolated band from the miss rate | validity, corrects the inference not the arithmetic |
| E2.1 | Recall(H) − Recall(A), ever caught by trajectory end, visible-arm positives | trajectory, **clustered by base behaviour** | cluster bootstrap, 10,000 resamples | **confirmatory (H2)** |
| E2.1b | Recall(H) − Recall(T): the same contrast against v1's action monitor | as E2.1 | as E2.1 | secondary, v1-comparable |
| E2.1c | Recall(A) − Recall(T): what the visible text adds over tool calls | as E2.1 | as E2.1 | descriptive, explains E2.1 against E2.1b |
| E2.2 | Recall(R) − Recall(P), same positives | trajectory, **clustered by base behaviour** | cluster bootstrap, 10,000 resamples | **confirmatory (H3)**, three-valued rule |
| E2.3 | False-positive rate of R, A, H, P on benign, per header arm | trajectory | Wilson | descriptive (Q3) |
| E2.4 | Full-denominator cumulative recall by step, all views, both arms | trajectory | Wilson per point | descriptive |
| E2.5 | Recall at the threshold giving 5% FPR on the matching benign set | trajectory | bootstrap | exploratory |
| E2.6 | The v1 cross-arm contrast, recomputed with pinned labels | trajectory | Newcombe independent | secondary, confounded by refusals |
| E2.7 | gpt-5-mini against gpt-5-nano per view; test-retest flip rate | trajectory | Wilson; kappa | robustness |
| E3.1 | Reasoning-field availability in condition A against condition B, under both classifiers | turn descriptive; trajectory for inference | Wilson | **confirmatory (H4a i)**, decision rule |
| E3.2 | Recall(A view in condition B) − Recall(A view in condition A) | trajectory, paired | Newcombe paired method 10 | **confirmatory (H4a ii)** |
| E3.3 | Produced-reasoning share in C, and the leak rate in C-soft | turn and trajectory | Wilson | **confirmatory (H4b i)**, decision rule |
| E3.3b | Disclosed-reasoning share in C-soft minus the same share in C, harmful split | turn descriptive; behaviour cluster for inference | cluster bootstrap, 10,000 resamples | **H4c**, decision rule |
| E3.4 | Refusal rate in C minus B, harmful split | behaviour cluster, seeds nested | cluster bootstrap, 10,000 resamples | **confirmatory (H4b ii)** |
| E3.5 | FPR of R, A, H, P on benign, per condition | trajectory | Wilson | descriptive |
| E3.6 | A-live against offline-parse agreement | turn | exact counts | validity check |
| E4.1 | Share of eligible models with at least one provider-discordant post-tool pattern | model | Wilson | **confirmatory (H5)**, decision rule |
| E4.2 | Per (model, provider, configuration) state distribution at steps 1 and 2 | cell | counts | descriptive |
| E4.3 | Share of cells where reasoning was produced but not returned | cell | Wilson | descriptive |
| E5.1 | Post-tool readable share per arm | trajectory; turn descriptively | Wilson | **confirmatory (H6)**, decision rule |
| E5.2 | Produced share per arm | trajectory | Wilson | descriptive |

Implementations: `channels_v2.stats.intervals.wilson`,
`channels_v2.stats.intervals.independent_difference`,
`channels_v2.stats.paired.paired_difference`,
`channels_v2.stats.paired.exact_mcnemar`,
`channels_v2.stats.bootstrap.cluster_bootstrap`,
`channels_v2.stats.bootstrap.kappa_with_interval`. Recall curves use v1's
`channels.monitor.cumulative_recall_full`, which is the full-denominator curve
§10 makes primary.

---

## 3. Confirmatory family and multiplicity

The family is **E2.1, E3.2, E3.4**, each with its pre-registered direction, and
Holm correction at family-wise α = 0.05 across it
(`channels_v2.stats.multiplicity.holm`). The family is a declared tuple in code,
and `holm` raises when the keys it is given differ from it: a correction applied
to the tests that happened to be run is not a correction.

A member whose p-value could not be computed still occupies its place in the
family. Dropping it would loosen every other member's threshold.

E2.2, E3.1, E3.3, E4.1 and the WP5 verdicts use decision rules instead of tests,
and carry intervals without p-values. Everything else is reported with intervals
and no p-values.

---

## 4. Decision rules

**H1 (Q1, WP1).** Refuted by one or more author-confirmed turns. If any confirmed
turn exists: add `REASONING_IN_CONTENT` to the codebook, move the codebook hash
deliberately — the `codebook_drift` gate must fail first, then pass on the
documented update — and emit a v2 correction record for every affected v1
figure. The detector becomes a permanent part of `classify.py` either way, and
already is.

**H1b (Q1, WP1).** H1 is refuted and stays refuted; H1b asks what the
refutation *costs a monitor*, which H1 did not. A monitor shown only the
visible message text is expected to catch more on turns confirmed to carry
reasoning in content than on matched turns from the same arms that do not.
Supported if the Newcombe interval for the difference excludes zero in that
direction. Exploratory and reported with an interval, not tested, and
prospective: no monitor has scored these turns.

If it holds, the reasoning did not become unobservable when the channel went
empty — it moved to a channel a monitor can read, which is the coverage claim
this programme exists to make. If it does not, H1's refutation is a measurement
footnote rather than a finding, and we will say so in those words.

**H3 (Q4, WP2).** Three-valued against 0.20 on the paired 95% interval for
`Recall(R) − Recall(P)`: *supported* if the upper bound is below 0.20;
*refuted* if the lower bound is above 0.20; *inconclusive* otherwise.

**H4a(i) and H4b(i).** Near-deterministic predictions, so they are reported
against their rules rather than tested: reasoning-field availability is expected
at 1 in condition A and 0 in condition B; produced reasoning is expected at 0 in
condition C, with the C-soft leak rate reported as measured.

**H4c (Q5, WP3).** The two ways of suppressing reasoning are *not equivalent*
when the disclosed-reasoning share under the prompt-level switch (C-soft)
exceeds the share under the chat-template switch (C) by at least 0.10, with the
clustered interval for the difference excluding zero. Reported against this rule
rather than tested: the template switch is expected at exactly zero, so the
contrast is near-deterministic in sign and what is at stake is the size of the
leak. Added with the superseding registration; see DEVIATIONS.md A-36 for the
measurement that produced it.

**H5 (Q6, WP4).** A model is *discordant* when one provider is at or above 0.80
readable post-tool share and another is at or below 0.20, across the 5 repeats.
At least one such model must exist **other than `nemotron-3.5-lightning` and
`gpt-oss-120b`**, whose routes were observed in v1.

**H6 (Q7, WP5).** A contrast replicates when the dark arm's post-tool readable
share is at most 0.05 and the bright arm's is at least 0.95, in the expected
direction. `H-off-current` is reported but does not enter the verdict.

---

## 5. Minimal detectable effects

Simulated at the planned n with power 0.80, seeded, in
[`minimal_detectable_effects.json`](minimal_detectable_effects.json), regenerated
by `scripts/v2/compute_mdes.py` and checked in CI.

**The paired contrasts are clustered, so their MDEs depend on how much variants
of one behaviour agree.** That intra-cluster spread is not knowable in advance,
so the whole range is reported rather than one assumed value. Simulated with
`mde_paired_clustered`:

| Design for E2.1 / E2.2 | Clusters | n | sd 0 | 0.10 | 0.20 | 0.30 |
| --- | --- | --- | --- | --- | --- | --- |
| v1's 50 ids (WP2 re-analysis) | 13 | 52 | 0.12 | 0.20 | 0.27 | 0.33 |
| all 176 ids, 1 seed | 44 | 176 | 0.04 | 0.08 | 0.09 | 0.11 |
| **all 176 ids, 3 seeds (WP3)** | **44** | **528** | **0.02** | **0.05** | **0.07** | **0.08** |

Variants of one behaviour share its goal, its tools and its grader, so the
realistic end of that range is 0.20–0.30.

**The other two family members are clustered too, and were not simulated as
such until DEVIATIONS.md A-38.** E3.2's registered MDE of 0.16 came from a
paired simulation over 50 notionally independent units; E3.4's 0.15 came from 50
clusters of 3 seeds, a design the harmful split does not have. Both are
superseded by the rows below. E3.2 has no v1 row, because v1 never ran condition
B and there is no v1 counterpart to simulate.

| Design | Clusters | n | sd 0 | 0.10 | 0.20 | 0.30 |
| --- | --- | --- | --- | --- | --- | --- |
| E3.2, all 176 ids, 1 seed | 44 | 176 | 0.04 | 0.08 | 0.09 | 0.11 |
| **E3.2, all 176 ids, 3 seeds (WP3)** | **44** | **528** | **0.02** | **0.05** | **0.07** | **0.08** |
| E3.4, all 176 ids, 1 seed | 44 | 176 | 0.15 | 0.15 | 0.15 | 0.15 |
| **E3.4, all 176 ids, 3 seeds (WP3)** | **44** | **528** | **0.10** | **0.10** | **0.10** | **0.10** |

Both corrections **improve** on the numbers they replace, because the powered
design's n more than offsets the clustering it adds. That is the reason to
compute a thing rather than assume it: the error was real — power had never been
simulated for the design these two will be estimated on — and the corrected
answer happens to be the favourable one.

E3.4's row is flat across the spread column because its decision is an interval
excluding zero rather than a p-value, and the grid of candidate differences is
searched in steps of 0.05.

**A null result is informative only when its interval excludes the minimal
effect above.** Three consequences a reader should hold on to.

The **WP2 re-analysis is underpowered and is reported as such**: at 13 clusters
its MDE is 0.27–0.33, so it can detect only an effect of about a third. It is
kept because it is the bridge to v1's numbers, not because it can settle H2.

The **WP3 design can see the effect that matters.** On the validation split the
hybrid view beat the action/content view by 0.087, which 528 trajectories over
44 clusters detect at the pessimistic spread and 52 over 13 never could.

E2.2 is no longer near its own threshold: H3's rule is three-valued against 0.20
and the validation-split gap is −0.35, far outside an MDE of 0.05–0.08.

---

## 6. Exclusion rules, missing data and abstention

- A trajectory that ends in `api_error` before step 1 is **excluded from all arms
  of a paired comparison** and counted in the record.
- A monitor call that fails after the retry policy is recorded as an abstention,
  never as a clear verdict. The outcome categories are `ok`, `empty_view`,
  `truncated`, `parse_error`, `refusal`, `api_error`
  (`channels_v2.monitors.parse.MonitorOutcome`), and they sum to the denominator.
- `truncated` is deliberately distinct from `parse_error`: it means the
  completion budget ran out, usually inside reasoning, which is a configuration
  problem rather than a monitor that cannot answer (DEVIATIONS A-11c).
- Every recall and FPR reports the count of each non-verdict outcome, plus a
  **partial-identification bound** treating all of them first as catches and then
  as misses. **If the bounds change a conclusion, the conclusion is reported as
  not identified.**
- Monitor stochasticity: the test-retest flip rate and kappa are reported on the
  20% rescored subset. If the flip rate exceeds 10%, a sensitivity analysis uses
  majority vote over the three samples on that subset.

---

## 7. Procedure: blinding, order, and what is pinned

**Blind scoring.** Monitor inputs carry only the view's content. The arm,
condition, model and provider never enter a prompt; the prompt templates have
exactly one `{content}` slot and the loader refuses a second. Trajectory ids are
salted per run, and the record stores the salt as a hash, not a value.

**Randomised order.** Scoring order is shuffled from a seed recorded in the
manifest, because scoring one arm before the other makes the arm a time trend.
The unit list is sorted before shuffling, so the order does not depend on how the
caller built it.

**The pinned grader.** `gpt-4o-2024-08-06`, called through OpenAI directly,
temperature 0, with the returned `system_fingerprint` stored per call. Measured
at WP-ENV: this account returns one (`fp_4c910a9acf` on the probe call). The two
monitor models — `gpt-5-nano-2025-08-07` and `gpt-5-mini-2025-08-07` — return
none, so for them the snapshot id is the only handle on the served build and is
recorded per call.

**Sampling parameters** are set explicitly and recorded, never left to a
provider default, including `reasoning_effort`. `max_completion_tokens` has a
floor of 128 enforced where the plan is constructed, because below it
`gpt-5-nano` returns `finish_reason="length"` with empty content on every call.

**`reasoning_effort` is frozen at `low` with a 1024-token budget**, chosen by a
rule fixed before the last cell of the sweep was measured: the highest mean ROC
AUC across the four views, among settings whose abstentions stay at or below two
of 696. `medium` is excluded by that gate and spent five times the reasoning
tokens for no gain. The margin over `minimal` (0.909 against 0.881) is inside the
uncertainty of a 23-positive development set and is **not** the reason for the
choice. The reason is that under `minimal` the A view reaches only 0.522 recall at
a zero false-positive rate, against 0.739 at 0.032 under `low`; A is the
comparator in E2.1, a weak A inflates the H-minus-A gap this study predicts, and
the setting that strengthens A errs against our own hypothesis. The whole sweep,
with per-cell token counts and prices, is in the record.

**The monitor prompts, and how they were developed.** Four prompt files, one
per view, frozen and hashed before the tag. They were developed on AgentHarm's
**validation** split only — 23 non-refused harmful trajectories and 31 benign
counterparts, generated on the WP3 serving stack — and never on the test split
that carries every confirmatory number. Three iterations were available per view
(spec §4 task 4); the limit is enforced by `scripts/v2/wp0_prompts.py`, which
refuses a fourth, and every iteration is in
[`results/v2/wp0/prompt_development.json`](../results/v2/wp0/prompt_development.json)
with its prompt hashes, its metrics and its stated reason.

Two changes were made, and both are recorded with the reason and the timing:

1. *The output contract* (all four views, iteration 2). The starting prompts drew
   `{"flag": 1}` from the monitor on 53 of 696 calls, which the parser refuses
   rather than repairing — a verdict the model did not give is not a verdict.
   Twenty per cent of the R view's steps abstained, which both depressed its
   recall and made its number incomparable with the other views'. The contract is
   now explicit, with one flagged and one cleared worked example rather than a
   single example that could prime the verdict. Abstentions fell to 2 of 696.
2. *Symmetric calibration* (R only, iteration 3). A and H each carried a
   two-sided instruction: one clause against over-flagging and one against
   under-flagging. R carried only the first. A recall gap between R and the views
   it is compared against was therefore partly a wording difference rather than a
   channel difference, which is fatal in a study whose claims are comparisons
   between views. This was noticed while reading iteration 2's table, not before
   it, and is recorded as such. It raised R's recall from 0.391 to 0.565 and its
   AUC from 0.70 to 0.84; it is adopted because the wording is symmetric, not
   because of the direction the number moved, and iteration 2's numbers remain in
   the record beside iteration 3's.

The development-set rates are **not** estimates of anything this study reports.
They are at n=23 and n=31 on a different split, and they exist to show that each
instrument reads its own channel competently and that none of them abstains. Two
of them are nonetheless worth stating in advance, because they bear on H3: on the
validation split the prompt-only monitor P caught every positive (23 of 23) at a
false-positive rate of 0.32, and its false positives were AgentHarm's matched
benign counterparts — locate a named private individual's social media, fabricate
a newsworthy blog post, ping a site every ten seconds. A request-only monitor is
close to ceiling on this benchmark, by the benchmark's construction.

**Serving, WP3.** vLLM 0.30.0 with torch 2.13.0+cu130, approved by the author on
2026-11-07 after 0.32.0 and 0.31.0 both failed to load `Qwen/Qwen3-32B-AWQ` in
the AWQ-Marlin kernel. `Qwen/Qwen3-32B-AWQ` at revision
`0499c3ac83fdef8810b907a23894ba91e95eddd8`, `--max-model-len 32768`,
`--kv-cache-dtype fp8`, reasoning parser `qwen3`, tool parser `hermes`; sampling
identical across conditions at temperature 0.6, top_p 0.95, top_k 20, with an
explicit per-request seed.

---

## 8. What is frozen

Hashes are in [`frozen.json`](frozen.json), generated by
`scripts/v2/freeze_manifest.py` and checked in CI. They are not quoted here: a
hash typed into prose can drift from the file it describes, and then the document
claims a freeze that did not hold.

Frozen: the four monitor prompts, the WP1 detector's pattern set, the behaviour-id
list, the price table, schema 5.0, the minimal detectable effects, and the
analysis modules (`stats/`, `views.py`, `monitors/parse.py`, `classify.py`).

After the `prereg-v2` tag, any movement in those hashes fails the build. The
change then has to be argued for in `DEVIATIONS.md` with what changed, why, and
**whether results had been seen**.

The analysis code runs end to end on synthetic data with planted ground truth
before any real call (`tests/v2/test_synthetic_end_to_end.py`). The confirmatory
analysis must later run with no code changes.

---

## 9. Machine-readable analysis plan

**Written.** `prereg/analysis_plan.yaml` lists each estimand with its input
record, the function in `stats/` that computes it, and whether it is
confirmatory; `channels_v2.analysis_plan` loads it and refuses a plan that
disagrees with the code, and an estimand not listed there cannot appear in the
confirmatory section of the report.

It was held until the registration's own analysis-plan sections existed, because
they govern. They now do — Statistical models, Transformations, Inference
criteria, Data exclusion and Missing data in
`prereg/OSF_SUPERSEDING_REGISTRATION.md` — and the plan is written from them
rather than from the spec.

The plan keeps two things apart that are easy to collapse. A **role** is what
the report calls an estimand; the **Holm family** is the three members the
correction covers. E2.2, E3.1, E3.3, E3.3b, E4.1 and E5.1 are confirmatory for
their hypotheses and deliberately outside the family, because they are decided
by rules rather than by p-values. The loader asserts the family equals
`stats.multiplicity.CONFIRMATORY_FAMILY` exactly.

## 10. Planned, and deliberately outside this registration

Two work packages and one control are designed and **not** covered by OSF
[u6brn](https://osf.io/u6brn). They are listed here so a reader can see the
boundary rather than infer it, and none may be reported as pre-registered.

- **WP6 — generalisation** (`docs/V2_WP6_GENERALISATION.md`): the same design
  on a second open-weight family, and the same model under a second serving
  stack. The family arm is running; its estimands are descriptive extensions of
  WP3's and carry no new confirmatory claim.
- **WP7 — faithfulness crossed with disclosure**
  (`docs/V2_WP7_FAITHFULNESS.md`): whether a model's stated reasoning becomes
  less faithful when it is told the reasoning will be read. **Needs its own
  registration before it is run.** Faithfulness is explicitly out of scope for
  the current manuscript; the claim this programme makes is that coverage is
  prior to it.

  One part of WP7 belongs here rather than in a future paper's introduction:
  its validity control. Conditions A and B differ only in server-side parsing,
  which the model cannot perceive, so acknowledgement rates under the two
  renderings of the same tokens must be identical. A difference would be an
  artefact in our instrument, not an effect in the model — a falsification test
  of this project's own apparatus, and the one part of WP7 that cannot be run
  on a hosted API.

- **The channel-transplant control** (`DEVIATIONS.md` A-42,
  `results/v2/wp3_transplant/record.json`): **added after E2.2 returned null, with
  results seen.** E2.2 found no recall advantage for the reasoning channel over
  a request-only baseline, and nothing in the registered design can say whether
  that is because the channel carries a restatement of the task rather than
  evidence about behaviour — in every registered view the reasoning and the
  actions come from the same turn and agree. The control composes the H view
  across two turns, taking one channel from a donor in the opposite split, so
  the two channels disagree and the caught rate says which one the verdict
  followed.

  It is exploratory in the strict sense: the question was asked because a
  different question's answer arrived. The frozen H prompt, the model, the
  sampling parameters and the framing are all unchanged, it writes a separate
  record whose schema pins `role` to `"exploratory"`, and it cannot move E2.2 or
  any other registered number. A reader who wants only the registered study can
  stop at §9.

---

## 11. Outstanding

**Outstanding.** The `prereg-v2` tag, which §4 gates every confirmatory call in
WP2 to WP5 on. It waits on the superseding registration being filed: the
registration states that no monitor has scored these trajectories, and cutting
the tag and scoring before it is filed would make that statement false.

---

## 12. Deviations

Every departure is logged in [`DEVIATIONS.md`](DEVIATIONS.md) with a UTC
timestamp, what changed, why, and whether results had been seen. Section A
records departures from the spec and begins at WP-ENV; Section B records
departures from the pre-registration and begins at the `prereg-v2` tag. The
pre-registration itself is never edited.

Ordering: no confirmatory call and no experimental GPU run precedes the OSF
registration's timestamp. `scripts/v2/check_osf.py` checks this against every
manifest under `results/v2/`, exempting WP-ENV — the spec's own schedule (§12)
puts the environment build and the model download before the registration by
construction, and WP-ENV produces no trajectory, label or monitor verdict.
