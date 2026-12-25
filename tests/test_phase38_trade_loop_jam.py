"""Phase M2.5-B3 — trade loop can never jam: invalid mints + failure quarantine.

Regression tests for the stuck-READY incident (live agent looped
TRADE_EXEC_FAILED every cycle on a corrupt 46-char mint because
_transition_proposal only accepted PENDING_APPROVAL sources):

1. _is_valid_mint rejects corrupt mints (46 chars) and accepts real ones.
2. score_token refuses corrupt mints (no RPC burn, no proposal).
3. READY -> FAILED transition now works (the actual jam fix).
4. Invalid mint at execute time fails TERMINAL immediately (no retry).
5. Repeat non-terminal failures quarantine after 3 (loop stops hammering).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from database import get_db  # noqa: E402
from economic_core import trade_execution as tex  # noqa: E402
from economic_core import trading_engine as eng  # noqa: E402


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    from skills.memecoins import launch_executor as lex

    db = tmp_path / "test.db"
    import database

    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    monkeypatch.setattr(lex, "get_db", database.get_db, raising=False)
    database.init_db()
    yield str(db)


VALID_MINT = "So11111111111111111111111111111111111111112"
CORRUPT_MINT = "4L9FvHFBvHFBvHFBvHFBvHFBvHFBvHFBvHFBvHFBvHFB12"


def test_is_valid_mint_format(fresh_db):
    assert eng._is_valid_mint(VALID_MINT) is True
    assert eng._is_valid_mint(CORRUPT_MINT) is False
    assert eng._is_valid_mint("") is False
    assert eng._is_valid_mint(None) is False  # type: ignore[arg-type]


def test_score_token_rejects_corrupt_mint(fresh_db):
    out = eng.score_token(CORRUPT_MINT)
    assert out["score_ok"] is False
    assert "format" in out["reason"]


def _insert_ready(mint, pid="trd_jamtest"):
    eng._ensure_table()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES (?, 'conway-01', ?, 'BUY_MEMECOIN', 'SAFE', 1.0, 0.01,"
            " 0.10, 'READY', '{}', 1.0)",
            (pid, mint),
        )
        conn.commit()


def test_ready_to_failed_transition_works(fresh_db):
    _insert_ready(VALID_MINT)
    updated = eng._transition_proposal("trd_jamtest", "FAILED")
    assert updated["status"] == "FAILED"


def test_invalid_mint_fails_terminal_no_retry(fresh_db):
    _insert_ready(CORRUPT_MINT)
    out = tex.execute_trade_swap(
        {"id": "trd_jamtest", "mint": CORRUPT_MINT, "amount_usdc": 0.10},
        signer=None,
    )
    assert out["ok"] is False
    assert out.get("terminal") is True
    with get_db() as conn:
        row = conn.execute(
            "SELECT status FROM trade_proposals WHERE id = 'trd_jamtest'"
        ).fetchone()
    assert row[0] == "FAILED"


def test_repeat_failures_quarantine_after_3(fresh_db):
    _insert_ready(VALID_MINT)
    for _ in range(3):
        tex._record_exec_failure("trd_jamtest", "WrongSize")
    with get_db() as conn:
        row = conn.execute(
            "SELECT status FROM trade_proposals WHERE id = 'trd_jamtest'"
        ).fetchone()
    assert row[0] == "QUARANTINED"
