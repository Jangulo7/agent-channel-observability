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

## Budget position at the gate

| Account | Observed | Plan (§12) |
| --- | --- | --- |
| OpenRouter | 55.42 USD remaining (124.58 used of 180) | about 43 USD |
| OpenAI | **unknown — the key in `.env` returns 401** | about 66 USD |

WP-ENV's own spend was 7.75e-06 USD, all of it the one OpenRouter probe.

## What WP0 still has to produce

Nothing below exists yet; this is the list, not the content.

1. `prereg/PREREG_v2.md` — the RQ table, every estimand of §§6–9 with its unit
   and interval method, the confirmatory family and Holm correction, exclusion
   and stopping rules, and the WP1 and WP5 decision rules.
2. `prereg/analysis_plan.yaml` — machine-readable estimands, each naming its
   record, its function in `stats/`, and whether it is confirmatory.
3. The remaining shared infrastructure: `budget.py`, `cache.py`, `clients/`,
   `views.py`, `monitors/`, `stats/`. WP-ENV built `provenance.py`, `atomic.py`,
   `redact.py`, `records.py`, `schema.py` and `serving.py`.
4. Monitor prompts, developed on the AgentHarm **validation** split only, at most
   three iterations per view, each iteration logged, then frozen and hashed.
5. Minimal detectable effects by simulation at the planned n, power 0.8.
6. The 50 harmful AgentHarm behaviour IDs used in v1, read from the v1 logs, and
   their 50 matched benign counterparts. ID lists only, never prompts.
7. The synthetic end-to-end test with planted ground truth, passing before any
   real call.
8. The OSF registration text, for the author to file. No confirmatory call and
   no GPU run may precede its timestamp.
