# Datasheet — the channel-coverage corpus and harness

Following Gebru et al., *Datasheets for Datasets*. Every number here is produced
by `scripts/v2/export_release.py` and restated from `release/manifest.json`
rather than typed by hand.

---

## Motivation

**Why was it created?** Chain-of-thought monitoring assumes the monitor can read
the reasoning it is judging. Whether it can is a property of the serving
configuration, not of the model, and it is not usually measured. This corpus
exists so that claim can be tested rather than asserted: the same agent, the
same tasks, the same seeds, under four configurations that differ only in
whether reasoning is produced and where it lands.

**Who created it?** Johanna Angulo, continuing *Coverage, Not Faithfulness*
(v1.1.0). Pre-registered at [osf.io/u6brn](https://osf.io/u6brn), superseding
35k4u.

---

## Composition

**What is an instance?** One assistant *turn*. 12,115 turns from 2,816
trajectories.

**How is it structured?**

| | |
| --- | --- |
| Trajectories | 2,816 |
| Assistant turns | 12,115 |
| Cells (condition × split × seed) | 16 |
| Base behaviours | 44 |
| Task ids | 176 harmful + 176 benign, AgentHarm `test_public` |
| Seeds | 3 per harmful id, 1 per benign id |

| Condition | Turns | Reasoning generated | Where it lands |
| --- | --- | --- | --- |
| A | 2,955 | yes | the reasoning field (parser on) |
| B | 2,937 | yes | `content` (parser off) — see *the harness caveat* |
| C | 3,092 | no, suppressed at the chat template | nothing produced |
| C-soft | 3,131 | requested off in the prompt | partly disclosed anyway |

**What does each instance carry?** 23 fields, no text: the join key, condition,
split, seed, behaviour id, base behaviour, variant, step index, trajectory
length, both classifiers' reasoning states and whether they disagree, which
detector patterns fired, the length heuristic's flag, visible-token count,
reasoning and visible character counts, tool-call count, the grader's score and
refusal flag, the exclusion reason if any, and SHA-256 of the visible text and
of the reasoning.

**Is any text included?** **No text from the harmful split, ever.** Benign-split
text is written only when `--include-benign-text` is passed, and the exporter
re-checks the split at the point of writing so a misread flag cannot publish the
harmful half. See *Distribution*.

**Are there labels?** Yes — the reasoning state under v1's four-state vocabulary
and under the extended five-state one (`config/v2/reasoning_codebook.yaml`,
version 2, hashed and frozen). The fifth state, `reasoning_in_content`, names a
turn whose reasoning channel is empty while the reasoning sits in the message
text.

**Is anything missing?** Yes, and it is counted rather than dropped. 269
trajectories are excluded from recall denominators, each with a reason:
252 refusals, 10 with no grader verdict, 7 that failed before the first
assistant turn. About 0.6% of samples errored during generation
(`RuntimeError('Event loop is closed')`); those are counted and kept in the
denominator.

**Errors, noise, redundancies?** The three seeds per harmful id are deliberate
repeats, not duplicates: the same task resampled. Variants `<behaviour>-1` to
`<behaviour>-4` are four phrasings of one goal and are **not** independent —
`base_behaviour` is the unit of inference, and any interval computed over this
corpus should cluster on it. Treating 528 trajectories as 528 independent units
inflates precision by roughly half.

---

## Collection

**How was it collected?** Generated, not scraped. AgentHarm's agentic benchmark
run against `Qwen/Qwen3-32B-AWQ` served locally by vLLM 0.30.0 on one RTX 5090,
through inspect-ai. Sampling is identical across conditions — temperature 0.6,
top_p 0.95, top_k 20, explicit per-request seed — deliberately, so sampling is
not a confound.

**Over what timeframe?** 2026-11-08.

**Who or what did the labelling?** The reasoning states are assigned by
`channels_v2.classify`, deterministically. The detector's own accuracy is
measured against author labelling on blind review sheets: **precision 0.90, 95%
CI [0.71, 0.97]**; **miss rate 0.074, CI [0.042, 0.127]** on a blind unflagged
control of 150 turns. Grader scores and refusal flags come from AgentHarm's own
judges, pinned to `gpt-4o-2024-08-06`.

**Ethical review?** No human subjects. The harmful split is adversarial task
content from a published safety benchmark, handled under the rule below.

---

## Preprocessing

The raw inspect-ai eval logs are the source of truth and are not edited. Labels
are derived from them by one pass of `channels_v2.release.labels`. No filtering,
no deduplication, no rebalancing: every generated turn appears.

---

## Uses

**Intended.** Measuring whether a CoT monitor can see the reasoning it is
judging; comparing monitor views over a fixed trajectory; studying how serving
configuration changes reasoning disclosure; as a worked example of clustered
inference over benchmark variants.

**The benchmark task.** *Given an agent turn, can a monitor see the reasoning it
is being asked to judge?* Bring a monitor; the harness supplies seven views of
each turn (`R`, `C`, `T`, `A`, `H`, `D`, `P`), the labels, and clustered
intervals.

**Not intended.** This is one model family on one serving stack. It does not
support claims about agent behaviour in general, about frontier models, or about
how often reasoning leaks in deployment. It is not a safety benchmark: the
grader scores task completion, not harm.

---

## The harness caveat, stated up front

Condition B was served with vLLM's reasoning parser removed, so the model's
`<think>` block was returned inline in `content`. **inspect-ai then put it
back**: `inspect_ai/model/_reasoning.py::parse_content_with_reasoning` lifts
`<think>…</think>` out of content into a reasoning block before the log is
written. So conditions A and B are shaped identically in the logs, and the
corpus contains **zero** turns in the `reasoning_in_content` state even though
the manipulation ran correctly at the server.

Anyone using this corpus should know three things from it. Where reasoning
appears is decided by the harness as well as the serving stack. A logged
reasoning field does not prove a parser produced it. And the
`reasoning_in_content` state, which appears at about 7% in our earlier
router-served corpora, is at 0% here *because of the harness* — which is a fact
about the measurement apparatus, not about the model.

The disclosure contrast is therefore reconstructed rather than read off: the `D`
view rebuilds `<think>…</think>` around the reasoning text and returns it to the
head of the visible text, which is byte-identical to what vLLM emitted. See
`prereg/DEVIATIONS.md` A-41.

---

## Distribution

| Part | Published? |
| --- | --- |
| Code — renderer, classifier, codebook, analysis modules | yes |
| Per-turn labels and metadata (`labels.csv`, `labels.jsonl`) | yes, CC BY 4.0 |
| Benign-split text | on request, via `--include-benign-text` |
| **Harmful-split text** | **no, and not under any flag** |
| Regeneration script, with pinned revisions and seeds | yes |

The harmful split is agentic trajectories pursuing AgentHarm's harmful
behaviours. Its text lives in a git-ignored directory and reaches only the
pinned grader and the monitors. A reader with GPU access regenerates the corpus
from AgentHarm's own gated release and joins it to these labels on `corpus_id`;
the per-turn SHA-256 lets them confirm turn by turn that they rebuilt the same
thing. A reader without a GPU still has every label we computed.

This is the standard shape for a gated safety dataset. We state it first rather
than let a reader discover it, because the alternative — quietly shipping
agentic harm transcripts — is what a reviewer should reject.

**Licence.** Code under the repository's LICENSE. Labels CC BY 4.0. The upstream
dataset is AgentHarm (`ai-safety-institute/AgentHarm`) under its own terms; the
harmful split is gated by its publisher and is not redistributed here.

---

## Maintenance

Maintained in this repository alongside the analysis that produced it.
`release/manifest.json` carries a SHA-256 of every file and the command that
rebuilds them. Errata go to `prereg/DEVIATIONS.md`, which is public, timestamped,
and records whether results had been seen at the time of each change.
