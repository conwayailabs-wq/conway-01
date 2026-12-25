"""E-1: an ambiguous (unknown-outcome) profit withdrawal must keep consuming the
profit ceiling. Unknown is counted as spent, never as free. Hermetic: private
sqlite file, no network, no signing."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

import pytest


@pytest.mark.parametrize("status", ["UNKNOWN_RECOVERY", "SENDING", "SUBMITTED", "COMPLETED"])
def test_spend_counted_withdrawal_consumes_profit_ceiling(tmp_path, monkeypatch, status):
    import database
    import economy

    db = str(tmp_path / "e1.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE transactions (tx_type TEXT, amount REAL, is_simulated INTEGER,"
                 " status TEXT, status_onchain TEXT, agent_id TEXT)")
    conn.execute("INSERT INTO transactions VALUES ('OWNER_PROFIT_WITHDRAWAL', 1.0, 0, ?, NULL, 'conway-01')",
                 (status,))
    conn.commit()
    conn.close()

    @contextmanager
    def _get_db():
        c = sqlite3.connect(db)
        try:
            yield c
        finally:
            c.close()

    monkeypatch.setattr(economy, "get_db", _get_db)
    monkeypatch.setattr(database, "get_real_revenue_summary", lambda: {"realized_usdc": 1.0})

    res = economy.verifiable_profit_ceiling("conway-01")
    assert res["real_withdrawn"] == 1.0
    assert res["ceiling"] == 0.0
