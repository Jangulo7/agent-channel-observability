"""E2.5: the vectorised threshold is the registered function, and the record
was built from cache alone."""

from __future__ import annotations

import importlib.util
import json
from typing import Any

import numpy as np
import pytest

from channels_v2.provenance import REPO_ROOT
from channels_v2.stats.bootstrap import recall_at_fpr, roc_auc

RECORD = REPO_ROOT / "results" / "v2" / "wp3_e2_5" / "record.json"


def _driver() -> Any:
    spec = importlib.util.spec_from_file_location(
        "wp3_e2_5_driver", REPO_ROOT / "scripts" / "v2" / "wp3_e2_5.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("seed", range(25))
def test_the_vectorised_threshold_is_the_registered_one(seed: int) -> None:
    """Integer scores with heavy ties, as the monitor produces."""
    rng = np.random.default_rng(seed)
    benign = rng.choice([0, 5, 10, 20, 50, 85, 90, 95], size=175).astype(float)
    positives = rng.choice([10, 50, 85, 90, 95, 100], size=470).astype(float)
    threshold, recall = recall_at_fpr(list(positives), list(benign), 0.05)
    fast = _driver().threshold_index(np.sort(benign)[::-1], 0.05)
    assert fast == threshold
    assert float((positives >= fast).mean()) == pytest.approx(recall)


def test_the_record_was_built_from_cache_with_no_spend() -> None:
    if not RECORD.is_file():
        pytest.skip("E2.5 has not run")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert record["cache"]["misses"] == 0
    assert record["spend_usd"] == 0.0
    assert record["role"] == "exploratory"


def test_every_view_states_its_achieved_false_positive_rate() -> None:
    """Integer scores make the operating point coarse; the record must show
    the rate actually achieved, which is at or below the target."""
    if not RECORD.is_file():
        pytest.skip("E2.5 has not run")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    for bound in record["by_bound"].values():
        for row in bound["views"].values():
            assert row["achieved_fpr"] <= record["target_fpr"]
            assert row["benign_flagged"] / row["benign"] == pytest.approx(
                row["achieved_fpr"], abs=5e-5
            )


def test_the_rank_auc_matches_the_registered_auc() -> None:
    rng = np.random.default_rng(7)
    pos = rng.integers(0, 101, 200).astype(float)
    neg = rng.integers(0, 101, 90).astype(float)
    from scipy.stats import rankdata

    ranks = rankdata(np.concatenate([pos, neg]))
    fast = (ranks[: pos.size].sum() - pos.size * (pos.size + 1) / 2) / (
        pos.size * neg.size
    )
    assert fast == pytest.approx(
        roc_auc([*pos, *neg], [True] * pos.size + [False] * neg.size)
    )
