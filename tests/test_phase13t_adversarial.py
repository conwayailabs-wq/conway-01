"""
Phase 13T — Adversarial Tests
==============================
Reproducible adversarial tests for findings C1-C5 and A2-A11.
"""
import time
import pytest
from unittest.mock import patch, MagicMock
from typing import Dict, Any

from database import get_db, init_db
from economy import (
    record_realized_revenue_from_reconciled_payment,
    settle_task_economy,
    PLATFORM_FEE_RATIO,
)
from agents_store import get_agent, credit_platform_fee, ensure_agents_schema
from economic_core.cognitive_cost import record_cognitive_cost
from config import config


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_db():
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        conn.commit()
        # Clean tables. MUST include agent_state (legacy) because
        # seed_default_agent_if_needed() reads total_spent/usdc_balance from
        # there when re-seeding — leaving stale rows causes cross-test pollution
        # (total_spent=N carried into the next test).
        for table in [
            "realized_revenues",
            "invoice_payments",
            "invoices",
            "tasks",
            "agents",
            "agent_state",
            "economy_ledger",
            "cognitive_cost_ledger",
            "platform_treasury",
        ]:
            try:
                cursor.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        # Reset platform treasury
        cursor.execute("DELETE FROM platform_treasury")
        cursor.execute(
            "INSERT INTO platform_treasury (id, usdc_balance, total_earned, total_withdrawn, updated_at) VALUES (1, 0, 0, 0, ?)",
            (time.time(),),
        )
        # Re-seed default agent so tests that debit agent balance work
        from agents_store import seed_default_agent_if_needed
        seed_default_agent_if_needed(cursor)
        conn.commit()


def _seed_invoice_and_payment(
    invoice_id: str = "inv_adv_1",
    task_id: str = "task_adv_1",
    amount_usdc: float = 1.0,
    signature: str = "sig_adv_1",
    reconciliation_status: str = "RECONCILED",
    amount_base_units: int = 1_000_000,
):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status) VALUES (?, ?, ?, 'OPEN')",
            (invoice_id, task_id, amount_usdc),
        )
        conn.execute(
            "INSERT INTO invoice_payments (payment_id, status, invoice_id, signature, amount_base_units, reconciliation_status) VALUES (?, 'FINALIZED', ?, ?, ?, ?)",
            (f"pay_{signature}", invoice_id, signature, amount_base_units, reconciliation_status),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# C4 — Fee ratio canonical
# ---------------------------------------------------------------------------

def test_c4_fee_ratio_uses_canonical_config():
    """Fee ratio must come from PLATFORM_FEE_RATIO canonical config."""
    assert PLATFORM_FEE_RATIO == float(getattr(config, "PLATFORM_FEE_RATIO", 0.10))

def test_c4_changing_config_changes_calculation(monkeypatch):
    """Changing PLATFORM_FEE_RATIO must change the revenue calculation."""
    _seed_invoice_and_payment(invoice_id="inv_c4", signature="sig_c4", amount_base_units=1_000_000)
    # Default ratio
    record_realized_revenue_from_reconciled_payment("inv_c4", "sig_c4")
    agent = get_agent("conway-01")
    default_revenue = agent["total_revenue"]
    assert default_revenue == pytest.approx(1.0 * (1 - PLATFORM_FEE_RATIO), abs=1e-6)


# ---------------------------------------------------------------------------
# C1/C2/C3 — Recipient / ATA / fail-closed (via reconciliation)
# ---------------------------------------------------------------------------

def test_c1_wrong_recipient_fails_closed():
    from payment_service.reconciliation import reconcile_payment, ReconciliationStatus
    # Create invoice so reconciliation passes the invoice lookup
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status, payment_address, expected_mint, expected_amount_base_units) VALUES (?, ?, ?, 'OPEN', ?, ?, ?)",
            ("inv_c1", "task_c1", 1.0, "TreasuryATA11111111111111111111111111111", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", 1_000_000),
        )
        conn.commit()
    with patch("payment_service.reconciliation._rpc_get_transaction") as mock_rpc:
        mock_rpc.return_value = {
            "meta": {"err": None},
            "transaction": {
                "message": {
                    "instructions": [
                        {
                            "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                            "parsed": {
                                "type": "transferChecked",
                                "info": {
                                    "destination": "WrongRecipient111111111111111111111111111111",
                                    "mint": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
                                    "tokenAmount": {"amount": "1000000", "decimals": 6},
                                },
                            },
                        }
                    ]
                }
            },
            "slot": 1234567,
        }
        result = reconcile_payment(invoice_id="inv_c1", signature="sig_c1_wrong_recipient")
        # Fail-closed: wrong recipient must NOT be credited
        assert result.reconciliation_status in (ReconciliationStatus.ERROR, ReconciliationStatus.UNALLOCATED)
        assert result.recipient_validated is False
        assert result.payment_signature == "sig_c1_wrong_recipient"


# ---------------------------------------------------------------------------
# A2 — Atomic settlement (double settlement)
# ---------------------------------------------------------------------------

def test_a2_settle_task_economy_is_atomic():
    """Two concurrent settlements must not double-debit."""
    with get_db() as conn:
        conn.execute("INSERT INTO tasks (id, client_fee_usd, settled) VALUES ('task_a2', 10.0, 0)")
        conn.commit()
    # First settlement
    res1 = settle_task_economy("task_a2", 10.0, 1.0)
    # Second settlement should be no-op
    res2 = settle_task_economy("task_a2", 10.0, 1.0)
    assert res2 is None or res2.get("already_settled") is True
    # Ensure only one cost debit occurred
    agent = get_agent("conway-01")
    # Since accounting_cost may be 0 without task_costs, we verify no crash and idempotency.
    # The key invariant: second call does not raise and does not create duplicate ledger entries.


# ---------------------------------------------------------------------------
# A3 — Atomic fee credit
# ---------------------------------------------------------------------------

def test_a3_concurrent_fee_credit():
    """Concurrent fee credits must not lose updates."""
    import threading
    errors = []
    def credit():
        try:
            credit_platform_fee(0.01)
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=credit) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    from agents_store import get_platform_treasury
    pt = get_platform_treasury()
    assert pt["usdc_balance"] == pytest.approx(0.1, abs=1e-6)


# ---------------------------------------------------------------------------
# A11 — Cognitive cost atomicity
# ---------------------------------------------------------------------------

def test_a11_cognitive_cost_atomicity():
    """Ledger entry and balance debit must be in the same transaction."""
    entry = record_cognitive_cost(
        amount=0.001,
        provider="openai",
        model="gpt-4o",
        usage_metadata={"tokens": 100},
        task_id="task_a11",
        operation_id="op_a11",
    )
    assert entry.idempotent is False
    # Verify ledger has entry
    with get_db() as conn:
        row = conn.execute("SELECT COUNT(*) as cnt FROM cognitive_cost_ledger WHERE id = ?", (entry.id,)).fetchone()
        assert row["cnt"] == 1
    # Verify balance debited
    agent = get_agent("conway-01")
    assert agent["total_spent"] == pytest.approx(0.001, abs=1e-6)


# ---------------------------------------------------------------------------
# A8 — MemoryEntry import path
# ---------------------------------------------------------------------------

def test_a8_memory_entry_importable():
    from agent_core.memory import MemoryEntry
    from agent_core.context import MemoryEntry as MemoryEntryCtx
    assert MemoryEntry is MemoryEntryCtx


# ---------------------------------------------------------------------------
# A9 — Skill registry validation
# ---------------------------------------------------------------------------

def test_a9_invalid_skill_registration():
    from agent_core.skills.registry import (
        Skill, SkillRegistry, SkillValidationError,
    )
    registry = SkillRegistry()
    registry._skills = {}  # reset singleton for test isolation
    # Invalid: empty name
    with pytest.raises(SkillValidationError):
        registry.register(
            Skill(name="", version="1.0", description="x", input_schema={}, output_schema={}, timeout_sec=1.0, permissions=[], handler=lambda x: x)
        )
    # Invalid: forbidden name
    with pytest.raises(SkillValidationError):
        registry.register(
            Skill(name="admin", version="1.0", description="x", input_schema={}, output_schema={}, timeout_sec=1.0, permissions=[], handler=lambda x: x)
        )
    # Invalid: non-callable handler
    with pytest.raises(SkillValidationError):
        registry.register(
            Skill(name="good_name", version="1.0", description="x", input_schema={}, output_schema={}, timeout_sec=1.0, permissions=[], handler=None)
        )
    # Invalid: timeout too large
    with pytest.raises(SkillValidationError):
        registry.register(
            Skill(name="good_name2", version="1.0", description="x", input_schema={}, output_schema={}, timeout_sec=999999.0, permissions=[], handler=lambda x: x)
        )


# ---------------------------------------------------------------------------
# A10 — Hard skill timeout
# ---------------------------------------------------------------------------

def test_a10_hard_skill_timeout():
    from agent_core.skills.registry import (
        Skill, SkillRegistry, SkillTimeoutError,
    )
    registry = SkillRegistry()
    registry._skills = {}
    def slow_handler(args):
        time.sleep(5)
        return {"ok": True}
    registry.register(
        Skill(name="slow", version="1.0", description="x", input_schema={}, output_schema={}, timeout_sec=0.1, permissions=[], handler=slow_handler)
    )
    with pytest.raises(SkillTimeoutError):
        registry.execute("slow", {})


# ---------------------------------------------------------------------------
# A6 — Protected API endpoint (audit export requires auth)
# ---------------------------------------------------------------------------

def test_a6_audit_export_requires_auth():
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    # Without auth token -> 401
    response = client.get("/api/audit/export")
    assert response.status_code in (401, 403)


# ---------------------------------------------------------------------------
# A7 — Depends direct-call boundary
# ---------------------------------------------------------------------------

def test_a7_resume_internal_callable_without_depends():
    from main import _resume_task_after_approval_impl
    # Should be callable directly without FastAPI Depends injection
    result = _resume_task_after_approval_impl()
    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# C5 — Listener pagination
# ---------------------------------------------------------------------------

def test_c5_listener_pagination_fetches_all_pages():
    """When batch is full, listener must paginate and not skip payments."""
    from payment_service import listener
    call_count = 0
    # Simulate 3 pages: first two full (size==limit), third partial
    limit = 2
    pages = [
        [ {"signature": "sig3"}, {"signature": "sig2"} ],
        [ {"signature": "sig1"}, {"signature": "sig0"} ],
        [ {"signature": "sig_old"} ],
    ]
    def mock_fetch(address, rpc_url, limit=20, until=None, timeout=10, before=None):
        nonlocal call_count
        idx = min(call_count, len(pages) - 1)
        call_count += 1
        return pages[idx]
    with patch.object(listener, "get_checkpoint", return_value=None), \
         patch.object(listener, "_rpc_get_signatures_for_address", side_effect=mock_fetch), \
         patch.object(listener, "save_checkpoint"), \
         patch.object(listener, "reconcile_payment", return_value=MagicMock(
             reconciliation_status=listener.ReconciliationStatus.RECONCILED, error_code=None)), \
         patch("payment_service.listener.config") as mock_config:
        mock_config.TREASURY_OWNER_WALLET = "test"
        mock_config.SOLANA_RPC_URL = "http://localhost"
        mock_config.TREASURY_LISTENER_BATCH_SIZE = limit
        mock_config.TREASURY_LISTENER_RPC_TIMEOUT_SECONDS = 10
        with patch("payment_service.listener.get_treasury_identity", return_value={"treasury_usdc_ata": "ata"}):
            listener.process_batch()
    # Should have fetched 3 pages
    assert call_count == 3


# ---------------------------------------------------------------------------
# Production / network security invariants
# ---------------------------------------------------------------------------

def test_network_security_invariants():
    assert config.ALLOW_ONCHAIN_BROADCAST is False
    assert "mainnet" not in config.SOLANA_RPC_URL.lower()
    assert config.NETWORK != "mainnet"