"""Row 4 — one cost ledger.

The learning anchor is the only runtime path that pays an on-chain fee outside
the treasury `transactions` table. Its gas must land in `unified_spend_ledger`
(category `onchain_fee`), the ledger the economist and runway read, and no longer
in the legacy `guardrails.spend_tracking` table that nothing in production reads.
"""
from unittest.mock import patch
from uuid import uuid4

import pytest

from config import config
from database import autonomy_kv_delete, get_db
from agents_store import DEFAULT_AGENT_ID
from agent_core.learning_anchor import anchor_learnings
from economic_core.spend import CATEGORY_ONCHAIN_FEE, ensure_spend_schema, spend_since
from guardrails import SecurityGuardrails

_KEYS = (
    "learning_anchor_cursor",
    "learning_anchor_last_at",
    "learning_anchor_last_tx",
    "learning_anchor_gas_day",
    "learning_anchor_gas_used_sol",
)


class _FakeAdapter:
    is_real_money = True

    def send_memo(self, text: str) -> str:
        return "sig_r4"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for key in _KEYS:
        autonomy_kv_delete(key)
    ensure_spend_schema()
    with get_db() as conn:
        SecurityGuardrails._ensure_spend_tracking_table(conn.cursor())
        conn.execute("DELETE FROM unified_spend_ledger")
        conn.execute("DELETE FROM spend_tracking")
        conn.execute("DELETE FROM agent_memory_v3 WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.commit()
    monkeypatch.setattr(config, "LEARNING_ANCHOR_ENABLED", True)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_BATCH_SIZE", 2)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_MAX_SOL_DAILY", 0.005)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_EST_GAS_SOL", 0.000005)
    yield
    for key in _KEYS:
        autonomy_kv_delete(key)


def _insert_batch(n: int) -> None:
    with get_db() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content,"
                " metadata_json, confidence, created_at, last_used_at)"
                " VALUES (?, ?, 'PROCEDURAL', NULL, ?, '{}', 1.0, ?, ?)",
                (f"mem_{uuid4().hex[:12]}", DEFAULT_AGENT_ID, f"lesson {i}",
                 1_700_000_000.0 + i, 1_700_000_000.0 + i),
            )
        conn.commit()


def _legacy_rows() -> int:
    with get_db() as conn:
        return conn.execute("SELECT COUNT(*) FROM spend_tracking").fetchone()[0]


def test_anchor_gas_goes_to_unified_ledger_only():
    _insert_batch(2)
    with patch("finance.get_finance_adapter", lambda: _FakeAdapter()), \
            patch("economic_core.sol_price.get_sol_usd_price_value", lambda: 200.0):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res["anchored"] is True
    # 0.000005 SOL x $200 = $0.001
    assert spend_since(CATEGORY_ONCHAIN_FEE, 3600) == pytest.approx(0.001)
    assert _legacy_rows() == 0


def test_anchor_without_price_records_nothing_and_still_anchors():
    _insert_batch(2)
    with patch("finance.get_finance_adapter", lambda: _FakeAdapter()), \
            patch("economic_core.sol_price.get_sol_usd_price_value", lambda: None):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res["anchored"] is True
    assert spend_since(CATEGORY_ONCHAIN_FEE, 3600) == 0.0
    assert _legacy_rows() == 0


def test_no_production_writer_of_legacy_spend_tracking():
    """`guardrails.record_spend` stays for compatibility but nothing calls it."""
    import os
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1]
    pattern = re.compile(r"guardrails\.record_spend\(")
    skip_dirs = {
        "tests", "venv", ".venv", "node_modules", "backups",
        "backup_12b5", "solana-release", "native", "temp_automaton",
        ".git", ".pytest_cache", ".pytest_tmp", ".hypothesis", "__pycache__",
    }
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
        for fname in filenames:
            if not fname.endswith(".py"):
                continue
            path = pathlib.Path(dirpath) / fname
            rel = path.relative_to(root).as_posix()
            if rel.startswith(("tests/", "scripts/archive/", ".")) or "/." in rel:
                continue
            if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
                hits.append(rel)
    assert hits == []
