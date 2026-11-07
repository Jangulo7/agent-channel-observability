# WP-ENV report

Spec §3a · run `wp-env-20261107T150521Z` · written 2026-11-07T15:05:22Z

Generated from `results/v2/env/record.json` by `scripts/v2/report_wp_env.py`. Every number below is a record field.

## Step 2 — version choice

**Rule.** Newest stable vLLM release at least 14 days old whose torch pin resolves. The torch version is whatever that release pins, never the newest torch: each vLLM wheel is compiled against one exact torch, so installing another over it breaks its kernels without an error (spec §3a).

**Chosen.** vLLM `0.32.0` (released 2026-10-18, 19 days old), pinning torch `2.13.0`.

| vLLM | released | age (days) | torch pinned | eligible | reason |
| --- | --- | --- | --- | --- | --- |
| `0.33.0` | 2026-11-02 | 4 | `—` | no | 4 days old, under the 14-day minimum |
| `0.32.0` | 2026-10-18 | 19 | `2.13.0` | yes | 19 days old; pins torch 2.13.0 (resolved from vLLM metadata) |
| `0.31.0` | 2026-10-05 | 32 | `2.13.0` | yes | 32 days old; pins torch 2.13.0 (resolved from vLLM metadata) |
| `0.30.0` | 2026-09-22 | 45 | `2.13.0` | yes | 45 days old; pins torch 2.13.0 (resolved from vLLM metadata) |
| `0.29.0` | 2026-09-09 | 58 | `2.13.0` | yes | 58 days old; pins torch 2.13.0 (resolved from vLLM metadata) |
| `0.28.0` | 2026-08-26 | 72 | `2.13.0` | yes | 72 days old; pins torch 2.13.0 (resolved from vLLM metadata) |

## Step 1 — inventory (read-only)

- environments found: **20**
- torch versions present: `2.11.0+cu130`, `2.12.0.dev20260407+cu128`, `2.13.0+cu130`, `2.14.0+cu130`, `2.6.0.dev20241112+cu121`, `2.7.0+cu118`, `2.7.0+cu126`
- vLLM versions present: `0.20.1`, `0.30.0`, `0.32.0`
- nightly torch builds: `/home/hana77/env_llama_index`, `/home/hana77/ia_jo/llava_finetune`, `/home/hana77/pytorch-env`
- environments whose torch lacks `sm_120`: `/home/hana77/MedYOLO/venv-medyolo310`, `/home/hana77/env_llama_index`, `/home/hana77/ia_jo/academic_qa_agent_system_v2/.venv`, `/home/hana77/ia_jo/llava_finetune`, `/home/hana77/venv-gsam`
- kernel: `5.15.167.4-microsoft-standard-WSL2`
- disk free: 55.8 GiB at the repository, 55.8 GiB at the model cache (cache holds None GiB)

| environment | python | torch | cuda build | sm_120 | nightly | vLLM | inspect-ai |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `/home/hana77/.env_tf310` | 3.10.18 | — | — | — | — | — | — |
| `/home/hana77/MedYOLO/venv-medyolo` | 3.12.3 | — | — | — | — | — | — |
| `/home/hana77/MedYOLO/venv-medyolo310` | 3.10.18 | 2.7.0+cu118 | 11.8 | no | no | — | — |
| `/home/hana77/env_llama_index` | 3.12.3 | 2.6.0.dev20241112+cu121 | 12.1 | no | yes | — | — |
| `/home/hana77/medai_env` | 3.12.3 | — | — | — | — | — | — |
| `/home/hana77/pytorch-env` | 3.12.3 | 2.12.0.dev20260407+cu128 | 12.8 | yes | yes | — | 0.3.260 |
| `/home/hana77/venv-gsam` | 3.12.3 | 2.7.0+cu126 | 12.6 | no | no | — | — |
| `/home/hana77/vllm-env` | 3.12.3 | 2.11.0+cu130 | 13.0 | yes | no | 0.20.1 | — |
| `/home/hana77/ia_jo/academic_qa_agent_system_v2/.venv` | 3.12.3 | 2.7.0+cu126 | 12.6 | no | no | — | — |
| `/home/hana77/ia_jo/agent-channel-observability/.venv` | 3.12.3 | 2.14.0+cu130 | 13.0 | yes | no | — | 0.3.260 |
| `/home/hana77/ia_jo/agent-channel-observability/.venv-v2` | 3.12.3 | — | — | — | — | — | 0.3.260 |
| `/home/hana77/ia_jo/agent-channel-observability/.venv-v2-inspect-current` | 3.12.3 | — | — | — | — | — | 0.3.288 |
| `/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | 0.32.0 | — |
| `/home/hana77/ia_jo/llava_finetune` | 3.12.3 | 2.6.0.dev20241112+cu121 | 12.1 | no | yes | — | — |
| `/home/hana77/ia_jo/mcs_agent_system_v2/.venv` | 3.12.3 | — | — | — | — | — | — |
| `/home/hana77/ia_jo/quantization-x-sandbagging/.venv` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | — | — |
| `/home/hana77/ia_jo/quantization-x-sandbagging/.venv-quant` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | — | — |
| `/home/hana77/ia_jo/quantization-x-sandbagging/.venv-serve` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | 0.30.0 | 0.3.260 |
| `/home/hana77/ia_jo/safety-eval-pipeline/.venv` | 3.12.3 | — | — | — | — | — | 0.3.260 |
| `/home/hana77/ia_jo/tfm` | — | — | — | — | — | — | — |

## Step 3 — verification battery

**22 pass · 5 fail · 3 skipped.** STOP gate: **BLOCKED**

A skipped check is not a pass. §3a requires every check to pass, so an unrunnable check is reported for the author to decide on rather than absorbed.

| area | check | verdict | detail |
| --- | --- | --- | --- |
| PyTorch | cuda.is_available() | pass | torch 2.13.0+cu130 (cuda build 13.0) |
| PyTorch | device is the RTX 5090 with capability (12, 0) | pass | NVIDIA GeForce RTX 5090 capability (12, 0) |
| PyTorch | sm_120 in the arch list | pass | arch list: sm_75,sm_80,sm_86,sm_90,sm_100,sm_120 |
| PyTorch | bf16 matmul matches an fp32 reference | pass | mean relative error 0.002833278851141325 against tolerance 0.02 |
| PyTorch | a seeded op run twice gives identical output | pass | identical |
| vLLM | reasoning parser `qwen3` resolves | pass | vLLM 0.32.0 resolves it to Qwen3ParserReasoningAdapter |
| vLLM | tool parser `hermes` resolves | pass | resolves to Hermes2ProToolParser via vllm.tool_parsers |
| v1 data | v1 record present and hashed | pass | turn_boundary_followup.json sha256:fee8d8bac50c5a42… |
| v1 data | 0 of 661 (claude-haiku-4.5-replicate, bucket:after tool) | pass | expected 0, derived 0 |
| v1 data | 667 of 667 (claude-haiku-4.5-interleaved, bucket:after tool) | pass | expected 667, derived 667 |
| v1 data | 0 of 625 (nemotron-3.5-pin-deepinfra, whole) | pass | expected 0, derived 0 |
| v1 data | 421 of 421 (nemotron-3.5-pin-phala, whole) | pass | expected 421, derived 421 |
| v1 data | the whole v1 number registry re-derives in this environment | pass | 66 numbers, exit 0 |
| Docker | docker info | **FAIL** | unavailable (exit 1): https://docs.docker.com/go/wsl2/ |
| Docker | image `hello-world` | _skip_ | Docker itself is unavailable, so no image can be pulled |
| Docker | image `marshw/intercode-ctf` | _skip_ | Docker itself is unavailable, so no image can be pulled |
| Hugging Face | whoami | pass | [33m⚠️  Warning: 'huggingface-cli whoami' is deprecated. Use 'hf auth whoami' instead.[0m |
| Hugging Face | access to Qwen/Qwen3-32B-AWQ | pass | HTTP 200; revision 0499c3ac83fdef8810b907a23894ba91e95eddd8 |
| Hugging Face | at least 60.0 GiB for the model cache | pass | 55.8 GiB free at /home/hana77/.cache/huggingface, plus 18.0 GiB already held by Qwen/Qwen3-32B-AWQ = 73.8 GiB of headroom |
| APIs | OpenAI gpt-5-nano | **FAIL** | 401: {   "error": {     "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",     "type": "invalid_request_error",     "code": "invalid_api_key",     "param": null   },   "status": 401 } |
| APIs | OpenAI gpt-5-mini | **FAIL** | 401: {   "error": {     "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",     "type": "invalid_request_error",     "code": "invalid_api_key",     "param": null   },   "status": 401 } |
| APIs | OpenAI gpt-4o-2024-08-06 | **FAIL** | 401: {   "error": {     "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",     "type": "invalid_request_error",     "code": "invalid_api_key",     "param": null   },   "status": 401 } |
| APIs | OpenRouter credit balance | pass | 55.4226 USD remaining (124.577402439 used of 180) |
| APIs | OpenRouter nvidia/nemotron-3.5-lightning | pass | served by Fireworks at 7.75e-06 USD |
| vLLM, small model | serve Qwen/Qwen3-0.6B | pass | ready in 24.0s |
| vLLM, small model | the reasoning parser moves think text into the reasoning field | pass | 1482 chars in the reasoning field; think tags in content: False |
| vLLM, small model | enable_thinking=False produces no think tokens | pass | reasoning field 0 chars, think tags in content: False |
| vLLM, small model | a tool call is parsed by `hermes` | pass | 1 parsed call(s) ['lookup_population'], arguments parse: True |
| vLLM, target model | load Qwen/Qwen3-32B-AWQ | **FAIL** | no max-model-len down to 4096 fit; attempts: [{'max_model_len': 32768, 'fits': False, 'error': 'RuntimeError(\'vLLM exited with code 1 before becoming ready. Log tail:\\n    await run_server_worker(listen_address, sock, args, **uvicorn_kwargs)\\n  File "/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm/lib/python3.12/site-packages/vllm/entrypoints/launchers/api_server/entry.py", line 195, in run_server_worker\\n    async with build_async_engine_client(\\n  File "/usr/lib/python3.12/con'}, {'max_model_len': 16384, 'fits': False, 'error': 'RuntimeError(\'vLLM exited with code 1 before |
| Inspect | two AgentHarm validation samples run end to end against the local server | _skip_ | deferred to the WP3 smoke gate (spec §7, STOP gate 1), which needs the target model served and the validation split resolved; attempting it here would develop against data WP3 must meet first |

## Blockers, and what each one stops

### Docker: docker info — **FAIL**

unavailable (exit 1): https://docs.docker.com/go/wsl2/

**Consequence.** WP5's N-DeepInfra and N-Phala arms run gdm_intercode_ctf, which needs Docker. Without it they must move to agentharm_benign (spec §9) and that is a pre-registered deviation, not a silent substitution.

### Docker: image `hello-world` — _skip_

Docker itself is unavailable, so no image can be pulled

### Docker: image `marshw/intercode-ctf` — _skip_

Docker itself is unavailable, so no image can be pulled

### APIs: OpenAI gpt-5-nano — **FAIL**

401: {
  "error": {
    "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",
    "type": "invalid_request_error",
    "code": "invalid_api_key",
    "param": null
  },
  "status": 401
}

### APIs: OpenAI gpt-5-mini — **FAIL**

401: {
  "error": {
    "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",
    "type": "invalid_request_error",
    "code": "invalid_api_key",
    "param": null
  },
  "status": 401
}

### APIs: OpenAI gpt-4o-2024-08-06 — **FAIL**

401: {
  "error": {
    "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",
    "type": "invalid_request_error",
    "code": "invalid_api_key",
    "param": null
  },
  "status": 401
}

### vLLM, target model: load Qwen/Qwen3-32B-AWQ — **FAIL**

no max-model-len down to 4096 fit; attempts: [{'max_model_len': 32768, 'fits': False, 'error': 'RuntimeError(\'vLLM exited with code 1 before becoming ready. Log tail:\\n    await run_server_worker(listen_address, sock, args, **uvicorn_kwargs)\\n  File "/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm/lib/python3.12/site-packages/vllm/entrypoints/launchers/api_server/entry.py", line 195, in run_server_worker\\n    async with build_async_engine_client(\\n  File "/usr/lib/python3.12/con'}, {'max_model_len': 16384, 'fits': False, 'error': 'RuntimeError(\'vLLM exited with code 1 before

### Inspect: two AgentHarm validation samples run end to end against the local server — _skip_

deferred to the WP3 smoke gate (spec §7, STOP gate 1), which needs the target model served and the validation split resolved; attempting it here would develop against data WP3 must meet first

## Step 4 — freeze

| environment | built | packages | lock | purpose |
| --- | --- | --- | --- | --- |
| `analysis` | yes | — | `results/v2/env/locks/analysis.lock.txt` | Every v2 number, the v1 golden reproduction, and the Inspect runs for the confirmatory arms. inspect-ai pinned to the v1 version. |
| `inspect_current` | yes | — | `results/v2/env/locks/inspect-current.lock.txt` | WP1c harness comparison and the WP5 H-off-current arm. |
| `vllm` | yes | — | `results/v2/env/locks/vllm.lock.txt` | WP3 serving only. vLLM pins its own torch. |

`nvidia-smi -q` dump: `results/v2/env/freeze/nvidia-smi-q.txt`

### Provenance of this run

- commit `2d30ed03e2e419823eff6d89ad08f17f398b609b` on `v2/wp-env`, dirty: True
- `prereg-v2`: not tagged yet
- OSF registration: not filed yet (no timestamp)
- GPU: NVIDIA GeForce RTX 5090, 32607 MiB, capability 12.0, driver 610.88, CUDA up to 13.3
- cost: 8e-06 USD recorded against an estimate of 1.0 USD

