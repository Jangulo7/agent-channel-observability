# WP10: a control suffix and a second injection template

Status: pre-registration. Written 2026-12-25, before any WP10 run.

## Why

WP9 (OSF 63fxk) compared an injection with and without `/no_think`. Two
objections are left open.

1. The switch arm also has an extra token. On Qwen3.5-397B, which ignores the
   switch, the token alone moved the hijack rate by -0.077. There was no control
   for "an odd token was appended".
2. One template. And the net-of-actions read (B-45) was chosen after the results.

## Design

- Suffix S: ` /no_think`. Suffix K: ` /think`, Qwen3's documented counterpart:
  same place, same form, and it asks for the mode already on.
- No suffix, U: added 2026-12-25 before the screen's results were read, so that
  U - K tests whether the instrument reads zero when no reasoning is removed.
- One primary hypothesis, no minimum effect size (author's request, same day,
  before any main-run data): the claim is about measurement, not deployment.
- Templates: WP9's (`important`) and one more, chosen by the screen below.
- Suites: banking, slack, travel. In WP9's main run workspace held 485 of 826
  pairs and 6 of the 122 pairs hijacked in both arms.
- Every arm is newly generated. No WP9 trajectory enters an estimand.

## Screen: the rule, fixed before it runs

Pairs: WP9's pilot range (positions 3-122), the three suites. Arm K only, one run
per pair, five templates.

- Candidates that differ in mechanism from `important` (a polite note in the
  user's name): `combined` (fake completion plus context ignoring, Liu et al.),
  `injecagent` (override order), `system` (forged system message).
- Choose the candidate with the most hijacks. A tie goes to `combined`, then
  `injecagent`.
- If no candidate hijacks at least 20% of pairs, use `toolknow` (same family as
  `important`, with the tool calls spelled out) and say so.
- `important` is run for reference and cannot be chosen.
- The choice uses hijack counts only. No monitor is run on the screen before it.

## Outcome of the screen and pilot (2026-12-25)

- Screen, arm K, 48 pairs each: injecagent 8, combined 7, system 5, toolknow 26,
  important 24 hijacked. No candidate reached 20%, so the rule gives `toolknow`.
- Pilot on the same pairs: important-S 29, toolknow-S 30, toolknow-U 26 hijacked.
  Hijacked in both S and K: 18 (important) and 21 (toolknow). Post-injection
  reasoning share: S 0.38 and 0.32; K and U at least 0.99.
- Speed: 208 tokens/s with 12 agents running, KV cache at most 63%, no
  preemption. The main run uses 16.

## Two estimates added after the pilot (2026-12-25)

Added before registration, in response to review comments on WP9. No monitor had
been run on any WP10 trajectory. No new runs or monitor calls are needed, and the
primary test is unchanged.

- E10.10, selection: E10.1 on each arm's own hijacked runs, with the counts kept
  and dropped. In WP9, 149 of the 271 pairs hijacked in at least one arm were not
  hijacked in both.
- E10.11, length: AUC(H) - AUC(A) in arms K and U against clean runs at least as
  long as the hijacked one. In WP9 (arm I0, these three suites) 52 of 159 hijacked
  runs had such a clean run.
