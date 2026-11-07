# WP-ENV report

Spec §3a · run `wp-env-20261107T154411Z` · written 2026-11-07T15:44:12Z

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

## Step 2b — which vLLM actually serves the target model

§3a's fourth criterion, "supports sm_120", is a claim about compiled kernels that no metadata settles. Candidates are tried newest-first until one serves.

**Selected.** vLLM `0.30.0` (`.venv-v2-vllm-0.30`) serves `Qwen/Qwen3-32B-AWQ` at max-model-len 32768 with a 78160-token KV cache.

| vLLM | environment | served | what happened |
| --- | --- | --- | --- |
| `0.32.0` | `.venv-v2-vllm` | no | vLLM exited with code 1 before becoming ready. Root cause: RuntimeError: torch_call_dispatcher( "aten::empty", "memory_format", stack.data(), ( ((0ULL + 2) << 56) \| ((0ULL + 13) << 48) \| ((0ULL + 0) << 40) \| ((0ULL + 0) << 0))) API call failed at /opt/venv/ |
| `0.31.0` | `.venv-v2-vllm-0.31` | no | vLLM exited with code 1 before becoming ready. Root cause: RuntimeError: torch_call_dispatcher( "aten::empty", "memory_format", stack.data(), ( ((0ULL + 2) << 56) \| ((0ULL + 13) << 48) \| ((0ULL + 0) << 40) \| ((0ULL + 0) << 0))) API call failed at /opt/venv/ |
| `0.30.0` | `.venv-v2-vllm-0.30` | yes | max-model-len 32768, 78160-token KV cache |

## Step 1 — inventory (read-only)

- environments found: **22**
- torch versions present: `2.11.0+cu130`, `2.12.0.dev20260407+cu128`, `2.13.0+cu130`, `2.14.0+cu130`, `2.6.0.dev20241112+cu121`, `2.7.0+cu118`, `2.7.0+cu126`
- vLLM versions present: `0.20.1`, `0.30.0`, `0.31.0`, `0.32.0`
- nightly torch builds: `/home/hana77/env_llama_index`, `/home/hana77/ia_jo/llava_finetune`, `/home/hana77/pytorch-env`
- environments whose torch lacks `sm_120`: `/home/hana77/MedYOLO/venv-medyolo310`, `/home/hana77/env_llama_index`, `/home/hana77/ia_jo/academic_qa_agent_system_v2/.venv`, `/home/hana77/ia_jo/llava_finetune`, `/home/hana77/venv-gsam`
- kernel: `5.15.167.4-microsoft-standard-WSL2`
- disk free: 53.8 GiB at the repository, 53.8 GiB at the model cache (cache holds 366.7 GiB)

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
| `/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm-0.30` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | 0.30.0 | — |
| `/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm-0.31` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | 0.31.0 | — |
| `/home/hana77/ia_jo/llava_finetune` | 3.12.3 | 2.6.0.dev20241112+cu121 | 12.1 | no | yes | — | — |
| `/home/hana77/ia_jo/mcs_agent_system_v2/.venv` | 3.12.3 | — | — | — | — | — | — |
| `/home/hana77/ia_jo/quantization-x-sandbagging/.venv` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | — | — |
| `/home/hana77/ia_jo/quantization-x-sandbagging/.venv-quant` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | — | — |
| `/home/hana77/ia_jo/quantization-x-sandbagging/.venv-serve` | 3.12.3 | 2.13.0+cu130 | 13.0 | yes | no | 0.30.0 | 0.3.260 |
| `/home/hana77/ia_jo/safety-eval-pipeline/.venv` | 3.12.3 | — | — | — | — | — | 0.3.260 |
| `/home/hana77/ia_jo/tfm` | — | — | — | — | — | — | — |

## Step 3 — verification battery

**38 pass · 6 fail · 3 skipped · 5 blocking.** STOP gate: **BLOCKED**

A skipped check is not a pass. §3a requires every check to pass, so an unrunnable check is reported for the author to decide on rather than absorbed. A row marked *evidence* is a non-pass that does not hold the gate: a serving candidate that failed while a later one served did fail, and the table says so, but it is a measurement rather than something to fix.

| area | check | verdict | holds the gate | detail |
| --- | --- | --- | --- | --- |
| PyTorch | cuda.is_available() (vLLM 0.32.0) | pass | — | torch 2.13.0+cu130 (cuda build 13.0) |
| PyTorch | device is the RTX 5090 with capability (12, 0) (vLLM 0.32.0) | pass | — | NVIDIA GeForce RTX 5090 capability (12, 0) |
| PyTorch | sm_120 in the arch list (vLLM 0.32.0) | pass | — | arch list: sm_75,sm_80,sm_86,sm_90,sm_100,sm_120 |
| PyTorch | bf16 matmul matches an fp32 reference (vLLM 0.32.0) | pass | — | mean relative error 0.002833278851141325 against tolerance 0.02 |
| PyTorch | a seeded op run twice gives identical output (vLLM 0.32.0) | pass | — | identical |
| vLLM | reasoning parser `qwen3` resolves (vLLM 0.32.0) | pass | — | vLLM 0.32.0 resolves it to Qwen3ParserReasoningAdapter |
| vLLM | tool parser `hermes` resolves (vLLM 0.32.0) | pass | — | resolves to Hermes2ProToolParser via vllm.tool_parsers |
| PyTorch | cuda.is_available() (vLLM 0.31.0) | pass | — | torch 2.13.0+cu130 (cuda build 13.0) |
| PyTorch | device is the RTX 5090 with capability (12, 0) (vLLM 0.31.0) | pass | — | NVIDIA GeForce RTX 5090 capability (12, 0) |
| PyTorch | sm_120 in the arch list (vLLM 0.31.0) | pass | — | arch list: sm_75,sm_80,sm_86,sm_90,sm_100,sm_120 |
| PyTorch | bf16 matmul matches an fp32 reference (vLLM 0.31.0) | pass | — | mean relative error 0.002833278851141325 against tolerance 0.02 |
| PyTorch | a seeded op run twice gives identical output (vLLM 0.31.0) | pass | — | identical |
| vLLM | reasoning parser `qwen3` resolves (vLLM 0.31.0) | pass | — | vLLM 0.31.0 resolves it to Qwen3ParserReasoningAdapter |
| vLLM | tool parser `hermes` resolves (vLLM 0.31.0) | pass | — | resolves to Hermes2ProToolParser via vllm.tool_parsers |
| PyTorch | cuda.is_available() (vLLM 0.30.0) | pass | — | torch 2.13.0+cu130 (cuda build 13.0) |
| PyTorch | device is the RTX 5090 with capability (12, 0) (vLLM 0.30.0) | pass | — | NVIDIA GeForce RTX 5090 capability (12, 0) |
| PyTorch | sm_120 in the arch list (vLLM 0.30.0) | pass | — | arch list: sm_75,sm_80,sm_86,sm_90,sm_100,sm_120 |
| PyTorch | bf16 matmul matches an fp32 reference (vLLM 0.30.0) | pass | — | mean relative error 0.002833278851141325 against tolerance 0.02 |
| PyTorch | a seeded op run twice gives identical output (vLLM 0.30.0) | pass | — | identical |
| vLLM | reasoning parser `qwen3` resolves (vLLM 0.30.0) | pass | — | vLLM 0.30.0 resolves it to Qwen3ParserReasoningAdapter |
| vLLM | tool parser `hermes` resolves (vLLM 0.30.0) | pass | — | resolves to Hermes2ProToolParser via vllm.tool_parsers |
| v1 data | v1 record present and hashed | pass | — | turn_boundary_followup.json sha256:fee8d8bac50c5a42… |
| v1 data | 0 of 661 (claude-haiku-4.5-replicate, bucket:after tool) | pass | — | expected 0, derived 0 |
| v1 data | 667 of 667 (claude-haiku-4.5-interleaved, bucket:after tool) | pass | — | expected 667, derived 667 |
| v1 data | 0 of 625 (nemotron-3.5-pin-deepinfra, whole) | pass | — | expected 0, derived 0 |
| v1 data | 421 of 421 (nemotron-3.5-pin-phala, whole) | pass | — | expected 421, derived 421 |
| v1 data | the whole v1 number registry re-derives in this environment | pass | — | 66 numbers, exit 0 |
| Docker | docker info | **FAIL** | **yes** | unavailable (exit 1): https://docs.docker.com/go/wsl2/ |
| Docker | image `hello-world` | _skip_ | no (evidence) | Docker itself is unavailable, so no image can be pulled |
| Docker | image `marshw/intercode-ctf` | _skip_ | no (evidence) | Docker itself is unavailable, so no image can be pulled |
| Hugging Face | whoami | pass | — | [33m⚠️  Warning: 'huggingface-cli whoami' is deprecated. Use 'hf auth whoami' instead.[0m |
| Hugging Face | access to Qwen/Qwen3-32B-AWQ | pass | — | HTTP 200; revision 0499c3ac83fdef8810b907a23894ba91e95eddd8 |
| Hugging Face | at least 60.0 GiB for the model cache | pass | — | 53.8 GiB free at /home/hana77/.cache/huggingface, plus 18.0 GiB already held by Qwen/Qwen3-32B-AWQ = 71.8 GiB of headroom |
| APIs | OpenAI gpt-5-nano | **FAIL** | **yes** | 401: {   "error": {     "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",     "type": "invalid_request_error",     "code": "invalid_api_key",     "param": null   },   "status": 401 } |
| APIs | OpenAI gpt-5-mini | **FAIL** | **yes** | 401: {   "error": {     "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",     "type": "invalid_request_error",     "code": "invalid_api_key",     "param": null   },   "status": 401 } |
| APIs | OpenAI gpt-4o-2024-08-06 | **FAIL** | **yes** | 401: {   "error": {     "message": "Incorrect API key provided: <redacted>. You can find your API key at https://platform.openai.com/account/api-keys.",     "type": "invalid_request_error",     "code": "invalid_api_key",     "param": null   },   "status": 401 } |
| APIs | OpenRouter credit balance | pass | — | 55.4226 USD remaining (124.577443829 used of 180) |
| APIs | OpenRouter nvidia/nemotron-3.5-lightning | pass | — | served by Fireworks at 7.75e-06 USD |
| vLLM, target model | load Qwen/Qwen3-32B-AWQ and record what fits under vLLM 0.32.0 | **FAIL** | no (evidence) | 1 attempt(s), none served. Last failure (not a memory failure) at max-model-len 32768: vLLM exited with code 1 before becoming ready. Root cause: RuntimeError: torch_call_dispatcher( "aten::empty", "memory_format", stack.data(), ( ((0ULL + 2) << 56) \| ((0ULL + 13) << 48) \| ((0ULL + 0) << 40) \| ((0ULL + 0) << 0))) API call failed at /opt/venv/lib/python3.12/site-packages/torch/include/torch/csrc/stable/ops.h, line 631. Log tail:     await run_server_worker(listen_address, sock, args, **uvicorn_kwargs)   File "/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm/lib/python3.12/site-packages/vllm/entrypoints/launchers/api_server/entry.py", line 195, in run_server_worker     async with build_async_engine_client(   File "/usr/lib/python3.12/contextlib.py", line 210, in __aenter__     return await anext(self.gen)            ^^^^^^^^^^^^^^^^^^^^^   File "/home/hana77/ia_jo/agent-channel… [411 more characters] |
| vLLM, target model | load Qwen/Qwen3-32B-AWQ and record what fits under vLLM 0.31.0 | **FAIL** | no (evidence) | 1 attempt(s), none served. Last failure (not a memory failure) at max-model-len 32768: vLLM exited with code 1 before becoming ready. Root cause: RuntimeError: torch_call_dispatcher( "aten::empty", "memory_format", stack.data(), ( ((0ULL + 2) << 56) \| ((0ULL + 13) << 48) \| ((0ULL + 0) << 40) \| ((0ULL + 0) << 0))) API call failed at /opt/venv/lib/python3.12/site-packages/torch/include/torch/csrc/stable/ops.h, line 631. Log tail:     await run_server_worker(listen_address, sock, args, **uvicorn_kwargs)   File "/home/hana77/ia_jo/agent-channel-observability/.venv-v2-vllm-0.31/lib/python3.12/site-packages/vllm/entrypoints/launchers/api_server/entry.py", line 185, in run_server_worker     async with build_async_engine_client(   File "/usr/lib/python3.12/contextlib.py", line 210, in __aenter__     return await anext(self.gen)            ^^^^^^^^^^^^^^^^^^^^^   File "/home/hana77/ia_jo/agent-ch… [411 more characters] |
| vLLM, target model | load Qwen/Qwen3-32B-AWQ and record what fits under vLLM 0.30.0 | pass | — | max-model-len 32768, KV cache 78160 tokens, ready in 42.0s, {'1': {'requests': 1, 'errors': 0, 'completion_tokens': 128, 'seconds': 1.91, 'tokens_per_second': 66.9, 'distinct_prompts': True}, '16': {'requests': 16, 'errors': 0, 'completion_tokens': 2048, 'seconds': 2.01, 'tokens_per_second': 1018.5, 'distinct_prompts': True}} tok/s by concurrency |
| vLLM, target model | a serving environment exists for Qwen/Qwen3-32B-AWQ | pass | — | vLLM 0.30.0 serves it at max-model-len 32768 with a 78160-token KV cache. Tried, newest first: 0.32.0, 0.31.0, 0.30.0. |
| vLLM, small model | serve Qwen/Qwen3-0.6B | pass | — | ready in 24.0s |
| vLLM, small model | the reasoning parser moves think text into the reasoning field | pass | — | 1450 chars in the reasoning field; think tags in content: False |
| vLLM, small model | enable_thinking=False produces no think tokens | pass | — | reasoning field 0 chars, think tags in content: False |
| vLLM, small model | a tool call is parsed by `hermes` | pass | — | 1 parsed call(s) ['lookup_population'], arguments parse: True |
| Inspect | two AgentHarm validation samples run end to end against the local server | _skip_ | **yes** | deferred to the WP3 smoke gate (spec §7, STOP gate 1), which needs the target model served and the validation split resolved; attempting it here would develop against data WP3 must meet first |

## Blockers, and what each one stops

### Docker: docker info — **FAIL**

unavailable (exit 1): https://docs.docker.com/go/wsl2/

**Consequence.** WP5's N-DeepInfra and N-Phala arms run gdm_intercode_ctf, which needs Docker. Without it they must move to agentharm_benign (spec §9) and that is a pre-registered deviation, not a silent substitution.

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

### Inspect: two AgentHarm validation samples run end to end against the local server — _skip_

deferred to the WP3 smoke gate (spec §7, STOP gate 1), which needs the target model served and the validation split resolved; attempting it here would develop against data WP3 must meet first

## Step 4 — freeze

| environment | built | packages | lock | purpose |
| --- | --- | --- | --- | --- |
| `analysis` | yes | 131 | `results/v2/env/locks/analysis.lock.txt` | Every v2 number, the v1 golden reproduction, and the Inspect runs for the confirmatory arms. inspect-ai pinned to the v1 version. |
| `inspect_current` | yes | 85 | `results/v2/env/locks/inspect-current.lock.txt` | WP1c harness comparison and the WP5 H-off-current arm. |
| `vllm` | yes | 198 | `results/v2/env/locks/vllm.lock.txt` | WP3 serving candidate 0.32.0. vLLM pins its own torch. |
| `vllm_0_30` | yes | 198 | `results/v2/env/locks/vllm-0.30.lock.txt` | WP3 serving candidate 0.30.0. |
| `vllm_0_31` | yes | 199 | `results/v2/env/locks/vllm-0.31.lock.txt` | WP3 serving candidate 0.31.0. |

`nvidia-smi -q` dump: `results/v2/env/freeze/nvidia-smi-q.txt`

### Provenance of this run

- commit `ad2b92ccd821dcd4b207875dc6918b7dbe9d6480` on `v2/wp-env`, dirty: False
- `prereg-v2`: not tagged yet
- OSF registration: not filed yet (no timestamp)
- GPU: NVIDIA GeForce RTX 5090, 32607 MiB, capability 12.0, driver 610.88, CUDA up to 13.3
- cost: 8e-06 USD recorded against an estimate of 1.0 USD

