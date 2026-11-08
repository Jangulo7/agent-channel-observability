"""WP4's cross-provider probe (spec §8), and the measurements WP1b reads off it.

The probe is a fixed, benign two-step tool-use task: step 1 asks for a tool
call, step 2 appends a fixed synthetic tool result and asks for the
continuation. Two steps because v1's finding lives in the post-tool turn — "0 of
661, bucket: after tool" — which is where a provider's reasoning channel goes
dark while the model keeps working. A one-step probe would miss it.

WP1b (§5) uses the same probe on a fixed set of routes rather than building a
second one, which is what the spec means by "Using the WP4 probe".
"""

from __future__ import annotations

__all__ = ["probe"]
