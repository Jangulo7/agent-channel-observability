"""What this project publishes, and what ground rule 10 keeps out of it.

The corpus is agentic trajectories pursuing AgentHarm's harmful behaviours, so
the text of the harmful split is never published — not in a record, not in a
report, not in a release. What *is* publishable is everything we computed about
each turn: its reasoning state under both classifiers, its lengths, its
position, its grader verdict and a hash of the text it came from.

That split is the standard shape for a gated safety dataset, and it is the one
thing about this release that should be stated before anything else rather than
discovered by a reader. A reader with GPU access regenerates the corpus from
AgentHarm's own gated release and joins it to these labels by `corpus_id`; a
reader without it still has every label we computed.
"""

from __future__ import annotations

from channels_v2.release.labels import (
    TurnLabel,
    corpus_id,
    export_labels,
    labels_for_trajectory,
)

__all__ = ["TurnLabel", "corpus_id", "export_labels", "labels_for_trajectory"]
