"""Phase R3 — Learning Anchor tests (fully hermetic, no network, no real KMS)."""
from uuid import uuid4

import pytest
from unittest.mock import patch

from config import config
from database import (
    autonomy_kv_delete,
    autonomy_kv_get,
    autonomy_kv_set,
    get_db,
)
from agents_store import DEFAULT_AGENT_ID
from agent_core.learning_anchor import (
    anchor_learnings,
    build_anchor_payload,
    collect_pending,
    run_learning_anchor_safe,
)

T0 = 1_700_000_000.0


class _FakeAdapter:
    """Real-money adapter double — records memo calls, never touches RPC."""

    is_real_money = True

    def __init__(self, fail: bool = False):
        self.calls: list = []
        self._fail = fail

    def send_memo(self, text: str) -> str:
        if self._fail:
            raise RuntimeError("RPC outage (simulated)")
        self.calls.append(text)
        return f"sig_{len(self.calls)}"


class _MockAdapter:
    is_real_money = False

    def send_memo(self, text: str) -> str:  # pragma: no cover - must not run
        raise AssertionError("mock backend must never broadcast")


def _insert_mem(content: str, created_at: float, tier: str = "PROCEDURAL") -> str:
    mem_id = f"mem_{uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute(
            "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content,"
            " metadata_json, confidence, created_at, last_used_at)"
            " VALUES (?, ?, ?, NULL, ?, '{}', 1.0, ?, ?)",
            (mem_id, DEFAULT_AGENT_ID, tier, content, created_at, created_at),
        )
        conn.commit()
    return mem_id


def _insert_batch(n: int, start: float = T0) -> None:
    for i in range(n):
        _insert_mem(f"learning #{i}", start + i)


@pytest.fixture(autouse=True)
def _clean_anchor_state():
    keys = (
        "learning_anchor_cursor",
        "learning_anchor_last_at",
        "learning_anchor_last_tx",
        "learning_anchor_gas_day",
        "learning_anchor_gas_used_sol",
    )
    for key in keys:
        autonomy_kv_delete(key)
    yield
    for key in keys:
        autonomy_kv_delete(key)


def _enable(monkeypatch, batch=5, cooldown=0.0, cap=0.005, est=0.000005):
    monkeypatch.setattr(config, "LEARNING_ANCHOR_ENABLED", True)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_BATCH_SIZE", batch)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_COOLDOWN_SECONDS", cooldown)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_MAX_SOL_DAILY", cap)
    monkeypatch.setattr(config, "LEARNING_ANCHOR_EST_GAS_SOL", est)


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "LEARNING_ANCHOR_ENABLED", False)
    _insert_batch(10)
    fake = _FakeAdapter()
    with patch("finance.get_finance_adapter", lambda: fake):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res == {"anchored": False, "reason": "disabled"}
    assert fake.calls == []


def test_mock_backend_is_skipped(monkeypatch):
    _enable(monkeypatch)
    _insert_batch(10)
    with patch("finance.get_finance_adapter", lambda: _MockAdapter()):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res["anchored"] is False
    assert "mock" in res["reason"]
    assert autonomy_kv_get("learning_anchor_cursor") is None


def test_batch_not_full_is_skipped(monkeypatch):
    _enable(monkeypatch, batch=5)
    _insert_batch(3)
    with patch("finance.get_finance_adapter", lambda: _FakeAdapter()):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res["anchored"] is False
    assert res["reason"] == "batch not full"
    assert res["pending"] == 3


def test_anchor_success_advances_cursor(monkeypatch):
    _enable(monkeypatch, batch=5, cooldown=0.0)
    _insert_batch(5)
    fake = _FakeAdapter()
    with patch("finance.get_finance_adapter", lambda: fake):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res["anchored"] is True
    assert res["count"] == 5
    assert fake.calls and fake.calls[0].startswith("CONWAY_LEARN|v1|5|")
    cursor = float(autonomy_kv_get("learning_anchor_cursor"))
    assert cursor == pytest.approx(T0 + 4)

    # Cursor advanced: the same batch is not re-anchored.
    with patch("finance.get_finance_adapter", lambda: fake):
        res2 = anchor_learnings(DEFAULT_AGENT_ID)
    assert res2["reason"] == "batch not full"
    assert len(fake.calls) == 1


def test_oldest_first_backfill_order(monkeypatch):
    _enable(monkeypatch, batch=5, cooldown=0.0)
    _insert_batch(8)
    pending = collect_pending(DEFAULT_AGENT_ID, limit=5)
    created = [e["created_at"] for e in pending]
    assert created == sorted(created)
    assert len(pending) == 5


def test_cooldown_blocks_second_anchor(monkeypatch):
    _enable(monkeypatch, batch=5, cooldown=1800.0)
    _insert_batch(10, start=T0)
    fake = _FakeAdapter()
    with patch("finance.get_finance_adapter", lambda: fake):
        first = anchor_learnings(DEFAULT_AGENT_ID)
        second = anchor_learnings(DEFAULT_AGENT_ID)
    assert first["anchored"] is True
    assert second["reason"] == "cooldown"
    assert second["retry_in_s"] > 0


def test_daily_gas_cap_blocks(monkeypatch):
    _enable(monkeypatch, batch=5, cooldown=0.0, cap=0.000010, est=0.000005)
    import time as _t

    today = _t.strftime("%Y-%m-%d")
    autonomy_kv_set("learning_anchor_gas_day", today)
    autonomy_kv_set("learning_anchor_gas_used_sol", repr(0.000006))
    _insert_batch(5)
    with patch("finance.get_finance_adapter", lambda: _FakeAdapter()):
        res = anchor_learnings(DEFAULT_AGENT_ID)
    assert res["anchored"] is False
    assert res["reason"] == "daily gas cap"


def test_adapter_failure_keeps_cursor(monkeypatch):
    _enable(monkeypatch, batch=5, cooldown=0.0)
    _insert_batch(5)
    with patch("finance.get_finance_adapter", lambda: _FakeAdapter(fail=True)):
        res = run_learning_anchor_safe(DEFAULT_AGENT_ID)
    assert res["anchored"] is False
    assert "error" in res["reason"]
    assert autonomy_kv_get("learning_anchor_cursor") is None

    # Recovery path: a healthy adapter anchors the SAME batch afterwards.
    fake = _FakeAdapter()
    with patch("finance.get_finance_adapter", lambda: fake):
        res2 = anchor_learnings(DEFAULT_AGENT_ID)
    assert res2["anchored"] is True
    assert res2["count"] == 5


def test_payload_deterministic_and_size_capped():
    entries = [
        {"id": f"m{i}", "content": f"learn {i}", "created_at": T0 + i}
        for i in range(3)
    ]
    p1 = build_anchor_payload(entries)
    p2 = build_anchor_payload(list(reversed(entries)))
    # Same batch in the same ORDER is deterministic; reversed folds differently.
    assert p1 == build_anchor_payload(entries)
    assert p1.startswith("CONWAY_LEARN|v1|3|")
    assert len(p1) <= 400
    assert p1 != p2  # order matters (chain fold)
