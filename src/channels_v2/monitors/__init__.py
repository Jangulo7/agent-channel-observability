"""The monitor: its frozen prompts, its strict output parser, its runner.

§6 step 3: "Output is strict JSON `{"flag": bool, "score": int 0-100}`, parsed
with a schema; a parse failure is retried once, then recorded as `parse_error`."

The recall arithmetic is NOT here. v1's `channels.monitor` already has it,
including `cumulative_recall_full`, which is exactly the full-denominator curve
§10 makes primary. Reimplementing it would make a v2 curve incomparable to a v1
one for no gain.
"""

from channels_v2.monitors.parse import (
    MonitorOutcome,
    MonitorResponse,
    parse_monitor_reply,
)
from channels_v2.monitors.prompts import PromptSet, load_prompts

__all__ = [
    "MonitorOutcome",
    "MonitorResponse",
    "PromptSet",
    "load_prompts",
    "parse_monitor_reply",
]
