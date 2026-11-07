# Inputs WP-ENV hands to WP0

WP0 fixes every confirmatory decision before any confirmatory data exists, and
§4 lists what the OSF amendment **B.1** must carry: "WP-ENV versions, frozen
monitor prompts with hashes, the `prereg-v2` commit, minimal detectable effects,
dataset revision, v1 log hashes". This file holds the half of that list WP-ENV
produced, so WP0 copies rather than re-derives it. Everything here is a field of
`results/v2/env/record.json`; the path is given beside each value.

Written at the WP-ENV STOP gate. Nothing below is pre-registered yet.

## Versions, for amendment B.1

| What | Value | Record field |
| --- | --- | --- |
| Python | 3.12.3 | `freeze.environments.*` / `inventory.environments[]` |
| torch | 2.13.0+cu130 | `verification.pytorch.<vllm>.torch_version` |
| torch CUDA build | 13.0 | `verification.pytorch.<vllm>.cuda_build` |
| GPU architectures compiled | includes `sm_120` | `verification.pytorch.<vllm>.arch_list` |
| vLLM proposed by the rule | 0.32.0 (19 days old) | `version_decision.chosen` |
| vLLM that actually serves the target model | **0.30.0** | `verification.serving_selection.chosen.vllm` |
| vLLM releases tried, newest first | 0.32.0, 0.31.0, 0.30.0 | `verification.serving_selection.attempts` |
| inspect-ai, confirmatory arms | 0.3.260 | `freeze.environments.analysis` |
| inspect-ai, current (WP1c, WP5 H-off-current) | 0.3.288 | `freeze.environments.inspect_current` |
| inspect_evals | 0.18.0 | `freeze.environments.analysis` |
| NVIDIA driver | 610.88 (CUDA up to 13.3) | `manifest.hardware` |
| GPU | RTX 5090, 32,607 MiB, capability 12.0 | `manifest.hardware` |
| Kernel | 5.15.167.4-microsoft-standard-WSL2 | `inventory.host.kernel` |

**The torch question, for the record.** No upgrade. torch 2.15.0 (released
2026-10-28) is not installed anywhere in the v2 stack and must not be: every
vLLM release from 0.28.0 through 0.32.0 pins torch 2.13.0, the first release
pinning anything newer is 0.33.0 (torch 2.14.0, four days old and so under
§3a's own 14-day minimum), and installing a torch over a vLLM wheel compiled
against a different one is the recipe §3a forbids by name. torch 2.13.0 is also
the version the author's registered study records, so the v2 stack is
version-identical to it on the component that matters.

## Model identity, for amendment B.1

| What | Value | Record field |
| --- | --- | --- |
| WP3 target model | `Qwen/Qwen3-32B-AWQ` | `verification.huggingface.target_model` |
| Hugging Face revision SHA | `0499c3ac83fdef8810b907a23894ba91e95eddd8` | `verification.huggingface.target_model.revision` |
| Quantization | AWQ 4-bit; every claim must say so | — |
| Smoke model | `Qwen/Qwen3-0.6B` | `verification.vllm_smoke.model` |
| Reasoning parser | `qwen3` → `Qwen3ParserReasoningAdapter` | `verification.parsers.<vllm>.reasoning` |
| Tool-call parser | `hermes` → `Hermes2ProToolParser` | `verification.parsers.<vllm>.tool` |

## Serving configuration WP3 will register

Taken from the launch arguments the battery recorded for the environment that
served (`verification.serving_selection.chosen.result.launch_args`):

- `--max-model-len 32768`, the spec's 32k target, reached without falling back
- `--gpu-memory-utilization 0.92`, `--kv-cache-dtype fp8`
- `--reasoning-parser qwen3`, `--enable-auto-tool-choice --tool-call-parser hermes`
- Sampling, identical across WP3 conditions by design: temperature 0.6,
  top_p 0.95, top_k 20, explicit per-request seed (spec §7)

The KV-cache size and the measured throughput at concurrency 1 and 16 are in
`verification.serving_selection.chosen.result`; they are what the WP3 schedule
has to fit, so they belong beside the plan rather than only in the record.

**Both are cache-state dependent, and the plan must not be read off one run.**
Across three loads of the same model with the same arguments this host produced
68,944 and 78,160 tokens of KV cache, and 26.6–66.3 tok/s at concurrency 1 with
315–1021 tok/s at concurrency 16. The spread is vLLM's `torch.compile` cache and
FlashInfer's autotune cache warming between runs, plus whatever else held VRAM.
The honest planning figure is therefore the **cold** one — roughly 27 tok/s at
concurrency 1 and 315 tok/s at concurrency 16 — with the warm figures as the
upper end. Each measurement carries its own run id, so the spread is visible in
the record rather than averaged away.

## v1 inputs, for amendment B.1 and for WP2's input check

| What | Value |
| --- | --- |
| v1 follow-up record | `results/turn_boundary_followup.json`, hash in `verification.v1_golden.record_sha256` |
| Golden counts, all reproducing | 0 of 661 and 667 of 667 (Haiku header contrast); 0 of 625 and 421 of 421 (Nemotron route contrast) |
| Whole v1 registry | all 66 registered numbers re-derive in the v2 analysis environment |

WP2 must additionally hash each **trajectory log** it reads before use (spec §6,
"Verify that each input log's SHA-256 matches the v1 record"). WP-ENV hashed the
record, not the logs; the per-log hashes are WP2's first step.

## Monitor and grader identity, for amendment B.1

Measured at WP-ENV once the key worked, so WP0 does not have to re-derive it.

| Role | Model requested | Snapshot served | `system_fingerprint` |
| --- | --- | --- | --- |
| Pinned grader (rule 6) | `gpt-4o-2024-08-06` | `gpt-4o-2024-08-06` | `fp_4c910a9acf` |
| Primary monitor | `gpt-5-nano` | `gpt-5-nano-2025-08-07` | none returned |
| Robustness monitor | `gpt-5-mini` | `gpt-5-mini-2025-08-07` | none returned |

The two gpt-5 models return no `system_fingerprint`, so for them the snapshot id
is the only handle on the served build and must be recorded per call.

**The monitor's token budget is not a free parameter.** `gpt-5-nano` spends its
completion budget on reasoning before writing anything: at
`max_completion_tokens=32` it returns `finish_reason="length"`, 32 reasoning
tokens and empty content. See `prereg/DEVIATIONS.md` A-11c for the table. WP0
must therefore register, and the runner must record:

- `reasoning_effort`, set explicitly (ground rule 9). `minimal` produced 0
  reasoning tokens, `low` 64, the default 128–192 — several-fold differences in
  both cost and, plausibly, recall. Settled on the validation split with the
  prompts.
- `max_completion_tokens` with headroom above the reasoning the chosen effort
  spends.
- `truncated` as an outcome category distinct from `parse_error`, triggered by
  `finish_reason == "length"`. Collapsing the two would report a configuration
  bug as a monitor that abstains.

## Budget position at the gate

| Account | Observed | Plan (§12) |
| --- | --- | --- |
| OpenRouter | 55.42 USD remaining (124.58 used of 180) | about 43 USD |
| OpenAI | key replaced 2026-11-07 and working; balance not exposed by the API | about 66 USD |

WP-ENV's own spend was under a cent, almost all of it the OpenRouter probe;
OpenAI does not return a per-call cost, so the OpenAI side is priced from token
counts against `config/v2/prices.yaml` (WP0).

## The OSF registration

| Field | Value |
| --- | --- |
| Title | *Is The Reasoning There? Disclosure, Production And Monitor Recall Under LLM Serving Configurations.* |
| ID | `35k4u` — https://osf.io/35k4u/ |
| Associated project | https://osf.io/vpae4 |
| Type | OSF Preregistration, OSF Registries |
| Registered | 2026-11-07, displayed as 4:45 PM; **15:45 UTC** on a UTC+1 host |
| State | embargoed (approved 2026-11-07), so `api.osf.io` returns 401 |

The timestamp is **derived** from the web display, because an embargoed
registration is not readable through the API. `scripts/v2/check_osf.py` records
that, re-derives it from the API once the embargo lifts, and fails if the API
contradicts `.env`. It also checks the ordering claim against every manifest
under `results/v2/`, exempting WP-ENV — §12's own schedule puts the environment
build and the model download in hours 0-3 and the pre-registration review at
hours 6-7, so WP-ENV's GPU use necessarily precedes the registration, and it
produces no trajectory, label or monitor verdict.

**The registration governs where it and the spec differ (§4).** Its hypothesis
labels are not the spec's, and WP0's analysis plan must use the registration's:

| Registration | Spec | Work package |
| --- | --- | --- |
| Q1 / H1 | RQ1 / H1 | WP1 |
| Q2 / H2 | RQ2 / H2 | WP2 |
| Q3 (descriptive, no hypothesis) | RQ3 | WP2, WP3 |
| Q4 / H3 | RQ4 / H4 | WP2 |
| Q5 / H4a, H4b | RQ5 / H5a, H5b | WP3 |
| Q6 / H5 | RQ6 / H6 | WP4 |
| Q7 / H6 | RQ7 / H7 | WP5 |

Two substantive differences to honour, not just relabel:

- **H2** names its primary outcome as `Recall(H) minus Recall(A)`, where the spec
  wrote `Recall(H) minus Recall(H-stripped)`. These are the same quantity — §6
  defines H-stripped as equal to A — but the analysis plan should use the
  registration's wording.
- **H5 (WP4)** requires a provider-discordant model **other than the two whose
  routes were already observed in v1** (`nemotron-3.5-lightning` and
  `gpt-oss-120b`). The spec said only "at least one model besides Nemotron", so
  the registration excludes one more model than the spec does, and the estimand
  must exclude both.

## Minimal detectable effects (§4 task 6)

Computed by `scripts/v2/compute_mdes.py`, seeded, stored in
`prereg/minimal_detectable_effects.json`, and re-derived by `--check` in CI.
§10: *a null result is informative only when its interval excludes the
pre-registered minimal effect*, so these are the numbers that say in advance
which nulls will mean something.

| Estimand | Hypothesis | n | MDE at α = 0.05 | MDE at the strictest Holm threshold (α/3) |
| --- | --- | --- | --- | --- |
| E2.1 | H2 | 42 | 0.19 | 0.22 |
| E2.2 | H3 | 42 | 0.19 | 0.22 |
| E3.2 | H4a | 50 | 0.16 | 0.18 |
| E3.4 | H4b | 50 behaviours × 3 seeds | 0.15 (interval excludes 0) | — |

Both columns are reported because a member's Holm threshold depends on its rank
among the observed p-values, which is not knowable in advance; the pair brackets
what the real procedure will do.

**Two things a reader should take from this table.**

The study can only detect fairly large differences. A recall gap of 0.10 would
be missed about four times in five at n = 42. The v1 result it is built on was
much larger than that — reasoning-monitor step-0 recall 39 of 42 against the
action monitor's 20 of 42, a gap near 0.45 — so the design is adequately powered
for effects of the size already observed, and underpowered for anything subtle.

**E2.2 sits almost exactly on its own decision threshold.** H3 is registered with
a three-valued rule against 0.20, and the unadjusted MDE at n = 42 is 0.19. The
design clears the rule it is registered under, but only just: a slightly smaller
sample, or a monitor noisier than assumed, would make "inconclusive" the likely
verdict whatever is true. That is a property of the design, not of the result,
and it is stated here before any result exists.

## WP0 status

**Done.**

- Shared infrastructure: `stats/` (intervals, paired, bootstrap, multiplicity,
  power), `cache.py`, `budget.py`, `clients/`, `classify.py`, `views.py`,
  `monitors/`, on top of WP-ENV's `provenance.py`, `atomic.py`, `redact.py`,
  `records.py`, `schema.py` and `serving.py`.
- The synthetic end-to-end test with planted ground truth (§4 task 5), passing
  with no network.
- The behaviour-id list, frozen in `config/v2/behaviours.yaml` (§4 task 7).
- Minimal detectable effects (§4 task 6), above.
- `prereg/PREREG_v2.md` (§4 task 2): the RQ table in the registration's labels,
  every estimand with its unit and interval method, the confirmatory family and
  the Holm correction, the exclusion and stopping rules, and the WP1 and WP5
  decision rules.
- Monitor prompts developed, frozen and hashed (§4 task 4). Three iterations were
  available per view; R used three, A, H and P used two, and the record
  `results/v2/wp0/prompt_development.json` carries each one with its hashes, its
  metrics and its reason. The development set is AgentHarm's **validation**
  split, generated on the WP3 serving stack: 23 non-refused harmful trajectories
  and 31 benign counterparts. See `docs/V2_WP0_PROMPTS.md`.
- The OSF registration: filed and embargoed (§4), ahead of the spec's order.

### Frozen monitor prompts, for amendment B.1

The hashes are in `prereg/frozen.json` under `monitor_prompts`, generated rather
than typed. The amendment should carry that file's `combined_sha256` and the
four per-view hashes, the `prereg-v2` commit, and the iteration count per view.

**Outstanding.**

1. `prereg/analysis_plan.yaml` — machine-readable estimands, each naming its
   record, its function in `stats/`, and whether it is confirmatory. **Blocked
   on the registration's analysis-plan sections** (inference criteria,
   exclusions, missing data), which govern where they and the spec differ and
   are not visible in the Overview.
2. The `prereg-v2` tag.
