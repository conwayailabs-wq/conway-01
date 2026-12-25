"""Tests for A2: LEARNING_ANCHOR must not create duplicate pending memos."""
from __future__ import annotations

import time
from unittest.mock import patch
from uuid import uuid4

import pytest

from agents_store import DEFAULT_AGENT_ID
from agent_core.learning_anchor import anchor_learnings, run_learning_anchor_safe
from config import config
from database import autonomy_kv_delete, get_db


def _ensure_signer_tables() -> None:
    with get_db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS signer_operations ("
            "operation_id TEXT PRIMARY KEY, operation_type TEXT NOT NULL, "
            "network TEXT NOT NULL, intent_digest TEXT NOT NULL, "
            "fingerprint TEXT, signature TEXT, state TEXT NOT NULL, "
            "created_at REAL, updated_at REAL, detail TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS signer_approval_requests ("
            "operation_id TEXT PRIMARY KEY, intent_digest TEXT NOT NULL, "
            "intent_json TEXT NOT NULL, created_at REAL, status TEXT NOT NULL)"
        )
        conn.commit()


def _seed_memories(n: int = 5) -> None:
    now = 1_700_000_000.0
    with get_db() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content, "
                "metadata_json, confidence, created_at, last_used_at) "
                "VALUES (?, ?, 'PROCEDURAL', NULL, ?, '{}', 1.0, ?, ?)",
                (f"mem_a2_{uuid4().hex[:10]}", DEFAULT_AGENT_ID, f"lesson {i}", now + i, now + i),
            )
        conn.commit()


class _ApprovalRequiringMemoAdapter:
    """Simulates mainnet B2 approval gate creating a pending memo on each send_memo."""

    is_real_money = True

    def __init__(self) -> None:
        self.calls: list[str] = []

    def send_memo(self, text: str) -> str:
        self.calls.append(text)
        op_id = f"memo_{uuid4().hex[:16]}"
        now = time.time()
        with get_db() as conn:
            conn.execute(
                "INSERT INTO signer_operations (operation_id, operation_type, network, "
                "intent_digest, state, created_at, updated_at, detail) "
                "VALUES (?, 'memo', 'solana-mainnet', 'dig', 'AWAITING_APPROVAL', ?, ?, '')",
                (op_id, now, now),
            )
            conn.execute(
                "INSERT INTO signer_approval_requests (operation_id, intent_digest, "
                "intent_json, created_at, status) VALUES (?, 'dig', '{}', ?, 'PENDING')",
                (op_id, now),
            )
            conn.commit()
        raise RuntimeError(f"operator approvals required for {op_id}")


def test_two_consecutive_cycles_generate_at_most_one_pending_memo(tmp_path, monkeypatch):
    from database import init_db

    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "a2.db"))
    init_db()
    _ensure_signer_tables()
    for k in (
        "learning_anchor_cursor",
        "learning_anchor_last_at",
        "learning_anchor_last_tx",
        "learning_anchor_gas_day",
        "learning_anchor_gas_used_sol",
    ):
        autonomy_kv_delete(k)

    monkeypatch.setattr(config, "LEARNING_ANCHOR_ENABLED", True)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_BATCH_SIZE", 5)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_MAX_SOL_DAILY", 0.005)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_EST_GAS_SOL", 0.000005)

    _seed_memories(5)
    adapter = _ApprovalRequiringMemoAdapter()

    with patch("finance.get_finance_adapter", lambda: adapter):
        r1 = run_learning_anchor_safe(DEFAULT_AGENT_ID)
        r2 = run_learning_anchor_safe(DEFAULT_AGENT_ID)

    with get_db() as conn:
        pending_ops = conn.execute(
            "SELECT COUNT(*) FROM signer_operations WHERE operation_type = 'memo' AND state = 'AWAITING_APPROVAL'"
        ).fetchone()[0]
        pending_reqs = conn.execute(
            "SELECT COUNT(*) FROM signer_approval_requests WHERE operation_id LIKE 'memo_%' AND status = 'PENDING'"
        ).fetchone()[0]

    assert r1["anchored"] is False
    assert r2["anchored"] is False
    assert r2["reason"] == "memo_approval_pending"
    assert len(adapter.calls) == 1
    assert pending_ops == 1
    assert pending_reqs == 1
