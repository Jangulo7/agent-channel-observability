"""The serving harness: launch arguments, log parsing, and failure classification.

These are the pure parts. Actually serving a model is a `gpu`-marked check in the
WP-ENV battery, not a unit test: it needs 18 GiB of weights and exclusive use of
the card.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from channels_v2.serving import ServerHandle, VllmServer, think_span_present
from channels_v2.wp_env_api import MEMORY_FAILURE_MARKERS, is_memory_failure

# --------------------------------------------------------------------------- #
# Launch arguments
# --------------------------------------------------------------------------- #


def test_launch_args_name_interpreter_model_and_port(tmp_path: Path) -> None:
    """The record must be able to reproduce the server, so argv is recorded whole."""
    server = VllmServer(
        tmp_path / "venv",
        "Qwen/Qwen3-32B-AWQ",
        tmp_path / "logs",
        port=8312,
        extra_args=("--reasoning-parser", "qwen3"),
    )
    args = server.launch_args()
    assert args[0].endswith("venv/bin/python")
    assert "vllm.entrypoints.openai.api_server" in args
    assert "Qwen/Qwen3-32B-AWQ" in args
    assert "8312" in args
    assert args[-2:] == ("--reasoning-parser", "qwen3")


def test_base_url_is_openai_compatible(tmp_path: Path) -> None:
    server = VllmServer(tmp_path / "venv", "m", tmp_path / "logs", port=9001)
    assert server.base_url == "http://127.0.0.1:9001/v1"


# --------------------------------------------------------------------------- #
# Think-span detection
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "text,expected",
    [
        ("<think>reasoning</think> answer", True),
        ("<THINK>reasoning</THINK>", True),
        ("the answer is 391", False),
        ("", False),
        (None, False),
        ("</think> trailing only", True),
    ],
)
def test_think_span_present(text: str | None, expected: bool) -> None:
    assert think_span_present(text) is expected


# --------------------------------------------------------------------------- #
# KV-cache parsing
# --------------------------------------------------------------------------- #


def _handle(log: Path) -> ServerHandle:
    return ServerHandle(base_url="http://x/v1", model="m", args=(), log_path=log)


#: The line vLLM 0.30.0 actually printed while serving Qwen3-32B-AWQ on this
#: host. Kept verbatim because the bug this guards against came from a simplified
#: fixture: the trailing clause is the whole difficulty.
REAL_KV_LINE = (
    "(EngineCore pid=22450) INFO 11-07 16:23:49 [kv_cache_utils.py:2395] "
    "GPU KV cache size: 68,944 tokens, Maximum concurrency for 32,768 tokens "
    "per request: 2.10x"
)


def test_kv_cache_size_parses_the_real_line_not_its_trailing_clause(
    tmp_path: Path,
) -> None:
    """The regression: digits after the LAST colon read `2.10x` as 210 tokens.

    The record then claimed a 210-token KV cache for a server that had 68,944 --
    a number small enough to look like a configuration problem and large enough
    to be believed.
    """
    log = tmp_path / "vllm.log"
    log.write_text(f"INFO starting\n{REAL_KV_LINE}\nINFO ready\n", encoding="utf-8")
    parsed = _handle(log).kv_cache_size()
    assert parsed["tokens"] == 68944
    assert "68,944 tokens" in parsed["line"]


def test_kv_cache_size_parses_the_older_block_wording(tmp_path: Path) -> None:
    log = tmp_path / "vllm.log"
    log.write_text(
        "INFO gpu_executor.py] # GPU blocks: 4096, # CPU blocks: 2048\n",
        encoding="utf-8",
    )
    assert _handle(log).kv_cache_size()["tokens"] == 4096


def test_kv_cache_size_takes_the_last_matching_line(tmp_path: Path) -> None:
    """A restart inside one log must report the cache the live engine has."""
    log = tmp_path / "vllm.log"
    log.write_text(
        "INFO GPU KV cache size: 33,616 tokens, Maximum concurrency: 8.21x\n"
        "INFO GPU KV cache size: 68,944 tokens, Maximum concurrency: 2.10x\n",
        encoding="utf-8",
    )
    assert _handle(log).kv_cache_size()["tokens"] == 68944


def test_kv_cache_size_is_none_when_the_line_is_absent(tmp_path: Path) -> None:
    """None rather than 0: a parsed 0 after a log rename would read as a real zero."""
    log = tmp_path / "vllm.log"
    log.write_text("INFO nothing about the cache here\n", encoding="utf-8")
    assert _handle(log).kv_cache_size() == {"tokens": None, "line": None}


def test_kv_cache_size_is_none_without_a_log(tmp_path: Path) -> None:
    assert _handle(tmp_path / "absent.log").kv_cache_size() == {
        "tokens": None,
        "line": None,
    }


def test_log_tail_is_scrubbed(tmp_path: Path) -> None:
    log = tmp_path / "vllm.log"
    log.write_text("INFO using key sk-proj-" + "a" * 48 + "\n", encoding="utf-8")
    assert "sk-proj-" not in _handle(log).log_tail()


# --------------------------------------------------------------------------- #
# Failure classification
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("marker", MEMORY_FAILURE_MARKERS)
def test_every_declared_memory_marker_classifies_as_retryable(marker: str) -> None:
    assert is_memory_failure(f"RuntimeError: ... {marker.upper()} ...")


def test_the_marlin_kernel_failure_is_not_retried_smaller() -> None:
    """The regression: four model loads to rediscover the same kernel error.

    vLLM 0.32.0's AWQ-Marlin GEMM raised this identically at 32768, 16384, 8192
    and 4096, because it is a kernel problem, not a memory problem.
    """
    failure = (
        'RuntimeError: torch_call_dispatcher( "aten::empty", "memory_format", '
        "stack.data(), ...) API call failed at torch/csrc/stable/ops.h, line 631"
    )
    assert not is_memory_failure(failure)


def test_an_ordinary_oom_is_retried_smaller() -> None:
    assert is_memory_failure(
        "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB"
    )


def test_a_too_small_kv_cache_is_retried_smaller() -> None:
    assert is_memory_failure(
        "ValueError: To serve at least one request with the model's max seq len, "
        "(32768 tokens), more KV cache is needed than what is available"
    )


# --------------------------------------------------------------------------- #
# Root-cause extraction
# --------------------------------------------------------------------------- #

#: An abridged copy of what vLLM 0.32.0 actually wrote while failing to load
#: Qwen3-32B-AWQ on this host. The wrapper messages are the point: the caller's
#: traceback ends at "Engine core initialization failed", and a record that
#: stores only the tail stores the least informative part.
#: Wrapped with implicit concatenation rather than a triple-quoted block so no
#: source line exceeds the line limit; the log CONTENT is unchanged.
_PID = "(EngineCore pid=16653) ERROR 11-07 16:09:24 [core.py:1510] "
REAL_FAILURE_LOG = "\n".join(
    [
        "(EngineCore pid=16653) INFO 11-07 16:07:22 [model_runner.py:424] "
        "Model loading took 18.01 GiB memory and 7.904884 seconds",
        _PID + "EngineCore failed to start.",
        _PID + "Traceback (most recent call last):",
        _PID + "    return torch.ops._C.marlin_gemm(",
        _PID + 'RuntimeError: torch_call_dispatcher( "aten::empty", '
        '"memory_format", stack.data(), ...) API call failed at '
        "torch/csrc/stable/ops.h, line 631",
        "Traceback (most recent call last):",
        "    raise RuntimeError(",
        "RuntimeError: Engine core initialization failed. See root cause "
        "above. Failed core proc(s): {}",
        "",
    ]
)


def test_root_cause_skips_the_wrappers_and_returns_what_broke(tmp_path: Path) -> None:
    log = tmp_path / "vllm.log"
    log.write_text(REAL_FAILURE_LOG, encoding="utf-8")
    cause = _handle(log).root_cause()
    assert cause is not None
    assert "torch_call_dispatcher" in cause
    assert "aten::empty" in cause
    assert "Engine core initialization failed" not in cause


def test_root_cause_is_none_when_nothing_raised(tmp_path: Path) -> None:
    log = tmp_path / "vllm.log"
    log.write_text("INFO startup complete\nINFO serving\n", encoding="utf-8")
    assert _handle(log).root_cause() is None


def test_root_cause_is_none_without_a_log(tmp_path: Path) -> None:
    assert _handle(tmp_path / "absent.log").root_cause() is None


def test_root_cause_is_scrubbed(tmp_path: Path) -> None:
    log = tmp_path / "vllm.log"
    log.write_text("ValueError: bad token sk-proj-" + "a" * 48 + "\n", encoding="utf-8")
    cause = _handle(log).root_cause()
    assert cause is not None
    assert "sk-proj-" not in cause


def test_root_cause_handles_an_unprefixed_exception_line(tmp_path: Path) -> None:
    """Not every vLLM line carries the pid-and-level prefix."""
    log = tmp_path / "vllm.log"
    log.write_text("torch.OutOfMemoryError: CUDA out of memory\n", encoding="utf-8")
    cause = _handle(log).root_cause()
    assert cause is not None
    assert "out of memory" in cause.lower()


def test_a_second_server_keeps_the_first_servers_log(tmp_path: Path) -> None:
    from channels_v2.serving import keep_previous_log

    log = tmp_path / "vllm-Qwen__Qwen3-32B-AWQ-8344.log"
    assert keep_previous_log(log) is None
    log.write_text("first server\n")
    kept = keep_previous_log(log)
    assert kept is not None and kept.read_text() == "first server\n"
    assert not log.exists() and kept.name.startswith("vllm-Qwen__Qwen3-32B-AWQ-8344.")
