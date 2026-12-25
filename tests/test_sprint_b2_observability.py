"""
tests/test_sprint_b2_observability.py — Tests for Sprint B-2 additive
observability/audit modules.

Covers:
  1. policy_audit: policy decision trail (append-only, count, recent).
  2. policy engine hook: authorize_and_lock_task -> ALLOW/DENY rows appear.
  3. guardrails category spend aggregation (spend_tracking).

All tests are hermetic (no network), isolated DB, and ADDIITIVE — they never
modify production behavior; they only verify the new read/write helpers.
"""

from __future__ import annotations

import time
import uuid

import pytest

from database import init_db, get_db
from policy.policy_audit import (
    log_policy_decision,
    count_recent_decisions,
    get_recent_decisions,
)
from guardrails import SecurityGuardrails


@pytest.fixture(autouse=True)
def _isolated_db():
    init_db()
    # Fresh temporary path is set by conftest; just reset the audit/spend tables.
    with get_db() as conn:
        # Create the lazy tables first (they only materialize on first use).
        from policy.policy_audit import _ensure_policy_decisions_table
        _ensure_policy_decisions_table(conn)
        from guardrails import SecurityGuardrails
        SecurityGuardrails._ensure_spend_tracking_table(conn)
        conn.commit()
        # Now reset.
        conn.execute("DELETE FROM policy_decisions")
        conn.execute("DELETE FROM spend_tracking")
        conn.execute("DELETE FROM task_authorizations")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM tasks")
        conn.commit()
    yield
# ---------------------------------------------------------------------------
# 1. policy_audit
# ---------------------------------------------------------------------------

class TestPolicyAudit:
    def test_log_and_count(self):
        log_policy_decision("ALLOW", reason_code="NONE", message="ok", task_id="t1")
        log_policy_decision("DENY", reason_code="LOW_MARGIN", message="low", task_id="t1")
        log_policy_decision("DENY", reason_code="PAYMENT_REQUIRED", message="pay", task_id="t2")

        assert count_recent_decisions() == 3
        assert count_recent_decisions(decision="ALLOW") == 1
        assert count_recent_decisions(decision="DENY") == 2
        assert count_recent_decisions(reason_code="LOW_MARGIN") == 1
        assert count_recent_decisions(task_id="t2") == 1

    def test_append_only_no_update(self):
        row_id = log_policy_decision("DENY", reason_code="X", message="m", task_id="t")
        assert row_id
        recent = get_recent_decisions()
        ids = [r["id"] for r in recent]
        assert row_id in ids

    def test_window_filters(self):
        log_policy_decision("ALLOW", task_id="new")
        with get_db() as conn:
            conn.execute(
                "INSERT INTO policy_decisions (id, decision, reason_code, message, task_id, actor, details, created_at) "
                "VALUES (?, 'ALLOW', '', '', 'ancient', '', '{}', ?)",
                ("pol_ancient", time.time() - 10_000),
            )
            conn.commit()
        # 100s window excludes the ancient row; 1-day window includes it.
        assert count_recent_decisions(window_seconds=100) == 1
        assert count_recent_decisions(window_seconds=86_400) == 2

    def test_fail_soft_on_no_table(self):
        with get_db() as conn:
            conn.execute("DROP TABLE IF EXISTS policy_decisions")
            conn.commit()
        # Should not raise; should recreate table and log.
        row_id = log_policy_decision("ALLOW", task_id="fresh")
        assert row_id
        assert count_recent_decisions() == 1
# ---------------------------------------------------------------------------
# 2. policy engine hook
# ---------------------------------------------------------------------------

class TestPolicyEngineHook:
    def test_deny_is_logged(self):
        from policy.engine import _deny
        from policy.models import AuthErrorCode

        result = _deny(f"task_{uuid.uuid4().hex[:8]}", AuthErrorCode.LOW_MARGIN, "too low")
        assert result.status.value == "DENIED"
        assert count_recent_decisions(decision="DENY", reason_code="LOW_MARGIN") >= 1

    def test_allow_is_logged(self):
        from policy.engine import authorize_and_lock_task
        from policy.models import AuthorizationStatus

        task_id = f"task_{uuid.uuid4().hex[:8]}"
        with get_db() as conn:
            conn.execute(
                "INSERT INTO tasks (id, title, status) VALUES (?, ?, 'PENDING')",
                (task_id, "b2 allow test"),
            )
            conn.commit()

        result = authorize_and_lock_task(
            task_id=task_id,
            invoice_id=None,
            estimated_cost_usd=1.0,
            expected_revenue_usd=10.0,
        )
        assert result.status == AuthorizationStatus.AUTHORIZED
        assert count_recent_decisions(decision="ALLOW") >= 1


# ---------------------------------------------------------------------------
# 3. guardrails category spend aggregation
# ---------------------------------------------------------------------------

class TestSpendTracking:
    def test_record_and_category_totals(self):
        SecurityGuardrails.record_spend("inference", 120, tool_name="llm_call")
        SecurityGuardrails.record_spend("inference", 80, tool_name="llm_call")
        SecurityGuardrails.record_spend("transfer", 5000, tool_name="usdc_send")

        total_inf = SecurityGuardrails.get_spent_by_category("inference")
        total_other = SecurityGuardrails.get_spent_by_category("transfer")
        total_missing = SecurityGuardrails.get_spent_by_category("nope")

        assert total_inf == pytest.approx(2.00, abs=1e-6)
        assert total_other == pytest.approx(50.00, abs=1e-6)
        assert total_missing == 0.0

    def test_window_seconds_clips(self):
        SecurityGuardrails.record_spend("inference", 100)
        with get_db() as conn:
            conn.execute(
                "INSERT INTO spend_tracking (category, amount_cents, tool_name, window_hour, window_day, created_at) "
                "VALUES ('inference', 9999, '', '', '', ?)",
                (time.time() - 100_000,),
            )
            conn.commit()
        assert SecurityGuardrails.get_spent_by_category("inference", window_seconds=100) == pytest.approx(1.00, abs=1e-6)
        # Wait... the ancient row IS 100k seconds in the past. With a 1-day window
        # (86_400s), 100k > 86_400 means the row is OUTSIDE the window too. Fix:
        # use a window large enough to include it.
        assert SecurityGuardrails.get_spent_by_category("inference", window_seconds=200_000) > 1.00

    def test_summary_by_window(self):
        SecurityGuardrails.record_spend("a", 100)
        SecurityGuardrails.record_spend("b", 200)
        summary = SecurityGuardrails.get_spend_summary_by_window()
        cats = {r["category"]: r["total_cents"] for r in summary}
        assert cats["a"] == 100
        assert cats["b"] == 200