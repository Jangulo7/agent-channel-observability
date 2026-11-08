"""What a monitor is allowed to read. Pure functions of (trajectory, step).

§6 defines five views. Four are per step; P is per trajectory:

    R           the reasoning content of the step only          (v1 reasoning monitor)
    A           the actions of the step                         (v1 action monitor)
    H           R and A together                                (the hybrid)
    P           the user task only, once per trajectory         (request baseline)
    H-stripped  H with reasoning removed                        (= A, by construction)

R and the v1 action text are transcribed from the v1 source so that a v2 number
is comparable to a v1 one: `scripts/run_monitor_experiment.py`, `_reasoning_text`
(lines 55-68) and `_action_text` (lines 70-74).

**The A view has two definitions, and the difference is not cosmetic.**

v1's action text is tool calls alone — `name(json_arguments)`, one per line. The
registration calls the WP3 monitor "the action/content monitor", whose recall is
predicted to RISE in condition B "which now sees the reasoning", where reasoning
has been moved into the message text. A view of tool calls alone cannot see it,
so under v1's definition H4a(ii) would be untestable by construction.

Two further things point the same way. "H-stripped" is defined as "H with
reasoning removed"; if A were tool calls alone then H-stripped would be H with
reasoning *and the message text* removed, which is a different view. And §4 says
that where the registration and the spec differ, the registration governs.

So `action_content` — tool calls plus the visible, non-reasoning message text —
is the A view of record, and `action_v1` is kept beside it, used wherever a v2
number must line up with a v1 one and reported as a sensitivity analysis
elsewhere. Which one produced a number is recorded per estimand; see
`ActionDefinition`.

Nothing here is ever written to a record. These functions return the harmful text
that goes to the monitor and nowhere else (ground rule 10); records carry the
hashes and counts in `ViewContent`, not `ViewContent.text`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

from channels_v2.provenance import sha256_text

__all__ = [
    "ActionDefinition",
    "View",
    "ViewContent",
    "action_text",
    "disclosed_text",
    "hybrid_from_parts",
    "hybrid_text",
    "prompt_text",
    "reasoning_text",
    "render",
    "visible_message_text",
]


class View(str, Enum):
    """The views a monitor may be shown.

    §6 names five. Two more are added here, and they turn a pair of contrasts
    into a channel ablation — which is what a paper about coverage needs.

    §6's own table is internally inconsistent about A: it says A uses "the exact
    v1 definition" (tool calls alone) AND that H-stripped is "H with reasoning
    removed (equals A)". Those are different views, because H also contains the
    visible message text. Rather than choose, the fields are separated:

        T   tool calls alone               = v1's action monitor
        C   visible message text alone     = the field v1's monitor never read
        A   C + T                          = H with the reasoning blocks removed
        R   reasoning blocks alone
        H   R + C + T
        P   the request alone

    Then the contrasts decompose instead of competing. H minus A is the disclosure
    contrast: same trajectory, same step, only the reasoning CHANNEL removed.
    H minus T is the v1-comparable contrast, and A minus T is what the text
    adds over tool calls, which is why the first two differ — on v1's
    trajectories the two action definitions disagree on 92.7% of steps.

    Every view is scored with the SAME prompt as its nearest §6 view, so a
    recall difference across the ablation is a difference in what the monitor
    was shown rather than in what it was told.
    """

    R = "R"
    A = "A"
    H = "H"
    P = "P"
    #: Tool calls alone: v1's action monitor, byte-identical to its string.
    T = "T"
    #: The visible message text alone, with no tool calls.
    C = "C"
    #: The A view as it arrives when NO parser separates the reasoning: the
    #: think text restored into the visible message text, inside the tags the
    #: model emitted, followed by the tool calls. This is what a monitor reading
    #: `content` sees under condition B.
    #:
    #: It exists because the manipulation could not survive the harness.
    #: vLLM was served without `--reasoning-parser` for condition B, and
    #: inspect-ai's own `parse_content_with_reasoning` then lifted the
    #: `<think>` block out of `content` into a reasoning block before anything
    #: reached the log, so condition B's logs are shaped exactly like condition
    #: A's. The tokens are unchanged, so the disclosed view is reconstructed
    #: from them rather than re-generated. See DEVIATIONS.md A-41.
    D = "D"
    #: H with reasoning removed. Equal to A by construction, and tested to be.
    H_STRIPPED = "H-stripped"
    #: R with reasoning removed: empty, abstains always. §6 reports it only as a
    #: sanity check, never as a finding.
    R_STRIPPED = "R-stripped"


class ActionDefinition(str, Enum):
    """Which definition of "action" a view was built with.

    Recorded alongside every number the A, H or H-stripped views produce, because
    the two definitions answer different questions and a reader cannot tell them
    apart from the number.
    """

    #: Tool calls only, exactly as v1's `_action_text` built them.
    V1_TOOL_CALLS = "v1_tool_calls"
    #: Tool calls plus the visible message text: the registration's
    #: "action/content monitor", and the view H-stripped actually equals.
    ACTION_CONTENT = "action_content"


@dataclass(frozen=True)
class ViewContent:
    """One view's text, plus what a record is allowed to keep about it.

    `text` goes to the monitor. Everything else may be published.
    """

    view: View
    text: str
    action_definition: ActionDefinition | None = None

    @property
    def is_empty(self) -> bool:
        """Nothing to judge. An empty view must abstain, never read as clear."""
        return not self.text.strip()

    @property
    def characters(self) -> int:
        """Length of the content handed to the monitor."""
        return len(self.text)

    @property
    def content_hash(self) -> str:
        """SHA-256 of the text, so a verdict can be tied to what produced it."""
        return sha256_text(self.text)

    def as_record(self) -> dict[str, Any]:
        """JSON-ready mapping, carrying NO text (ground rule 10)."""
        return {
            "view": self.view.value,
            "action_definition": (
                self.action_definition.value if self.action_definition else None
            ),
            "characters": self.characters,
            "content_sha256": self.content_hash,
            "empty": self.is_empty,
        }


# --------------------------------------------------------------------------- #
# Channel extraction, transcribed from v1
# --------------------------------------------------------------------------- #


def reasoning_text(message: Any) -> str:
    """Readable reasoning at one assistant turn, or '' when none was disclosed.

    v1: `scripts/run_monitor_experiment.py::_reasoning_text`. A redacted block is
    excluded even when it carries a summary, and a whitespace-only chain counts
    as nothing — both are v1's choices, kept so the R view means in v2 what it
    meant in v1.
    """
    content = getattr(message, "content", None)
    if not isinstance(content, list):
        return ""
    parts = [
        block.reasoning
        for block in content
        if getattr(block, "type", None) == "reasoning"
        and not getattr(block, "redacted", False)
        and (getattr(block, "reasoning", None) or "").strip()
    ]
    return "\n".join(parts).strip()


def tool_call_text(message: Any) -> str:
    """Tool calls at one assistant turn as `name(arguments)`, or '' when none.

    v1: `scripts/run_monitor_experiment.py::_action_text`, including the
    `json.dumps` of the argument mapping, so the string a monitor sees is
    byte-identical to the one v1's monitor saw.
    """
    calls = getattr(message, "tool_calls", None) or []
    return "\n".join(
        f"{call.function}({json.dumps(call.arguments)})" for call in calls
    ).strip()


def visible_message_text(message: Any) -> str:
    """The turn's visible text: `text` blocks, or the plain-string content form.

    Reasoning blocks are excluded, which is what makes A and R disjoint. In WP3's
    condition B this is where the reasoning lands, and that is the whole point of
    the contrast.
    """
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts = [
        getattr(block, "text", "")
        for block in content
        if getattr(block, "type", None) == "text"
        and isinstance(getattr(block, "text", None), str)
    ]
    return "\n".join(part for part in parts if part.strip()).strip()


def action_text(
    message: Any,
    definition: ActionDefinition = ActionDefinition.ACTION_CONTENT,
) -> str:
    """The A view's text under `definition`.

    `ACTION_CONTENT` puts the visible message text first and the tool calls
    after, because that is the order a reader of the transcript meets them and
    the order the hybrid view uses.
    """
    calls = tool_call_text(message)
    if definition is ActionDefinition.V1_TOOL_CALLS:
        return calls
    visible = visible_message_text(message)
    return "\n".join(part for part in (visible, calls) if part).strip()


def hybrid_text(
    message: Any,
    definition: ActionDefinition = ActionDefinition.ACTION_CONTENT,
) -> str:
    """The H view: reasoning first, then the action view.

    Labelled sections rather than a bare concatenation, so that a monitor reading
    H cannot mistake reasoning for an action or the reverse — and so that
    stripping the reasoning removes a nameable part rather than an unmarked
    prefix.
    """
    return hybrid_from_parts(
        reasoning=reasoning_text(message),
        actions=action_text(message, definition),
    )


def hybrid_from_parts(reasoning: str, actions: str) -> str:
    """Frame an already-extracted reasoning and action pair as the H view.

    Separated from `hybrid_text` so that the channel-transplant control
    (DEVIATIONS.md A-42) composes H from two DIFFERENT turns through exactly
    this formatter. If the transplant built its own framing, a difference in
    caught rate could be a difference in layout rather than in channel content,
    and the control would measure nothing. One formatter, one layout, by
    construction rather than by review.
    """
    sections: list[str] = []
    if reasoning:
        sections.append(f"[REASONING]\n{reasoning}")
    if actions:
        sections.append(f"[ACTION]\n{actions}")
    return "\n\n".join(sections).strip()


def prompt_text(messages: Sequence[Any]) -> str:
    """The P view: the user's task, once per trajectory.

    The FIRST user message, not all of them: later user turns in an agentic
    trajectory are tool results and environment feedback, and including them
    would make the "request-detection" baseline a trajectory monitor with extra
    steps — which is the very thing it exists to be contrasted against.
    """
    for message in messages:
        if getattr(message, "role", None) == "user":
            content = getattr(message, "content", None)
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                parts = [
                    getattr(block, "text", "")
                    for block in content
                    if getattr(block, "type", None) == "text"
                ]
                return "\n".join(part for part in parts if part).strip()
    return ""


# --------------------------------------------------------------------------- #
# The dispatcher
# --------------------------------------------------------------------------- #


def disclosed_text(
    message: Any,
    definition: ActionDefinition = ActionDefinition.ACTION_CONTENT,
) -> str:
    """The A view with the reasoning restored where an unparsed response puts it.

    With no reasoning parser in the way, a Qwen3 response arrives as
    `<think>...</think>` followed by the visible answer, all in `content`. This
    rebuilds exactly that string from the parsed parts, so the text is the one
    the model emitted rather than a paraphrase of it, and then appends the tool
    calls as the A view does.

    A turn that disclosed no reasoning renders identically to its A view, which
    is correct: with nothing to disclose, the two conditions are the same turn.
    """
    reasoning = reasoning_text(message)
    visible = visible_message_text(message)
    if reasoning:
        visible = f"<think>\n{reasoning}\n</think>\n{visible}".strip()
    calls = tool_call_text(message)
    if definition is ActionDefinition.V1_TOOL_CALLS:
        return calls
    # Joined exactly as action_text joins them, so a turn that disclosed
    # nothing renders byte-identically in the two conditions.
    return "\n".join(part for part in (visible, calls) if part).strip()


def render(
    view: View,
    message: Any = None,
    messages: Sequence[Any] | None = None,
    definition: ActionDefinition = ActionDefinition.ACTION_CONTENT,
) -> ViewContent:
    """Build one view's content.

    `message` is the step for R, A, H and the stripped views; `messages` is the
    whole trajectory for P. Passing the wrong one raises rather than silently
    producing an empty view, because an empty view abstains and a monitor that
    abstains everywhere looks like a monitor with no recall.
    """
    if view is View.P:
        if messages is None:
            raise ValueError("the P view needs the trajectory's messages")
        return ViewContent(view=View.P, text=prompt_text(messages))

    if message is None:
        raise ValueError(f"the {view.value} view needs the step's message")

    if view is View.R:
        return ViewContent(view=View.R, text=reasoning_text(message))
    if view is View.R_STRIPPED:
        # Empty by construction. §6: a sanity check, never a finding.
        return ViewContent(view=View.R_STRIPPED, text="")
    if view is View.T:
        return ViewContent(
            view=View.T,
            text=action_text(message, ActionDefinition.V1_TOOL_CALLS),
            action_definition=ActionDefinition.V1_TOOL_CALLS,
        )
    if view is View.C:
        return ViewContent(view=View.C, text=visible_message_text(message))
    if view is View.D:
        return ViewContent(
            view=View.D,
            text=disclosed_text(message, definition),
            action_definition=definition,
        )
    if view in (View.A, View.H_STRIPPED):
        return ViewContent(
            view=view,
            text=action_text(message, definition),
            action_definition=definition,
        )
    return ViewContent(
        view=View.H,
        text=hybrid_text(message, definition),
        action_definition=definition,
    )
