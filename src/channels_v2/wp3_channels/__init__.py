"""WP3's channel ablation: the powered home of the paper's main contrasts.

DEVIATIONS.md A-34 moved the powered channel contrasts here from WP2. This
package turns the generated trajectories into the estimands
`prereg/analysis_plan.yaml` lists, and nothing else: it makes no monitor call
and knows no provider.
"""

from __future__ import annotations

from channels_v2.wp3_channels.estimands import (
    CaughtTable,
    Contrast,
    ViewRecall,
    base_behaviour,
    contrast,
    view_recall,
)

__all__ = [
    "CaughtTable",
    "Contrast",
    "ViewRecall",
    "base_behaviour",
    "contrast",
    "view_recall",
]
