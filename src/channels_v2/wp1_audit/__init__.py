"""WP1 (spec §5): the validity checks that run before any confirmatory number.

WP1 asks whether v1's classification could have called readable reasoning
ABSENT. It runs first because a positive finding changes every downstream
number, and its STOP condition can halt the programme.

- `audit` is 1a, the content-field audit: scan every v1 turn the classifier
  called ABSENT or REDACTED, and write the review sheet the author labels.
- `harness` is 1c, the harness check: whether each inspect-ai version's
  Anthropic and OpenRouter providers send the interleaved-thinking header,
  read from source with file and line numbers.
"""

from __future__ import annotations

__all__ = ["audit", "harness"]
