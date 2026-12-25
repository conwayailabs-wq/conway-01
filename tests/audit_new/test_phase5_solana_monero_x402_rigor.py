"""
tests/audit_new/test_phase5_solana_monero_x402_rigor.py
======================================================
Protocol-level rigor tests for Solana (x402 exact + work_receipts), Monero
(P2Pool Mini share accounting, reorg clawback & re-quittance), and on-chain
Jupiter Lock mathematical provenance. 100% hermetic (no Mainnet RPC / no funds).
"""
from __future__ import annotations

import base64
import json
import math
import os
import sqlite3
import tempfile
import time
from pathlib import Path

import pytest
from solders.address_lookup_table_account import AddressLookupTableAccount
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0, to_bytes_versioned
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer as sys_transfer
from solders.transaction import VersionedTransaction

from config import config
from miner_onboarding.models import STATE_PAGANDO, STATE_QUITADA
from miner_onboarding.onboarding_service import MINIMUM_SHARE_DIFFICULTY, OnboardingError, OnboardingService
from payment_service import work_receipts as wr
from payment_service import x402_exact as xe

TOKEN_PROGRAM = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
ATA_PROGRAM = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
MEMO_PROGRAM = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")

TEST_XMR_WALLET = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
TEST_SOL_WALLET = "Bad6i2eKhA7QJKMZYunqGtzBkdbDZmJqcNKEn8GuGNDQ"


def _ata(owner: Pubkey, mint: Pubkey) -> Pubkey:
    return Pubkey.find_program_address([bytes(owner), bytes(TOKEN_PROGRAM), bytes(mint)], ATA_PROGRAM)[0]


def _build_exact_tx(
    *,
    amount: int = 50_000,
    compute_price: int = 5,
    pay_to: str = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7",
    fee_payer: Pubkey | None = None,
    extra_ixs: list[Instruction] | None = None,
    sign_valid: bool = True,
    lookup_tables: list[AddressLookupTableAccount] | None = None,
    authority_override: Pubkey | None = None,
) -> tuple[str, dict]:
    payer = fee_payer or Keypair().pubkey()
    client = Keypair()
    mint = Pubkey.from_string(config.USDC_MINT)
    auth = authority_override or client.pubkey()
    transfer_ix = Instruction(
        TOKEN_PROGRAM,
        bytes([12]) + amount.to_bytes(8, "little") + bytes([6]),
        [
            AccountMeta(_ata(client.pubkey(), mint), False, True),
            AccountMeta(mint, False, False),
            AccountMeta(_ata(Pubkey.from_string(pay_to), mint), False, True),
            AccountMeta(auth, True, False),
        ],
    )
    ixs = [set_compute_unit_limit(20_000), set_compute_unit_price(compute_price), transfer_ix]
    if extra_ixs:
        ixs.extend(extra_ixs)
    msg = MessageV0.try_compile(payer, ixs, lookup_tables or [], Hash.default())
    sigs = [Signature.default()] * msg.header.num_required_signatures
    keys = list(msg.account_keys)
    if client.pubkey() in keys[: len(sigs)]:
        signer = client if sign_valid else Keypair()
        sigs[keys.index(client.pubkey())] = signer.sign_message(to_bytes_versioned(msg))
    tx_b64 = base64.b64encode(bytes(VersionedTransaction.populate(msg, sigs))).decode()
    req = xe.exact_requirements("analyze SOL", 0.05, pay_to, str(payer))
    return tx_b64, req


# ---------------------------------------------------------------------------
# 1. Solana x402 Exact Transaction Structural & Signature Rigor
# ---------------------------------------------------------------------------

def test_solana_x402_rejects_fee_payer_hijack_and_alt_smuggling():
    payer = Keypair().pubkey()

    # Valid baseline passes
    valid_b64, req = _build_exact_tx(fee_payer=payer)
    assert xe.check_transaction(valid_b64, req) is True

    # Fee-payer smuggled into trailing Memo instruction account list
    hijack_memo = Instruction(MEMO_PROGRAM, b"drain", [AccountMeta(payer, True, True)])
    hijack_b64, req_h = _build_exact_tx(fee_payer=payer, extra_ixs=[hijack_memo])
    assert xe.check_transaction(hijack_b64, req_h) is False

    # Address Lookup Table (ALT) smuggling rejected (must reference an ALT address so MessageV0 emits lookup)
    alt_addr = Keypair().pubkey()
    alt = AddressLookupTableAccount(key=Keypair().pubkey(), addresses=[alt_addr])
    alt_memo = Instruction(MEMO_PROGRAM, b"alt-ref", [AccountMeta(alt_addr, False, False)])
    alt_b64, req_alt = _build_exact_tx(fee_payer=payer, extra_ixs=[alt_memo], lookup_tables=[alt])
    assert xe.check_transaction(alt_b64, req_alt) is False


def test_solana_x402_rejects_cu_price_bomb_forged_sig_and_extra_ixs():
    # Compute budget price bomb (> MAX_MICROLAMPORTS_PER_CU)
    bomb_b64, req_bomb = _build_exact_tx(compute_price=xe.MAX_MICROLAMPORTS_PER_CU + 1)
    assert xe.check_transaction(bomb_b64, req_bomb) is False

    # Forged client signature rejected before facilitator call
    forged_b64, req_forged = _build_exact_tx(sign_valid=False)
    assert xe.check_transaction(forged_b64, req_forged) is False

    # Unauthorized SystemProgram transfer appended at index 3
    extra_sys = sys_transfer(TransferParams(from_pubkey=Keypair().pubkey(), to_pubkey=Keypair().pubkey(), lamports=1000))
    sys_b64, req_sys = _build_exact_tx(extra_ixs=[extra_sys])
    assert xe.check_transaction(sys_b64, req_sys) is False

    # More than 1 Memo instruction rejected
    m1 = Instruction(MEMO_PROGRAM, b"m1", [])
    m2 = Instruction(MEMO_PROGRAM, b"m2", [])
    two_memos_b64, req_m = _build_exact_tx(extra_ixs=[m1, m2])
    assert xe.check_transaction(two_memos_b64, req_m) is False


# ---------------------------------------------------------------------------
# 2. Solana Work Receipt Verification Boundary Rigor
# ---------------------------------------------------------------------------

def _mock_rpc_tx(sig: str, recipient: str, ata: str, memo: str, pre_amount: int | None, post_amount: int, duplicate_ata: bool = False):
    keys = [str(Keypair().pubkey()), ata]
    if duplicate_ata:
        keys.append(ata)
    pre = []
    if pre_amount is not None:
        pre.append({
            "accountIndex": 1,
            "mint": config.USDC_MINT,
            "owner": recipient,
            "uiTokenAmount": {"decimals": 6, "amount": str(pre_amount)},
        })
    post = [{
        "accountIndex": 1,
        "mint": config.USDC_MINT,
        "owner": recipient,
        "uiTokenAmount": {"decimals": 6, "amount": str(post_amount)},
    }]
    return {
        "blockTime": int(time.time()) - 15,
        "meta": {"err": None, "preTokenBalances": pre, "postTokenBalances": post},
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": keys,
                "instructions": [{"programId": str(MEMO_PROGRAM), "parsed": memo}],
            },
        },
    }


def test_solana_work_receipt_exact_amount_fresh_ata_and_duplicate_key(monkeypatch):
    recipient = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
    ata = str(_ata(Pubkey.from_string(recipient), Pubkey.from_string(config.USDC_MINT)))
    sig = str(Signature.new_unique())
    key = "x" * 40
    memo = wr.payment_memo("analyze SOL", 0.05, recipient, key)

    # Fresh ATA created in-tx (preTokenBalances empty for ATA) with exact 50_000 micro-USDC -> True
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda s, u: _mock_rpc_tx(sig, recipient, ata, memo, None, 50_000))
    assert wr.verify_receipt(sig, 0.05, recipient, memo) is True

    # 1 micro-USDC underpayment (49_999) and 1 micro-USDC overpayment (50_001) -> False
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda s, u: _mock_rpc_tx(sig, recipient, ata, memo, 10_000, 59_999))
    assert wr.verify_receipt(sig, 0.05, recipient, memo) is False
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda s, u: _mock_rpc_tx(sig, recipient, ata, memo, 10_000, 60_001))
    assert wr.verify_receipt(sig, 0.05, recipient, memo) is False

    # Duplicate ATA key in accountKeys -> False
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda s, u: _mock_rpc_tx(sig, recipient, ata, memo, None, 50_000, duplicate_ata=True))
    assert wr.verify_receipt(sig, 0.05, recipient, memo) is False

    # Non-finite / sub-micro-USDC / negative prices -> False
    for bad_price in (0.0, -0.05, float("nan"), float("inf"), 0.0000001):
        assert wr.verify_receipt(sig, bad_price, recipient, memo) is False


def test_solana_work_receipt_memo_binds_all_order_dimensions():
    recipient = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
    key = "a" * 43
    base = wr.payment_memo("analyze SOL", 0.05, recipient, key)
    assert base.startswith("conway-work:") and len(base) == 76
    assert wr.payment_memo("analyze ETH", 0.05, recipient, key) != base
    assert wr.payment_memo("analyze SOL", 0.06, recipient, key) != base
    assert wr.payment_memo("analyze SOL", 0.05, str(Keypair().pubkey()), key) != base
    assert wr.payment_memo("analyze SOL", 0.05, recipient, "b" * 43) != base


# ---------------------------------------------------------------------------
# 3. Monero P2Pool Share Precision, Reorg Clawback & Re-Quittance Rigor
# ---------------------------------------------------------------------------

def test_monero_share_rejects_nonfinite_and_subfloor_difficulties():
    temp_dir = tempfile.mkdtemp(prefix="p5_xmr_")
    svc = OnboardingService(db_path=os.path.join(temp_dir, "miner.db"))
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 450.0, "xmrig/6.21.0", 15.0, "sig_p5_1_" + "a" * 50)

    for bad_diff in (0.0, -100.0, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(OnboardingError):
            svc.record_share(miner_id, "job_bad", f"nonce_{bad_diff}", difficulty=bad_diff, xmr_price_usd=160.0)

    subfloor = svc.record_share(miner_id, "job_sub", "nonce_sub", difficulty=MINIMUM_SHARE_DIFFICULTY - 0.01, xmr_price_usd=160.0)
    assert subfloor["accepted"] is False
    assert subfloor["credit_added"] == 0.0


def test_monero_reorg_clawback_and_requittance_idempotency():
    temp_dir = tempfile.mkdtemp(prefix="p5_reorg_")
    db_path = os.path.join(temp_dir, "miner.db")
    svc = OnboardingService(db_path=db_path)
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 500.0, "xmrig/6.21.0", 12.0, "sig_p5_reorg_" + "b" * 50)

    last_job, last_nonce = None, None
    achieved = False
    for i in range(1, 50):
        ri = svc.record_share(miner_id, f"j{i}", f"n{i}", difficulty=2_000_000.0, xmr_price_usd=160.0)
        assert ri["accepted"] is True
        last_job, last_nonce = f"j{i}", f"n{i}"
        if ri["quittance_achieved"]:
            achieved = True
            break
    assert achieved and last_job is not None

    # Reorg orphans the share that pushed miner across $20.00 -> must drop back to PAGANDO
    rev = svc.revoke_reorged_share(miner_id, last_job, last_nonce)
    assert rev["revoked"] is True
    assert rev["status"] == STATE_PAGANDO
    assert rev["passport_revoked"] is True

    # New valid canonical share pushes miner back >= $20.00 -> re-quittance without duplicate rows
    r_recover = svc.record_share(miner_id, "j_canon", "n_canon", difficulty=2_000_000.0, xmr_price_usd=160.0)
    assert r_recover["accepted"] is True
    assert r_recover["quittance_achieved"] is True

    with sqlite3.connect(db_path) as conn:
        passports = conn.execute("SELECT COUNT(*) FROM sovereign_agent_passports WHERE agent_id = ?", (miner_id,)).fetchone()[0]
        cards = conn.execute("SELECT COUNT(*) FROM x402_native_agent_cards WHERE agent_id = ?", (miner_id,)).fetchone()[0]
    assert passports == 1
    assert cards == 1


# ---------------------------------------------------------------------------
# 4. On-Chain Jupiter Lock & Public Claims Mathematical Invariant
# ---------------------------------------------------------------------------

def test_jupiter_locks_public_claims_base58_and_exact_sum():
    claims_path = Path(__file__).resolve().parents[2] / "docs" / "public_claims.json"
    claims = json.loads(claims_path.read_text(encoding="utf-8"))
    jl = claims["jupiter_locks"]
    locks = jl["locks"]
    assert len(locks) == 6

    total = 0.0
    for lock in locks:
        assert lock["escrow"] and lock["creation_tx"] and lock["locked_tokens"] is not None
        Pubkey.from_string(lock["program"])
        Pubkey.from_string(lock["escrow"])
        Signature.from_string(lock["creation_tx"])
        assert math.isfinite(float(lock["locked_tokens"])) and float(lock["locked_tokens"]) > 0
        total += float(lock["locked_tokens"])

    assert math.isclose(total, float(jl["announced_total_tokens"]), rel_tol=0.0, abs_tol=1e-6)


# ---------------------------------------------------------------------------
# 5. SEC-08: P2Pool Mini PPLNS Window Verification & Supervisor Integration
# ---------------------------------------------------------------------------

def test_sec08_pplns_window_verification_fail_closed_and_pass(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="p5_pplns_")
    db_path = os.path.join(temp_dir, "miner.db")
    p2pool_dir = Path(temp_dir) / "p2pool-data"
    (p2pool_dir / "local").mkdir(parents=True, exist_ok=True)

    svc = OnboardingService(db_path=db_path)
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 500.0, "xmrig/6.21.0", 12.0, "sig_p5_pplns_" + "c" * 50)

    monkeypatch.setenv("CONWAY_REQUIRE_PPLNS_PROOF", "true")
    monkeypatch.setenv("P2POOL_DATA_API_DIR", str(p2pool_dir))

    # 1. Fail-closed when local/p2pool file is missing
    for i in range(1, 25):
        res = svc.record_share(miner_id, f"jp{i}", f"np{i}", difficulty=2_000_000.0, xmr_price_usd=160.0)
        assert res["accepted"] is True
        if res.get("quittance_deferred_reason"):
            assert res["quittance_achieved"] is False
            assert res["quittance_deferred_reason"] == "p2pool_data_api_unavailable"
            break

    # 2. Fail-closed when local/p2pool reports 0 shares in PPLNS window
    (p2pool_dir / "local" / "p2pool").write_text(json.dumps({"shares": 0, "pplns_weight": 0}), encoding="utf-8")
    res_zero = svc.record_share(miner_id, "jp_zero", "np_zero", difficulty=2_000_000.0, xmr_price_usd=160.0)
    assert res_zero["quittance_achieved"] is False
    assert res_zero["quittance_deferred_reason"] == "no_shares_in_pplns_window"

    # 3. Quittance succeeds once P2Pool Mini reports active shares in PPLNS window
    (p2pool_dir / "local" / "p2pool").write_text(json.dumps({"shares": 3, "pplns_weight": 1500000}), encoding="utf-8")
    res_ok = svc.record_share(miner_id, "jp_ok", "np_ok", difficulty=2_000_000.0, xmr_price_usd=160.0)
    assert res_ok["accepted"] is True
    assert res_ok["quittance_achieved"] is True


def test_supervisor_includes_stratum_proxy_3334():
    sup = (Path(__file__).resolve().parents[2] / "scripts" / "conway_supervisor.ps1").read_text(encoding="utf-8")
    assert "miner_onboarding.stratum_proxy" in sup
    assert "3334" in sup
    assert "DISABLED (C-02)" in sup
    assert '-ArgumentList "-m miner_onboarding.stratum_proxy"' not in sup
    assert "P2POOL_DATA_API_DIR" in sup

