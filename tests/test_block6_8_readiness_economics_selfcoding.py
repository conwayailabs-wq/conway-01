"""Blocks 6–8: controlled-mainnet checklist, reconciled economics, self-coding fence.
Temp DBs, fake signer health, no network."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    import database

    db = tmp_path / "b6.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()

    # An affirmative readiness result is only meaningful when every accounting
    # ledger is present. Initialize the empty ledgers explicitly in this fixture;
    # the production gate must still fail closed if any of them is missing.
    from finance.signing import ensure_schema as ensure_signer_schema
    from economic_core.trading_engine import _ensure_table as ensure_trade_proposal_schema
    from database import get_db

    ensure_signer_schema()
    ensure_trade_proposal_schema()
    with get_db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY,
                status TEXT,
                status_onchain TEXT
            )"""
        )
        conn.commit()
    yield db


def _run(summary, age=0.0):
    from database import get_db

    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS onchain_reconciliation_runs (run_id TEXT PRIMARY KEY, created_at REAL NOT NULL,"
                     " wallet TEXT NOT NULL, rpc TEXT NOT NULL, summary_json TEXT NOT NULL)")
        conn.execute("INSERT INTO onchain_reconciliation_runs VALUES (?,?,?,?,?)",
                     (f"r{time.time_ns()}", time.time() - age, "W", "t", json.dumps(summary)))
        conn.commit()


GOOD = {"reconciliation_status": "RECONCILED", "reconciliation_reason": "", "distributable_profit_usdc": 0.0,
        "balance": {"onchain_now_lamports": 50_000_000, "onchain_now_usdc_raw": 1_000_000}}


def _mainnet_ready_config(monkeypatch):
    from config import config

    for k, v in {"NETWORK": "solana-mainnet", "SOLANA_RPC_URL": "https://api.mainnet-beta.solana.com",
                 "PER_TX_LIMIT_USD": 1.0, "HOURLY_LIMIT_USD": 2.0, "DAILY_LIMIT_USD": 5.0,
                 "MAINNET_CONTROLLED_MAX_DAILY_USD": 10.0, "GAS_MIN_RESERVE_SOL": 0.01, "SELF_CODING_ENABLED": False,
                 "LLM_PROVIDER": "ollama"}.items():
        monkeypatch.setattr(config, k, v, raising=False)
    monkeypatch.setattr("security.multisig.is_multisig_enabled", lambda: True)


HEALTHY = lambda: {"gate": "OPEN", "reasons": [], "network": "solana-mainnet", "signing_enabled": True}  # noqa: E731


def test_checklist_passes_only_when_every_condition_holds(fresh_db, monkeypatch):
    from security.mainnet_readiness import evaluate_controlled_mainnet

    _mainnet_ready_config(monkeypatch)
    # A positive controlled-Mainnet readiness test must model a live scheduler
    # lease, not only a persisted singleton row with no active owner.
    from database import get_db
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduling_authority SET owner_id = ?, generation = ?, lease_until = ? WHERE id = 1",
            ("ci-scheduler", 1, time.time() + 120.0),
        )
        conn.commit()
    _run(GOOD)
    res = evaluate_controlled_mainnet(signer_health=HEALTHY)
    assert res["ready"] is True, [c for c in res["checks"] if not c["ok"]]


@pytest.mark.parametrize("breaker", ["partial", "stale", "signer_closed", "signer_net", "no_ceiling", "caps_order",
                                     "reserve", "unknown_op", "submitted_trade", "cycle_recovery", "unallocated_payment",
                                     "unresolved_invoice_error", "self_coding", "hosted_llm", "devnet", "unknown_rpc"])
def test_any_failed_condition_fails_closed(fresh_db, monkeypatch, breaker):
    from config import config
    from database import get_db
    from security.mainnet_readiness import evaluate_controlled_mainnet

    _mainnet_ready_config(monkeypatch)
    health = HEALTHY
    summary, age = dict(GOOD), 0.0
    if breaker == "partial":
        summary["reconciliation_status"] = "PARTIALLY_RECONCILED"
    elif breaker == "stale":
        age = 7 * 3600
    elif breaker == "signer_closed":
        health = lambda: {"gate": "CLOSED", "reasons": ["key_acl_not_hardened"], "network": "solana-mainnet"}  # noqa: E731
    elif breaker == "signer_net":
        health = lambda: {"gate": "OPEN", "reasons": [], "network": "solana-devnet"}  # noqa: E731
    elif breaker == "no_ceiling":
        monkeypatch.setattr(config, "MAINNET_CONTROLLED_MAX_DAILY_USD", 0.0, raising=False)
    elif breaker == "caps_order":
        monkeypatch.setattr(config, "DAILY_LIMIT_USD", 50.0, raising=False)
    elif breaker == "reserve":
        summary["balance"] = {"onchain_now_lamports": 1_000, "onchain_now_usdc_raw": 0}
    elif breaker == "self_coding":
        monkeypatch.setattr(config, "SELF_CODING_ENABLED", True, raising=False)
    elif breaker == "hosted_llm":
        monkeypatch.setattr(config, "LLM_PROVIDER", "openai", raising=False)
    elif breaker == "devnet":
        monkeypatch.setattr(config, "NETWORK", "solana-devnet", raising=False)
        monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com", raising=False)
    elif breaker == "unknown_rpc":
        monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://not-an-approved-rpc.example.org", raising=False)
    _run(summary, age)
    with get_db() as conn:
        if breaker == "unknown_op":
            from finance.signing import ensure_schema

            ensure_schema()
            conn.execute("INSERT INTO signer_operations (operation_id, operation_type, network, intent_digest,"
                         " fingerprint, signature, state, created_at, updated_at, detail)"
                         " VALUES ('op','swap','n','d','fp',NULL,'UNKNOWN',1,1,'')")
        if breaker == "submitted_trade":
            from economic_core.trading_engine import _ensure_table

            _ensure_table()
            conn.execute("INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score, price_usd, amount_usdc,"
                         " status, metadata, created_at) VALUES ('t','a','m','BUY_MEMECOIN','SAFE',1,1,1,'SUBMITTED','{}',1)")
        if breaker in {"unallocated_payment", "unresolved_invoice_error"}:
            inv_id = "inv_unallocated_gate" if breaker == "unallocated_payment" else "inv_error_gate"
            conn.execute(
                """INSERT INTO invoices (
                       invoice_id, amount, currency, status, created_at,
                       payment_asset, expected_amount_base_units, expected_mint, payment_address
                   ) VALUES (?, 1, 'USDC', 'OPEN', ?, 'USDC', 1000000, 'mint', 'recipient')""",
                (inv_id, time.time()),
            )
            if breaker == "unallocated_payment":
                conn.execute(
                    """INSERT INTO invoice_payments (
                           payment_id, invoice_id, signature, amount_base_units, mint, recipient,
                           status, detected_at, reconciliation_status
                       ) VALUES ('pay_unallocated_gate', ?, 'sig_unallocated_gate', 1000000,
                                 'mint', 'recipient', 'INVALID', ?, 'UNALLOCATED')""",
                    (inv_id, time.time()),
                )
                conn.execute(
                    "UPDATE treasury_allocations SET unallocated_onchain_funds_bu = 1000000 WHERE id = 'default_treasury'"
                )
            else:
                conn.execute(
                    """INSERT INTO invoice_payments (
                           payment_id, invoice_id, signature, amount_base_units, mint, recipient, slot,
                           status, detected_at, reconciliation_status, error_code
                       ) VALUES ('pay_error_gate', ?, 'sig_error_gate', 500000, 'mint', 'recipient', 999,
                                 'UNDERPAID', ?, 'ERROR', 'UNDERPAID')""",
                    (inv_id, time.time()),
                )
        if breaker == "cycle_recovery":
            conn.execute("UPDATE scheduling_authority SET active_cycle_status='UNKNOWN_RECOVERY' WHERE id=1")
        conn.commit()
    res = evaluate_controlled_mainnet(signer_health=health)
    assert res["ready"] is False


def test_mainnet_gate_includes_the_checklist(fresh_db, monkeypatch):
    from security import mainnet_gate, mainnet_readiness

    _mainnet_ready_config(monkeypatch)
    monkeypatch.setattr(mainnet_readiness, "cached_controlled_mainnet",
                        lambda: {"ready": False, "checks": [{"id": "signer_healthy", "ok": False, "detail": "x"}]})
    rep = mainnet_gate.evaluate_mainnet_readiness()
    assert "controlled_mainnet_checklist" in rep["blocking"] and rep["ready"] is False


def test_reconciled_economics_never_invents_values(fresh_db):
    from database import get_db
    from finance.economics_report import UNKNOWN, economics_report

    _run({**GOOD, "revenue_confirmed_usdc": 0.0,
          "trading": {"realized_sol": -0.0002, "realized_usdc": -0.03, "unknown_realized_sells": 2, "open_positions": 13},
          "withdrawals_usdc": {"PROFIT": 0.0, "CAPITAL": 19.78}, "capital_in": {"SOL": 0.38, "USDC": 4.85}})
    with get_db() as conn:
        conn.execute("CREATE TABLE onchain_tx_ledger (signature TEXT PRIMARY KEY, first_run_id TEXT, slot INTEGER, block_time INTEGER,"
                     " ok INTEGER, flow TEXT, purpose TEXT, fee_lamports INTEGER, economic_flow_json TEXT, programs_json TEXT, db_refs_json TEXT)")
        conn.execute("INSERT INTO onchain_tx_ledger VALUES ('s1','r',1,1000,1,'SWAP','TRADING',5000,'{}','[]','[]')")
        conn.execute("INSERT INTO onchain_tx_ledger VALUES ('s2','r',2,87400,1,'FEE','NETWORK_FEE_ONLY',5000,'{}','[]','[]')")
        conn.commit()
    r = economics_report()
    assert r["REVENUE"]["confirmed_usdc"] == 0.0
    assert r["TRADING_PNL"]["unrealized"] == UNKNOWN and r["NET_PROFIT"]["total_usd"] == UNKNOWN
    assert r["CHANNELS"]["TRADING"]["revenue"] == "trading volume is not revenue"
    assert r["CAPITAL"]["withdrawn_as_profit_usdc"] == 0.0 and r["CHANNELS_WITH_PROVEN_POSITIVE_RESULT"] == []
    assert r["NET_PROFIT"]["proven_sol_part"] == pytest.approx(-0.0002 - 0.00001)       # fees reduce the result


def test_self_coding_can_never_touch_money_paths():
    import agent_core.self_coding as sc
    from config import config

    assert config.SELF_CODING_ENABLED is False
    for target in ("finance/signing.py", "finance/reconciliation_state.py", "finance/reconciliation_job.py",
                   "finance/onchain_reconciliation.py", "finance/economics_report.py", "security/mainnet_readiness.py",
                   "security/signer_policy.py", "security/remote_signer.py", "scripts/remote_signer_server.py",
                   "scripts/approve_operation.py", "scripts/record_operator_decision.py", "api/routes_transactions.py",
                   "agent_core/autonomy_loop.py", "agent_core/scheduling_authority.py", "wallet.py", "economy.py",
                   "guardrails.py", "config.py", "sandbox.env", "llm.env", "./finance/../finance/signing.py",
                   "agent_core/../finance/signing.py", "skills/../security/signer_policy.py", "../outside.py",
                   "C:/Windows/x.py"):
        assert sc.is_financially_protected(target), target
    # every target the self-coder could ever pick is protected
    src = (ROOT / "agent_core" / "self_coding.py").read_text(encoding="utf-8")
    block = src.split("targets = [", 1)[1].split("]", 1)[0]
    for t in [x.strip().strip('"\'') for x in block.split(",") if x.strip()]:
        assert sc.is_financially_protected(t), t
