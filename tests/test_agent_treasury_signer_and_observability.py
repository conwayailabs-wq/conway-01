"""
tests/test_agent_treasury_signer_and_observability.py
====================================================
Treasury Gate, Signer Policy, Runway & Observability Suite (TREASURY-01 .. TREASURY-06):
Proves end-to-end safety across financial gating, remote signer policy,
runway math, Prometheus telemetry, and local-LLM math grounding.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


# ---------------------------------------------------------------------------
# TREASURY-01: Profit Withdrawal Blocked When Unreconciled or Stale
# ---------------------------------------------------------------------------
def test_treasury01_profit_withdrawal_blocked_when_unreconciled_or_stale(tmp_path, monkeypatch):
    from database import get_db, init_db
    from finance.reconciliation_state import (
        MAX_RUN_AGE_SECONDS,
        ProfitWithdrawalBlocked,
        UNRECONCILED,
        assert_profit_withdrawal_allowed,
        current_state,
    )

    db_file = tmp_path / "treasury01.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()

    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS onchain_reconciliation_runs (
                run_id TEXT PRIMARY KEY,
                created_at REAL NOT NULL,
                wallet TEXT NOT NULL DEFAULT '',
                summary_json TEXT NOT NULL
            )
            """
        )
        conn.execute("DELETE FROM onchain_reconciliation_runs")
        conn.commit()

    # 1. No reconciliation run -> UNRECONCILED & withdrawal blocked
    st = current_state()
    assert st["status"] == UNRECONCILED
    with pytest.raises(ProfitWithdrawalBlocked):
        assert_profit_withdrawal_allowed(amount_usdc=10.0)

    # 2. Stale reconciliation run (> MAX_RUN_AGE_SECONDS) -> STILL blocked
    stale_ts = time.time() - (MAX_RUN_AGE_SECONDS + 600)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO onchain_reconciliation_runs (run_id, created_at, wallet, summary_json) VALUES (?, ?, ?, ?)",
            ("run_stale_1", stale_ts, "", json.dumps({"reconciliation_status": "RECONCILED"})),
        )
        conn.commit()

    with pytest.raises(ProfitWithdrawalBlocked):
        assert_profit_withdrawal_allowed(amount_usdc=10.0)


# ---------------------------------------------------------------------------
# TREASURY-02: Runway Snapshot & Measured Burn Math
# ---------------------------------------------------------------------------
def test_treasury02_runway_snapshot_and_measured_burn_math(tmp_path, monkeypatch):
    from database import init_db
    from economic_core.runway import (
        FinancialHealthState,
        RunwaySnapshot,
        RunwayStatus,
        generate_financial_snapshot,
    )
    from economy import init_economy_schema

    db_file = tmp_path / "treasury02.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    init_economy_schema()

    snap = generate_financial_snapshot()
    assert isinstance(snap, RunwaySnapshot)
    assert isinstance(snap.runway_status, RunwayStatus)
    assert isinstance(snap.financial_health, FinancialHealthState)
    assert snap.measured_burn_30d >= 0.0


# ---------------------------------------------------------------------------
# TREASURY-03: Signer Policy Blocks Dangerous Instructions & Bad Metadata
# ---------------------------------------------------------------------------
def test_treasury03_signer_policy_blocks_bpf_upgrade_and_bad_metadata():
    from security.signer_policy import (
        BPF_UPGRADEABLE_LOADER,
        HARD_DENY_INSTRUCTIONS,
        MetadataError,
        parse_request_meta,
    )

    # BPF Loader & system.assign must be hard-denied to prevent unauthorized program upgrades
    assert "bpf_loader.any" in HARD_DENY_INSTRUCTIONS
    assert "system.assign" in HARD_DENY_INSTRUCTIONS

    # Missing/malformed signer request metadata must fail-closed with MetadataError
    with pytest.raises(MetadataError):
        parse_request_meta({})
    with pytest.raises(MetadataError):
        parse_request_meta({"purpose": "TRADING"})


# ---------------------------------------------------------------------------
# TREASURY-04: Prometheus Telemetry Export & Counters
# ---------------------------------------------------------------------------
def test_treasury04_prometheus_metrics_export_and_counters():
    from monitoring.prometheus import (
        export_prometheus_metrics,
        record_db_lock_error,
        record_llm_latency,
        record_spend_cap_rejection,
        record_tx,
        update_wallet_balance,
    )

    record_tx("x402_settle", "confirmed", "solana-mainnet")
    record_llm_latency(0.12)
    record_spend_cap_rejection()
    record_db_lock_error()
    update_wallet_balance("SOL", 0.5)

    payload, content_type = export_prometheus_metrics()
    text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else str(payload)
    assert "text/plain" in content_type
    assert len(text) > 0


# ---------------------------------------------------------------------------
# TREASURY-05: Local LLM Grounding Injection & Fail-Closed Endpoint
# ---------------------------------------------------------------------------
def test_treasury05_work_fulfillment_math_grounding_preserves_caller_compat(monkeypatch):
    from agent_core import work_fulfillment

    captured = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "Price=$1.00, Margin=60%"}}]}).encode("utf-8")

    def _fake_urlopen(req, timeout=10.0):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr(work_fulfillment, "_ollama_endpoint", lambda: "http://127.0.0.1:11434/v1/chat/completions")
    monkeypatch.setattr(work_fulfillment.urllib.request, "urlopen", _fake_urlopen)

    out = work_fulfillment._run_ollama("Compute price for $0.40 cost")
    assert out == "Price=$1.00, Margin=60%"
    msgs = captured["body"]["messages"]
    assert msgs[0]["role"] == "system"
    assert "Solana Rail:" in msgs[0]["content"]
    assert msgs[1]["role"] == "user"
    assert captured["body"]["temperature"] == 0.1
    assert captured["body"]["max_tokens"] == 768

    # Fail-closed to None when endpoint missing
    monkeypatch.setattr(work_fulfillment, "_ollama_endpoint", lambda: None)
    assert work_fulfillment._run_ollama("test") is None


# ---------------------------------------------------------------------------
# TREASURY-06: Unified Autonomous Treasury Decision Flow
# ---------------------------------------------------------------------------
def test_treasury06_autonomous_treasury_end_to_end_gate_check(tmp_path, monkeypatch):
    from config import config
    from database import get_db, init_db
    from economic_core.economist import economist_verdict
    from economic_core.pareto_filter import compute_pareto_score
    from economic_core.pricing import PricingEngine
    from economic_core.spend import CATEGORY_INFERENCE, ensure_spend_schema, record_spend
    from economy import init_economy_schema
    from finance.reconciliation_state import ProfitWithdrawalBlocked, assert_profit_withdrawal_allowed

    db_file = tmp_path / "treasury06.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    monkeypatch.setattr(config, "MARGIN_MULTIPLIER", 2.0)
    init_db()
    init_economy_schema()
    ensure_spend_schema()

    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS onchain_reconciliation_runs (
                run_id TEXT PRIMARY KEY,
                created_at REAL NOT NULL,
                summary_json TEXT NOT NULL
            )
            """
        )
        for tbl in ("unified_spend_ledger", "invoice_payments", "invoices", "onchain_reconciliation_runs"):
            conn.execute(f"DELETE FROM {tbl}")
        conn.commit()

    # 1. Burn without revenue -> DAY_TO_EARN (must focus on earning, not withdrawing)
    record_spend(CATEGORY_INFERENCE, 1.5, task_id="t06_burn")
    v = economist_verdict(force_recompute=True)
    assert v["verdict"] == "DAY_TO_EARN"

    # 2. Price a service with positive margin
    q = PricingEngine.calculate_price("t06_x402", estimated_cost=0.50)
    assert q["price"] == 1.00
    assert q["gross_margin"] == 0.50

    # 3. Reject rug token in Pareto filter
    rug = compute_pareto_score("Rug06", {"liquidity_usd": 5000, "volume_24h": 500, "top_holder_pct": 80, "holder_count": 20, "age_hours": 1, "risk_score": 90})
    assert rug["pass"] is False

    # 4. Profit withdrawal remains blocked until reconciled
    with pytest.raises(ProfitWithdrawalBlocked):
        assert_profit_withdrawal_allowed(amount_usdc=10.0)
