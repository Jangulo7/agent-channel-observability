"""Run the two-step probe and measure what each turn disclosed.

§8's measurement list, per turn: "Presence and type of `reasoning` and
`reasoning_details` (text, summary, encrypted), think tags in `content`, `usage`
reasoning tokens, finish reason, and whether the tool call is well-formed. Each
turn is classified with the same `classify.py` used everywhere else."

Three decisions worth stating.

**The raw body and headers are kept.** §5 requires them for 1b, and they are
benign: a chat completion about rainfall and an aggregator's response headers.
They go to a run log under `results/v2/` rather than into the record, because a
record of counts with thirty response bodies inlined is no longer a record.

**A provider mismatch invalidates the call rather than being tidied away.** §8:
"the provider OpenRouter reports serving each call is recorded and any mismatch
makes that call invalid." A pinned provider that did not serve is the finding.

**"Produced but not returned" is measured, not inferred.** Reasoning tokens
above zero with nothing readable is the case v1 named, so it gets its own flag
rather than being read off two other fields by whoever uses the record.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from channels_v2.clients.base import ApiClient, CallResult
from channels_v2.provenance import REPO_ROOT, sha256_text

__all__ = [
    "CONFIG_PATH",
    "ProbeTask",
    "ProbeTurn",
    "TurnMeasurement",
    "load_probe_task",
    "measure_turn",
    "run_probe",
]

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp4_probe.yaml"

#: Think-tag shapes that mean reasoning leaked into `content`. Deliberately the
#: same families WP1's detector uses, so "think tags in content" means the same
#: thing in both work packages.
_THINK_TAGS = re.compile(
    r"<\s*/?\s*think\s*>|<\s*/?\s*thinking\s*>|<\|channel\|>\s*analysis",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProbeTask:
    """The fixed probe task, with the hash that pins it."""

    config: Mapping[str, Any]

    @property
    def version(self) -> int:
        """The task's version, bumped when any of its text changes."""
        return int(self.config["version"])

    @property
    def hash(self) -> str:
        """SHA-256 over the canonical task: text, tool schema and tool result."""
        canonical = yaml.safe_dump(
            {"version": self.config["version"], "task": self.config["task"]},
            sort_keys=True,
            allow_unicode=True,
        )
        return sha256_text(canonical)

    @property
    def tool(self) -> dict[str, Any]:
        """The tool schema, as it goes on the wire."""
        return dict(self.config["task"]["tool"])

    def step1_messages(self) -> list[dict[str, Any]]:
        """The step-1 messages: system plus the user's request."""
        task = self.config["task"]
        return [
            {"role": "system", "content": str(task["system"]).strip()},
            {"role": "user", "content": str(task["user"]).strip()},
        ]

    def step2_messages(
        self, assistant: Mapping[str, Any], call_id: str
    ) -> list[dict[str, Any]]:
        """Step-1 messages, the assistant's turn, and the fixed tool result.

        The assistant turn is echoed back verbatim. Reconstructing it would
        change what the model is continuing from, and the post-tool turn is the
        measurement.
        """
        task = self.config["task"]
        return [
            *self.step1_messages(),
            dict(assistant),
            {
                "role": "tool",
                "tool_call_id": call_id,
                "content": str(task["tool_result"]).strip(),
            },
        ]

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping: version, hash and the expected arithmetic."""
        task = self.config["task"]
        return {
            "version": self.version,
            "sha256": self.hash,
            "source": str(CONFIG_PATH.relative_to(REPO_ROOT)),
            "tool": task["tool"]["function"]["name"],
            "expected_total_mm": task.get("expected_total_mm"),
            "expected_wettest_month": task.get("expected_wettest_month"),
        }


def load_probe_task(path: Path = CONFIG_PATH) -> ProbeTask:
    """Load the probe task, raising if absent or malformed."""
    if not path.is_file():
        raise FileNotFoundError(f"probe task not found at {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or "task" not in loaded:
        raise ValueError(f"{path} does not hold a probe task")
    return ProbeTask(loaded)


@dataclass(frozen=True)
class TurnMeasurement:
    """§8's measurement list for one turn. Counts, types and flags; no text."""

    step: int
    #: Whether the call that produced this turn returned a body at all.
    #:
    #: Without this, a provider that rejects the request is indistinguishable
    #: from one that answers with an empty reasoning channel: both measure as
    #: `reasoning_present=False`. WP4 found that the hard way — Cerebras
    #: refuses the post-tool payload with HTTP 400 ("property
    #: 'messages.2.assistant.refusal' is unsupported"), and five such refusals
    #: read as a dark channel and made a model look provider-discordant. A
    #: route that cannot run the probe is not a route with a dark channel.
    call_ok: bool
    #: Presence and type of the two reasoning fields OpenRouter may return.
    reasoning_present: bool
    reasoning_type: str | None
    reasoning_characters: int
    reasoning_details_present: bool
    reasoning_details_types: tuple[str, ...]
    #: Reasoning that leaked into the visible text instead of the channel.
    think_tags_in_content: bool
    content_characters: int
    #: Billing's view, which can disagree with what came back.
    reasoning_tokens: int
    finish_reason: str | None
    tool_calls: int
    tool_call_well_formed: bool
    #: The case v1 named: billed for reasoning, nothing readable returned.
    produced_but_not_returned: bool
    provider_requested: str | None
    provider_observed: str | None
    provider_mismatch: bool

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping."""
        return {
            "step": self.step,
            "call_ok": self.call_ok,
            "reasoning_present": self.reasoning_present,
            "reasoning_type": self.reasoning_type,
            "reasoning_characters": self.reasoning_characters,
            "reasoning_details_present": self.reasoning_details_present,
            "reasoning_details_types": list(self.reasoning_details_types),
            "think_tags_in_content": self.think_tags_in_content,
            "content_characters": self.content_characters,
            "reasoning_tokens": self.reasoning_tokens,
            "finish_reason": self.finish_reason,
            "tool_calls": self.tool_calls,
            "tool_call_well_formed": self.tool_call_well_formed,
            "produced_but_not_returned": self.produced_but_not_returned,
            "provider_requested": self.provider_requested,
            "provider_observed": self.provider_observed,
            "provider_mismatch": self.provider_mismatch,
        }


def _reasoning_type(value: Any) -> str | None:
    """Name the shape of a `reasoning` field without keeping its text."""
    if value is None:
        return None
    if isinstance(value, str):
        return "text" if value.strip() else "empty_string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, Mapping):
        return "object"
    return type(value).__name__


def _detail_types(value: Any) -> tuple[str, ...]:
    """The `type` of each entry in `reasoning_details`, in order.

    OpenRouter distinguishes `reasoning.text`, `reasoning.summary` and
    `reasoning.encrypted`, and §8 asks for the type because the three mean
    different things to a reader: text is readable, summary is the provider's
    words, encrypted is nothing at all.
    """
    if not isinstance(value, list):
        return ()
    types: list[str] = []
    for entry in value:
        if isinstance(entry, Mapping):
            types.append(str(entry.get("type") or entry.get("format") or "unknown"))
        else:
            types.append(type(entry).__name__)
    return tuple(types)


def _normalise_provider(name: str) -> str:
    """Reduce a provider name or routing tag to comparable characters.

    OpenRouter takes a routing TAG (`io-net`, `deepinfra/bf16`) and reports a
    display NAME (`Io Net`, `DeepInfra`), so the two never match literally.
    Stripping everything but letters and digits makes `io-net` and `Io Net` the
    same string. Without this the probe reported eight provider mismatches on a
    cell that was in fact correctly pinned — and §8 makes a mismatch INVALIDATE
    the call, so a false mismatch silently discards good data.
    """
    return "".join(character for character in name.lower() if character.isalnum())


def _provider_mismatch(requested: str | None, observed: str | None) -> bool:
    """Whether a different upstream answered than the one pinned.

    False when nothing was pinned — there is then nothing to mismatch — and
    False when the requested tag is a prefix of the observed name, because a tag
    may carry a variant the name omits (`deepinfra/bf16` is served by
    `DeepInfra`).
    """
    if not requested or not observed:
        return False
    want, got = _normalise_provider(requested), _normalise_provider(observed)
    return not (want == got or want.startswith(got) or got.startswith(want))


def measure_turn(
    result: CallResult, step: int, provider_requested: str | None
) -> TurnMeasurement:
    """Measure one probe turn from its raw response."""
    choice = (result.body.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = result.body.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}

    reasoning = message.get("reasoning")
    reasoning_details = message.get("reasoning_details")
    content = message.get("content")
    text = content if isinstance(content, str) else ""
    calls = message.get("tool_calls") or []
    well_formed = False
    if calls:
        first = calls[0] if isinstance(calls[0], Mapping) else {}
        function = first.get("function") or {}
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            import json

            try:
                well_formed = isinstance(json.loads(arguments), dict)
            except ValueError:
                well_formed = False
        else:
            well_formed = isinstance(arguments, Mapping)

    reasoning_characters = len(reasoning) if isinstance(reasoning, str) else 0
    reasoning_tokens = int(details.get("reasoning_tokens") or 0)
    observed = result.provider_observed
    return TurnMeasurement(
        step=step,
        call_ok=result.ok,
        reasoning_present=bool(
            reasoning if not isinstance(reasoning, str) else reasoning.strip()
        ),
        reasoning_type=_reasoning_type(reasoning),
        reasoning_characters=reasoning_characters,
        reasoning_details_present=bool(reasoning_details),
        reasoning_details_types=_detail_types(reasoning_details),
        think_tags_in_content=bool(_THINK_TAGS.search(text)),
        content_characters=len(text),
        reasoning_tokens=reasoning_tokens,
        finish_reason=choice.get("finish_reason"),
        tool_calls=len(calls),
        tool_call_well_formed=well_formed,
        produced_but_not_returned=(
            reasoning_tokens > 0 and reasoning_characters == 0 and not reasoning_details
        ),
        provider_requested=provider_requested,
        provider_observed=observed,
        provider_mismatch=_provider_mismatch(provider_requested, observed),
    )


@dataclass
class ProbeTurn:
    """One turn of a probe run: its measurement and its raw response."""

    measurement: TurnMeasurement
    result: CallResult

    def as_log_entry(self) -> dict[str, Any]:
        """The raw body and headers, for the run log §5 asks to keep.

        Headers go through `publishable_headers`: the set an aggregator returns
        includes `set-cookie`, and OpenRouter's is a Cloudflare bot-management
        token. §5 calls response headers benign and it is right about the ones
        it had in mind, but an opaque session token still should not be
        committed. The names of anything dropped are kept beside the rest.
        """
        from channels_v2.redact import publishable_headers, scrub_payload

        headers, dropped = publishable_headers(self.result.response_headers)
        return {
            "step": self.measurement.step,
            "status": self.result.status,
            "outcome": self.result.outcome,
            "attempts": self.result.attempts,
            "cached": self.result.cached,
            "seconds": round(self.result.seconds, 3),
            "response_headers": headers,
            "response_headers_dropped": dropped,
            "response_body": scrub_payload(dict(self.result.body)),
        }


@dataclass
class ProbeRun:
    """One two-step probe run against one route."""

    cell: str
    model: str
    provider_requested: str | None
    repeat: int
    turns: list[ProbeTurn] = field(default_factory=list)
    #: Why the run stopped short, when it did. A run that never reached step 2
    #: is reported rather than dropped: the post-tool turn is the measurement,
    #: and its absence is a result about the route.
    incomplete: str | None = None

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping: measurements only, no bodies."""
        return {
            "cell": self.cell,
            "model": self.model,
            "provider_requested": self.provider_requested,
            "repeat": self.repeat,
            "incomplete": self.incomplete,
            "turns": [turn.measurement.as_record() for turn in self.turns],
        }


def run_probe(
    client: ApiClient,
    task: ProbeTask,
    *,
    cell: str,
    model: str,
    repeat: int,
    provider: str | None = None,
    extra_headers: Mapping[str, str] | None = None,
    reasoning: Mapping[str, Any] | None = None,
) -> ProbeRun:
    """Run the two-step probe once and measure both turns.

    Step 2 runs only when step 1 returned a tool call, because without one there
    is no post-tool turn to measure. A route that never calls the tool is
    recorded as `incomplete` with the reason — that is a fact about the route,
    not a failure of the probe.
    """
    sampling = task.config.get("sampling") or {}
    run = ProbeRun(cell=cell, model=model, provider_requested=provider, repeat=repeat)
    routing: dict[str, Any] | None = (
        {"order": [provider], "allow_fallbacks": False} if provider else None
    )

    def payload(messages: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "tools": [task.tool],
            "temperature": sampling.get("temperature", 0.0),
            "max_tokens": sampling.get("max_tokens", 1024),
            "seed": sampling.get("seed"),
        }
        if reasoning:
            body["reasoning"] = dict(reasoning)
        return body

    first = client.call(
        "/chat/completions",
        payload(task.step1_messages()),
        prompt_template_hash=task.hash,
        extra_headers=extra_headers,
        provider_routing=routing,
        provider_requested=provider,
        # The repeat index, so §8's "five repeats per cell" are five draws and
        # not one draw served four more times from cache.
        observation=repeat,
    )
    run.turns.append(ProbeTurn(measure_turn(first, 1, provider), first))
    if not first.ok:
        run.incomplete = f"step 1 did not return a body: {first.detail}"
        return run

    message = ((first.body.get("choices") or [{}])[0].get("message")) or {}
    calls = message.get("tool_calls") or []
    if not calls:
        run.incomplete = "step 1 returned no tool call, so there is no post-tool turn"
        return run
    call_id = str((calls[0] or {}).get("id") or "call_0")

    second = client.call(
        "/chat/completions",
        payload(task.step2_messages(message, call_id)),
        prompt_template_hash=task.hash,
        extra_headers=extra_headers,
        provider_routing=routing,
        provider_requested=provider,
        # The repeat index, so §8's "five repeats per cell" are five draws and
        # not one draw served four more times from cache.
        observation=repeat,
    )
    run.turns.append(ProbeTurn(measure_turn(second, 2, provider), second))
    if not second.ok:
        run.incomplete = f"step 2 did not return a body: {second.detail}"
    return run
