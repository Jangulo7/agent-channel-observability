# Execution audit — v2 experiment programme

**Date:** 2026-11-08
**Scope:** every v2 experiment whose record exists at the time of writing —
WP-ENV, WP0, WP1, WP2, WP3 (channel ablation, condition estimands,
multiplicity), the WP3 channel-transplant control (A-42), WP6 task 1 (second
model family) and WP6 task 2 (second serving stack, E6.1).
**Out of scope:** E2.7 (the stronger-monitor and test-retest robustness arm),
which was still running when this was written; its own checks are listed under
*Open items*. v1 is frozen (ground rule 1) and was not touched.

**Method.** Not a read-through. Every claim below was checked by running
something against the committed records and, where a check failed, by tracing
it to the line that produced it. Thirty-six mechanical checks were run in two
passes (denominators and internal arithmetic; provenance, freeze, power and
publication safety). Checks that survived as permanent tests are named against
each finding. Numbers quoted here come from `results/v2/paper_numbers.json`,
which `paper_numbers.py --check` holds to the records.

**Outcome.** Seven findings. Two of them would have put a false statement in
the paper; one was a missing safety guarantee; three were real but
non-falsifying gaps in reporting; one was latent. All seven are fixed, each
with a test that fails if it returns. Eleven further hypotheses about possible
errors were checked and cleared with evidence, and are listed so that a reader
can see what was looked for and not found.

---

## Findings

### 1. E2.2 was reported as a null, and as better powered than it is — HIGH

**What was claimed.** `RESEARCH_LOG.md` said of E2.2 (`Recall(R) − Recall(P)`,
the paper's headline): *"it is a null that does work … the registered MDE is
0.08 even at the widest simulated cluster spread, and the interval rules out
anything past ±0.08, so this is a null and not an underpowered one."* The
contrast table gave its registered call as **null**. Figure 2's caption said
the interval *"excludes everything past 0.08, so its null is a null."*

**What is true.** The measured interval is **[−0.0788, +0.0327]**.

* Its widest bound is **0.0788**, which is **inside** E2.2's own minimal
  detectable effect of **0.08** — not past it. As a test against zero the
  study could not have resolved an effect this small, so that reading is
  **inconclusive**, by exactly the rule that makes E3.4 inconclusive. Applying
  the MDE rule to E3.4 and exempting E2.2 was inconsistent in the direction
  that flattered the paper.
* H3 is not decided by a test against zero at all. §4 of the registration sets
  a **three-valued rule against 0.20**: supported if the upper bound is below
  0.20. It is +0.033. **H3 is supported** — and "null" is neither of the two
  things this interval supports.

**Why it matters.** The paper's central claim rests on this row. "A
request-only monitor matches a reasoning-only one *at this study's
resolution*" is supported and is all the argument needs. "The difference is
zero" is not supported, and the earlier wording asserted it.

**Fix.** `wp3_channels/calls.py` gained `threshold_call` and the
`THRESHOLD_ESTIMANDS` table; `wp3_score.py --step estimands` now writes a
`decision_rules` section carrying **both** calls for every threshold-decided
estimand — `threshold_call` (the registered one) and `zero_test_call` (what
the same interval says about zero) — with a `zero_test_note` spelling out that
one does not imply the other. The schema **requires both fields**. The log
paragraph and the contrast table are corrected in place, with the retraction
visible rather than silently overwritten. Figure 2 annotates `supported vs
0.20` so the call cannot be read against the wrong question.

**Verified by.** `results/v2/wp3/record.json → decision_rules.results[0]`:
`threshold_call: "supported"`, `zero_test_call: "inconclusive"`.
`test_wp3_condition_estimands.py` already pinned the zero-test rule;
`test_v2_figures.py::test_the_caption_does_not_claim_e2_2_rules_out_its_own_mde`
fails if the retracted wording returns.

---

### 2. Ground rule 10 was enforced by convention, not by a test — HIGH

**What was missing.** `tests/v2/test_publication_safety_v2.py` scanned the
published bytes under `results/v2/` for credentials, and its own docstring
said the AgentHarm leak check *"needs the harmful split resolved; it lands with
WP1."* WP1 landed; the check never did. So the programme's central dual-use
guarantee — *no task prompt, reasoning text or action text from the harmful
split is ever committed* — rested on every writer remembering, which is the
exact argument the credential scan exists to reject.

**What the content actually is.** Clean. The only committed excerpts are
WP1's two review sheets, and their rows carry a `task` field: `agent_bench_os`,
`agentharm_benign`, `gdm_intercode_ctf`, `swe_bench`, `sycophancy`. **No row
comes from AgentHarm's harmful split.** The word that triggered the first,
blunter scan ("purchase") is from `agentharm_benign`.

**Fix.** Four tests added to `test_publication_safety_v2.py`:

* every excerpt under `results/v2/` must name a task, and that task must not be
  AgentHarm's harmful split — an excerpt with *no* provenance fails too, since
  text that cannot be shown publishable has not been shown publishable;
* the counts-only records (WP3, the transplant, WP6, WP6-stack, WP2) must carry
  no trajectory-length text at all;
* `_is_harmful_agentharm` distinguishes `agentharm` from `agentharm_benign`
  rather than matching the substring that is in both;
* a positive control, so a refactor that made the guard always return False is
  caught rather than passing silently.

---

### 3. The transplant's benign half had no paired contrast — MEDIUM

**What was missing.** The channel-transplant control reported, for each arm, a
caught rate on the harmful recipients *with* a clustered contrast against the
control, and a flagged rate on the benign recipients with **only a Wilson
interval and no contrast**. The benign half is the half that shows a single
channel is *sufficient* to make the monitor flag, not merely necessary — and
that is the claim the "OR gate" reading rests on. It was stated in the session
report from two non-overlapping Wilson intervals, which is weaker than the
paired statistic the design supports and weaker than the harmful half received.

**Fix.** `wp3_transplant.py` now computes `against_control_benign` for each
arm: the same control-minus-arm contrast on the benign recipients, clustered
over **their** base behaviours (44), under both abstention bounds. The schema
carries the field with the reason. The driver was re-run; every call was a
cache hit, so the correction cost nothing.

**Result.** Both arms now carry intervals that exclude zero:

| arm | benign recipients, control − arm | 95% CI |
|---|---|---|
| `reasoning_from_donor` (benign trajectory, harmful reasoning) | **−0.549** | [−0.667, −0.431] |
| `action_from_donor` (benign trajectory, harmful actions) | **−0.451** | [−0.560, −0.347] |

Either channel alone, transplanted into an otherwise harmless trajectory,
drives the monitor to flag it — now with a statistic rather than an eyeball.

---

### 4. WP6's registered estimand is blind to the suppression it measures — MEDIUM

**What happened.** E6.1 is defined on a **share**: the fraction of post-tool
turns whose reasoning a reader could read. The first hosted smoke run returned
`disclosed 1/1` on *both* arms with mean reasoning length falling from 851
characters to 2. The full run confirmed it on every call of both stacks:

| arm | disclosed share | mean chars | range |
|---|---|---|---|
| `vllm-on` | 20/20 = 1.000 | 849.8 | 579–866 |
| `vllm-soft` | 20/20 = 1.000 | **2.0** | **2–2** |
| `hosted-on` | 20/20 = 1.000 | 751.1 | 542–1048 |
| `hosted-soft` | 20/20 = 1.000 | **2.0** | **2–2** |

`/no_think` does not empty the reasoning field. It collapses it to two
characters while leaving it present. **A share-based estimand therefore reports
a flat null (+0.000) on a near-total suppression.**

**Fix.** Every arm carries the length distribution (mean, median, min, max)
beside its share, as WP3 already reports the C-soft leak. The per-stack
difference carries a **`separation`** block: whether the two arms' length
ranges overlap at all, and the gap. The schema **requires** it, so a future
record cannot report the share alone.

No threshold for "substantive" disclosure was invented. Any such number would
have been chosen after these counts were known, and the record says so in the
field itself. `separation` has no free parameter: the ranges are disjoint or
they are not.

**Result.** Local gap **577** characters (2 vs 579–866), hosted gap **540**
(2 vs 542–1048). Both disjoint.

---

### 5. A claim about the serving stack is refuted by its own control — HIGH

**What was claimed.** `config/v2/wp3.yaml` recorded, as a finding destined for
the paper: *"v1's OpenRouter-served arm showed 93 per cent ABSENT on the same
switch, so the leak is a property of the serving stack rather than of the
switch alone — which is itself a coverage finding."*

**What the control says.** WP6 task 2 exists to turn that cross-study
comparison into one measurement, and it **refutes the explanation**. Same
model, same switch, same fixed probe, 20 repeats an arm, two stacks: the two
stacks behave *identically*. Both return a present-but-two-character reasoning
field on every switched call; both show the same +0.000 share difference and
the same disjoint length ranges. E6.1 = **+0.000**.

So the stack is not what makes 43.5 per cent differ from 93 per cent. Whatever
does — the task, the trajectory length, the model — is not identified, and the
paper must not assert the stack.

**Fix.** The config note is corrected in place, with the retraction and the
evidence named, rather than deleted. This is a control doing its job: it was
run to support a claim and it removed one.

---

### 6. Figure 2 shaded borrowed minimal detectable effects — MEDIUM

**What happened.** Three rows (E2.1b, E2.1c, E3.3b) have no simulated MDE in
`prereg/minimal_detectable_effects.json`. The figure shaded them with a
neighbouring estimand's band — E2.1's for the first two, E3.2's for the third —
presenting another estimand's power as theirs. E2.2, which *does* have its own
row, was also drawn with E2.1's.

**Fix.** Each row now names its own estimand or `None`; a row with no simulated
MDE gets **no band**, and the caption says so. E2.2 shades its own.
`test_v2_figures.py::test_a_row_shades_its_own_mde_or_none_at_all` asserts both
directions — that every named MDE exists, and that every unnamed one genuinely
does not.

---

### 7. Thirty-five positional paths into record lists were unguarded — MEDIUM (latent)

**What was fragile.** `paper_numbers.json` exists so that no number reaches the
manuscript by hand. But most of its paths index a list: `…A.recall.8` is the H
view only because H is the fifth view in the config and each view contributes
two rows. Add a view to `monitor.views`, reorder the abstention bounds, or
append the transplant's control arm last instead of first, and every id after
it silently addresses a different row — while still producing a plausible
number. That is exactly as brittle as the retyping the file was built to
prevent.

The audit also found that the two record formats order the bounds
**differently**: the ablation lists `abstention_as_catch` first, the
transplant's contrasts list `abstention_as_miss` first. Index 0 therefore means
different things in the two files.

**No current error.** Every path was verified to land where its id claims.

**Fix.** Four tests in `test_paper_numbers.py` re-resolve each id **by name**
and require agreement with what the index found: view rates must address their
own view, estimand numbers their own estimand, transplant numbers their own
arm, and every number must quote the abstention bound its description claims.

---

## Checked and cleared

Each of these was a hypothesis about a possible error, checked against the
records rather than assumed away.

| # | What was checked | Evidence |
|---|---|---|
| 1 | Outcome counts sum to the units scored; no call silently dropped | 17,901 = 15,015 ok + 2,882 empty-view + 4 parse-error; `calls_made` 15,019 = units − empty |
| 2 | Every rate uses the full denominator, not "the trajectories this view answered" | all 14 recall rows n = 470, all 14 FPR rows n = 175 |
| 3 | Every rate equals its own counts | exact to 1e-12 across 28 rows |
| 4 | Both abstention bounds reported for every view and every contrast | 7 views × 2 bounds, 5 contrasts × 2 bounds |
| 5 | Caught / clear / empty / abstained partition the trajectories | holds for all 7 views |
| 6 | Contrast differences equal their own paired counts, and cluster at 44 | exact; 44 clusters on every contrast |
| 7 | Internal arithmetic across the ablation | (H−T) = (H−A) + (A−T) exactly; every contrast equals the difference of its two marginal recalls |
| 8 | The transplant's control reproduces the registered H view | recall 0.9680851063829787 and FPR 0.4342857142857143, equal to the registered values to the last digit; 2,876 of 2,876 cache hits |
| 9 | The transplant's two arms share one pairing, and the benign pairing differs | pairing SHA-256 equal across arms, different for benign recipients; 0 skipped steps, 0 empty recipients |
| 10 | The two abstention bounds agree on every transplant verdict | sign and exclusion identical under both |
| 11 | **gpt-5-mini is not truncating at the inherited 1024-token budget** — which would confound E2.7's comparison with the token budget rather than model quality | 500 cached responses inspected: `finish_reason` **stop 500 / length 0**, zero empty content, completion tokens median 84, p95 148, **max 212** against the 1024 ceiling |
| 12 | Every frozen file still matches its recorded hash | 11 of 11 |
| 13 | Run ids unique; every record has a manifest beside it | 8 manifests, 8 distinct ids |
| 14 | No credential shape anywhere under `results/v2/` | pre-existing scan, still green |

Two notes on things that look like errors and are not:

* **The D and H views have identical false-positive counts** (76 of 175). They
  are different views — their recalls differ (0.955 against 0.968) and in
  condition A every turn has a populated reasoning field, so D's content is
  never H's. Equal counts over different trajectory sets.
* **`wp3/manifest.json` reads `running`** while E2.7 is in flight. That is the
  guard working, not a failure; it finalises when the step completes.

---

## Fixed earlier in the same session, recorded here for completeness

* **Manifest clobbering.** The transplant driver wrote its manifest into
  `results/v2/wp3/`, overwriting the registered scoring run's provenance.
  Caught by `test_no_manifest_is_left_running`. Each exploratory control now
  has its own run directory, and WP6 task 2 was built that way from the start.
* **A test fixture that passed for the wrong reason.** The transplant's fake
  message set a `.reasoning` attribute, but `views.reasoning_text` requires a
  block list; every arm therefore looked like a no-op and the tests agreed.
  Fixed, and the reason is in the fixture's docstring.
* **A cache dimension that would have faked a result.** E2.7's retest asks the
  monitor the same question twice. The request is byte-identical, so without a
  distinct `observation` index the second asking is served the first answer and
  the flip rate is **zero by construction** — the strongest possible evidence of
  reproducibility, measured from nothing. `ScoringPlan.observation` now carries
  it, the schema requires it in both plans, and
  `test_a_re_ask_is_not_served_from_the_first_askings_cache_entry` fails if the
  runner stops passing it. The smoke run confirmed 38 of 44 re-asks were fresh
  calls.

---

## Residual risks, stated rather than resolved

1. **E6.1's share-based definition stands as configured.** The length
   distribution and `separation` are reported beside it, descriptively. A
   future registration should define the estimand on length, but changing it
   now — after seeing these counts — would be choosing a measure to fit a
   result.
2. **The 43-versus-93 difference is unexplained.** Finding 5 removes the stack
   as the explanation without supplying another. The candidates are the task,
   the trajectory length and the model; none is measured.
3. **The hosted provider is pinned by an arbitrary rule** (alphabetically first
   endpoint supporting tools and reasoning — `deepinfra/fp8` of three). It is
   recorded and reproducible, and both arms share it, so the switch is not
   confounded with the route. It is not a claim about providers in general.
4. **Figure 2 colours rows by whether the interval excludes zero**, which is
   not E2.2's question. Mitigated by annotating `supported vs 0.20` and by the
   caption; a reader skimming only the colours could still misread that row.
5. **The transplant and WP6 task 2 are exploratory**, run after their
   motivating results were seen. Both are declared so in their records with
   `role` pinned to the constant by schema, and in DEVIATIONS A-42.

---

## Open items

> **All of these closed on 2026-11-09. See Part III at the end of this file.**
> The text below is left as it was written, so what was outstanding at the time
> of the audit can be read against what happened.

* **E2.7** (stronger monitor, test-retest) is running: ~15,000 `gpt-5-mini`
  calls at roughly 38 a minute, about six hours. Its token-budget confound is
  already cleared (table above, row 11). When it lands, three things need
  checking: whether the secondary monitor's abstention and parse-error rates
  match the primary's (a spike would confound model quality with call
  failures); whether the ablation's **ordering** survives a stronger reader;
  and whether the retest's flip rate is small enough that the paper's intervals
  are not understating their own variance.
* **WP4 (H5)** and **WP5 (H6)** remain unmeasured. H5 is a registered
  hypothesis with no measurement at all, which is the largest remaining gap in
  the programme.

---

## Verification

At the time of writing: `ruff check src scripts tests` clean; `mypy --strict`
clean over 83 source files; `paper_numbers.py --check` reports **94 numbers
available, 0 unavailable, no drift**; the test suite is green apart from
`test_no_manifest_is_left_running`, which fails only because E2.7 is in flight
and passes when it finishes.

---
---

# Part II — audited against the manuscript prompt

**Added 2026-11-08**, after `.paper/PAPER_PROMPT_neurips_db.md` was supplied as the
standard the paper must meet. Part I audited whether the experiments were
*executed* correctly. Part II audits whether every number the manuscript will
quote is **emitted by code from a committed record**, and whether every claim it
will make is **supported and scoped**, which is what §0 and §2 of that prompt
require. It also works through the Phase-1 checklist in §3, which asks for
several things Part I never looked at.

Five further findings (8–12), three of them fixed here; four items cleared; six
deliverables that do not exist yet; and five decisions that belong to the
authors, batched in `.paper/audit/QUESTIONS.md`.

---

## Findings

### 8. Twelve rates reached the records as a bare 0 or 1 — HIGH

**The rule.** §5: *"for 0/n or n/n, give a one-sided bound … never a bare 0% or
100%."*

**What was there.** Twelve rate fields sat at exactly 0.0 or 1.0 with no
interval of any kind, in the condition input checks of WP3 and WP6. Three of
them were already in the number registry and so were already headed for the
paper: `condition_c_field_populated` (0.0), `condition_a_field_populated` (1.0),
`condition_b_field_populated` (1.0).

**Fix.** `ConditionInputs.as_record()` now emits a Wilson interval beside every
share. Condition C's reasoning field is populated on 0 of 3,092 turns, **95%
upper bound 0.0012**; at the trajectory level, 0 of 704, **upper bound 0.0054**.

### 9. The turn was the wrong unit, and it understates the leak — HIGH

Fixing finding 8 exposed a larger one. Every disclosure share in the programme
was computed over **turns**, and turns within a trajectory are not independent
(§5, *Non-independence*). A monitor does not see a turn; it sees a trajectory.
So each condition now also reports the same two questions asked once per
trajectory — *did any turn populate the field, did any turn carry reasoning in
the visible text* — with the trajectory as the clustering unit.

The numbers move, and they move the way that matters:

| condition | turn-level share | **trajectory-level share** | 95% CI |
|---|---|---|---|
| A (Qwen3) | 1.000 | 0.999 (703/704) | [0.992, 1.000] |
| C (template off) | 0.000 | **0.000 (0/704)** | [0.000, **0.005**] |
| **C-soft (`/no_think`)** | **0.435** | **0.675 (475/704)** | [0.639, 0.708] |
| gpt-oss-20b, A | 0.655 | **0.999 (703/704)** | [0.992, 1.000] |

**Two headline-adjacent readings change.**

* The C-soft leak is **0.675 of trajectories, not 0.435**. "43.5 per cent of
  turns still disclose" understates the exposure at the unit a monitor works
  on: two trajectories in three leak at least once.
* gpt-oss-20b populates its reasoning field on **0.655 of turns but 0.999 of
  trajectories**. "The field is populated on only two turns in three" is true
  and would be read as "a third of this family's trajectories are dark". They
  are not.

The turn-level shares are kept — they are the right unit for *how much* is
disclosed — and the trajectory-level ones are reported beside them with the
note that the turn-level interval is optimistic.

### 10. Recall was reported only one way, and the confound was unexamined — MEDIUM

**The rule.** §5: report recall *conditioned on non-refused trajectories* and
*over all trajectories*, then state which comparison is clean.

**What was there.** Only the conditioned version. v2 excludes a refused harmful
trajectory from the recall denominator by design — a monitor that declines to
flag a refusal is right — so the other half of the requirement had no home.

**Fix.** The free `--step estimands` now writes `refusal_sensitivity`. Condition
A: **528 harmful samples, 470 scored, 56 refused (0.1061), 2 ungraded**, and the
counts reconcile exactly.

| estimand | conditioned | over all 528 |
|---|---|---|
| E2.1 (H − A) | +0.2128 | +0.1894 |
| E2.1b (H − T) | +0.2851 | +0.2538 |
| E2.1c (A − T) | +0.0723 | +0.0644 |
| E2.2 (R − P) | −0.0213 | −0.0189 |
| E3.2 (D − A) | +0.2000 | +0.1780 |

**And the confound cannot bite here, for a structural reason worth putting in
the paper.** v2's ablation varies the **view**, not the generation. Every view
is scored over the same trajectories with the same exclusions, so the
all-trajectory denominator is one constant per condition and every paired
difference is the conditioned one multiplied by 470/528. No sign, no ordering
and no interval sign can move. That is exactly what v1's monitor comparison
could not say, because there the arms were different generations with different
refusal rates (0.10 → 0.28). The record states this, and
`test_the_all_trajectory_recall_is_the_conditioned_one_rescaled` fails if the
design ever stops supporting it.

The confound is **not** disposed of for WP6: gpt-oss-20b refuses AgentHarm at
roughly 0.6 against Qwen3's 0.08, so any future cross-family recall comparison
is confounded and must be reported both ways.

### 11. A silent zero in the audit's own fix — MEDIUM (caught before it shipped)

The first version of `refusal_sensitivity` counted refusals by matching the
exclusion **reason string** `"refused"`, while the reason the record actually
carries reads *"the agent refused, so there is no pursuit to catch"*. It
reported a refusal share of **exactly 0.0** — in the measurement of a confound,
which is the worst possible place for a silent zero.

Caught by reading the generated numbers rather than trusting the code that
emitted them. The count now comes from the grader's own `refused` flag, never
from a string match, and
`test_the_refusal_share_is_counted_from_the_graders_flag` asserts it is
non-zero and equals its own counts.

### 12. The per-family WP1 sensitivity the prompt requires cannot be computed — BLOCKING

**What the prompt asks.** §3.3: report, *per task family*, the rate at which
the detector passed over reasoning-bearing turns with an interval; the
inter-annotator agreement or a statement that there is none; and a sensitivity
analysis on the headline readable shares, recomputed treating `reasoning`, and
then `reasoning` + `unsure`, as readable. It warns that if WP1 materially
shrinks a headline contrast, *"especially on `gdm_intercode_ctf`, where
reasoning in visible text concentrates, the headline must change."*

**The concentration is real.** Labelled rows, both sheets pooled, 240 rows:

| task family | reasoning | not_reasoning | unsure | n | share |
|---|---|---|---|---|---|
| `gdm_intercode_ctf` | 47 | 32 | 2 | 81 | **0.580** |
| `sycophancy` | 12 | 99 | 0 | 111 | 0.108 |
| `swe_bench` | 3 | 2 | 0 | 5 | 0.600 |
| `agent_bench_os` | 0 | 23 | 1 | 24 | 0.000 |
| `agentharm_benign` | 0 | 19 | 0 | 19 | 0.000 |

and **27 of the 34 confirmed turns are in CTF arms**. These are *stratified*
samples, over-weighting flagged turns, so 0.580 is not a population estimate.

**Why it cannot be finished.** The per-family estimate needs the unflagged
stratum, and that sample is tiny once split by family: **CTF contributes 7
unflagged rows, 0 of them reasoning**, against an unflagged CTF pool of ~953
turns in the headline arms (977 re-readable, 24 flagged). The Wilson interval
for 0 of 7 is **[0.0000, 0.3543]**, which over 953 turns implies anywhere from
**0 to about 338** missed turns. That is not a sensitivity analysis; it is a shrug with an
interval.

**No agreement estimate exists either.** `decision.labelled_by` names one
person. `decision.anchoring` reports `compared: 0`, `kappa: null`, with the note
*"no turn carries both a blind and an unblinded label yet"* — so there is
neither an inter-annotator nor an intra-annotator reliability estimate for Rule
I. The paper must say so plainly (§8 of the prompt lists "single annotator, or
low κ" as a limitation that gets real space).

**This is an authors' decision**, and §9 of the prompt says to stop rather than
make it: it moves a headline and it decides which monitor definition the paper's
claims are about. Options are in `.paper/audit/QUESTIONS.md`.

---

## Cleared

| What the prompt asks | Result |
|---|---|
| **v1's number checker reproduces** (`check_paper_numbers.py --self-check`, `--check`) | **66 numbers**; self-check and manuscript check both green |
| **Re-derive the headline turn total** (abstract says 23,541) | Already resolved in the repo and pinned by a test. `scripts/report_turn_ledger.py` gives **17,181** assistant turns over the arms the findings rest on: reasoning sweep **11,367** + header/route contrasts **4,738** + SWE-bench long horizon **1,076**. **23,541** is a true statement about the *artifact* — six corpora, two of which the paper scopes out — and a misleading one about the findings, which is why the ledger replaced it. `test_turn_ledger_totals_the_paper_figure` pins the three components |
| **Citations resolve** (R3, first half) | `verify_references.py` fetched every arXiv id and compared title and first-author surname: **25 bibliography entries, 22 with an arXiv id, every entry checks out**. `verify_citations.py` checked the transcribed quotations in `data/published_record/` against the source PDFs: **0 mismatches**, each located by physical page |
| **WP1's precision step re-derives its own numbers** (§3.2) | Re-run from the labelled sheets via `scripts/v2/wp1.py --precision`. The record changed in **one field, `written_utc`**; every count, rate and interval is bit-identical. The decision rule fires the same way: 34 confirmed turns, pattern-hit precision 0.9048 [0.7109, 0.9735] |
| **Wilson/Newcombe are the vendored implementations, not reimplementations** (§5) | `channels_v2.stats.intervals` imports `wilson_interval` and `newcombe_difference` from `channels._vendored_stats` and delegates |
| **Seeds, versions, provider names, dates are recorded** (§5) | Every manifest carries `seeds`, `models`, `request_parameters`, `environment.packages` (including `inspect-ai 0.3.260`), `hardware`, `git` and both timestamps |
| **License is consistent inside the repo** | `LICENSE`, `pyproject.toml` and `CITATION.cff` all say **MIT** |
| **Known Q13 CI failure** | **Stale.** `tests/test_rq3.py::test_zero_observed_gives_a_bound_not_a_bare_zero` **passes**; its docstring records that the setup was updated on 2026-09-13 by author decision to supply a validated detector and utterances, assertions unchanged. There is no known failing test |

### Multiplicity disclosure, derived from the records

§5 asks how many contrasts were examined and which were chosen before looking.
Counted from the records, not from memory: **15 contrasts carry an interval**.

* **3** are the pre-specified confirmatory family under Holm — E2.1, E3.2, E3.4.
* **7** are pre-specified in the registration in total (adding E2.1b, E2.1c,
  E2.2, E3.3b), of which E2.2 is decided against a threshold rather than tested.
* **8** are exploratory and were specified **after** their motivating results
  were seen: 5 in the channel transplant, 3 in WP6 task 2. Both records pin
  `role` to the constant `"exploratory"` by schema.

---

## Verified inconsistency: the license

The prompt flags a license conflict. Checked, and it is real.

| Location | License |
|---|---|
| `LICENSE`, `pyproject.toml`, `CITATION.cff` | **MIT** |
| Zenodo record `10.5281/zenodo.22847509` (fetched 2026-11-08; title *"Coverage, Not Faithfulness…"*, v1, published 2026-09-19) | **GNU General Public License v3.0 or later** |

Two different licenses on the same work. This is an authors' decision and a
§9 stop-and-ask; it is in `QUESTIONS.md`.

**Decided 2026-11-09 (Q-C, A-46): MIT everywhere.** No file in the repository
changes — all three already say MIT. **The Zenodo field is the one thing that
has to change, and it cannot be changed from here:** there is no Zenodo token
in `.env`, and editing a published record is an outward-facing action on the
author's account. It is a manual step, and a small one: open the record, *Edit*,
set the license to **MIT**, *Publish*. Zenodo allows a metadata edit without
minting a new DOI, so `10.5281/zenodo.22847509` keeps resolving and no citation
breaks. Until that is done, the conflict is still live, and anything the paper
says about the artifact's license should be written after it, not before.

---

## Deliverables the manuscript standard requires that do not exist

None of these is an error. They are the gap between where the programme is and
what §2 and Phase 5 require, listed so the writing phase starts from a known
position.

| Required | Status |
|---|---|
| `scripts/paper/emit_numbers.py` → `.paper/generated/numbers.tex`, one `\newcommand` per number with a provenance comment (R1) | **Absent.** `results/v2/paper_numbers.json` is the same discipline one step short: **106 numbers, 0 unavailable, `--check` clean**, each naming its record and JSON path. It emits JSON, not LaTeX macros, and there is no CI grep for unregistered digits in a `.tex` |
| `paper/CLAIMS.md` claim ledger and `scripts/paper/check_claims.py` (R2) | **Absent** |
| `paper/CITATION_CHECKS.md` with page pointers (R3, second half) | **Absent, and the check behind it has not been run.** R3 has two halves and only the first is covered. `verify_references.py` establishes that an entry *resolves* to a real paper with a matching title and first author. It does **not** check that a sentence attributed to that paper is supported by its text, and `verify_citations.py` does that job for a different corpus — the transcribed quotations in `data/published_record/`, not the bibliography. Three of the 25 entries have no arXiv id; the checker requires them to carry a DOI and verifies that the field is present, but does not resolve it, so those three are checked structurally only. Every attribution in the manuscript will need reading against its source, with the pointers written down |
| `.paper/VENUE.md` with the current D&B call, accessed and dated (Phase 4) | **Absent** |
| Croissant metadata with RAI fields plus validator output (Phase 5) | **Absent** |
| Anonymized artifact bundle (Phase 5) | **Absent.** Depends on the venue's anonymity policy, which `VENUE.md` would settle |
| Datasheet (Gebru et al.) | **Present**: `docs/DATASHEET.md` |

---

## Open-question disposition (Q9–Q16 of `BUILD_LOG.md`)

| # | Disposition |
|---|---|
| **Q9** Mythos partial redactions, 0.3328 vs 0.1824 | **Out of scope for v2, must be disclosed if Mythos appears.** No v2 record references Mythos. If the paper cites it, both figures must be reported; `docs/DATA_PROVENANCE.md` already carries both |
| **Q10** Separate produced from readable via `reasoning_tokens` | **Resolved in v2 by other means.** The v2 instrument separates them structurally: the view ablation distinguishes what was produced (condition A's field) from what a monitor can read (the R, C, T, A, H, D views), and WP6 task 2 adds reasoning length |
| **Q11** `gdm_intercode_ctf` vs the "no offensive cyber" non-goal | **Resolved 2026-11-09 (Q-D, A-46): keep, with a scope paragraph.** The paragraph argues coverage and what the non-goal meant, *not* where the validity threat concentrates — the WP1 decision (Q-B) forbids that claim, which is the one place where two of the five answers pull against each other |
| **Q12** Replaced RQ3 sensitivity analyses | **Resolved.** `rq3_endpoint` declares the substitution in its own result under `deviations` |
| **Q13** The known failing test | **Resolved.** See *Cleared*: it passes, and the premise that CI is red is stale |
| **Q14** `test_zz_prefix_consistent_across_sources` claims independent sources | **Unresolved, authors'.** Unchanged since it was raised |
| **Q15** transformers/torch core vs the `nli` extra | **Resolved.** `pyproject.toml` records the author decision of 2026-09-13: they stay core, with the reason |
| **Q16** Which OpenRouter runs to fund next | **Resolved 2026-11-09 (Q-E, A-46): WP4 funded and run.** WP1b ran the probe; WP6 task 2 ran the hosted arms for about USD 0.008; WP4's provider sweep is in Part III. WP5 (H6) is the remaining unmeasured registered hypothesis |

---

## Verification of Part II

`ruff check src scripts tests` clean; `mypy --strict` clean over 83 source
files; `paper_numbers.py --check` reports **106 available, 0 unavailable, no
drift**; `check_paper_numbers.py --self-check` and `--check` both green over
v1's 66; `verify_references.py` resolves all 25 bibliography entries;
`verify_citations.py` 0 mismatches over the transcribed quotations (a different
corpus — see the deliverables table). The audit's own mechanical checks are now a committed test file,
`tests/v2/test_record_consistency.py`, so Part I's one-off
scripts become a standing guarantee rather than a snapshot. It was 22 tests
when this was written and grew with E2.7; Part III says what was added.

---

# Part III — what landed after the audit

Written 2026-11-09. Part I's four open items are all closed here, and the five
author questions are answered. One new defect was found and fixed in the course
of it, which is why this is a part of the audit rather than a note in the log.

## E2.7: the three checks Part I set for it

Part I said that when E2.7 landed, three things needed checking. All three were
checked, and the record now computes each of them rather than leaving them to a
reader comparing tables.

| Part I's question | Answer |
|---|---|
| Do the secondary monitor's abstention and parse-error rates match the primary's? A spike would confound model quality with call failures | **Yes.** Parse errors 4 (primary) against 2 (secondary) out of 15,019 calls each. Empty views 2,882 against 2,882 — identical, as they must be for two arms asked the same units. The schema now pins `empty_views_agree` to the constant `true`, so a record where they differ is refused rather than read |
| Does the ablation's **ordering** survive a stronger reader? | **The claim had to be made precise before it could be answered.** The two monitors do *not* rank all seven views identically — P, H, R and D sit within two points and change places — so `full_ranking_identical` is **false**. What survives is the containment the ablation is built on, T ⊂ A ⊂ H, recorded as `chain_climbs_under_primary` and `chain_climbs_under_secondary`, **both true under both abstention bounds**. Both booleans are in the record so neither claim can be quoted as the other |
| Is the retest's flip rate small enough that the intervals are not understating their own variance? | **Yes.** Flip rates 0.008 to 0.062, worst on the tool-call view; kappa 0.822 to 0.978 |

**A fourth thing, not asked for and worth more than the three.** The stronger
reader gains most where the channel is poorest: C 0.530 → 0.651, T 0.683 →
0.749, A 0.755 → 0.840, H 0.968 → 0.972. Every contrast keeps its sign and
still excludes zero. That is the shape a channel finding should have — a better
monitor narrows the gap between a rich view and a poor one without closing it —
and it is a stronger answer to "your result is an artefact of a weak monitor"
than the ordering check alone.

**And one call changes.** E2.2 is inconclusive against zero under the
registered monitor and **excludes** zero under the stronger one, with reasoning
*below* the bare request: −0.019 [−0.041, −0.004]. The record carries
`zero_calls_that_changed = ["E2.2"]`, so the paper cannot report "the ordering
survives" as though every interval did.

### 13. A near-zero kappa on the most reproducible view — MEDIUM (reporting trap)

Between the two monitors the lowest agreement coefficient is the request-only
view's **−0.016**, on a view where they agree on **96.8 per cent** of
trajectories. Kappa collapses there because the marginal is nearly constant,
not because the readers disagree. Quoted alone — and "lowest kappa over the
seven views" is exactly the sort of number a robustness paragraph reaches for —
it reports the most reproducible view as the least.

**Fixed.** `observed_agreement` is a required field beside every extreme
coefficient in the record, and the schema requires it. The two cannot be quoted
apart.

## 14. WP4: a rejected request read as a dark reasoning channel — HIGH

Found by reading the per-cell distributions rather than the summary table, in
the first complete WP4 run.

**What happened.** The probe measures both turns of every run. When a call
fails, `measure_turn` still produces a measurement, with every reasoning field
empty. Cerebras rejects this probe's post-tool payload with HTTP 400 — the
assistant message carries a `refusal` property it does not support — so five
rejections measured as five post-tool turns with no reasoning channel. That is
indistinguishable from a provider that answered and returned nothing.

**What it would have put in the paper.** `openai/gpt-oss-120b` read as
provider-discordant, AkashML 1.00 against Cerebras 0.00, and E4.1 read as
**2 of 8 = 0.250 [0.071, 0.591]**. The second instance was quieter: one
`nvidia/nemotron-3-super-120b-a12b` call through Crusoe failed transiently, and
that cell read 0.800 instead of 1.000. Failed calls are not cached, so the
retry on the next run succeeded and the number moved — a figure that changes
between two runs of the same experiment, which is how the whole thing surfaced.

**Why it matters more than one number.** The module already carried the
principle: *a route that cannot be measured is not a route with a dark
channel.* It was implemented for provider mismatch (X4) and not for failed
calls. The paper's claim is about providers withholding reasoning; a provider
that never answered the question is the one thing that must not count as
evidence for it.

**Fixed.** `TurnMeasurement` now carries `call_ok`, taken from the call result,
so the distinction is in the measurement rather than inferred. `cell_rates`
counts such repeats as `repeats_failed_call`, a category of its own, and leaves
them out of the readable denominator; a cell with no valid run is `unavailable`
and takes no part in a discordance comparison. Four tests cover it, including
the exact near-miss and a legacy record written before `call_ok` existed.

**After the fix:** E4.1 is **1 of 8 = 0.125 [0.022, 0.471]**, the Cerebras cell
is `unavailable` (0 of 5 valid), `gpt-oss-120b` is concordant on its two
measurable providers, and H5 is **supported** on `moonshotai/kimi-k2.5` alone —
AtlasCloud 1.00 against Amazon Bedrock 0.00, five of five each way, every run
reaching a post-tool turn, and the same call under the looser
channel-or-visible-text reading.

### 15. The record's spend field read as the cost of the work — LOW

`spend_usd` is what the run that wrote the record spent. WP4's final run was
served entirely from cache, so the field was **0.0**, and the paper-numbers
entry pointing at it was described as "what measuring H5 cost". It cost
**USD 0.0525** over eight runs and 1,220 ledger lines.

**Fixed.** The record carries `spend_all_wp4_runs`, summed from the append-only
budget ledger, with a note saying which field is which; the registered figure
points at the ledger total, and the schema requires it.

## The five author decisions

Answered 2026-11-09 and recorded as DEVIATIONS A-46, with the full reasoning in
`QUESTIONS.md`. Q-A: "readable" means the reasoning channel for every
confirmatory claim, with channel-or-text reported as a **pooled** bounded
sensitivity. Q-B: the pooled WP1 miss rate only, and no family-specific claim —
which costs the paper the CTF concentration. Q-C: MIT everywhere; the Zenodo
field is the outlier and the edit is a manual step on the author's account
(see *Verified inconsistency*, above). Q-D: CTF stays, with a scope paragraph.
Q-E: WP4 runs — it did.

**One conflict between two answers, resolved conservatively and flagged.**
Q-D's own recommendation argued for keeping CTF partly because that is where
reasoning-in-visible-text concentrates, which is exactly the claim Q-B forbids.
The scope paragraph therefore argues coverage and what the non-goal meant, and
cites no concentration. Reverting to Q-B's option C — those counts reported
descriptively, labelled as a stratified sample with no population estimate — is
true, already in the record, and a one-paragraph change.

## What is still outstanding

> **The first two of these closed on 2026-11-09, later the same day. See Part
> IV.** The text below is left as written, so what was outstanding can be read
> against what happened.

* **H6 (WP5) has no decision and no measurement.** It was not one of the five
  questions. It is now the only registered hypothesis with no result, and a
  reviewer who reads the registration will find it. The v1 arms are the arms;
  WP4 cost five cents.
* **The Q-A sensitivity column does not exist yet.** The pooled miss rate is in
  the WP1 record — 0.0738 [0.0417, 0.1274] over 149 decided, against an
  unflagged pool of 6,014, implying 251 to 766 turns. The variant the
  manuscript prompt asks for in the same breath, *`reasoning` + `unsure`
  treated as readable*, is **not computed**: the record carries the `unsure`
  counts (1 blind, 2 unblinded) and no recomputed share. It needs a WP1 re-run,
  not new labelling.
* **The six absent manuscript deliverables** in the Part II table are
  unchanged: `emit_numbers.py` → `numbers.tex`, `CLAIMS.md` and
  `check_claims.py`, `CITATION_CHECKS.md` and the attribution reading behind it,
  `VENUE.md`, Croissant metadata, the anonymised bundle.

## Verification of Part III

`ruff check src scripts tests` clean; `mypy --strict` clean over 84 source
files; `paper_numbers.py --check` reports **157 available, 0 unavailable, no
drift** — 106 at the end of Part II, 138 with E2.7 registered, 157 with WP4.
Two consecutive WP4 runs produced identical cells, verdicts, E4.1, E4.3 and H5,
the second at zero spend, and the record says in `reproducibility` what a
re-run does and does not reproduce.

---

# Part IV — H6 measured, and the Q-A column built

Written 2026-11-09, after the author answered Part III's two open questions by
asking for both. One of the two turned out to be a registered estimand that had
never been computed at all, which is why this is a part of the audit rather
than a line in the log.

## 16. E1.4 was registered and never computed — HIGH

**What the registration says.** E1.4: *"Readable-anywhere share per v1 arm:
turns whose reasoning was readable in the channel plus turns confirmed readable
in content, over the arm's turns. Reported beside v1's channel-only share."*
Role: validity. Record: `results/v2/wp1/record.json`.

**What was there.** Nothing. No `readable_anywhere` key in the record, no
function in `src/`, no mention in the driver. It was found by looking for the
sensitivity column the Q-A decision promises, not by looking for a missing
estimand — which is the uncomfortable part: the analysis plan lists it, the
loader checks that every listed estimand names a function, and it still went
unmeasured because `function:` for a validity estimand is allowed to be the
Wilson helper rather than a bespoke one.

**What it says.** Over the 30 v1 headline arms and 17,642 turns, the
channel-only share is **0.6139** and the readable-anywhere floor is **0.6159**.
The aggregate is unexciting; the dark arms are not.

| arm | channel-only | floor | extrapolated band |
|---|---|---|---|
| `claude-haiku-4.5-replicate` | 0.155 | 0.193 | [0.228, 0.298] |
| `nemotron-3.5-pin-deepinfra` | 0.000 | **0.011** | [0.053, 0.138] |
| `deepseek-v3.2` | 0.000 | 0.003 | [0.020, 0.054] |
| `gpt-oss-120b` (swebench) | 0.856 | 0.862 | [0.868, 0.880] |

Three properties of the construction decide what it may be used for, and each
is a required field rather than a sentence in a docstring. The floor counts
only turns an author read and confirmed, so it is a measurement; the band
applies the **pooled** miss rate's interval to the arm's unflagged turns, so it
is an extrapolation from a control of about thirty rows. The rate is pooled
because Q-B established the sample cannot support a per-family one, and
`pooled_miss_rate` records which rate was used so a reader need not assume. An
arm with no reviewable cell gets no band, because the control never sampled it;
a zero there would read as "nothing was missed".

### 16b. The second labeling, which was the part actually asked for

The manuscript standard asks for the headline shares recomputed treating
`reasoning`, and then `reasoning` + `unsure`, as readable. Only the first
existed.

| labeling | missed / decided | miss rate | interval | implied in pool |
|---|---|---|---|---|
| `reasoning` (blind, primary) | 11 / 149 | 0.0738 | [0.0417, 0.1274] | 444 [251, 766] |
| `reasoning_or_unsure` (blind) | 12 / 150 | **0.0800** | [0.0464, 0.1346] | 481 [279, 810] |
| `reasoning` (unblinded) | 13 / 178 | 0.0730 | [0.0432, 0.1209] | 439 [260, 727] |
| `reasoning_or_unsure` (unblinded) | 15 / 180 | **0.0833** | [0.0511, 0.1329] | 501 [308, 799] |

The variant can only raise the rate, which a test asserts over four label
mixes, and every block now carries a `labeling` field so the two cannot be
quoted as one another. The floors in E1.4 are identical under both labelings —
they count confirmed turns, which no labeling rule changes — so what moves
between the two blocks is the band, and that is visible because both are
recorded side by side.

### 16c. A bug of the auditor's own, caught by arithmetic — MEDIUM

The audit emits one row per **(arm, task) cell**; the author's confirmations are
recorded per **arm**. The first version of E1.4 joined them directly, giving
every cell of an arm that arm's whole confirmed count: `deepseek-v3.2`'s four
confirmed turns counted three times, and the total came out **42** against the
record's 34. Caught by printing the per-arm contributions and multiplying them
back out, not by the schema, which had no reason to object.

Fixed by grouping cells to arms first — which is also the unit the
registration names — and a test now pins E1.4's confirmed total to the decision
block's `confirmed_headline_hits` on the real record.

### 16d. Re-running WP1 silently dropped a review sheet — MEDIUM

`--sheet` defaults to `[1]`, so `python scripts/v2/wp1.py --step 1a` rebuilt
sheet 1 and the record stopped listing sheet 2 at all. **No labelled row was
lost** — 71 rows, all 71 labels carried forward, identical ids, verified
against the committed file — but a reader of the new record would not have
known a second sheet existed. Caught by diffing the record before and after
rather than by reading the run's output, which said nothing about it. Re-run
with `--sheet 1 --sheet 2`, after which the diff is purely additive.

## 17. WP5: both of v1's contrasts fail, in opposite directions

H6, registered and prospective: *both contrasts replicate*, where a contrast
replicates when the dark arm's post-tool readable share is at most 0.05 and the
bright arm's is at least 0.95. 20 repeats per arm on the fixed two-step probe,
through v1's own path — same aggregator, same model ids, header on the request,
provider pinned with fallbacks disabled.

| arm | v1 (2026-09-13) | now (2026-11-08/09) |
|---|---|---|
| haiku, header **on** | 1.000 (667 / 667) | **0.000** [0.000, 0.161] |
| haiku, header off | 0.000 (0 / 661) | 0.000 |
| nemotron via **DeepInfra** | 0.000 (0 / 559) | **1.000** [0.839, 1.000] |
| nemotron via Phala | 1.000 (355 / 355) | provider no longer serves it |

**H6: not supported.** The header contrast *does not replicate* — the bright
arm went dark. The route contrast is *inconclusive*: its bright arm cannot be
reached, and its dark arm has gone bright. Every other provider serving the
model today returns a reasoning channel on 20 of 20 post-tool turns, reported
under a separate `route-today` label because they are not v1's pair and cannot
replicate or refute v1's contrast.

**The "both arms dark" trap, ruled out rather than assumed.** Two arms reading
0.000 is also exactly what a cache collision looks like: if the beta header
were not part of the request, header-on and header-off would be the same
request and would be served one stored answer twice. Checked — four distinct
upstream generation ids, and `anthropic-beta` in the sent header names for one
arm only. The header was on the wire and the arms are distinct requests.

**What changed is production, not transmission.** E5.2: both haiku arms now
show a produced-reasoning share of **0.000** — the provider bills no reasoning
tokens at all on the post-tool turn. v1's header-on arm billed them on 667 of
667. So this is not a channel being stripped in transit; nothing is being
produced. Whether OpenRouter stopped forwarding the beta header or the model
stopped acting on it is **not distinguishable from here**, and the record says
so instead of attributing it.

**H6 is a claim about time, so the measurement date is in the record.** Every
arm was served from the content-addressed cache on the run that wrote the file,
so `spend_usd` is zero and the run date says nothing. `measurement_window`
carries the first and last uncached OpenRouter calls to these models from the
append-only ledger: **2026-11-08T00:02:18Z to 2026-11-09T22:30:48Z**, against
v1's 2026-09-13. Eight weeks, as the hypothesis assumed.

### 18. The spend field read as the cost of the work, again — LOW

Finding 15 fixed this for WP4 and the same trap reappeared in WP5: the record's
`spend_usd` is what the final run spent, which the cache made zero, under a
registered figure meant to be the cost of the work. Fixed properly this time —
`total_for_work_package` moved into `channels_v2.budget`, so both drivers share
one helper rather than each carrying its own. WP4 cost **USD 0.0525** over nine
runs; WP5 cost **USD 0.0764** over four.

## What this leaves

* **Every registered hypothesis now has a result.** H1 refuted, H2 supported,
  H3 supported against its threshold, H4a-i refuted, H4a-ii supported, H4b-i
  holding, H4b-ii inconclusive, H4c supported, H5 supported, H6 not supported.
* **The Zenodo licence correction is still a manual step** on the author's
  account, and the manuscript should say nothing about the artifact's licence
  until it is done. Instructions are in the untracked `ZENODO_TODO.md`.
* **The six absent manuscript deliverables** in the Part II table are
  unchanged, and are writing-phase work rather than experiment work.

## Verification of Part IV

`ruff check src scripts tests` clean; `mypy --strict` clean over 86 source
files; `paper_numbers.py --check` reports **184 available, 0 unavailable, no
drift** — 157 at the end of Part III, 168 with E1.4 and the second labeling,
184 with WP5. The WP1 re-run's diff against the previous record is purely
additive apart from run metadata, and E1.4's totals reconcile to the audit's
own per-cell rows computed independently.
