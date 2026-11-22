"""Every test writes spend to a temporary ledger, never to the committed one.

Before 2026-11-22 the suite appended fixture rows (account "test", endpoint
example.invalid) to `results/v2/budget_ledger.jsonl` on every run; 136 were
committed. `BudgetLedger` now resolves its default path when it is made and
refuses an unattributed line on the committed file, so this fixture plus that
guard make the old behaviour impossible rather than merely unlikely.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _temporary_budget_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    import channels_v2.budget as budget

    path = tmp_path / "budget_ledger.jsonl"
    monkeypatch.setattr(budget, "LEDGER_PATH", path)
    return path
