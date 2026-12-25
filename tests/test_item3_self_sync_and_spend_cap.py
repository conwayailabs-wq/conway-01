"""ITEM 3 verification: self_sync table-health error root cause + US$5/tx cap enforcement.

All tests run against an isolated per-test SQLite DB under tmp_path (never
data/conway_agent.db) and avoid socketpair/TestClient for sandbox compatibility.
"""
from __future__ import annotations

import time
import pytest


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    """Provision a clean temporary SQLite database per test."""
    from database import get_db, init_db, update_agent_state

    db_file = tmp_path / "item3_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    recipient = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
            (recipient, "Item3TestWhitelist", time.time()),
        )
        conn.commit()
    update_agent_state({
        "status": "ALIVE",
        "is_paused": 0,
        "is_killed": 0,
        "usdc_balance": 100.0,
        "sol_balance": 10.0,
    })
    return db_file, recipient


@pytest.fixture
def live_limits_env(monkeypatch):
    """Match production US$5/tx cap while keeping hourly/daily high enough to isolate per-tx."""
    from config import config

    monkeypatch.setattr(config, "SIMULATION_MODE", False, raising=False)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet", raising=False)
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", raising=False)
    monkeypatch.setattr(config, "FINANCE_BACKEND", "mock_ledger", raising=False)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False, raising=False)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False, raising=False)
    monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", False, raising=False)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 5.0, raising=False)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 50.0, raising=False)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 200.0, raising=False)
    monkeypatch.setattr(config, "MONTHLY_LIMIT_USD", 1000.0, raising=False)
    return config


class TestSelfSyncSpendTrackingAndLessons:
    """Prove why 'Tabelas com erro: [\"spend_tracking\", \"lessons\"]' occurred and that it is handled."""

    def test_optional_absent_tables_do_not_trigger_error_alert(self, temp_db):
        from database import get_db
        from agent_core.self_sync import _check_critical_tables_health, run_self_sync

        with get_db() as conn:
            conn.execute("DROP TABLE IF EXISTS spend_tracking")
            conn.execute("DROP TABLE IF EXISTS lessons")
            conn.execute(
                "INSERT INTO scheduled_jobs (id, job_type, status, next_run_at, created_at, updated_at) "
                "VALUES ('sync-job-1', 'AGENT_SELF_SYNC', 'SCHEDULED', 9999999999, 1.0, 1.0)"
            )
            conn.commit()

        health = _check_critical_tables_health()
        assert health["spend_tracking"] == {"count": 0, "ok": True, "optional_absent": True}
        assert health["lessons"] == {"count": 0, "ok": True, "optional_absent": True}

        snap = run_self_sync(notify=False)
        assert snap["ok"] is True
        assert snap["alerts"] == []

    def test_present_spend_tracking_and_lessons_tables_report_counts_without_error(self, temp_db):
        from database import get_db
        from guardrails import SecurityGuardrails
        from agent_core.self_sync import _check_critical_tables_health, run_self_sync

        with get_db() as conn:
            SecurityGuardrails._ensure_spend_tracking_table(conn.cursor())
            conn.execute(
                "CREATE TABLE IF NOT EXISTS lessons ("
                "name TEXT PRIMARY KEY, summary TEXT, provenance TEXT, "
                "times_reviewed INTEGER DEFAULT 0, created_at REAL)"
            )
            conn.execute(
                "INSERT INTO spend_tracking (category, amount_cents, tool_name, window_hour, window_day, created_at) "
                "VALUES ('inference', 150, 'test', '2026-11-28T00', '2026-11-28', ?)",
                (time.time(),),
            )
            conn.execute(
                "INSERT INTO lessons (name, summary, provenance, times_reviewed, created_at) "
                "VALUES ('l1', 'summary', 'test', 1, ?)",
                (time.time(),),
            )
            conn.execute(
                "INSERT INTO scheduled_jobs (id, job_type, status, next_run_at, created_at, updated_at) "
                "VALUES ('sync-job-2', 'AGENT_SELF_SYNC', 'SCHEDULED', 9999999999, 1.0, 1.0)"
            )
            conn.commit()

        health = _check_critical_tables_health()
        assert health["spend_tracking"] == {"count": 1, "ok": True}
        assert health["lessons"] == {"count": 1, "ok": True}

        snap = run_self_sync(notify=False)
        assert snap["ok"] is True
        assert snap["alerts"] == []

    def test_missing_mandatory_critical_table_still_triggers_table_error_alert(self, temp_db):
        from database import get_db
        from agent_core.self_sync import _check_critical_tables_health, run_self_sync

        with get_db() as conn:
            conn.execute("DROP TABLE autonomy_kv")
            conn.commit()

        health = _check_critical_tables_health()
        assert health["autonomy_kv"]["ok"] is False

        snap = run_self_sync(notify=False)
        assert snap["ok"] is False
        assert any("Tabelas com erro:" in a and "autonomy_kv" in a for a in snap["alerts"])


class TestFiveDollarPerTxLimit:
    """Prove that the US$5/tx limit (PER_TX_LIMIT_USD=5.0) is strictly enforced."""

    def test_validate_transaction_safety_usdc_allows_5_00_and_blocks_5_01(self, temp_db, live_limits_env):
        from database import get_agent_state
        from guardrails import guardrails

        _, recipient = temp_db

        ok_at_cap, msg_at_cap = guardrails.validate_transaction_safety(
            5.00, recipient, tx_type="USDC_TRANSFER"
        )
        assert ok_at_cap is True, msg_at_cap

        ok_over, msg_over = guardrails.validate_transaction_safety(
            5.01, recipient, tx_type="USDC_TRANSFER"
        )
        assert ok_over is False
        assert "Per-transaction limit of $5.00 exceeded!" in msg_over
        assert get_agent_state()["is_paused"] == 1

    def test_spend_cap_violation_enforces_exact_5_00_boundary(self, temp_db, live_limits_env):
        from guardrails import guardrails

        assert guardrails.spend_cap_violation(5.00, "USDC_TRANSFER", token="USDC") is None
        violation = guardrails.spend_cap_violation(5.000001, "USDC_TRANSFER", token="USDC")
        assert violation is not None
        assert "Per-transaction limit of $5.00 exceeded!" in violation

    def test_sol_transfer_uses_usd_quote_against_5_dollar_cap(self, temp_db, live_limits_env, monkeypatch):
        from guardrails import guardrails
        import economic_core.sol_price as sol_price

        _, recipient = temp_db
        fresh_quote = {
            "price": 100.0,
            "source": "jupiter",
            "fetched_at": time.time(),
        }
        monkeypatch.setattr(sol_price, "get_sol_spend_quote", lambda *a, **kw: dict(fresh_quote))

        # 0.05 SOL * $100/SOL = $5.00 -> allowed
        ok_at_cap, msg_at_cap = guardrails.validate_transaction_safety(
            0.05, recipient, tx_type="SOL_TRANSFER", token="SOL"
        )
        assert ok_at_cap is True, msg_at_cap

        # 0.051 SOL * $100/SOL = $5.10 > $5.00 -> blocked
        ok_over, msg_over = guardrails.validate_transaction_safety(
            0.051, recipient, tx_type="SOL_TRANSFER", token="SOL"
        )
        assert ok_over is False
        assert "Per-transaction limit of $5.00 exceeded!" in msg_over

    def test_wallet_execute_approved_transaction_blocks_5_01_usdc_before_broadcast(
        self, temp_db, live_limits_env, monkeypatch
    ):
        from database import get_agent_state, get_db
        from wallet import SolanaAgentWallet

        _, recipient = temp_db
        wallet = SolanaAgentWallet()

        staged_over = wallet.stage_usdc_transfer(recipient, 5.01)
        called = []
        monkeypatch.setattr(
            "chain.broadcast.confirm_transfer",
            lambda *a, **kw: called.append((a, kw)) or "unexpected_sig",
        )

        with pytest.raises(ValueError, match=r"Per-transaction limit of \$5\.00 exceeded!"):
            wallet.execute_approved_transaction(staged_over["id"], source="human")

        assert called == []
        assert float(get_agent_state()["usdc_balance"]) == pytest.approx(100.0)
        with get_db() as conn:
            row = conn.execute(
                "SELECT status, status_onchain FROM transactions WHERE id = ?",
                (staged_over["id"],),
            ).fetchone()
        assert row["status"] != "COMPLETED"
        assert row["status_onchain"] == "PENDING"

