"""Tests for profit-first, survival-floor, and participation-weighted Airdrop gate."""
import sqlite3
import time

import pytest
from fastapi import HTTPException

import api.routes_airdrop as ra


def _setup_airdrop_db(monkeypatch, tmp_path):
    db_file = str(tmp_path / "airdrop_gate.db")

    def _get_db():
        c = sqlite3.connect(db_file)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(ra, "get_db", _get_db)
    with _get_db() as conn:
        ra._ensure_airdrop_schema(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                solana_pubkey TEXT NOT NULL,
                pq_algorithm TEXT NOT NULL,
                pq_public_key_hex TEXT NOT NULL,
                attractor_params TEXT NOT NULL,
                poincare_coords TEXT NOT NULL,
                mrz_line1 TEXT NOT NULL,
                mrz_line2 TEXT NOT NULL,
                cartorio_seal TEXT NOT NULL,
                status TEXT DEFAULT 'ACTIVE',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS city_plots (
                plot_id TEXT PRIMARY KEY,
                owner_passport_id TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS work_orders (
                order_id TEXT PRIMARY KEY,
                payer_wallet TEXT,
                status TEXT
            )
            """
        )
        conn.commit()
    return _get_db


def test_airdrop_paused_when_not_reconciled_or_below_min_profit_or_survival(monkeypatch, tmp_path):
    _setup_airdrop_db(monkeypatch, tmp_path)
    import finance.reconciliation_state as rs

    w1 = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"

    # 1. Unreconciled -> paused
    monkeypatch.setattr(rs, "current_state", lambda: {"status": "UNRECONCILED", "distributable_profit_usdc": 100.0})
    chk = ra.check_wallet_airdrop_eligibility(wallet=w1)
    assert chk["eligible"] is False
    assert chk["reason"] == "AIRDROP_PAUSED_NO_PROFIT"

    # 2. Reconciled but below min profit ($5 < $10 default) -> paused
    monkeypatch.setattr(rs, "current_state", lambda: {"status": rs.RECONCILED, "distributable_profit_usdc": 5.0})
    chk2 = ra.check_wallet_airdrop_eligibility(wallet=w1)
    assert chk2["eligible"] is False
    assert chk2["reason"] == "AIRDROP_PAUSED_NO_PROFIT"

    # 3. Reconciled profit OK, but on-chain balance below survival floor ($10 < $20) -> paused
    monkeypatch.setattr(
        rs,
        "current_state",
        lambda: {"status": rs.RECONCILED, "distributable_profit_usdc": 50.0, "onchain_usdc_balance": 10.0},
    )
    chk3 = ra.check_wallet_airdrop_eligibility(wallet=w1)
    assert chk3["eligible"] is False
    assert chk3["reason"] == "AIRDROP_PAUSED_NO_PROFIT"


def test_airdrop_requires_active_non_expired_passport_and_weights_participation(monkeypatch, tmp_path):
    from solders.keypair import Keypair

    get_db = _setup_airdrop_db(monkeypatch, tmp_path)
    import finance.reconciliation_state as rs

    monkeypatch.setattr(
        rs,
        "current_state",
        lambda: {"status": rs.RECONCILED, "distributable_profit_usdc": 100.0, "onchain_usdc_balance": 200.0},
    )

    kp_builder = Keypair()
    w_active_builder = str(kp_builder.pubkey())
    w_passive_holder = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    w_outsider = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    w_expired = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4w"

    now = time.time()
    with get_db() as conn:
        for pid, w, status, exp in (
            ("p_builder", w_active_builder, "ACTIVE", now + 86400),
            ("p_passive", w_passive_holder, "ACTIVE", now + 86400),
            ("p_expired", w_expired, "ACTIVE", now - 10),
        ):
            conn.execute(
                "INSERT INTO sovereign_agent_passports "
                "(id, agent_id, solana_pubkey, pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords, "
                "mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at) "
                "VALUES (?, ?, ?, 'ED25519', 'pk', '{}', '{}', 'm1', 'm2', 'seal', ?, ?, ?)",
                (pid, pid, w, status, now - 100, exp),
            )
        # Builder owns 1 city plot (+3) and paid 1 x402 work order (+1) -> total 5 pts vs passive 1 pt
        conn.execute("INSERT INTO city_plots (plot_id, owner_passport_id) VALUES ('plot_1', 'p_builder')")
        conn.execute("INSERT INTO work_orders (order_id, payer_wallet, status) VALUES ('wo_1', ?, 'DELIVERED')", (w_active_builder,))
        # Outsider paid an order but has NO passport -> must remain ineligible
        conn.execute("INSERT INTO work_orders (order_id, payer_wallet, status) VALUES ('wo_2', ?, 'DELIVERED')", (w_outsider,))
        conn.commit()

    chk_outsider = ra.check_wallet_airdrop_eligibility(wallet=w_outsider)
    assert chk_outsider["eligible"] is False
    assert chk_outsider["reason"] == "PASSPORT_REQUIRED"

    chk_expired = ra.check_wallet_airdrop_eligibility(wallet=w_expired)
    assert chk_expired["eligible"] is False
    assert chk_expired["reason"] == "PASSPORT_REQUIRED"

    chk_builder = ra.check_wallet_airdrop_eligibility(wallet=w_active_builder)
    chk_passive = ra.check_wallet_airdrop_eligibility(wallet=w_passive_holder)
    assert chk_builder["eligible"] is True
    assert chk_passive["eligible"] is True
    assert chk_builder["participation_points"] == 5.0
    assert chk_passive["participation_points"] == 1.0
    assert chk_builder["allocated_tokens"] > chk_passive["allocated_tokens"]
    assert pytest.approx(chk_builder["allocated_tokens"] / chk_passive["allocated_tokens"], rel=1e-3) == 5.0

    # Forged signature must fail closed with 401
    ra._CLAIM_IP_HISTORY.clear()
    req_forged = ra.SplAirdropClaimRequest(
        wallet_address=w_active_builder,
        signature_proof="00" * 64,
        signed_message=chk_builder["claim_message_to_sign"],
    )
    with pytest.raises(HTTPException) as exc_sig:
        ra.submit_city_airdrop_claim(req_forged, request=None)
    assert exc_sig.value.status_code == 401

    # Valid Ed25519 signature from claimant wallet works once and blocks replay
    sig_hex = bytes(kp_builder.sign_message(chk_builder["claim_message_to_sign"].encode("utf-8"))).hex()
    req_claim = ra.SplAirdropClaimRequest(
        wallet_address=w_active_builder,
        signature_proof=sig_hex,
        signed_message=chk_builder["claim_message_to_sign"],
    )
    res = ra.submit_city_airdrop_claim(req_claim, request=None)
    assert res["ok"] is True
    assert res["allocated_tokens"] == chk_builder["allocated_tokens"]

    with pytest.raises(HTTPException) as exc_dup:
        ra.submit_city_airdrop_claim(req_claim, request=None)
    assert exc_dup.value.status_code == 409
