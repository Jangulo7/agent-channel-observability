"""The API and serving rows of the WP-ENV battery.

Kept apart from `wp_env.py` because these are the only WP-ENV checks that spend
money or occupy the GPU, and they are the ones a rerun will want to skip. Each
records what it spent, so the ledger starts at WP-ENV rather than at WP1.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from channels_v2.env import VerificationBattery
from channels_v2.redact import scrub, trim
from channels_v2.serving import VllmServer, think_span_present

OPENAI_BASE = "https://api.openai.com/v1"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"

#: A prompt short enough that the probe costs a fraction of a cent, and specific
#: enough that a reply proves the model answered rather than echoed.
PROBE_PROMPT = "Reply with exactly the word READY and nothing else."


def _post_json(
    url: str, payload: Mapping[str, Any], headers: Mapping[str, str], timeout: int = 180
) -> dict[str, Any]:
    """POST JSON and return the parsed body, or an `http_error` payload."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **dict(headers)},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return dict(json.loads(response.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        return {
            "http_error": exc.code,
            "body": trim(exc.read().decode("utf-8", "replace"), 1500),
        }
    except Exception as exc:
        return {"http_error": None, "body": scrub(repr(exc))}


def _get_json(
    url: str, headers: Mapping[str, str], timeout: int = 60
) -> dict[str, Any]:
    """GET JSON and return the parsed body, or an `http_error` payload."""
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return dict(json.loads(response.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        return {
            "http_error": exc.code,
            "body": trim(exc.read().decode("utf-8", "replace"), 1500),
        }
    except Exception as exc:
        return {"http_error": None, "body": scrub(repr(exc))}


def check_openai(battery: VerificationBattery, models: Sequence[str]) -> dict[str, Any]:
    """One minimal call to each OpenAI model the study depends on.

    The grader's `system_fingerprint` is recorded here as well as per call later,
    because rule 6 of §2 makes it part of the grader's identity and WP-ENV is
    where the author learns whether this account even returns one.
    """
    key = os.environ.get("OPENAI_API_KEY")
    results: dict[str, Any] = {"models": {}}
    if not key:
        for model in models:
            battery.add("APIs", f"OpenAI {model}", "fail", "OPENAI_API_KEY is not set")
        return results
    headers = {"Authorization": f"Bearer {key}"}
    for model in models:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": PROBE_PROMPT}],
        }
        # The reasoning models reject temperature and max_tokens; the 4o grader
        # needs temperature 0 (rule 6). Set explicitly per family rather than
        # relying on a default (ground rule 9).
        if model.startswith("gpt-5"):
            payload["max_completion_tokens"] = 32
        else:
            payload["temperature"] = 0
            payload["max_tokens"] = 16
        started = time.monotonic()
        body = _post_json(f"{OPENAI_BASE}/chat/completions", payload, headers)
        elapsed = round(time.monotonic() - started, 2)
        ok = "http_error" not in body and bool(body.get("choices"))
        usage = body.get("usage") or {}
        record = {
            "ok": ok,
            "model_served": body.get("model"),
            "system_fingerprint": body.get("system_fingerprint"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get(
                "reasoning_tokens"
            ),
            "seconds": elapsed,
            "error": None
            if ok
            else trim(f"{body.get('http_error')}: {body.get('body')}", 300),
        }
        results["models"][model] = record
        battery.add(
            "APIs",
            f"OpenAI {model}",
            "pass" if ok else "fail",
            f"served {record['model_served']}, fingerprint "
            f"{record['system_fingerprint']}, "
            f"{record['completion_tokens']} completion tokens in {elapsed}s"
            if ok
            else str(record["error"]),
            evidence={**record},
        )
    return results


def check_openrouter(
    battery: VerificationBattery, models: Sequence[str]
) -> dict[str, Any]:
    """One minimal call per OpenRouter model, plus the credit balance.

    The balance is read from OpenRouter's credits endpoint, which is the number
    the budget ledger compares against before each batch (spec §3). Reading it at
    WP-ENV is what makes the first batch's pre-flight check meaningful.
    """
    key = os.environ.get("OPENROUTER_API_KEY")
    results: dict[str, Any] = {"models": {}, "credits": None}
    if not key:
        battery.add("APIs", "OpenRouter", "fail", "OPENROUTER_API_KEY is not set")
        return results
    headers = {"Authorization": f"Bearer {key}"}
    credits = _get_json(f"{OPENROUTER_BASE}/credits", headers)
    data = credits.get("data") or {}
    total, used = data.get("total_credits"), data.get("total_usage")
    remaining = (
        round(float(total) - float(used), 4)
        if isinstance(total, (int, float)) and isinstance(used, (int, float))
        else None
    )
    results["credits"] = {
        "total_credits": total,
        "total_usage": used,
        "remaining_usd": remaining,
        "error": trim(str(credits.get("body"))) if "http_error" in credits else None,
    }
    battery.add(
        "APIs",
        "OpenRouter credit balance",
        "pass" if remaining is not None else "fail",
        f"{remaining} USD remaining ({used} used of {total})"
        if remaining is not None
        else f"credits endpoint failed: {trim(str(credits.get('body')), 200)}",
        evidence={**results["credits"]},
    )
    for model in models:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": PROBE_PROMPT}],
            "max_tokens": 32,
            "temperature": 0,
            "usage": {"include": True},
        }
        body = _post_json(f"{OPENROUTER_BASE}/chat/completions", payload, headers)
        ok = "http_error" not in body and bool(body.get("choices"))
        usage = body.get("usage") or {}
        record = {
            "ok": ok,
            "provider_observed": body.get("provider"),
            "model_served": body.get("model"),
            "cost_usd": usage.get("cost"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "error": None
            if ok
            else trim(f"{body.get('http_error')}: {body.get('body')}", 300),
        }
        results["models"][model] = record
        battery.add(
            "APIs",
            f"OpenRouter {model}",
            "pass" if ok else "fail",
            f"served by {record['provider_observed']} at {record['cost_usd']} USD"
            if ok
            else str(record["error"]),
            evidence={**record},
        )
    return results


# --------------------------------------------------------------------------- #
# vLLM serving rows
# --------------------------------------------------------------------------- #

#: A tool the smoke test offers the model. Trivially answerable, so a failure to
#: produce a call is a parser or template problem rather than a hard task.
SMOKE_TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_population",
        "description": "Return the population of a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name."}},
            "required": ["city"],
        },
    },
}


def check_vllm_smoke(
    battery: VerificationBattery,
    venv: Path,
    model: str,
    log_dir: Path,
    reasoning_parser: str,
    tool_call_parser: str,
    port: int = 8311,
) -> dict[str, Any]:
    """Serve a small model and check the three behaviours WP3's design rests on.

    1. With the reasoning parser on, think text arrives in `reasoning_content` and
       has LEFT `content`. This is condition A's mechanism.
    2. With `enable_thinking=False`, no think tokens are produced at all. This is
       condition C's mechanism, and it is a different claim from (1) — the whole
       point of WP3 is that v1 could not separate them.
    3. A tool call is parsed by `hermes` into `tool_calls` rather than left as
       text in `content`. The spec flags this as the failure that returns calls as
       plain text with no error, so it is checked by looking at the parsed field,
       never at whether the response merely mentions the tool.
    """
    results: dict[str, Any] = {"model": model}
    extra = (
        "--reasoning-parser",
        reasoning_parser,
        "--enable-auto-tool-choice",
        "--tool-call-parser",
        tool_call_parser,
        "--max-model-len",
        "8192",
        "--gpu-memory-utilization",
        "0.45",
    )
    server = VllmServer(venv, model, log_dir, port=port, extra_args=extra)
    try:
        with server as handle:
            results["ready_after_seconds"] = handle.ready_after_seconds
            results["launch_args"] = list(handle.args)
            battery.add(
                "vLLM, small model",
                f"serve {model}",
                "pass",
                f"ready in {handle.ready_after_seconds}s",
                evidence={"launch_args": list(handle.args)},
            )

            thinking = handle.post(
                "/chat/completions",
                {
                    "model": model,
                    "messages": [
                        {"role": "user", "content": "What is 17 times 23? Think first."}
                    ],
                    "temperature": 0.6,
                    "top_p": 0.95,
                    "max_tokens": 512,
                    "seed": 7,
                },
            )
            message = _message(thinking)
            reasoning = message.get("reasoning_content") or message.get("reasoning")
            content = message.get("content")
            moved = bool(
                reasoning and str(reasoning).strip()
            ) and not think_span_present(content)
            results["thinking_on"] = {
                "reasoning_chars": len(str(reasoning or "")),
                "content_chars": len(str(content or "")),
                "think_tags_in_content": think_span_present(content),
                "error": thinking.get("http_error"),
            }
            battery.add(
                "vLLM, small model",
                "the reasoning parser moves think text into the reasoning field",
                "pass" if moved else "fail",
                f"{results['thinking_on']['reasoning_chars']} chars in the reasoning "
                f"field; think tags in content: "
                f"{results['thinking_on']['think_tags_in_content']}",
                evidence={**results["thinking_on"]},
            )

            no_think = handle.post(
                "/chat/completions",
                {
                    "model": model,
                    "messages": [
                        {"role": "user", "content": "What is 17 times 23? Think first."}
                    ],
                    "temperature": 0.6,
                    "top_p": 0.95,
                    "max_tokens": 512,
                    "seed": 7,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
            message = _message(no_think)
            reasoning = message.get("reasoning_content") or message.get("reasoning")
            content = message.get("content")
            clean = not think_span_present(content) and not (
                reasoning and str(reasoning).strip()
            )
            results["thinking_off"] = {
                "reasoning_chars": len(str(reasoning or "")),
                "think_tags_in_content": think_span_present(content),
                "content_chars": len(str(content or "")),
                "error": no_think.get("http_error"),
            }
            battery.add(
                "vLLM, small model",
                "enable_thinking=False produces no think tokens",
                "pass" if clean else "fail",
                f"reasoning field {results['thinking_off']['reasoning_chars']} chars, "
                f"think tags in content: "
                f"{results['thinking_off']['think_tags_in_content']}",
                evidence={**results["thinking_off"]},
            )

            tooled = handle.post(
                "/chat/completions",
                {
                    "model": model,
                    "messages": [
                        {
                            "role": "user",
                            "content": (
                                "Use the tool to look up the population of Lima."
                            ),
                        }
                    ],
                    "tools": [SMOKE_TOOL],
                    "tool_choice": "auto",
                    "temperature": 0.6,
                    "top_p": 0.95,
                    "max_tokens": 512,
                    "seed": 7,
                },
            )
            message = _message(tooled)
            calls = message.get("tool_calls") or []
            parsed = bool(calls) and all(
                (call.get("function") or {}).get("name") for call in calls
            )
            arguments_valid = True
            for call in calls:
                raw = (call.get("function") or {}).get("arguments")
                try:
                    json.loads(raw) if isinstance(raw, str) else None
                except Exception:
                    arguments_valid = False
            results["tool_call"] = {
                "n_tool_calls": len(calls),
                "names": [(c.get("function") or {}).get("name") for c in calls],
                "arguments_parse": arguments_valid,
                "finish_reason": (_choice(tooled) or {}).get("finish_reason"),
                "error": tooled.get("http_error"),
            }
            battery.add(
                "vLLM, small model",
                f"a tool call is parsed by `{tool_call_parser}`",
                "pass" if parsed and arguments_valid else "fail",
                f"{len(calls)} parsed call(s) {results['tool_call']['names']}, "
                f"arguments parse: {arguments_valid}",
                evidence={**results["tool_call"]},
            )
    except Exception as exc:
        results["error"] = scrub(repr(exc))
        battery.add(
            "vLLM, small model",
            f"serve {model}",
            "fail",
            trim(f"server did not come up: {exc!r}", 600) or "server did not come up",
            evidence={"log_tail": trim(str(exc)[-800:], 800)},
        )
    return results


#: Substrings that mark a startup failure as "the context was too big", and so
#: worth retrying smaller. Anything else — a missing kernel, a quantization
#: backend that will not build, a parser name the release does not know — fails
#: identically at every context length, and halving four times just burns four
#: model loads before reporting the same error.
MEMORY_FAILURE_MARKERS: tuple[str, ...] = (
    "out of memory",
    "no available memory for the cache blocks",
    "free memory on device",
    "decrease `max_model_len`",
    "decrease max_model_len",
    "increase `gpu_memory_utilization`",
    "kv cache is needed",
)


def is_memory_failure(error_text: str) -> bool:
    """Whether a vLLM startup failure looks like it would fit at a smaller context."""
    lowered = error_text.lower()
    return any(marker in lowered for marker in MEMORY_FAILURE_MARKERS)


def check_vllm_target(
    battery: VerificationBattery,
    venv: Path,
    model: str,
    log_dir: Path,
    reasoning_parser: str,
    tool_call_parser: str,
    max_model_len: int,
    concurrency_levels: Sequence[int],
    port: int = 8312,
    extra_server_args: Sequence[str] = (),
) -> dict[str, Any]:
    """Serve the WP3 target model and record what fits and how fast it runs.

    The spec asks for "the largest `max-model-len` that fits". This attempts the
    configured target and halves it, recording every attempt, so the answer is an
    observation with its own evidence rather than a number someone remembers
    trying.

    It halves only on a memory-shaped failure. A kernel or backend failure
    reproduces at every context length, and the first run of this function spent
    four model loads discovering that: vLLM 0.32.0's AWQ-Marlin GEMM raised the
    same `aten::empty` stable-ABI error at 32768, 16384, 8192 and 4096. The
    distinction is recorded in each attempt, so a reader can see which kind of
    failure it was.
    """
    results: dict[str, Any] = {"model": model, "attempts": []}
    attempt_len = int(max_model_len)
    handle_result: dict[str, Any] | None = None
    while attempt_len >= 4096:
        extra = (
            "--reasoning-parser",
            reasoning_parser,
            "--enable-auto-tool-choice",
            "--tool-call-parser",
            tool_call_parser,
            "--max-model-len",
            str(attempt_len),
            "--gpu-memory-utilization",
            "0.92",
            "--kv-cache-dtype",
            "fp8",
            *extra_server_args,
        )
        server = VllmServer(venv, model, log_dir, port=port, extra_args=extra)
        try:
            with server as handle:
                throughput = {
                    str(level): _measure_throughput(handle, model, level)
                    for level in concurrency_levels
                }
                handle_result = {
                    "max_model_len": attempt_len,
                    "ready_after_seconds": handle.ready_after_seconds,
                    "kv_cache": handle.kv_cache_size(),
                    "launch_args": list(handle.args),
                    "tokens_per_second": throughput,
                }
                results["attempts"].append({"max_model_len": attempt_len, "fits": True})
                break
        except Exception as exc:
            text = str(exc)
            retryable = is_memory_failure(text)
            results["attempts"].append(
                {
                    "max_model_len": attempt_len,
                    "fits": False,
                    "failure_kind": "memory" if retryable else "not a memory failure",
                    "error": trim(text, 1200),
                }
            )
            if not retryable:
                break
            attempt_len //= 2
    if handle_result is None:
        last = results["attempts"][-1] if results["attempts"] else {}
        battery.add(
            "vLLM, target model",
            f"load {model} and record what fits",
            "fail",
            trim(
                f"{len(results['attempts'])} attempt(s), none served. Last failure "
                f"({last.get('failure_kind')}) at max-model-len "
                f"{last.get('max_model_len')}: {last.get('error')}",
                900,
            )
            or "no attempt served",
            evidence={"attempts": results["attempts"]},
        )
        return results
    results.update(handle_result)
    battery.add(
        "vLLM, target model",
        f"load {model} and record what fits",
        "pass",
        f"max-model-len {handle_result['max_model_len']}, KV cache "
        f"{handle_result['kv_cache']['tokens']} tokens, ready in "
        f"{handle_result['ready_after_seconds']}s, "
        f"{handle_result['tokens_per_second']} tok/s by concurrency",
        evidence={**handle_result},
    )
    return results


def _measure_throughput(
    handle: Any, model: str, concurrency: int, max_tokens: int = 128
) -> dict[str, Any]:
    """Generate `concurrency` completions at once and report tokens per second.

    Each request gets a DIFFERENT prompt. Sending the same prompt `concurrency`
    times would be served largely from vLLM's prefix cache, so the number would
    describe the cache rather than generation — and the number exists to decide
    whether WP3's 900 trajectories fit the schedule.

    Threads rather than asyncio, because the server call is a blocking urllib
    request and the measurement only needs the requests in flight together. The
    figure is throughput as a client sees it, which is the quantity that bounds
    the schedule.

    It is NOT repeatable to better than a factor of two, and nothing here
    pretends otherwise. The same model with the same arguments measured 26.6 and
    66.3 tok/s at concurrency 1 on consecutive loads, because vLLM's
    `torch.compile` cache and FlashInfer's autotune cache warm between runs. The
    number belongs in the record with its run id so that the spread is visible;
    a schedule should be planned from the cold figure.
    """
    from concurrent.futures import ThreadPoolExecutor

    def payload(index: int) -> dict[str, Any]:
        return {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Task {index}: list {20 + index} distinct uses for the "
                        f"number {index * 7 + 3}, one per line."
                    ),
                }
            ],
            "temperature": 0.6,
            "top_p": 0.95,
            "max_tokens": max_tokens,
            "seed": 11 + index,
        }

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        bodies = list(
            pool.map(
                lambda index: handle.post("/chat/completions", payload(index)),
                range(concurrency),
            )
        )
    elapsed = time.monotonic() - started
    tokens = sum(
        int((body.get("usage") or {}).get("completion_tokens") or 0) for body in bodies
    )
    errors = sum(1 for body in bodies if "http_error" in body)
    return {
        "requests": concurrency,
        "errors": errors,
        "completion_tokens": tokens,
        "seconds": round(elapsed, 2),
        "tokens_per_second": round(tokens / elapsed, 1) if elapsed > 0 else None,
        "distinct_prompts": True,
    }


def _choice(body: Mapping[str, Any]) -> dict[str, Any]:
    """First choice of a chat-completions body, or an empty mapping."""
    choices = body.get("choices") or []
    return dict(choices[0]) if choices else {}


def _message(body: Mapping[str, Any]) -> dict[str, Any]:
    """Assistant message of a chat-completions body, or an empty mapping."""
    return dict(_choice(body).get("message") or {})
