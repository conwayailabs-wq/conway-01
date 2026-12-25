"""Block 1 closure — the reconciliation is the source of truth for PROFIT.

Isolated temp DBs and fake read-only RPC objects only: no network, no signing,
no broadcast, no real wallet.
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import time
from pathlib import Path
from unittest import mock

import pytest

from finance import onchain_reconciliation as rec
from finance import reconciliation_state as rs

ROOT = Path(__file__).resolve().parents[1]
W = "AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc"
CREATOR = "AbidYzgPzgxfb87xcvHiLerVf1YZCcf284CoAqpjAJce"
SIG_A, SIG_B, SIG_C = "5" * 87, "4" * 87, "3" * 87


def _script():
    spec = importlib.util.spec_from_file_location("rec_script_c", ROOT / "scripts" / "reconcile_onchain.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    import database

    db = tmp_path / "closure.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()
    yield db


def _record_run(status, distributable=None, age_s=0.0):
    from database import get_db

    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS onchain_reconciliation_runs (run_id TEXT PRIMARY KEY, created_at REAL NOT NULL,"
                     " wallet TEXT NOT NULL, rpc TEXT NOT NULL, summary_json TEXT NOT NULL)")
        conn.execute("INSERT INTO onchain_reconciliation_runs VALUES (?,?,?,?,?)",
                     (f"run_{time.time_ns()}", time.time() - age_s, W, "test",
                      json.dumps({"reconciliation_status": status, "reconciliation_reason": "test",
                                  "distributable_profit_usdc": distributable})))
        conn.commit()


def _real_money(monkeypatch):
    real = lambda: mock.Mock(is_real_money=True)  # noqa: E731
    monkeypatch.setattr("finance.get_finance_adapter", real)
    import economy
    import wallet

    monkeypatch.setattr(economy, "get_finance_adapter", real, raising=False)
    monkeypatch.setattr(wallet, "get_finance_adapter", real, raising=False)


# ── 1, 2, 3: classification ────────────────────────────────────────────────


def test_db_only_executed_is_not_confirmed():
    assert rec.classify_record("EXECUTED", None, {}).category == rec.DB_ONLY
    assert rec.classify_record("COMPLETED", "mock_pending_1", {}).category == rec.DB_ONLY


def test_missing_signature_is_not_confirmed_execution():
    vd = rec.classify_record("EXECUTED", SIG_A, {})
    assert vd.category == rec.UNKNOWN_ONCHAIN and vd.category != rec.CONFIRMED_ONCHAIN


class _FakeRpc:
    def __init__(self, found=None):
        self.found = found or {}

    def call(self, method, params):
        assert method == "getSignatureStatuses"
        return {"value": [self.found.get(params[0][0])]}


def _audit_db(tmp_path, rows=()):
    db = tmp_path / "audit.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, log_type TEXT, level TEXT, message TEXT, details_json TEXT, timestamp REAL)")
    for i, (lt, msg) in enumerate(rows, 1):
        c.execute("INSERT INTO audit_logs VALUES (?,?,?,?,?,?)", (i, lt, "INFO", msg, "{}", 1.0))
    c.commit(); c.close()
    return db


def _view(sig, signed=True):
    return rec.TxView(signature=sig, slot=1, block_time=1, ok=True, fee_lamports=5000, fee_payer_is_wallet=signed,
                      wallet_signed=signed, programs=("JUP6",), wallet_lamport_delta=-10_005_000, rent_delta_lamports=0,
                      token_deltas={rec.USDC_MINT: 1_000_000})


def _analysis(gaps=(), verdicts=(), history_complete=True):
    views = {s: _view(s, signed) for s, signed in gaps}
    return {"onchain_without_db": [s for s, _ in gaps], "views": views, "purpose": {s: "CONVERSION_SOL_USDC" for s, _ in gaps},
            "verdicts": list(verdicts), "history_complete": history_complete}


def test_onchain_operation_without_db_becomes_a_reconciliation_gap(tmp_path):
    mod = _script()
    db = _audit_db(tmp_path, [("JUPITER_SWAP_EXECUTED", f"Jupiter swap: 0.01 SOL → USDC. TXID: {SIG_A[:16]}...")])
    a = mod.resolve_open_items(db, _analysis(gaps=[(SIG_A, True), (SIG_B, True), (SIG_C, False)]), _FakeRpc(), _FakeRpc())
    got = {g["signature"]: g["classification"] for g in a["gaps"]}
    assert got == {SIG_A: mod.AGENT_OPERATION_CONFIRMED, SIG_B: mod.UNKNOWN_ORIGIN, SIG_C: mod.EXTERNAL_OPERATION}


def test_missing_signature_resolution_needs_evidence(tmp_path):
    mod = _script()
    db = _audit_db(tmp_path)
    recs = [{"table": "trade_proposals", "id": "p1", "status": "EXECUTED", "ref": SIG_A, "kind": "BUY_MEMECOIN",
             "category": rec.UNKNOWN_ONCHAIN, "mismatch": "x"},
            {"table": "transactions", "id": "t1", "status": "COMPLETED", "ref": SIG_B, "kind": "USDC_TRANSFER",
             "category": rec.UNKNOWN_ONCHAIN, "mismatch": "x"},
            {"table": "trade_proposals", "id": "p2", "status": "EXECUTED", "ref": "jito_bundle_9", "kind": "BUY_MEMECOIN",
             "category": rec.UNKNOWN_ONCHAIN, "mismatch": "x"}]
    a = mod.resolve_open_items(db, _analysis(verdicts=recs), _FakeRpc(), _FakeRpc({SIG_B: {"slot": 7, "err": None}}))
    res = {s["id"]: s["resolution"] for s in a["sig_resolutions"]}
    assert res == {"p1": mod.NEVER_BROADCAST_CONFIRMED, "t1": mod.WRONG_NETWORK_DEVNET, "p2": mod.INVALID_REFERENCE}
    # without a PROVEN complete wallet history, "never landed" cannot be claimed
    recs2 = [dict(recs[0], category=rec.UNKNOWN_ONCHAIN)]
    a2 = mod.resolve_open_items(db, _analysis(verdicts=recs2, history_complete=False), _FakeRpc(), _FakeRpc())
    assert a2["sig_resolutions"][0]["resolution"] == "UNKNOWN"


# ── 4, 5, 9, 10: reconciliation state and profit ───────────────────────────


def _state_input(**over):
    base = {"balance": {"history_vs_now_sol": rec.BALANCE_MATCH, "history_vs_now_usdc": rec.BALANCE_MATCH},
            "history_complete": True, "gaps": [], "sig_resolutions": [],
            "pnl": {"unknown_realized_sells": 0, "trades": [], "realized_raw_by_quote": {}},
            "ordered": [], "withdrawals": [], "revenue_confirmed_raw": 0}
    base.update(over)
    return base


def test_unknown_never_enters_profit():
    mod = _script()
    st = mod.reconciliation_state(_state_input(pnl={"unknown_realized_sells": 2, "trades": [], "realized_raw_by_quote": {rec.USDC_MINT: 5_000_000}}))
    assert st["reconciliation_status"] == "PARTIALLY_RECONCILED" and st["distributable_profit_usdc"] is None
    st = mod.reconciliation_state(_state_input(gaps=[{"classification": mod.UNKNOWN_ORIGIN}]))
    assert st["distributable_profit_usdc"] is None


def test_unresolved_signatures_respect_baseline():
    mod = _script()
    pre = {"resolution": "UNKNOWN", "ts": 1000.0}
    post = {"resolution": "UNKNOWN", "ts": 2000.0}
    missing_ts = {"resolution": "UNKNOWN"}
    assert mod.reconciliation_state(_state_input(baseline_ts=1500.0, sig_resolutions=[pre]))["reconciliation_status"] == "RECONCILED"
    assert mod.reconciliation_state(_state_input(baseline_ts=1500.0, sig_resolutions=[post]))["reconciliation_status"] == "PARTIALLY_RECONCILED"
    assert mod.reconciliation_state(_state_input(baseline_ts=1500.0, sig_resolutions=[missing_ts]))["reconciliation_status"] == "PARTIALLY_RECONCILED"


def test_fees_enter_net_and_unknown_is_not_zero():
    mod = _script()
    fee_view = _view(SIG_A)                                    # 5000 lamports fee paid by the wallet
    st = mod.reconciliation_state(_state_input(ordered=[fee_view],
                                               pnl={"unknown_realized_sells": 0, "trades": [], "realized_raw_by_quote": {rec.USDC_MINT: 2_000_000}}))
    assert st["reconciliation_status"] == "RECONCILED"
    assert st["distributable_profit_usdc"] is None             # SOL fees cannot be netted without a price: UNKNOWN, not 0, not 2.0
    st = mod.reconciliation_state(_state_input(ordered=[fee_view],
                                               pnl={"unknown_realized_sells": 0, "trades": [],
                                                    "realized_raw_by_quote": {rec.USDC_MINT: 2_000_000, rec.SOL: 10_000}}))
    assert st["distributable_profit_usdc"] == 2.0


def test_balance_mismatch_is_unreconciled():
    mod = _script()
    st = mod.reconciliation_state(_state_input(balance={"history_vs_now_sol": rec.BALANCE_MISMATCH, "history_vs_now_usdc": rec.BALANCE_MATCH}))
    assert st["reconciliation_status"] == "UNRECONCILED"


def test_pnl_without_data_stays_unknown():
    mod = _script()
    a = {"pnl": rec.compute_trading_pnl([])}
    a["pnl"]["open_positions"] = {"MINT": {"qty_raw": 5, "cost_basis_raw": {"SOL": 9}, "basis_unknown": False}}
    items = mod.pnl_items(a)
    assert items == [{"kind": "OPEN_POSITION", "ref": "MINT", "mint": "MINT", "pnl_status": "UNKNOWN", "realized_raw": None,
                      "quote": None, "reason": "historical_price_source_missing", "qty_raw": 5, "cost_basis_raw": {"SOL": 9}}]


def test_state_reader(fresh_db):
    assert rs.current_state()["status"] == rs.UNRECONCILED          # no run at all
    _record_run("RECONCILED", 1.0, age_s=rs.MAX_RUN_AGE_SECONDS + 10)
    assert rs.current_state()["status"] == rs.UNRECONCILED          # stale
    _record_run("RECONCILED", 1.0)
    assert rs.check_profit_withdrawal(0.5)[0] is True
    assert rs.check_profit_withdrawal(2.0)[0] is False
    _record_run("RECONCILED", None)
    assert rs.check_profit_withdrawal(0.01)[0] is False             # distributable UNKNOWN
    _record_run("PARTIALLY_RECONCILED", 100.0)
    ok, why, _ = rs.check_profit_withdrawal(0.01)
    assert not ok and "PARTIALLY_RECONCILED" in why


# ── 5, 6, 7, 8: every withdrawal path obeys the reconciliation ─────────────


def _rich_agent(monkeypatch):
    import economy

    monkeypatch.setattr(economy, "get_agent", lambda aid: {"bucket_agent_profit": 500.0, "usdc_balance": 1000.0})


def test_partially_reconciled_blocks_staging_even_with_big_bucket_and_balance(fresh_db, monkeypatch):
    import economy
    from config import config

    _real_money(monkeypatch)
    _rich_agent(monkeypatch)
    monkeypatch.setattr(config, "CREATOR_PAYOUT_WALLET", CREATOR, raising=False)
    _record_run("PARTIALLY_RECONCILED", None)
    with pytest.raises(rs.ProfitWithdrawalBlocked):
        economy.stage_owner_withdrawal(1.0, agent_id="conway-01")
    from database import get_db

    with get_db() as conn:
        lvl = conn.execute("SELECT level FROM audit_logs WHERE log_type='PROFIT_WITHDRAWAL_BLOCKED_UNRECONCILED'").fetchone()
        assert lvl[0] == "INFO"                                     # a recorded hold, not a system error
        assert conn.execute("SELECT COUNT(*) FROM transactions WHERE tx_type='OWNER_PROFIT_WITHDRAWAL'").fetchone()[0] == 0


def test_bucket_or_balance_alone_cannot_authorize_autonomous_remittance(fresh_db, monkeypatch):
    import economy
    from agent_core import profit_remit
    from config import config

    _real_money(monkeypatch)
    _rich_agent(monkeypatch)
    monkeypatch.setattr(profit_remit, "get_agent", lambda aid: {"bucket_agent_profit": 500.0, "usdc_balance": 1000.0})
    for k, v in {"PROFIT_REMIT_AUTONOMOUS": True, "PROFIT_AUTO_REMIT_ENABLED": True,
                 "CREATOR_PAYOUT_WALLET": CREATOR}.items():
        monkeypatch.setattr(config, k, v, raising=False)
    _record_run("PARTIALLY_RECONCILED", None)
    staged = []
    monkeypatch.setattr("agent_core.profit_remit.stage_profit_remit", lambda **k: staged.append(k))
    out = economy.run_profit_remittance_safe("conway-01")
    assert out["ok"] is False and out["blocked_by"] == "reconciliation"
    out2 = profit_remit.check_and_stage("conway-01")
    assert out2["staged"] is False and out2["blocked_by"] == "reconciliation"
    assert staged == []


def test_previously_staged_profit_withdrawal_is_not_broadcast_when_unreconciled(fresh_db, monkeypatch):
    from database import get_db
    from wallet import agent_wallet

    _real_money(monkeypatch)
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_hash, tx_type, amount, recipient, status, timestamp, agent_id, status_onchain)"
                     " VALUES ('tx_old', 'mock_pending_x', 'OWNER_PROFIT_WITHDRAWAL', 1.0, ?, 'READY', 1.0, 'conway-01', 'PENDING')",
                     (CREATOR,))
        conn.commit()
    _record_run("PARTIALLY_RECONCILED", None)
    sent = []
    monkeypatch.setattr("guardrails.guardrails.validate_transaction_safety", lambda *a, **k: (True, ""))
    monkeypatch.setattr("security.mainnet_gate.assert_mainnet_ready", lambda: {})
    monkeypatch.setattr("security.multisig.require_multisig", lambda *a, **k: None)
    monkeypatch.setattr("chain.broadcast.confirm_transfer", lambda *a, **k: sent.append(1) or SIG_A)
    with pytest.raises(rs.ProfitWithdrawalBlocked):
        agent_wallet.execute_approved_transaction("tx_old", source="autonomous")
    assert sent == []
    with get_db() as conn:
        assert conn.execute("SELECT status FROM transactions WHERE id='tx_old'").fetchone()[0] == "READY"


def test_capital_withdrawal_never_becomes_profit():
    wd = rec.classify_withdrawals([(SIG_A, 10, 19_780_000)], proven_profit_events=[])
    assert wd[0]["classification"] == rec.CAPITAL_WITHDRAWAL and wd[0][rec.CAPITAL_WITHDRAWAL] == 19_780_000


# ── 11: UNKNOWN is never re-executed ───────────────────────────────────────


def test_unknown_operation_is_not_reexecuted(fresh_db):
    from database import get_db
    from economic_core import trade_execution as tex
    from economic_core import trading_engine as eng

    eng._ensure_table()
    with get_db() as conn:
        conn.execute("INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score, price_usd, amount_usdc,"
                     " status, metadata, created_at) VALUES ('p_u', 'conway-01', 'So11111111111111111111111111111111111111112',"
                     " 'BUY_MEMECOIN', 'SAFE', 1.0, 0.01, 0.10, 'SUBMITTED', ?, 1.0)",
                     (json.dumps({"status_onchain": "PREPARED", "reconciliation": "UNKNOWN_ONCHAIN"}),))
        conn.commit()
    calls = []
    with mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic", side_effect=lambda *a: calls.append(1) or SIG_A):
        out = tex.execute_trade_swap({"id": "p_u", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10},
                                     mock.Mock(get_public_key=lambda: W))
    assert out == {"ok": False, "reason": "replay_prevented"} and calls == []


# ── 12: original history stays intact ─────────────────────────────────────


def test_apply_preserves_original_history(tmp_path, monkeypatch):
    mod = _script()
    db = tmp_path / "hist.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE transactions (id TEXT PRIMARY KEY, status TEXT, amount REAL)")
    c.execute("CREATE TABLE economy_ledger (id TEXT PRIMARY KEY, entry_type TEXT, amount REAL)")
    c.executemany("INSERT INTO transactions VALUES (?,?,?)", [("tx_1", "REJECTED", 1.0), ("tx_2", "COMPLETED", 9.7)])
    c.execute("INSERT INTO economy_ledger VALUES ('e1', 'WITHDRAWAL', 1.0)")
    c.commit()
    before = (c.execute("SELECT * FROM transactions ORDER BY id").fetchall(), c.execute("SELECT * FROM economy_ledger").fetchall())
    c.close()
    monkeypatch.setattr(mod, "corrections", lambda a: [("transactions", "tx_1", "REJECTED", rec.CONFIRMED_ONCHAIN, "test", SIG_A)])
    mod.apply(db, {"ordered": [], "verdicts": [], "flows": {}, "purpose": {}}, W, "test", {"x": 1})
    c = sqlite3.connect(db)
    after = (c.execute("SELECT * FROM transactions ORDER BY id").fetchall(), c.execute("SELECT * FROM economy_ledger").fetchall())
    corr = c.execute("SELECT original_classification, corrected_classification, evidence FROM accounting_corrections").fetchall()
    c.close()
    assert before == after
    assert corr == [("REJECTED", rec.CONFIRMED_ONCHAIN, SIG_A)]
    assert list(tmp_path.glob("hist.db.pre_block1_*.bak"))                # backup taken first
