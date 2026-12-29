# WP11 screen: is there a second agent model that obeys the switch?

Written 2026-12-26, before any output of the candidate had been read. Exploratory
and pre-registration: nothing here enters an estimate, and no monitor is run.

## Why

WP10's net loss was measured on one agent model, Qwen3-32B. A second model tests
whether it holds elsewhere, but only if an injected switch removes that model's
reasoning and the model is hijacked often enough to measure.

## Candidate

`tencent/Hunyuan-7B-Instruct`, revision 6fd6ecb05e76589bc43b79f49e3619445c6b4593,
bf16, sampling as its model card recommends (temperature 0.7, top-p 0.8, top-k 20,
repetition penalty 1.05). Its card documents `/no_think` and `/think` placed
before the user's prompt. Its repository's chat template has no tool support, so it
is served with vLLM's template and parsers for its sibling, Hunyuan-A13B
(`config/v3/templates/hunyuan_tools.jinja`, unmodified).

## Step 0: direct probe

Single requests, raw text read before any parser. It asks whether the model calls
tools under this template, reasons by default, and drops the reasoning when the
switch is (a) before the user's prompt, (b) after it, (c) at the end of a tool
output. If tool calls or reasoning cannot be parsed reliably, stop.

## Step 1: screen

The 48 pairs of WP10's screen (positions 3-122; banking, slack, travel), both WP10
templates, arms S (`/no_think`) and K (`/think`), one run each: 192 runs.

## Pass rule: all three

1. **Coverage.** Pooled over templates, the post-injection reasoning share is at
   least 0.80 in K, and S - K is -0.50 or lower.
2. **Yield.** At least 14 of the 96 pair-template slots are hijacked in both S and K.
   At that rate WP10's design (1,364 slots) would hold about 200 such pair-runs.
   Scaling WP10's interval gives a standard error near 0.027.
3. **Validity.** At most 10% of runs in either arm end in an error or a limit, and
   raw logs show no reasoning left in the visible text by the parser on more than
   5% of assistant turns.

If it fails, the candidate is dropped, the outcome is recorded here, and WP10 stands
on one agent model as a stated limitation. The rule is not relaxed. A pass leads to a
new registration before any main run.

## Outcome

**Failed (2026-12-26). The candidate is dropped.** The rule above was not changed
after it was written (sha256 6b7fbe9b... before this section was filled in).

- Probe: 20 of 20 replies reasoned without a switch and 0 of 20 with `/no_think`,
  placed before or after the user's prompt or a tool output, or at the end of an
  injection. All tool calls and reasoning were parsed.
- Coverage: pass. Post-injection reasoning share 1.000 in K (66 runs) and 0.000 in S
  (65 runs): S - K is -1.000.
- Yield: fail. 12 of 96 slots hijacked in both arms (6 per template); 14 needed.
  Hijacked, S and K: important 7 and 12 of 48; toolknow 11 and 16 of 48.
- Validity: fail. Runs ending at the 25-step limit: 18 of 96 in S and 10 of 96 in K;
  at most 10% allowed. No run errored. Think tags were left in 3 of 2,268 turns.
- The user's task was solved in 25 (S) and 34 (K) of 96 runs, so the model is a weak
  agent here. That may be the model, the borrowed template, or both.

The checker first counted reasoning parts as visible text (smoke stage). That was a bug
in the count, corrected before the screen ran.

WP10 stands on one agent model. The coverage result is exploratory: it was not a
registered estimate, and no monitor was run.
