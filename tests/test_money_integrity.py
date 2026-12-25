"""Block 1 — money integrity. Pure reconciliation logic + the proven accounting
bug fixes. No network, no signing, no broadcast: synthetic transactions only,
isolated temp DB for anything that touches the database.
"""
from __future__ import annotations

import json
import threading
from unittest import mock

import pytest

from finance import onchain_reconciliation as rec
from tests.strict_quote import strict_quote

W = "AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc"
CREATOR = "AbidYzgPzgxfb87xcvHiLerVf1YZCcf284CoAqpjAJce"
MEME = "MemeMint1111111111111111111111111111111111111"
SIG_A = "5" * 87
SIG_B = "4" * 87
SIG_C = "3" * 87
JUP = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"


def _k(pub, signer=False):
    return {"pubkey": pub, "signer": signer, "writable": True}


def mk_tx(*, wallet_pre, wallet_post, fee=5000, signed=True, err=None, tokens=(), extra_keys=(), programs=(JUP,), t=1000):
    """tokens: (index_offset, mint, owner, pre_raw, post_raw, decimals, pre_lamports, post_lamports)."""
    keys = [_k(W, signed) if signed else _k("Payer11111111111111111111111111111111111111", True)]
    pre_b, post_b = [], []
    if signed:
        pre_b.append(wallet_pre); post_b.append(wallet_post)
    else:
        pre_b.append(10_000_000); post_b.append(10_000_000 - fee)
        keys.append(_k(W)); pre_b.append(wallet_pre); post_b.append(wallet_post)
    pre_t, post_t = [], []
    for i, (mint, owner, pre_raw, post_raw, dec, pre_l, post_l) in enumerate(tokens):
        idx = len(keys)
        keys.append(_k(f"TokAcct{i}" + "1" * 36))
        pre_b.append(pre_l); post_b.append(post_l)
        if pre_raw is not None:
            pre_t.append({"accountIndex": idx, "mint": mint, "owner": owner,
                          "uiTokenAmount": {"amount": str(pre_raw), "decimals": dec}})
        if post_raw is not None:
            post_t.append({"accountIndex": idx, "mint": mint, "owner": owner,
                           "uiTokenAmount": {"amount": str(post_raw), "decimals": dec}})
    for k in extra_keys:
        keys.append(_k(k)); pre_b.append(0); post_b.append(0)
    return {"slot": t, "blockTime": t,
            "meta": {"err": err, "fee": fee, "preBalances": pre_b, "postBalances": post_b,
                     "preTokenBalances": pre_t, "postTokenBalances": post_t, "innerInstructions": []},
            "transaction": {"message": {"accountKeys": keys, "instructions": [{"programId": p} for p in programs]}}}


def view(sig, tx):
    v = rec.view_from_rpc(sig, tx, W)
    assert v is not None
    return v


# ── classification: the DB status is never proof ───────────────────────────


def test_db_only_never_becomes_confirmed():
    for st in ("EXECUTED", "COMPLETED", "SOLD", "LAUNCHED"):
        assert rec.classify_record(st, None, {}).category == rec.DB_ONLY
        assert rec.classify_record(st, "mock_pending_abc", {}).category == rec.DB_ONLY
        assert rec.classify_record(st, "demo_tx_1", {}).category == rec.DB_ONLY


def test_missing_signature_is_detected_with_reason():
    vd = rec.classify_record("EXECUTED", None, {})
    assert vd.category == rec.DB_ONLY and "no on-chain signature" in vd.mismatch


def test_unknown_never_becomes_success():
    assert rec.classify_record("EXECUTED", SIG_A, {}).category == rec.UNKNOWN_ONCHAIN   # sig not found
    assert rec.classify_record("SUBMITTED", None, {}).category == rec.UNKNOWN_ONCHAIN   # in flight
    assert rec.classify_record("EXECUTED", "jito_bundle_abc123", {}).category == rec.UNKNOWN_ONCHAIN
    assert rec.classify_record("EXECUTED", "jito_bundle_abc123", {}).category != rec.CONFIRMED_ONCHAIN


def test_onchain_mismatch_detection():
    ok = view(SIG_A, mk_tx(wallet_pre=1_000_000, wallet_post=995_000))
    bad = view(SIG_B, mk_tx(wallet_pre=1_000_000, wallet_post=995_000, err={"InstructionError": [0, "x"]}))
    chain = {SIG_A: ok, SIG_B: bad}
    vd = rec.classify_record("REJECTED", SIG_A, chain)
    assert vd.category == rec.CONFIRMED_ONCHAIN and "CONFIRMED on-chain" in vd.mismatch
    vd = rec.classify_record("EXECUTED", SIG_B, chain)
    assert vd.category == rec.FAILED_ONCHAIN and "FAILED on-chain" in vd.mismatch
    assert rec.classify_record("EXECUTED", SIG_A, chain) == rec.RecordVerdict(rec.CONFIRMED_ONCHAIN, None)


def test_every_record_gets_exactly_one_known_category():
    for st in ("EXECUTED", "REJECTED", "PENDING_APPROVAL", "READY", "FAILED", "SUBMITTED", "CANCELLED", "", "weird"):
        for ref in (None, SIG_A, "mock_x", "jito_bundle_1"):
            assert rec.classify_record(st, ref, {}).category in rec.RECORD_CATEGORIES


def test_duplicate_transaction_detection():
    dup = rec.find_duplicate_references([("trade_proposals", "p1", SIG_A), ("trade_proposals", "p2", SIG_A),
                                         ("transactions", "t1", SIG_B), ("x", "y", None)])
    assert dup == {SIG_A: ["trade_proposals:p1", "trade_proposals:p2"]}


# ── units, fees, decimals ───────────────────────────────────────────────────


def test_decimals_and_raw_units_are_respected():
    # buy 2_500 MEME (9 decimals) for 0.1 SOL; ATA rent 2_039_280 is NOT a trading cost
    tx = mk_tx(wallet_pre=1_000_000_000, wallet_post=1_000_000_000 - 5000 - 2_039_280 - 100_000_000,
               tokens=[(MEME, W, None, 2_500 * 10**9, 9, 0, 2_039_280)])
    v = view(SIG_A, tx)
    assert v.decimals[MEME] == 9
    assert v.economic_flow() == {MEME: 2_500 * 10**9, rec.SOL: -100_000_000}
    assert rec.amount_mismatch(1.0, -1_000_000, 6) is None
    assert rec.amount_mismatch(1.0, -100_000, 6) is not None


def test_fees_reduce_net_result_and_are_not_trading_flow():
    tx = mk_tx(wallet_pre=1_000_000, wallet_post=995_000, programs=("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",))
    v = view(SIG_A, tx)
    assert v.economic_flow() == {} and v.network_fee_paid() == 5000
    assert rec.classify_flow(v) == rec.FLOW_FEE_ONLY
    failed = view(SIG_B, mk_tx(wallet_pre=1_000_000, wallet_post=995_000, err={"x": 1}))
    pnl = rec.compute_trading_pnl([failed])
    assert pnl["fees_lamports"] == 5000 and pnl["realized_raw_by_quote"] == {}


# ── P&L: no invented values ─────────────────────────────────────────────────


def _swap(sig, t, sol_delta, meme_delta, usdc_delta=0):
    toks = [(MEME, W, 10**12, 10**12 + meme_delta, 9, 2_039_280, 2_039_280)]
    if usdc_delta:
        toks.append((rec.USDC_MINT, W, 10**9, 10**9 + usdc_delta, 6, 2_039_280, 2_039_280))
    return view(sig, mk_tx(wallet_pre=10**10, wallet_post=10**10 + sol_delta - 5000, tokens=toks, t=t))


def test_realized_pnl_same_quote_and_fees():
    buy = _swap(SIG_A, 1, -100_000_000, 1_000)
    sell = _swap(SIG_B, 2, 130_000_000, -1_000)
    pnl = rec.compute_trading_pnl([sell, buy])
    assert pnl["realized_raw_by_quote"] == {rec.SOL: 30_000_000}
    assert pnl["fees_lamports"] == 10_000          # net = 30_000_000 - 10_000


def test_pnl_does_not_invent_data():
    buy = _swap(SIG_A, 1, -100_000_000, 1_000)                       # bought with SOL
    sell_usdc = _swap(SIG_B, 2, 0, -1_000, usdc_delta=20_000_000)     # sold for USDC
    pnl = rec.compute_trading_pnl([buy, sell_usdc])
    assert pnl["realized_raw_by_quote"] == {} and pnl["unknown_realized_sells"] == 1
    # selling tokens that were never bought: basis unknown, not zero-cost profit
    pnl2 = rec.compute_trading_pnl([_swap(SIG_C, 3, 50_000_000, -500)])
    assert pnl2["realized_raw_by_quote"] == {} and pnl2["unknown_realized_sells"] == 1
    # open positions are never valued
    pnl3 = rec.compute_trading_pnl([buy])
    assert pnl3["open_positions"][MEME]["qty_raw"] == 1_000 and "value" not in pnl3["open_positions"][MEME]


def test_trade_is_not_revenue_and_quote_is_not_profit():
    buy = _swap(SIG_A, 1, -100_000_000, 1_000)
    pnl = rec.compute_trading_pnl([buy])
    assert pnl["realized_raw_by_quote"] == {}                          # an executed trade is not profit
    wd = rec.classify_withdrawals([(SIG_B, 5, 1_000_000)], proven_profit_events=[])
    assert wd[0]["classification"] == rec.CAPITAL_WITHDRAWAL          # volume never funds "profit"


# ── withdrawals ─────────────────────────────────────────────────────────────


def test_capital_withdrawal_never_becomes_profit():
    wd = rec.classify_withdrawals([(SIG_A, 10, 1_000_000), (SIG_B, 20, 1_000_000)],
                                  proven_profit_events=[(5, 1_500_000)])
    assert wd[0]["classification"] == rec.PROFIT_WITHDRAWAL
    assert wd[1][rec.PROFIT_WITHDRAWAL] == 500_000 and wd[1][rec.CAPITAL_WITHDRAWAL] == 500_000
    later = rec.classify_withdrawals([(SIG_A, 1, 1_000_000)], proven_profit_events=[(5, 9_000_000)])
    assert later[0]["classification"] == rec.CAPITAL_WITHDRAWAL        # profit realized AFTER cannot fund it
    unk = rec.classify_withdrawals([(SIG_A, 10, 1_000_000)], [], unknown_profit_before=[5])
    assert unk[0]["classification"] == rec.UNKNOWN_WITHDRAWAL


def test_internal_balance_never_replaces_onchain():
    assert rec.compare_balance(123.0, None, 6) == rec.BALANCE_UNKNOWN
    assert rec.compare_balance(0.111679, 111_679, 6) == rec.BALANCE_MATCH
    assert rec.compare_balance(0.111604, 111_679, 6) == rec.BALANCE_MISMATCH


def test_flow_classes():
    inc = view(SIG_A, mk_tx(wallet_pre=0, wallet_post=61_267_000, signed=False, programs=(rec.SYSTEM_PROGRAM,)))
    assert rec.classify_flow(inc) == rec.FLOW_CAPITAL_IN
    out = view(SIG_B, mk_tx(wallet_pre=10**9, wallet_post=10**9 - 5000, programs=(rec.SPL_TOKEN,),
                            tokens=[(rec.USDC_MINT, W, 5_000_000, 4_000_000, 6, 2_039_280, 2_039_280),
                                    (rec.USDC_MINT, CREATOR, 0, 1_000_000, 6, 2_039_280, 2_039_280)]))
    assert rec.classify_flow(out) == rec.FLOW_TRANSFER_OUT and CREATOR in out.counterparty_gains[rec.USDC_MINT]


def test_reconciler_rpc_is_read_only():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("rec_script", Path(__file__).resolve().parents[1] / "scripts" / "reconcile_onchain.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rpc = mod.ReadOnlyRpc("http://127.0.0.1:9")
    for m in ("sendTransaction", "requestAirdrop", "simulateTransaction", "sendRawTransaction"):
        with pytest.raises(PermissionError):
            rpc.call(m, [])


# ── proven bug fixes (isolated DB) ──────────────────────────────────────────


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    import database

    db = tmp_path / "b1.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    # T-1: BUY execution needs the strict spend price (unknown = blocked).
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_quote", strict_quote(100.0))
    database.init_db()
    yield str(db)


def _ready(pid, mint="So11111111111111111111111111111111111111112", amount=0.10):
    from database import get_db
    from economic_core import trading_engine as eng

    eng._ensure_table()
    with get_db() as conn:
        conn.execute("INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score, price_usd,"
                     " amount_usdc, status, metadata, created_at) VALUES (?, 'conway-01', ?, 'BUY_MEMECOIN', 'SAFE',"
                     " 1.0, 0.01, ?, 'READY', '{}', 1.0)", (pid, mint, amount))
        conn.commit()


def _row(pid):
    from database import get_db

    with get_db() as conn:
        r = conn.execute("SELECT status, metadata FROM trade_proposals WHERE id = ?", (pid,)).fetchone()
    return r[0], json.loads(r[1] or "{}")


class _Signer:
    def get_public_key(self):
        return W


def test_trade_success_records_txid_and_executed(fresh_db):
    from economic_core import trade_execution as tex

    _ready("p_ok")
    with mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic", return_value=SIG_A):
        out = tex.execute_trade_swap({"id": "p_ok", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10}, _Signer())
    st, meta = _row("p_ok")
    assert out["ok"] and st == "EXECUTED" and meta["txid"] == SIG_A and meta["status_onchain"] == "SUBMITTED"


def test_trade_claim_is_atomic_no_duplicate_execution(fresh_db):
    from economic_core import trade_execution as tex

    _ready("p_race")
    wins = []
    barrier = threading.Barrier(4)

    def worker():
        barrier.wait()
        wins.append(tex._claim_for_execution("p_race"))

    ts = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert wins.count(True) == 1
    calls = []
    with mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic", side_effect=lambda *a: calls.append(1) or SIG_A):
        out = tex.execute_trade_swap({"id": "p_race", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10}, _Signer())
    assert out == {"ok": False, "reason": "replay_prevented"} and calls == []


def test_trade_claim_storage_failure_is_fail_closed(fresh_db):
    from economic_core import trade_execution as tex

    _ready("p_db")
    calls = []
    with mock.patch.object(tex, "get_db", side_effect=RuntimeError("disk")), \
            mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic", side_effect=lambda *a: calls.append(1) or SIG_A):
        out = tex.execute_trade_swap({"id": "p_db", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10}, _Signer())
    assert out["ok"] is False and calls == []


def test_ambiguous_broadcast_failure_is_unknown_and_never_retried(fresh_db):
    from economic_core import trade_execution as tex
    from finance.jupiter_swap import JupiterSwapError

    _ready("p_amb")
    with mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic",
                    side_effect=JupiterSwapError("Failed to broadcast swap transaction: timeout")):
        out = tex.execute_trade_swap({"id": "p_amb", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10}, _Signer())
    st, meta = _row("p_amb")
    assert out["outcome"] == "UNKNOWN_ONCHAIN" and st == "SUBMITTED" and meta["reconciliation"] == "UNKNOWN_ONCHAIN"
    again = tex.execute_trade_swap({"id": "p_amb", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10}, _Signer())
    assert again == {"ok": False, "reason": "replay_prevented"}


def test_pre_broadcast_failure_returns_to_ready(fresh_db):
    from economic_core import trade_execution as tex
    from finance.jupiter_swap import JupiterSwapError

    _ready("p_quote")
    with mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic",
                    side_effect=JupiterSwapError("Failed to get Jupiter quote: 500")):
        out = tex.execute_trade_swap({"id": "p_quote", "mint": "So11111111111111111111111111111111111111112", "amount_usdc": 0.10}, _Signer())
    st, meta = _row("p_quote")
    assert out["ok"] is False and st == "READY" and meta["status_onchain"] == "NOT_SENT"


def test_no_route_sell_does_not_crash_and_writes_off(fresh_db):
    from database import get_db
    from economic_core import trade_execution as tex
    from finance.jupiter_swap import JupiterNoRouteError

    _ready("p_sell")
    with get_db() as conn:
        conn.execute("UPDATE trade_proposals SET action='SELL_TOKEN' WHERE id='p_sell'"); conn.commit()
    with mock.patch("skills.memecoins.real_risk.fetch_mint_facts", return_value={"ok": True, "decimals": 6}), \
            mock.patch("finance.jupiter_swap.execute_jupiter_sell", side_effect=JupiterNoRouteError("No routes found")):
        out = tex.execute_trade_swap({"id": "p_sell", "mint": "So11111111111111111111111111111111111111112",
                                      "amount_usdc": 1.00, "price_usd": 1.0, "action": "SELL_TOKEN"}, _Signer())
    assert out["reason"] == "dead_token_writeoff" and _row("p_sell")[0] == "DEAD_TOKEN_WRITEOFF"


def _tx_row(tid, status, onchain, tx_type="OWNER_PROFIT_WITHDRAWAL", amount=1.0):
    from database import get_db

    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_hash, tx_type, amount, recipient, status, timestamp, agent_id,"
                     " status_onchain) VALUES (?, ?, ?, ?, ?, ?, 1.0, 'conway-01', ?)",
                     (tid, SIG_A, tx_type, amount, CREATOR, status, onchain))
        conn.commit()


def test_profit_remit_never_relabels_a_broadcast_withdrawal(fresh_db, monkeypatch):
    from agent_core import profit_remit
    from config import config
    from database import get_db

    _tx_row("tx_done", "COMPLETED", "CONFIRMED")
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True, raising=False)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 5.0, raising=False)
    monkeypatch.setattr("economy.stage_owner_withdrawal",
                        lambda amt, agent_id=None: {"id": "tx_done", "status": "COMPLETED"})
    tx = profit_remit.stage_profit_remit(agent_id="conway-01", amount=1.0)
    with get_db() as conn:
        assert conn.execute("SELECT status FROM transactions WHERE id='tx_done'").fetchone()[0] == "COMPLETED"
    assert tx["status"] == "COMPLETED"


def test_broadcast_withdrawal_cannot_be_rejected(fresh_db, monkeypatch):
    from fastapi import HTTPException

    from api.routes_transactions import TransactionApprovalRequest, reject_transaction

    _tx_row("tx_sent", "READY", "CONFIRMED")
    with pytest.raises(HTTPException) as e:
        reject_transaction(TransactionApprovalRequest(transaction_id="tx_sent"))
    assert e.value.status_code == 409


def test_approve_route_does_not_debit_profit_twice(fresh_db, monkeypatch):
    from api import routes_transactions as rt

    calls = []
    monkeypatch.setattr("economy.apply_owner_withdrawal", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(rt.agent_wallet, "execute_approved_transaction",
                        lambda tx_id, **k: {"id": tx_id, "tx_type": "OWNER_PROFIT_WITHDRAWAL", "amount": 1.0, "agent_id": "conway-01"})
    monkeypatch.setattr(rt, "resume_task_after_approval_impl", lambda: None)
    rt.approve_transaction(rt.TransactionApprovalRequest(transaction_id="tx_x"))
    assert calls == []      # the wallet (mocked here) is the single owner of the debit


def test_real_money_profit_withdrawal_requires_verified_profit(fresh_db, monkeypatch):
    import economy
    from config import config

    monkeypatch.setattr("finance.get_finance_adapter", lambda: mock.Mock(is_real_money=True))
    monkeypatch.setattr(config, "CREATOR_PAYOUT_WALLET", CREATOR, raising=False)
    monkeypatch.setattr(economy, "get_agent", lambda aid: {"bucket_agent_profit": 50.0})
    # Block 1 closure: the reconciliation gate runs first. With a RECONCILED run
    # that (wrongly) allows profit, the independent revenue ceiling still holds.
    import time as _t

    from database import get_db

    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS onchain_reconciliation_runs (run_id TEXT PRIMARY KEY, created_at REAL NOT NULL,"
                     " wallet TEXT NOT NULL, rpc TEXT NOT NULL, summary_json TEXT NOT NULL)")
        conn.execute("INSERT INTO onchain_reconciliation_runs VALUES ('r1', ?, ?, 't', ?)",
                     (_t.time(), W, json.dumps({"reconciliation_status": "RECONCILED", "distributable_profit_usdc": 100.0})))
        conn.commit()
    with pytest.raises(ValueError, match="CAPITAL withdrawal labelled as profit"):
        economy.stage_owner_withdrawal(1.0, agent_id="conway-01")
    assert economy.verifiable_profit_ceiling("conway-01")["ceiling"] == 0.0
