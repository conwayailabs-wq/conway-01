"""
tests/test_economist.py
=======================
Phase E1 — The Economist (hermetic).

  - economist_pnl reads the unified spend ledger (incl. the cognitive-cost
    mirror) + reconciled revenue -> one PnL number.
  - economist_verdict is deterministic: burn_24h > revenue_7d/7 -> DAY_TO_EARN.
  - economist_day_close persists to autonomy_kv and is read back unchanged.
  - Fail-closed: empty DB yields zeros, never raises.

Follows tests/conftest.py hermetic pattern: temp DB, mock ledger, no network.
"""
from __future__ import annotations

import json
import time

import pytest

from database import get_db, init_db
from agents_store import DEFAULT_AGENT_ID
from economic_core.spend import (
    CATEGORY_INFERENCE,
    CATEGORY_ONCHAIN_FEE,
    CATEGORY_TOOL,
    ensure_spend_schema,
    record_spend,
)
from economic_core.economist import (
    economist_pnl,
    economist_verdict,
    economist_day_close,
    last_day_close,
    economist_daily_target,
    burn_24h_usd,
    burn_7d_avg_usd,
    cost_by_category,
    open_ar_usdc,
)


def _fresh():
    init_db()
    with get_db() as conn:
        ensure_spend_schema(conn.cursor())
        conn.execute("DELETE FROM invoice_payments")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM unified_spend_ledger")
        conn.execute("DELETE FROM autonomy_kv")
        conn.commit()


def _seed_revenue_usdc(amount_usd: float):
    """Insert one RECONCILED invoice payment (amount in base units)."""
    from database import get_db
    now = time.time()
    amount_base_units = int(round(amount_usd * 1_000_000.0))
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES (?, ?, 'USDC', 'PAID', ?, 'USDC', ?)""",
            ("inv_econ", amount_usd, now, amount_base_units),
        )
        conn.execute(
            "INSERT INTO invoice_payments (payment_id, invoice_id, signature,"
            " amount_base_units, mint, sender, recipient, slot, status,"
            " detected_at, finalized_at, reconciliation_status, error_code,"
            " error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"pay_{int(time.time() * 1000)}",
                "inv_econ",
                "sig_econ",
                amount_base_units,
                "USDC",
                "senderX",
                "recipientY",
                1,
                "CONFIRMED",
                now,
                now,
                "RECONCILED",
                None,
                None,
            ),
        )
        conn.commit()


def test_empty_db_fail_closed():
    """Empty ledger -> zeros, no raise; verdict still deterministic."""
    _fresh()
    pnl = economist_pnl(days=7)
    assert pnl["revenue_usdc"] == 0.0
    assert pnl["total_cost_usdc"] == 0.0
    assert pnl["pnl_usdc"] == pytest.approx(0.0)
    v = economist_verdict(force_recompute=True)
    assert v["verdict"] in ("DAY_TO_EARN", "BALANCED")
    assert burn_24h_usd() == 0.0
    assert open_ar_usdc() == 0.0





def test_sol_native_units_do_not_count_as_usdc_revenue_or_receivables():
    _fresh()
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES (?, 2.0, 'SOL', 'OPEN', ?, 'SOL', 2000000000)""",
            ("inv_sol_open", now),
        )
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   paid_at, payment_asset, expected_amount_base_units
               ) VALUES (?, 2.0, 'SOL', 'PAID', ?, ?, 'SOL', 2000000000)""",
            ("inv_sol_paid", now, now),
        )
        conn.execute(
            """INSERT INTO invoice_payments (
                   payment_id, invoice_id, signature, amount_base_units, mint,
                   status, detected_at, finalized_at, reconciliation_status
               ) VALUES (?, ?, ?, ?, ?, 'EXACT', ?, ?, 'RECONCILED')""",
            ("pay_sol_econ", "inv_sol_paid", "sig_sol_econ", 2000000000, "SOL", now, now),
        )
        # Legacy currency=SOL row whose added payment_asset column defaults
        # to USDC; revenue readers must reject this conflict, not divide
        # lamports by the USDC factor.
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   expected_amount_base_units
               ) VALUES ('inv_sol_legacy', 0.75, 'SOL', 'PAID', ?, 750000000)""",
            (now,),
        )
        conn.execute(
            """INSERT INTO invoice_payments (
                   payment_id, invoice_id, signature, amount_base_units, mint,
                   status, detected_at, finalized_at, reconciliation_status
               ) VALUES ('pay_sol_legacy', 'inv_sol_legacy', 'sig_sol_legacy',
                         750000000, 'SOL', 'EXACT', ?, ?, 'RECONCILED')""",
            (now, now),
        )
        conn.commit()

    pnl = economist_pnl(days=7)
    assert pnl["revenue_usdc"] == 0.0
    assert open_ar_usdc() == 0.0


def test_pnl_counts_unified_spend_ledger():
    _fresh()
    # Real spend (LLM inference mirror + tool + onchain fees).
    record_spend(CATEGORY_INFERENCE, 0.01, task_id="t1")
    record_spend(CATEGORY_TOOL, 0.02, task_id="t1")
    record_spend(CATEGORY_ONCHAIN_FEE, 0.005, task_id="t1")
    # Revenue: $0.10 reconciled.
    _seed_revenue_usdc(0.10)

    pnl = economist_pnl(days=7)
    assert pnl["revenue_usdc"] == pytest.approx(0.10)
    assert pnl["total_cost_usdc"] == pytest.approx(0.035)
    assert pnl["pnl_usdc"] == pytest.approx(0.065)
    assert pnl["costs_usdc"][CATEGORY_INFERENCE] == pytest.approx(0.01)
    assert pnl["costs_usdc"][CATEGORY_TOOL] == pytest.approx(0.02)


def test_pnl_no_double_count_cognitive_mirror():
    """record_cognitive_cost mirrors into the ledger; the economist must not
    count that cost twice (it reads ONLY unified_spend_ledger)."""
    _fresh()
    from economic_core.cognitive_cost import (
        ensure_cognitive_cost_schema,
        record_cognitive_cost,
    )
    with get_db() as conn:
        ensure_cognitive_cost_schema(conn.cursor())
        conn.commit()
    record_cognitive_cost(
        0.05, "openai", "gpt-4o-mini", {}, task_id="mirror-econ",
        operation_id="op1",
    )
    total = burn_24h_usd()
    assert total == pytest.approx(0.05)


def test_verdict_day_to_earn_when_burn_exceeds_daily_revenue():
    _fresh()
    # Revenue just $0.01 over 7d -> daily_rev ~= $0.00143.
    _seed_revenue_usdc(0.01)
    # Burn 0.05 USDC in 24h -> burn > daily_rev -> DAY_TO_EARN.
    record_spend(CATEGORY_INFERENCE, 0.05, task_id="t1")

    v = economist_verdict(force_recompute=True)
    assert v["verdict"] == "DAY_TO_EARN"
    assert v["burn_24h_usd"] == pytest.approx(0.05)
    # daily_target = burn_7d_avg * 1.2 = (0.05/7)*1.2
    assert v["daily_target_usd"] == pytest.approx((0.05 / 7.0) * 1.2)


def test_verdict_balanced_when_revenue_covers_burn():
    _fresh()
    # $1.00 revenue over 7d -> daily_rev ~= $0.143 >> $0.02 burn.
    _seed_revenue_usdc(1.00)
    record_spend(CATEGORY_TOOL, 0.02, task_id="t1")

    v = economist_verdict(force_recompute=True)
    assert v["verdict"] == "BALANCED"


def test_day_close_roundtrip_via_kv():
    _fresh()
    _seed_revenue_usdc(0.25)
    record_spend(CATEGORY_INFERENCE, 0.03, task_id="t1")

    close = economist_day_close(agent_id="test-agent")
    assert close["revenue_usdc"] == pytest.approx(0.25)
    assert close["cost_usdc"] == pytest.approx(0.03)
    assert close["pnl_usdc"] == pytest.approx(0.22)
    assert close["agent_id"] == "test-agent"

    # Round-trip: the persisted KV snapshot matches the returned dict.
    persisted = last_day_close()
    assert persisted.get("pnl_usdc") == pytest.approx(0.22)
    assert persisted.get("day") == close["day"]
    assert persisted.get("closed_at") == pytest.approx(close["closed_at"])


# ---------------------------------------------------------------------------
# Phase E2 — the economist's action directive + trading gate (hermetic)
# ---------------------------------------------------------------------------

def test_priority_degrades_to_conservative_earn_on_empty_db():
    """Empty DB -> priority EARN, trading allowed (BALANCED), no raise."""
    _fresh()
    from economic_core.economist import economist_priority

    p = economist_priority()
    assert p["priority"] == "EARN"
    assert p["verdict"] in ("DAY_TO_EARN", "BALANCED")
    assert p["top_income_channel"]  # non-empty fallback ("work_inbox")


def test_priority_earn_only_when_day_to_earn():
    """burn > daily revenue -> earn-only (trading window closed)."""
    _fresh()
    from economic_core.economist import economist_priority

    # Force a DAY_TO_EARN verdict via the KV (deterministic, no timing math).
    from economic_core.economist import KV_VERDICT as _KV_VERDICT
    from database import autonomy_kv_set
    autonomy_kv_set(
        _KV_VERDICT,
        json.dumps({
            "verdict": "DAY_TO_EARN",
            "burn_24h_usd": 0.05,
            "revenue_7d_usd": 0.01,
            "revenue_per_day_usd": 0.0014,
            "daily_target_usd": 0.05 * 1.2,
            "runway_status": "PARTIALLY_MEASURED",
        }),
    )
    p = economist_priority()
    assert p["verdict"] == "DAY_TO_EARN"
    assert p["allow_trading"] is False


def test_trading_gate_blocks_proposal_on_day_to_earn(monkeypatch):
    """DAY_TO_EARN blocks proposals ABOVE the micro-trade cap (E2b)."""
    _fresh()
    from config import config as _cfg
    from database import autonomy_kv_set
    from economic_core.economist import KV_VERDICT as _KV_VERDICT

    # Enable the trading path (fail-closed defaults are OFF in tests).
    monkeypatch.setattr(_cfg, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 0.0)
    # E2b: want (MAX_PROPOSE) above the micro cap -> gate still blocks.
    # (SOL-denominated since the USDC->SOL cap refactor)
    monkeypatch.setattr(_cfg, "TRADING_MAX_PROPOSE_SOL", 0.10)
    monkeypatch.setattr(_cfg, "TRADING_DAY_TO_EARN_MAX_SOL", 0.02)

    # Economist says: today we EARN, we do not trade.
    autonomy_kv_set(
        _KV_VERDICT,
        json.dumps({"verdict": "DAY_TO_EARN", "burn_24h_usd": 0.05,
                    "revenue_7d_usd": 0.01, "revenue_per_day_usd": 0.0014,
                    "daily_target_usd": 0.06, "runway_status": "MEASURED"}),
    )

    from economic_core.trading_engine import run_propose_autonomous_safe

    res = run_propose_autonomous_safe(DEFAULT_AGENT_ID)
    assert res["proposed"] is False
    assert res["reason"] == "day_to_earn"


def test_trading_gate_allows_micro_trade_on_day_to_earn(monkeypatch):
    """E2b: DAY_TO_EARN + want within the micro cap -> proposal window opens.

    The gate only opens the PROPOSAL window; the market layer still decides
    (no candidates in hermetic tests -> no_candidates_found, never day_to_earn).
    """
    _fresh()
    from config import config as _cfg
    from database import autonomy_kv_set
    from economic_core.economist import KV_VERDICT as _KV_VERDICT

    monkeypatch.setattr(_cfg, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 0.0)
    # E2b: want (MAX_PROPOSE) within the micro cap -> gate opens the window.
    monkeypatch.setattr(_cfg, "TRADING_MAX_PROPOSE_SOL", 0.01)
    monkeypatch.setattr(_cfg, "TRADING_DAY_TO_EARN_MAX_SOL", 0.02)
    # Hermetic liquidity: enough SOL so the E2c check never blocks.
    from economic_core import trading_engine as _te
    monkeypatch.setattr(_te, "_get_sol_balance", lambda: 1.0)

    autonomy_kv_set(
        _KV_VERDICT,
        json.dumps({"verdict": "DAY_TO_EARN", "burn_24h_usd": 0.05,
                    "revenue_7d_usd": 0.01, "revenue_per_day_usd": 0.0014,
                    "daily_target_usd": 0.06, "runway_status": "MEASURED"}),
    )

    from economic_core.trading_engine import run_propose_autonomous_safe

    res = run_propose_autonomous_safe(DEFAULT_AGENT_ID)
    assert res.get("reason") != "day_to_earn"


def test_trading_gate_blocks_micro_when_insufficient_liquidity(monkeypatch):
    """E2c: DAY_TO_EARN + insufficient USDC liquidity -> blocks micro-trades.

    When the agent has less USDC than the micro-cap, proposals are blocked
    to prevent the agent from trying to trade with no capital.
    """
    _fresh()
    from config import config as _cfg
    from database import autonomy_kv_set
    from economic_core.economist import KV_VERDICT as _KV_VERDICT

    monkeypatch.setattr(_cfg, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(_cfg, "TRADING_MAX_PROPOSE_SOL", 0.01)
    monkeypatch.setattr(_cfg, "TRADING_DAY_TO_EARN_MAX_SOL", 0.02)

    autonomy_kv_set(
        _KV_VERDICT,
        json.dumps({"verdict": "DAY_TO_EARN", "burn_24h_usd": 0.05,
                    "revenue_7d_usd": 0.01, "revenue_per_day_usd": 0.0014,
                    "daily_target_usd": 0.06, "runway_status": "MEASURED"}),
    )

    # Mock the liquidity function to return insufficient SOL
    from economic_core import trading_engine as _te
    monkeypatch.setattr(_te, "_get_sol_balance", lambda: 0.005)  # < 0.02 cap

    from economic_core.trading_engine import run_propose_autonomous_safe

    res = run_propose_autonomous_safe(DEFAULT_AGENT_ID)
    assert res["proposed"] is False
    assert res["reason"] == "day_to_earn_insufficient_liquidity"
    assert res["sol_balance"] == 0.005
    assert res["micro_cap_sol"] == 0.02


def test_trading_gate_blocks_micro_loop_on_consecutive_failures(monkeypatch):
    """E2c: DAY_TO_EARN + multiple consecutive failures -> anti-loop blocks.

    When the agent has been failing to propose trades repeatedly, the
    anti-loop protection stops new proposals to avoid wasting cycles.
    """
    _fresh()
    from config import config as _cfg
    from database import autonomy_kv_set, log_audit
    from economic_core.economist import KV_VERDICT as _KV_VERDICT

    monkeypatch.setattr(_cfg, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(_cfg, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(_cfg, "TRADING_MAX_PROPOSE_SOL", 0.01)
    monkeypatch.setattr(_cfg, "TRADING_DAY_TO_EARN_MAX_SOL", 0.02)
    monkeypatch.setattr(_cfg, "TRADING_MAX_CONSECUTIVE_FAILURES", 3)

    autonomy_kv_set(
        _KV_VERDICT,
        json.dumps({"verdict": "DAY_TO_EARN", "burn_24h_usd": 0.05,
                    "revenue_7d_usd": 0.01, "revenue_per_day_usd": 0.0014,
                    "daily_target_usd": 0.06, "runway_status": "MEASURED"}),
    )

    # Simulate 3+ failed proposals in the audit log
    for _ in range(4):
        log_audit(
            "TRADE_PROPOSE_FAIL",
            "ERROR",
            "[M2.5-B] Autonomous propose failed (simulated)",
            details={"agent_id": DEFAULT_AGENT_ID, "error": "no candidates"},
        )

    from economic_core.trading_engine import run_propose_autonomous_safe

    res = run_propose_autonomous_safe(DEFAULT_AGENT_ID)
    assert res["proposed"] is False
    assert res["reason"] == "day_to_earn_micro_loop_protected"
    assert res["consecutive_failures"] >= 3