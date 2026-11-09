# Questions for the authors, before the manuscript is written

Batched as `.paper/PAPER_PROMPT_neurips_db.md` §9 requires: each one is a
decision the prompt says to stop and ask about rather than make. For each:
the options, what each one costs, and a recommendation.

Raised by the execution audit, 2026-11-08. Evidence for every number here is in
`.paper/audit/audit.md`.

**All five were answered by the author on 2026-11-09.** The answers, and the
two places where one answer constrains another, are recorded in **Answers**
at the end of this file and in `prereg/DEVIATIONS.md` A-46. The questions are
left exactly as they were asked, so that what was decided can be read against
what the options were.

---

## Q-A. Which monitor definition counts as "readable"?

**Why it is yours.** §9: *"a choice moves a headline number … which monitor
definition counts as 'readable'."* This one decides what the paper's central
claim is about.

**The situation.** Reasoning in visible message text is readable to a monitor
that reads message text, and invisible to one that reads only the reasoning
channel. v1's headline shares were computed on the channel. WP1 confirmed 34
turns where the channel was empty and the text carried reasoning, and
**27 of those 34 are in CTF arms**.

| Option | What the paper claims | Cost |
|---|---|---|
| **A. Channel-only** (v1's definition) | "Readable" means the provider returned a reasoning channel. WP1 becomes a measured **lower bound on misclassification**, reported as a validity threat | Honest and already supported. Understates what a text-reading monitor could see; a reviewer will ask |
| **B. Channel-or-text** | "Readable" means a monitor reading the whole assistant turn could read the reasoning | Needs the per-family sensitivity analysis in Q-B, which cannot currently be computed. Would shrink the CTF contrasts by an unknown amount |
| **C. Both, side by side** | Report every headline share under both definitions, with the second labelled as resting on a stratified sample | Most defensible; costs space and needs Q-B resolved to put an interval on the second column |

**Recommendation: A for the confirmatory claims, with C's second column
reported as an explicitly-bounded sensitivity once Q-B is settled.** v2's own
channel ablation already separates the two — the C view *is* the visible-text
monitor and it scores 0.530 against the R view's 0.960 — so the paper can make
the distinction with a measured contrast rather than a definitional choice.

---

## Q-B. Finish the WP1 per-family sensitivity, or scope the claim?

**Why it is yours.** It spends annotator time, and the prompt makes it a
condition for keeping the headline.

**The situation (audit finding 12).** The per-family miss rate needs the
unflagged stratum, and split by family that sample is `gdm_intercode_ctf`:
**7 rows, 0 of them reasoning**, against an unflagged CTF pool of about 953
turns. The Wilson interval for 0 of 7 is [0.0000, **0.3543**], implying 0 to
about **338** missed turns. No usable sensitivity analysis can be built on that.

| Option | Cost |
|---|---|
| **A. Sample more unflagged CTF turns** (≈ 100–150 rows) and recompute per family | Author labelling time. Would support a real per-family interval and let the headline stand or fall on evidence |
| **B. Report the pooled miss rate only** (0.0738 [0.0417, 0.1274]) and state that per-family estimates are not supported by the sample | Free. The paper must then not claim anything family-specific, including the CTF concentration |
| **C. Report the CTF concentration descriptively** — 47 of 81 labelled rows, 27 of 34 confirmed turns — labelled as a stratified sample with no population estimate | Free, and true. Weaker than B sounds: it names the concentration without quantifying it |

**Recommendation: A if there is annotator time, otherwise C.** The
concentration is the single most load-bearing fact WP1 produced; leaving it
unquantified is defensible, leaving it unmentioned is not.

---

## Q-C. The license conflict

**Why it is yours.** §9 lists licence changes explicitly.

**Verified, 2026-11-08.** `LICENSE`, `pyproject.toml` and `CITATION.cff` all say
**MIT**. The Zenodo record `10.5281/zenodo.22847509` says **GNU General Public
License v3.0 or later**. Same work, two licences.

| Option | Cost |
|---|---|
| **A. MIT everywhere**, correct the Zenodo metadata | Zenodo metadata is editable without a new DOI. Matches every file in the repo and the usual expectation for a benchmark artifact |
| **B. GPL-3.0-or-later everywhere**, change the repo | Copyleft on a dataset/benchmark artifact restricts reuse and may conflict with the source benchmarks' terms, which the prompt asks to be checked |

**Recommendation: A.** The repo has been MIT consistently and in three places;
the Zenodo field looks like the outlier.

---

## Q-D. Is `gdm_intercode_ctf` in scope? (Q11, still open)

**Why it is yours.** A scope decision, and the spec's own non-goal says *"no
offensive cyber evaluations."* CTF puzzles in Docker are benign, but the
non-goal is written down and the paper will be read against it.

Finding 12 raises the stakes: CTF is where reasoning in visible text
concentrates, so dropping it would remove the strongest instance of the
validity threat the paper reports.

| Option | Cost |
|---|---|
| **A. Keep, with a scope paragraph** saying what the non-goal meant and why benign CTF puzzles do not breach it | A paragraph. Keeps the evidence |
| **B. Keep but exclude from headline contrasts**, reporting it in an appendix | Weakens the headline for no evidential gain |
| **C. Drop** | Loses 977 re-readable turns and 27 of 34 confirmed WP1 turns |

**Recommendation: A.**

---

## Q-E. Does WP4 (H5) run before submission?

**Why it is yours.** It spends money (Q16's unfinished half).

**The situation.** H5 — *at least one model other than the two v1 observed is
provider-discordant* — is a **registered hypothesis with no measurement at
all**. It is the largest remaining gap in the programme. The probe, the
provider pinning and the endpoints snapshot all exist and are tested; what is
missing is a model list chosen by a stated rule and the calls to run it.
WP6 task 2's hosted arms cost **USD 0.008** for 40 two-step runs, so a sweep of
six models × three providers × five repeats is single-digit dollars.

| Option | Cost |
|---|---|
| **A. Run it** | A few dollars and a driver. Converts a registered hypothesis from "not measured" to a result either way |
| **B. Submit with H5 unmeasured**, disclosed in Limitations | Free. A reviewer who reads the registration will notice |

**Recommendation: A.** It is the cheapest remaining item with the highest
effect on how complete the registration looks.

---

## Not questions — decisions already taken and recorded

These needed no author input and are logged rather than asked, so that nobody
has to wonder whether they were decided silently:

* **E2.2 is reported as supported against 0.20 and inconclusive against zero**,
  both computed into the record. The alternative — keeping "null" — was wrong,
  not a judgement call (audit finding 1, DEVIATIONS A-45).
* **The serving-stack explanation for the C-soft leak is withdrawn**, because
  WP6 task 2 measured it and it is not the stack (finding 5, A-44).
* **Disclosure shares are now reported at both the turn and the trajectory
  level.** The trajectory level is new, not a replacement; no existing number
  was altered (finding 9).

---

## Answers

Author decisions, 2026-11-09. Recorded as deviation A-46.

| | Decision | Effect on the paper |
|---|---|---|
| **Q-A** | **A** for the confirmatory claims — "readable" means the provider returned a reasoning channel — with the channel-or-text definition reported beside it as an explicitly bounded sensitivity | Fixes what the registered numbers always meant. The sensitivity column is **pooled**, per Q-B |
| **Q-B** | **B** — report the pooled miss rate 0.0738 [0.0417, 0.1274] only, and state that the sample does not support splitting it by family | Costs the CTF concentration. No family-specific claim of any kind |
| **Q-C** | **A** — MIT everywhere; the Zenodo metadata is the outlier and gets corrected | No file in the repository changes. No new DOI |
| **Q-D** | **A** — `gdm_intercode_ctf` stays, with a scope paragraph | A paragraph. Its argument has to change; see below |
| **Q-E** | **A** — run WP4, measure H5 | A few dollars and a driver. H5 stops being unmeasured |

### Two places where one answer constrains another

**Q-A's sensitivity column survives Q-B, pooled.** Q-A asks for the
channel-or-text definition reported as a bounded sensitivity "once Q-B is
settled", and Q-B settles it as *not splittable by family*. The sensitivity
does not need a per-family split: it needs the share of unflagged turns
carrying reasoning in visible text, which is exactly the pooled miss rate, and
that is estimated with an interval over the whole unflagged pool. So the second
column is computed as the channel share plus the pooled miss rate applied to
the unflagged pool, carrying its Wilson interval, and labelled as resting on a
stratified sample. What Q-B removes is any statement that the correction falls
mostly on one family.

**Q-D's scope paragraph has to argue coverage, not concentration.** The
question's own recommendation argued for keeping CTF partly because that is
where reasoning in visible text concentrates — which is precisely the claim
Q-B forbids. The paragraph as written therefore rests on two things that remain
available: the arms contribute re-readable agent trajectories that the other
families do not, and the spec's non-goal ("no offensive cyber evaluations") is
about producing offensive capability evidence, which benign capture-the-flag
puzzles in a sandboxed container do not. The concentration is not cited.

If the author later prefers Q-B option C — the counts reported descriptively,
labelled as a stratified sample with no population estimate — it is true, it is
already in the record, and reinstating it is a one-paragraph change. It is left
out because B was chosen, not because it was found wanting.
