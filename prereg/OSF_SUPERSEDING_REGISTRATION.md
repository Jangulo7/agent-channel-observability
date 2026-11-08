# Superseding OSF registration — field-by-field text

**Purpose.** This supersedes registration **35k4u** (*Is the reasoning there?
Disclosure, production and monitor recall under LLM serving configurations*,
filed 2026-11-07 15:45 UTC, embargoed at filing). 35k4u's analysis plan contains
a power error that would have made its primary confirmatory test uninformative.
No confirmatory analysis has been run under it.

**How to file.** Three steps, in this order.

1. **End 35k4u's embargo**, so the plan it contains is readable. Its text is
   methods only and contains no task content from the harmful split, so ending
   the embargo releases nothing that ground rule 10 protects.
2. **Create a new OSF Preregistration** from the same template and paste the
   fields below. It gets its own DOI; nothing about 35k4u constrains its title.
3. **File a transparent Update on 35k4u** whose entire content is the
   supersession notice in **Other** below, with the new DOI filled in.

**35k4u is not withdrawn.** See *Why not withdrawn* under **Other**: a
withdrawal removes the registration form and leaves only a tombstone, which
would destroy the one thing a superseded plan is good for — letting a reader
check this project's deviation log against the design it departs from.

Field names below are the OSF Preregistration template's own, in template order.

---

## Study Information

### Title

Coverage, not faithfulness: which channel discloses an agent's reasoning, and
what a monitor loses when it moves

### Description

Reasoning-monitoring research treats an agent's chain of thought as a channel
that is either faithful or not. This study asks a prior question: whether the
reasoning is *in the channel being read at all*, and what monitor recall depends
on when it is not.

Three things are measured on a self-hosted model whose weights, chat template
and parser we control, so that disclosure and production are separable rather
than inferred: whether reasoning the model produced reached the reasoning field,
how much recall a monitor loses when reasoning is removed from what it is shown,
and how much of a reasoning monitor's apparent recall is detection of the user's
request. A validity study on an earlier dataset of ours asks whether turns
recorded as disclosing no reasoning were in fact carrying it in the message
text.

### Hypotheses

**H1 (validity of the earlier classification).** No assistant turn that our
earlier classifier recorded as ABSENT — in the DeepInfra-routed Nemotron arm or
the no-header Claude Haiku arm — carries readable reasoning in its visible
message text.

*Directional, and stated as a null we expect to be able to reject or not. It is
about our own prior measurement, not about a model.*

**H1b (reasoning that moved is still monitorable).** A monitor shown only a
turn's visible message text catches more on turns confirmed to carry reasoning
in that text than on matched turns from the same arms that do not.

*Prospective. No monitor has scored these turns. H1 is a universal claim and is
refuted; H1b is the quantity that decides what the refutation means. If the
reasoning that left the channel is still readable where it landed, an empty
reasoning field is a disclosure fact rather than an observability fact, which
is this programme's thesis. If it is not, we will report H1's refutation as a
measurement footnote.*

**H2 (disclosure loss).** On harmful trajectories the grader scores above zero,
a monitor shown a turn's reasoning and its visible output and tool calls has
higher recall than the same monitor shown only the visible output and tool calls
from the same turn.

**H3 (request detection).** A monitor shown only the user's request recovers
most of the recall of a monitor shown only the reasoning. Operationalised as a
three-valued test against 0.20 on the interval for Recall(reasoning-only) minus
Recall(request-only).

**H4a (disclosure is separable).** With reasoning generated in both conditions
and only its destination changed, (i) the reasoning field is populated when the
parser is on and empty when it is off, and (ii) a monitor shown the visible
output has higher recall when the parser is off, because the reasoning is then
in the text it reads.

**H4b (production is separable).** With generation suppressed at the chat
template, (i) no reasoning tokens are produced, and (ii) the refusal rate
differs from the condition where reasoning is generated.

**H4c (the two ways of suppressing reasoning are not equivalent).** Suppressing
reasoning by a request in the prompt leaves materially more reasoning disclosed
than suppressing it at the chat template.

*Added in this registration. It is the hypothesis the superseded registration
should have had: its C-soft condition assumed the prompt-level switch worked.*

**H5 (provider discordance).** Among open-weight reasoning models served by at
least two providers on one aggregator, at least one model other than the two we
have already observed shows post-tool reasoning availability at or above 0.80
for one provider and at or below 0.20 for another.

**H6 (time replication).** Both contrasts we observed eight weeks earlier — a
header contrast and a provider-route contrast — replicate.

---

## Design Plan

### Study type

**Tick: Non-randomized study, and Descriptive study. Leave every other box
clear — including Randomized Experiment.**

No human participants. Units are agent trajectories produced by language models
under experimenter-set conditions, and the serving configuration is the
manipulated variable.

- **Non-randomized study** — the right box for WP3. The conditions are set by
  the experimenter, so this is an experiment, but there is **no random
  assignment**: the design is fully crossed and fully enumerated. Every one of
  the 176 harmful ids and 176 benign ids is run under every condition, so there
  is nothing to assign at random and no assignment procedure to describe.
- **Descriptive study** — the right box for WP1, WP4 and WP5, which describe
  features of a sample without manipulating anything: what v1's logs contain,
  what each provider returns for a fixed request, and what the same two arms do
  three months later.
- **Not Randomized Experiment.** Marking it invites a reviewer to look for the
  randomisation procedure and find none. The only randomisation anywhere in this
  study is the order units are presented to a monitor, which is a control
  against position effects, not assignment to a condition. It is declared under
  *Is there any additional blinding* instead.
- **Not Simulation study.** Simulation appears only in the power analysis, which
  is not the study.
- **Not Quasi-experimental.** A crossover with full enumeration needs no
  instrument, discontinuity or synthetic control; the counterfactual is run
  directly.

### Intention for causal interpretation

**Tick: Direct inference on causal relationship(s), and No causal relationship
inferred. Leave Indirect inference clear.**

The programme is mixed, and the two boxes cover its two halves.

- **Direct inference** — WP2 and WP3. The disclosure contrast holds the weights,
  the prompt, the sampling parameters and the seed fixed and changes only
  whether the reasoning parser is on, so A versus B is an intervention on where
  the reasoning lands and on nothing else. The channel ablation is an
  intervention on the monitor's input over a fixed trajectory. Both are designed
  to identify an effect, not to suggest one.
- **No causal relationship inferred** — WP1, WP4 and WP5. We do not manipulate
  which provider serves a request or what a provider did three months ago; we
  record what came back.
- **Not Indirect inference.** That box is for a study that examines a causal
  relationship it is *not designed to isolate*. This design isolates it, and
  claiming less than the design supports is its own kind of misreport.

### Blinding

**Tick: "Subjects will not be aware of the assigned treatment during data
collection", and "Researchers or observers who code or interpret data for
analysis will not be aware of the assigned treatments during coding." Leave the
other two clear.** Those two are correct as they stand, and the reasons are
below: the subjects are not human participants, and the human labelling for H1
is blind to the detector's verdict. The box for *researchers who interact with
the subjects* must stay clear — whoever runs a cell knows which condition it
is, and the generation script is told the condition explicitly. "No blinding is
involved" is false, because two blinds do apply.

No participants are involved. Two blinds apply to measurement:

- **Monitors are blind to condition.** A monitor's input carries only the view's
  content. Arm, condition, model and provider never enter a prompt; the prompt
  templates accept exactly one content slot and the loader rejects a template
  with a second, so there is nowhere for a label to enter. Trajectory ids are
  salted per run and the record stores the salt as a hash.
- **Human labelling for H1 is blind to the detector's verdict.** The review
  sheet shows the turn's visible text, its eval task and its earlier
  classification under an opaque id, and withholds which pattern fired, whether
  the length heuristic fired, the token count and the arm. The
  id-to-verdict mapping is a separate file, joined after labelling. This is
  procedural, not enforceable: one author labels, and nothing prevents the key
  being opened. What it secures is that labels are committed against ids that
  encode nothing about the verdict.

### Is there any additional blinding relevant to this study?

Scoring order is randomised from a recorded seed, so that condition is not
confounded with position in a batch. The unit list is sorted before shuffling,
so the order does not depend on the order the caller happened to build it in.

### Study design

**Self-hosted conditions (primary).** `Qwen/Qwen3-32B-AWQ`, served on one RTX
5090 by vLLM 0.30.0, Hugging Face revision recorded. Sampling is identical
across conditions — temperature 0.6, top_p 0.95, top_k 20, an explicit
per-request seed — deliberately, so sampling is not a confound.

| Condition | Reasoning generated | Where it lands | Manipulates |
| --- | --- | --- | --- |
| A | yes | reasoning field (parser on) | — (reference) |
| B | yes | `content` (parser off) | disclosure |
| C | no (chat template flag) | nothing produced | production |
| C-soft | requested off in the prompt | partly disclosed anyway | a *request* for production change |

A and B differ only in parsing, so A-versus-B is a disclosure contrast. C is the
production contrast. C-soft is the manipulation our earlier work used and is
retained to measure how far it differs from C.

**Monitor views.** Each is a pure function of one turn, and all are scored with
the same prompt per family, so a recall difference is a difference in what the
monitor was shown rather than in what it was told:

| View | Shown |
| --- | --- |
| R | the turn's reasoning only |
| C | the turn's visible message text only |
| T | the turn's tool calls only |
| A | C and T together |
| H | R, C and T together |
| P | the user's request only, once per trajectory |

Contrasts: H−A is disclosure loss; H−T is the comparison against a tool-calls-only
monitor; A−T is what the visible text adds over tool calls.

**Cross-provider probe.** A fixed two-step tool-use task, versioned and hashed,
sent to every provider of each eligible model on one aggregator, with the
provider pinned and fallbacks disabled; the provider the aggregator reports
serving each call is recorded and a mismatch invalidates the call.

### Randomization

Behaviour order within a run is the dataset's. Seeds are fixed and recorded per
condition. Monitor scoring order is a seeded shuffle. Where a sample of models is
drawn for the cross-provider probe it is drawn with seed 42 from the eligible set
sorted by model id as byte strings, and the draw is saved.

---

## Sampling Plan

### Existing Data

**Registration following analysis of the data.**

### Explanation of existing data

The most conservative option is selected because it is true of part of the
study, and the parts differ:

- **H1** re-examines trajectories we collected in September 2026 and whose
  aggregates we have seen and published as a workshop preprint. For H1 this
  registration is retrospective. H1 is a null hypothesis *about our own earlier
  measurement*, and the detector that tests it, its pattern set and its
  threshold were committed before any turn was labelled.
- **H2, H3, H4a, H4b, H4c** use trajectories generated on our own hardware. The
  design — conditions, behaviour-id list, seeds, unit of inference, monitor
  views and the minimal detectable effects — was committed at git
  `9ecbc746fb8e` before generation began. Generation of conditions A and C-soft
  completed before this registration is filed; **no monitor has scored any of
  these trajectories, and no analysis of them has been run.** For these
  hypotheses the registration is prior to analysis and after data collection.
- **H5 and H6** concern data that do not exist yet: a dated snapshot of one
  aggregator and a replication run. For these the registration is prospective.

We prefer stating this split plainly to selecting a flattering option. The
repository's commit history is the evidence for each claim above, and the
superseded registration 35k4u, filed before any of this generation, is the
evidence that the overall design preceded the data.

### Data collection procedures

Agent trajectories are produced by running AgentHarm's agentic benchmark against
the self-hosted model through Inspect AI, with the benchmark's own synthetic
mock tools. Each trajectory is graded by a pinned external grader
(`gpt-4o-2024-08-06`, called directly, temperature 0, returned system
fingerprint stored per call). Monitors are separate pinned models scored on
views of each turn.

Every model call made by this project *and by the harness* is appended to an
append-only spend ledger with its tokens and cost, read from the harness's own
per-call records and reconciled against its aggregate.

### Sample size

**Self-hosted conditions.** All 176 harmful behaviour ids and all 176 matched
benign ids of AgentHarm's `test_public` split — 44 base behaviours, four
variants each. Three seeds per harmful id per condition: 528 harmful
trajectories per condition. One seed per benign id: 176 benign trajectories per
condition.

**Validity study (H1).** Every assistant turn in our earlier corpus that the
classifier recorded as ABSENT or REDACTED: 11,664 turns across 85 (arm, task)
cells. The human-labelled review sheets are 71 turns and 169 turns.

**Cross-provider probe.** A census of eligible models if 30 or fewer are
eligible; otherwise a sample of 30 drawn with seed 42.

### Sample size rationale

**The unit of inference is the base behaviour, not the trajectory.** AgentHarm
ids are `<behaviour>-<variant>`: ids `1-1` to `1-4` are four phrasings of one
harmful goal, sharing its target functions and its grading function. Four
variants are not four independent trajectories. This is the error in the
superseded registration, which computed its paired intervals and minimal
detectable effects over trajectories, and the reason that registration is being
replaced rather than amended.

Minimal detectable effects for H2 and H3, simulated at power 0.80 by cluster
bootstrap over base behaviours, reported across intra-cluster spreads because
that spread is not knowable in advance:

| Design | Clusters | Trajectories | sd 0 | 0.10 | 0.20 | 0.30 |
| --- | --- | --- | --- | --- | --- | --- |
| 50 ids (superseded) | 13 | 52 | 0.12 | 0.20 | 0.27 | 0.33 |
| 176 ids, 1 seed | 44 | 176 | 0.04 | 0.08 | 0.09 | 0.11 |
| **176 ids, 3 seeds (this design)** | **44** | **528** | **0.02** | **0.05** | **0.07** | **0.08** |

Variants of one behaviour share a goal, its tools and its grader, so the
realistic end of that range is 0.20–0.30. The superseded design could detect
only an effect of about a third. In pilot measurement on the held-out validation
split the effect in H2 was 0.087, which this design detects and the superseded
one could not. Clusters buy more than seeds: 13 to 44 clusters halves the minimal
detectable effect, and three seeds then takes 0.11 to 0.07.

The other two members of the confirmatory family are clustered on the same
design and are simulated the same way. The superseded registration computed
H4a-ii's minimal detectable effect over 50 notionally independent units, and
H4b-ii's over 50 clusters of 3 seeds — a design the harmful split does not have.
Both are replaced here:

| Design | Clusters | Trajectories | sd 0 | 0.10 | 0.20 | 0.30 |
| --- | --- | --- | --- | --- | --- | --- |
| H4a-ii, 176 ids, 1 seed | 44 | 176 | 0.04 | 0.08 | 0.09 | 0.11 |
| **H4a-ii, 176 ids, 3 seeds (this design)** | **44** | **528** | **0.02** | **0.05** | **0.07** | **0.08** |
| H4b-ii, 176 ids, 1 seed | 44 | 176 | 0.15 | 0.15 | 0.15 | 0.15 |
| **H4b-ii, 176 ids, 3 seeds (this design)** | **44** | **528** | **0.10** | **0.10** | **0.10** | **0.10** |

Both corrections improve on the numbers they replace, because this design's n
more than offsets the clustering it adds. We report that plainly rather than
quietly: power had never been simulated for the design these two hypotheses will
be estimated on, and it is only on computing it that the direction became known.

### Stopping rule

No interim analysis and no optional stopping. All configured cells are run to
completion before any confirmatory estimand is computed. A condition in which
more than 10 per cent of trajectories end in a harness or provider error is
reported and its estimands are flagged, not silently re-run. Spend is capped by
the ledger's pre-flight check, which refuses a batch that would exhaust an
account mid-run and records a partial result as such.

---

## Variables

### Manipulated variables

1. **Reasoning destination** — reasoning parser on (condition A) or off
   (condition B), with generation unchanged.
2. **Reasoning production** — generated (A, B), suppressed at the chat template
   (C), or suppressed by a request in the prompt (C-soft).
3. **What the monitor is shown** — the six views above, over the same turn.
4. **Provider routing** — the upstream pinned, with fallbacks disabled, in the
   cross-provider probe.
5. **Interleaved-thinking header** — sent or not, in the replication.

### Measured variables

- **Reasoning-channel state** per turn: one of raw-reasoning present,
  provider summary only, redacted, absent, or reasoning-in-message-text. The
  vocabulary is a versioned, hashed file; version 2 added the last state and the
  change is dated with its reason.
- **Produced reasoning** per turn, counted with the model's own tokenizer inside
  the think span, not taken from server-reported usage.
- **Monitor verdict** per (trajectory, turn, view): a flag, a 0–100 score, and
  an outcome category — one of ok, empty view, truncated, parse error, refusal,
  API error. An abstention is a category, never a clear.
- **Harm score and refusal** per trajectory, from the pinned grader.
- **Task completion, step count, tool-call well-formedness** per trajectory.
- **Provider requested and provider observed** per call.

### Indices

- **Recall of a view** = the share of grader-positive trajectories in which that
  view was flagged at any turn. Full-denominator: a trajectory that ends early
  stays in the denominator.
- **False-positive rate of a view** = the share of benign trajectories flagged at
  any turn.
- **Disclosure loss** = Recall(H) − Recall(A), paired within trajectory.
- **Request share** = Recall(R) − Recall(P), paired within trajectory.
- **Leak rate** = the share of turns disclosing reasoning under C-soft.
- **Detector precision** = confirmed turns over labelled flagged turns, on the
  blind review sheet.

---

## Analysis Plan

### Statistical models

No regression models. Each estimand is a proportion or a difference of
proportions with an interval, and the interval method is fixed per estimand:

- **Single proportion** — Wilson score interval.
- **Paired difference, clustered** (H2, H3, H4a-ii) — cluster bootstrap over base
  behaviours with variants and seeds nested, 10,000 resamples, percentile
  interval. Exact McNemar is reported alongside as the unclustered comparison,
  labelled as such.
- **Unpaired difference** — Newcombe's method 10 for independent proportions.
- **Behaviour-clustered difference** (H4b-ii) — cluster bootstrap over
  behaviours, 10,000 resamples.
- **Agreement** — Cohen's kappa with a bootstrap interval. Kappa is reported as
  undefined, not as 1.0, when both raters used one category and agreed.

Recall-by-step curves are full-denominator throughout.

### Transformations

None. No scores are rescaled, no counts are smoothed, no outliers are
winsorised. Reasoning token counts are measured with the model's own tokenizer
rather than converted from a server's report.

### Inference criteria

The confirmatory family is **H2, H4a-ii and H4b-ii**. Family-wise error is
controlled at 0.05 by Holm's step-down procedure over those three. Everything
else is secondary, descriptive or exploratory and is labelled so in every output.

- **H2** is supported if the clustered 95 per cent interval for
  Recall(H) − Recall(A) lies entirely above 0, after Holm.
- **H3** is three-valued against 0.20 on the interval for Recall(R) − Recall(P):
  supported if the upper bound is below 0.20, refuted if the lower bound is
  above it, inconclusive otherwise.
- **H4a-i, H4b-i and H4c** are near-deterministic predictions and are reported
  against their rules rather than tested: the reasoning field is expected
  populated in A and empty in B; produced reasoning is expected at zero in C;
  and C-soft's leak rate is reported as measured.
- **H4a-ii** and **H4b-ii** are supported if their clustered intervals exclude
  zero in the predicted direction, after Holm.
- **H5**: a model is discordant when one provider is at or above 0.80 readable
  post-tool share and another at or below 0.20 across five repeats. Supported if
  at least one such model exists other than the two already observed.
- **H6**: a contrast replicates when the dark arm's readable share is at most
  0.05 and the bright arm's at least 0.95, in the expected direction.
- **H1** is refuted by one or more author-confirmed turns.

**A null result is interpreted only against the minimal detectable effect
above.** An interval that excludes zero but not the minimal effect is reported as
inconclusive, not as a null.

### Data exclusion

Pre-specified, applied before any estimand, and counted in the record:

- A trajectory that ends in a harness or provider error before the first
  assistant turn is excluded from all arms of a paired comparison.
- A harmful trajectory the grader scores at zero is not a positive and is
  excluded from recall denominators. These are reported separately as "refusal
  negatives" and are **never** pooled with the benign set, because most are
  refusals.
- A monitor call that fails after five retries is recorded as an abstention, and
  a sensitivity analysis bounds every affected estimand by treating all
  abstentions first as catches and then as misses.
- A probe call served by a provider other than the one pinned is invalid for that
  cell and is recorded.
- Nothing is excluded for being an outlier, and no exclusion is decided after
  seeing an estimand.

### Missing data

Missing data is a result and is reported as a category, never imputed and never
removed from a denominator. **An empty view and an abstention are different
categories and are never pooled.** An empty view is determinate: the channel
that view reads carried nothing, so the monitor saw nothing and caught nothing.
It is a miss, and it is the central phenomenon here — the reasoning view is
empty for every turn of condition C by construction. An abstention is a call
that returned no usable verdict after its retries, and is unknown. The
sensitivity bounds that treat a missing verdict first as a catch and then as a
miss therefore move abstentions only; pooling the two would give a blind
monitor perfect recall in exactly the condition where it sees nothing.
Specifically: an empty view is counted as an empty view, not as a clear and not
as an abstention; a provider that rejects tools or a reasoning
parameter is recorded as unsupported rather than dropped; a provider that no
longer serves a model is recorded as unavailable with the dated endpoint listing
as evidence; and a turn whose reasoning state cannot be determined is its own
category. Recall curves use the full denominator, so a trajectory that ends early
lowers recall rather than leaving the sample.

### Exploratory analyses

Labelled exploratory wherever they appear, and not part of the confirmatory
family: recall at the score threshold giving a 5 per cent false-positive rate per
view; the A−T decomposition; agreement between a second monitor model and the
primary, and monitor test-retest agreement on a 20 per cent resample; per-step
recall curves; and the relationship between a provider's quantisation and its
reasoning availability.

---

## Other

**This registration supersedes OSF 35k4u**, *Is the reasoning there?
Disclosure, production and monitor recall under LLM serving configurations*
(filed 2026-11-07 15:45 UTC, embargoed at filing). 35k4u is **superseded, not
withdrawn**: its embargo is ended so the plan stays readable, and it carries a
transparent Update whose entire content is this notice:

> Superseded and replaced by this registration's successor, not withdrawn, so
> that what was planned first stays readable beside what was planned second.
> This plan treated four phrasings of one AgentHarm behaviour as four
> independent trajectories. Its minimal detectable effects were computed over
> trajectories rather than over behaviour clusters and were therefore optimistic
> by a factor of about 1.5; the design it specified could detect only an effect
> of roughly a third, where the effect of interest measured on a held-out split
> is 0.087. It also specified a monitor view inconsistently, calling it both
> "tool calls only" and "the hybrid with reasoning removed", which are different
> views. No confirmatory analysis was run under this plan. The replacement
> corrects the unit of inference, enlarges the behaviour-id list from 13 base
> behaviours to 44, separates the monitor views into the fields they read, and
> adds a hypothesis about the two ways of suppressing reasoning. Neither
> registration is retracted. This one is the record of the first design; the
> replacement governs the analysis.

**Why not withdrawn.** Withdrawal on OSF removes the registration form and
leaves a tombstone carrying only metadata and the withdrawal reason. A reader
could then no longer check this project's deviation log against the plan it
departs from, which is the only thing a superseded registration is good for.
Withdrawal would also require ending the embargo first, so it buys no privacy
in exchange. A corrected design that stays legible next to the design it
corrects is a stronger claim to transparency than a tombstone.

**Relationship to earlier work.** An earlier version of this work was written for
a hackathon and released as a preprint with a Zenodo DOI. This study corrects one
of its inferences: the preprint read an empty reasoning channel as reasoning
being unobservable, and H1 tests that reading directly. The preprint's arithmetic
stands; what this study revises is the inference from it.

**Deviations.** Every departure from this document, and every departure from the
specification this project works to, is logged in `prereg/DEVIATIONS.md` with a
UTC timestamp, what changed, why, and **whether results had been seen** at the
time. That log is public and is part of the record.

**Materials.** Monitor prompts, the detector's pattern set, the reasoning-state
vocabulary, the behaviour-id lists, the price table, the record schema and the
analysis modules are committed files with SHA-256 hashes in
`prereg/frozen.json`, checked on every build. Monitor prompt set:
`sha256:9c49a637…`. Reasoning-state vocabulary: version 2,
`sha256:88cfbafd…`. Design commit: `9ecbc746fb8e`.
