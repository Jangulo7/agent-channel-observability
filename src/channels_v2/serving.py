"""Start, query and stop a local vLLM server, and record what it served.

WP3's identification argument depends on serving the same weights three ways and
being able to say exactly how each was served. That makes the server a measuring
instrument, so its launch arguments, its resolved model revision and its own
reported configuration all belong in the record rather than in a shell history.

The class is a context manager: the server is killed on the way out, including on
an exception, because a leaked vLLM process holds 30 GB of VRAM and the next
condition then fails for a reason that has nothing to do with the experiment.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from channels_v2.provenance import utc_now
from channels_v2.redact import scrub, trim

#: vLLM prefixes worker output with a pid tag and a log level, e.g.
#: `(EngineCore pid=22450) ERROR 11-07 16:09:24 [core.py:1510] `. Stripped before
#: matching so an exception line is recognised wherever it was emitted from.
_LOG_PREFIX = re.compile(
    r"^(?:\(\w+[^)]*\)\s*)?(?:DEBUG|INFO|WARNING|ERROR|CRITICAL)?\s*"
    r"(?:\d{2}-\d{2}\s+[\d:]+)?\s*(?:\[[^\]]+\])?\s*"
)

#: A Python exception line: `SomeError: message`.
_EXCEPTION_LINE = re.compile(r"^[A-Za-z_][\w.]*(?:Error|Exception|Exit)\s*:\s*\S")

#: Messages that only say that something else failed. Skipping them is what makes
#: the extracted line the cause rather than the outermost wrapper.
_WRAPPER_MESSAGES: tuple[str, ...] = (
    "Engine core initialization failed",
    "See root cause above",
    "EngineCore failed to start",
    "engine process failed to start",
    "API server process died",
)

#: The KV-cache line vLLM prints once the engine is up. Anchored on the label
#: and capturing only the number that follows it, so a trailing clause such as
#: "Maximum concurrency for 32,768 tokens per request: 2.10x" cannot be read as
#: the cache size. `# GPU blocks` is the older wording and is matched too.
_KV_CACHE_SIZE = re.compile(
    r"(?i)(?:GPU\s+KV\s+cache\s+size|#\s*GPU\s+blocks)\s*[:=]\s*"
    r"(?P<count>[0-9][0-9,]*)"
)


def keep_previous_log(log_path: Path) -> Path | None:
    """Move an earlier server's log aside, named by its last write (UTC).

    A resumed stage starts a second server in the same directory. Its log is
    the only record of the earlier process, so it is never overwritten
    (2026-11-30: WP8 main's first server log was).
    """
    if not log_path.exists():
        return None
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(log_path.stat().st_mtime))
    kept = log_path.with_name(f"{log_path.stem}.{stamp}.log")
    log_path.rename(kept)
    return kept


@dataclass
class ServerHandle:
    """A running vLLM server, its launch arguments and its log file."""

    base_url: str
    model: str
    args: tuple[str, ...]
    log_path: Path
    process: subprocess.Popen[bytes] | None = None
    started_utc: str = field(default_factory=utc_now)
    ready_after_seconds: float | None = None

    def post(
        self, route: str, payload: Mapping[str, Any], timeout: int = 600
    ) -> dict[str, Any]:
        """POST JSON to `route` on this server and return the parsed response.

        An HTTP error is returned as a payload with `http_error` rather than
        raised, so a probe that hits a 400 for an unsupported parameter records
        the refusal as data (the same rule the OpenRouter probe follows: a
        provider that rejects a parameter is `unsupported`, not dropped).
        """
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}{route}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer local",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return dict(json.loads(response.read().decode("utf-8")))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return {"http_error": exc.code, "body": trim(body, 2000)}
        except Exception as exc:
            return {"http_error": None, "body": scrub(repr(exc))}

    def get(self, route: str, timeout: int = 60) -> dict[str, Any]:
        """GET JSON from `route` on this server."""
        try:
            with urllib.request.urlopen(
                f"{self.base_url.rstrip('/')}{route}", timeout=timeout
            ) as response:
                return dict(json.loads(response.read().decode("utf-8")))
        except Exception as exc:
            return {"http_error": None, "body": scrub(repr(exc))}

    def root_cause(self) -> str | None:
        """The innermost exception line in the server log, or None.

        vLLM wraps a kernel failure in several layers: the engine reports
        "Engine core initialization failed", the launcher reports that the server
        exited, and the traceback that reaches the caller is the outer one. The
        line that says what actually broke sits further up the log, and a record
        that stores only the tail stores the least informative part.

        The generic wrapper messages are skipped by name, so what comes back is
        the first real exception reading upward.
        """
        if not self.log_path.is_file():
            return None
        text = self.log_path.read_text(encoding="utf-8", errors="replace")
        candidates: list[str] = []
        for raw in text.splitlines():
            line = _LOG_PREFIX.sub("", raw).strip()
            if not _EXCEPTION_LINE.match(line):
                continue
            if any(noise in line for noise in _WRAPPER_MESSAGES):
                continue
            candidates.append(line)
        if not candidates:
            return None
        return (scrub(candidates[-1]) or "")[:400]

    def log_tail(self, lines: int = 40) -> str:
        """Return the last `lines` of the server log, for a failure report."""
        if not self.log_path.is_file():
            return ""
        text = "\n".join(
            self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[
                -lines:
            ]
        )
        return scrub(text) or ""

    def kv_cache_size(self) -> dict[str, Any]:
        """Parse the KV-cache size vLLM prints at startup.

        Returns `{"tokens": int | None, "line": str | None}`. Read from the log
        because vLLM does not expose it over HTTP, and §3a's target-model row
        asks for it.

        Anchored on the label, not on the line. vLLM 0.30 prints

            GPU KV cache size: 68,944 tokens, Maximum concurrency for
            32,768 tokens per request: 2.10x

        and taking the digits after the LAST colon reads `2.10x` as 210 — which
        is what the first version of this did, putting a 210-token KV cache in
        the record for a server that had 68,944.

        The raw line travels with the number because vLLM reports tokens, not
        blocks, and the wording has changed across releases: a parser that
        returned only an integer would answer a question about blocks with a
        number about tokens, and would return None after a rename with nothing to
        show why.
        """
        if not self.log_path.is_file():
            return {"tokens": None, "line": None}
        for line in reversed(
            self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        ):
            match = _KV_CACHE_SIZE.search(line)
            if match is None:
                continue
            return {
                "tokens": int(match.group("count").replace(",", "")),
                "line": (scrub(line.strip()) or "")[:300],
            }
        return {"tokens": None, "line": None}


class VllmServer:
    """Launch a vLLM OpenAI-compatible server from a specific environment."""

    def __init__(
        self,
        venv: Path,
        model: str,
        log_dir: Path,
        *,
        port: int = 8311,
        host: str = "127.0.0.1",
        extra_args: Sequence[str] = (),
        env: Mapping[str, str] | None = None,
        startup_timeout: int = 1800,
    ) -> None:
        self.venv = venv
        self.model = model
        self.log_dir = log_dir
        self.port = port
        self.host = host
        self.extra_args = tuple(extra_args)
        self.env = dict(env or {})
        self.startup_timeout = startup_timeout
        self._handle: ServerHandle | None = None

    @property
    def base_url(self) -> str:
        """The server's OpenAI-compatible base URL."""
        return f"http://{self.host}:{self.port}/v1"

    def launch_args(self) -> tuple[str, ...]:
        """The exact argv used, so the record can reproduce the server."""
        python = self.venv / "bin" / "python"
        return (
            str(python),
            "-m",
            "vllm.entrypoints.openai.api_server",
            "--model",
            self.model,
            "--host",
            self.host,
            "--port",
            str(self.port),
            *self.extra_args,
        )

    def __enter__(self) -> ServerHandle:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        safe = self.model.replace("/", "__")
        log_path = self.log_dir / f"vllm-{safe}-{self.port}.log"
        keep_previous_log(log_path)
        args = self.launch_args()
        merged = dict(os.environ)
        merged.update(self.env)
        # A new process group, so that killing the server kills the engine workers
        # vLLM forks. Without it the parent dies and the workers keep the VRAM.
        stream = log_path.open("wb")
        process = subprocess.Popen(
            args, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True
        )
        handle = ServerHandle(
            base_url=self.base_url,
            model=self.model,
            args=args,
            log_path=log_path,
            process=process,
        )
        self._handle = handle
        started = time.monotonic()
        while time.monotonic() - started < self.startup_timeout:
            if process.poll() is not None:
                cause = handle.root_cause()
                raise RuntimeError(
                    f"vLLM exited with code {process.returncode} before becoming "
                    f"ready. Root cause: {cause or 'not found in the log'}. "
                    f"Log tail:\n{handle.log_tail()}"
                )
            try:
                with urllib.request.urlopen(
                    f"http://{self.host}:{self.port}/health", timeout=5
                ) as response:
                    if response.status == 200:
                        handle.ready_after_seconds = round(
                            time.monotonic() - started, 1
                        )
                        return handle
            except Exception:
                time.sleep(3)
        self._terminate()
        raise TimeoutError(
            f"vLLM did not become ready within {self.startup_timeout}s. "
            f"Root cause: {handle.root_cause() or 'not found in the log'}. "
            f"Log tail:\n{handle.log_tail()}"
        )

    def __exit__(self, *_exc: object) -> None:
        self._terminate()

    def _terminate(self) -> None:
        """Kill the server's whole process group, SIGTERM then SIGKILL."""
        handle = self._handle
        if handle is None or handle.process is None:
            return
        process = handle.process
        if process.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            process.terminate()
        try:
            process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                process.kill()
            process.wait(timeout=60)


def think_span_present(text: str | None) -> bool:
    """Whether `text` contains a Qwen-style think span.

    Used by the smoke test to assert the two directions the spec requires: with
    the reasoning parser on, the think text must have LEFT content; with thinking
    disabled, it must be absent from both fields.
    """
    if not text:
        return False
    lowered = text.lower()
    return "<think>" in lowered or "</think>" in lowered
