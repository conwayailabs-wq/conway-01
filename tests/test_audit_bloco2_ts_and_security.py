"""Regression tests for Bloco 2 TypeScript, PQ Passport, and Mainnet Security fixes."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
import urllib.request

import pytest
from starlette.datastructures import Headers
from config import config
from database import get_db, init_db
from miner_onboarding.models import STATE_MINERACAO_LIVRE, STATE_PAGANDO, STATE_QUITADA, init_miner_db
from miner_onboarding.onboarding_service import CONWAY_AGENT_MONERO_WALLET, OnboardingError, OnboardingService
from miner_onboarding.pricing_policy import DEFAULT_TARGET_QUOTA_USD, MAX_MACHINES_PER_SOLANA_WALLET, calculate_share_credit
from miner_onboarding.validator import MONERO_BASE58_ALPHABET
from solders.keypair import Keypair
from security.pq_passport import (
    ML_DSA_65_PUBLIC_KEY_BYTES,
    compute_cartorio_seal,
    generate_mldsa65_keypair,
    sign_mldsa65,
    verify_passport_status_and_signature,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _drive_coro(coro):
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


class _RawBodyRequest:
    def __init__(self, body_bytes: bytes, headers: dict[str, str]):
        self._raw = body_bytes
        self.headers = Headers(headers)
        self.url = "http://testserver/api/x402/work"

    async def body(self) -> bytes:
        return self._raw

    async def json(self):
        return json.loads(self._raw.decode("utf-8"))


def test_ts_executor_files_use_default_dlmm_import_and_no_empty_tx_stub():
    build_src = (REPO_ROOT / "ts_executor" / "build_deposit_tx.ts").read_text(encoding="utf-8")
    dlmm_src = (REPO_ROOT / "ts_executor" / "dlmm_deposit.ts").read_text(encoding="utf-8")

    assert 'import { DLMM } from "@meteora-ag/dlmm"' not in build_src
    assert 'import { DLMM } from "@meteora-ag/dlmm"' not in dlmm_src
    assert 'import DLMM, { StrategyType } from "@meteora-ag/dlmm"' in build_src
    assert 'import DLMM from "@meteora-ag/dlmm"' in dlmm_src

    assert "initializePositionAndAddLiquidityByStrategy" in build_src
    assert "tx.instructions.length === 0" in build_src
    assert 'status: "success"' not in build_src
    assert 'status: "unsigned"' in build_src
    assert (REPO_ROOT / "ts_executor" / "tsconfig.json").is_file()
    assert (REPO_ROOT / "ts_executor" / "bn.d.ts").is_file()


def test_solana_8004_uses_conwayagent_assets_and_valid_registration_fields():
    gen_src = (REPO_ROOT / "solana_8004" / "generate_metadata.ts").read_text(encoding="utf-8")
    reg_src = (REPO_ROOT / "solana_8004" / "register_8004_conway.ts").read_text(encoding="utf-8")
    collection_json = json.loads(
        (REPO_ROOT / "solana_8004" / "conway_collection_metadata.json").read_text(encoding="utf-8")
    )

    assert "conwayai.net" not in gen_src
    assert "conwayai.net" not in reg_src
    assert "conway_agent_attractor.svg" not in gen_src
    assert "conway_banner.png" not in gen_src
    assert "conway_banner.png" not in reg_src
    assert "\n  custom: {" not in gen_src
    assert "\n  metadata: {" in gen_src
    assert (REPO_ROOT / "solana_8004" / "tsconfig.json").is_file()
    assert (REPO_ROOT / "static" / "token_image.png").is_file()
    assert collection_json["image"] == "https://conwayagent.net/static/token_image.png"


def test_onboarding_service_uses_csprng_not_public_seed(tmp_path):
    miner_id = "conway-miner-csprng-01"
    sol_wallet = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    pks = []

    for idx in (1, 2):
        db_path = str(tmp_path / f"onboarding_{idx}.db")
        svc = OnboardingService(db_path=db_path)
        conn = sqlite3.connect(db_path)
        now = time.time()
        conn.execute(
            """
            INSERT INTO miner_machines (
                id, miner_id, monero_payout_wallet, solana_delivery_wallet,
                status, target_amount_usd, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"mach_{idx}",
                miner_id,
                "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm",
                sol_wallet,
                STATE_QUITADA,
                1.0,
                now,
                now,
            ),
        )
        conn.commit()
        conn.close()

        svc._execute_quittance_and_issue(miner_id)

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT pq_public_key_hex FROM sovereign_agent_passports WHERE agent_id = ?",
            (miner_id,),
        ).fetchone()
        machine_row = conn.execute(
            "SELECT status FROM miner_machines WHERE miner_id = ?",
            (miner_id,),
        ).fetchone()
        conn.close()

        assert row is not None
        assert machine_row is not None and machine_row[0] == STATE_MINERACAO_LIVRE
        pk_hex = row[0]
        assert len(pk_hex) == ML_DSA_65_PUBLIC_KEY_BYTES * 2
        ok, reason = verify_passport_status_and_signature(miner_id, db_path=db_path)
        assert (ok, reason) == (True, "ok")
        pks.append(pk_hex)

    assert pks[0] != pks[1], "PQ public key must come from CSPRNG, not deterministic public metadata"


def test_verify_passport_require_signature_flag(tmp_path):
    db_path = str(tmp_path / "passport_req_sig.db")
    init_miner_db(db_path)
    pk_hex, sk_hex = generate_mldsa65_keypair()
    pass_id = "aac_pass_req_sig_01"
    agent_id = "agent-req-sig-01"
    sol_pk = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    seal = compute_cartorio_seal(pass_id, agent_id, sol_pk, pk_hex)
    now = time.time()

    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO sovereign_agent_passports (
            id, agent_id, solana_pubkey, card_id, card_masked_pan,
            pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
            mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            pass_id,
            agent_id,
            sol_pk,
            "aac_crd_01",
            "402019******0001",
            "ED25519-SHAKE256-FIPS204-ENVELOPE",
            pk_hex,
            "{}",
            "{}",
            "MRZ1",
            "MRZ2",
            seal,
            "ACTIVE",
            now,
            now + 86400,
        ),
    )
    conn.commit()
    conn.close()

    assert verify_passport_status_and_signature(pass_id, db_path=db_path) == (True, "ok")
    assert verify_passport_status_and_signature(
        pass_id, message=b"hello", pq_signature_hex=None, db_path=db_path, require_signature=True
    ) == (False, "missing_mldsa65_signature")
    assert verify_passport_status_and_signature(
        pass_id, message=b"hello", pq_signature_hex="   ", db_path=db_path, require_signature=True
    ) == (False, "missing_mldsa65_signature")

    sig_hex = sign_mldsa65(sk_hex, b"hello")
    assert verify_passport_status_and_signature(
        pass_id, message=b"hello", pq_signature_hex=sig_hex, db_path=db_path, require_signature=True
    ) == (True, "ok")


def test_main_stats_and_source_do_not_expose_compromised_signer(monkeypatch):
    main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
    assert "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7" not in main_src

    monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    monkeypatch.setattr(config, "CREATOR_PAYOUT_WALLET", "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE")
    monkeypatch.delenv("PUMP_CREATOR_HARVESTER_PUBKEY", raising=False)

    def _fail_rpc(*_args, **_kwargs):
        raise OSError("offline unit test")

    monkeypatch.setattr(urllib.request, "urlopen", _fail_rpc)

    from main import p2pool_live_stats

    resp = _drive_coro(p2pool_live_stats())
    assert resp.status_code == 200
    data = json.loads(bytes(resp.body).decode("utf-8"))
    assert data["mining"]["stratum_endpoint"] == "pool.conwayagent.net:3333"
    assert data["mining"]["onboarding_proxy_port"] == 3334
    treasury = data["treasury"]
    assert treasury["hot_signer"]["address"] == "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    assert treasury["cold_vault"]["address"] == "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
    assert treasury["pump_creator_harvester"]["address"] == "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"


def test_x402_work_requires_signature_when_passport_header_present():
    init_db()
    db_path = os.environ["CONWAY_DB_PATH"]
    init_miner_db(db_path)

    pk_hex, sk_hex = generate_mldsa65_keypair()
    pass_id = "aac_pass_x402_gate_01"
    agent_id = "agent-x402-gate-01"
    sol_pk = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    seal = compute_cartorio_seal(pass_id, agent_id, sol_pk, pk_hex)
    now = time.time()

    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO sovereign_agent_passports (
                id, agent_id, solana_pubkey, card_id, card_masked_pan,
                pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pass_id,
                agent_id,
                sol_pk,
                "aac_crd_gate_01",
                "402019******0002",
                "ED25519-SHAKE256-FIPS204-ENVELOPE",
                pk_hex,
                "{}",
                "{}",
                "MRZ1",
                "MRZ2",
                seal,
                "ACTIVE",
                now,
                now + 86400,
            ),
        )
        conn.commit()

    from api.routes_x402 import request_work

    payload = b'{"request":"summarize market state"}'

    resp_missing_sig = _drive_coro(
        request_work(
            _RawBodyRequest(
                payload,
                {
                    "Content-Type": "application/json",
                    "X-Agent-Passport-ID": pass_id,
                },
            )
        )
    )
    assert resp_missing_sig.status_code == 403
    assert "missing_mldsa65_signature" in json.loads(bytes(resp_missing_sig.body).decode("utf-8")).get("error", "")

    valid_sig = sign_mldsa65(sk_hex, payload)
    resp_signed = _drive_coro(
        request_work(
            _RawBodyRequest(
                payload,
                {
                    "Content-Type": "application/json",
                    "X-Agent-Passport-ID": pass_id,
                    "X-Agent-PQ-Signature": valid_sig,
                },
            )
        )
    )
    assert resp_signed.status_code != 403


def test_verify_mainnet_isolates_db_writes_by_default(monkeypatch):
    import verify_mainnet

    sentinel_db = os.environ.get("CONWAY_DB_PATH")
    prev_payout = config.CREATOR_PAYOUT_WALLET
    observed_db_paths = []

    class _FakeAdapter:
        def get_usdc_balance(self):
            return 1.25

        def get_sol_balance(self):
            return 0.5

    monkeypatch.setattr(verify_mainnet, "get_finance_adapter", lambda: _FakeAdapter())
    monkeypatch.setattr(verify_mainnet, "get_sol_usd_price_value", lambda: 150.0)
    monkeypatch.setattr(verify_mainnet, "check_and_stage", lambda _aid: {"staged": False})
    monkeypatch.setattr(verify_mainnet, "apply_owner_withdrawal", lambda *_a, **_kw: observed_db_paths.append(os.environ.get("CONWAY_DB_PATH")))
    monkeypatch.setattr(
        verify_mainnet,
        "get_agent",
        lambda aid="conway-01": {"agent_id": aid, "bucket_agent_profit": 50.0},
    )
    monkeypatch.setattr(verify_mainnet, "update_agent", lambda aid, _upd: observed_db_paths.append(os.environ.get("CONWAY_DB_PATH")))

    used_db = verify_mainnet.run_validations(allow_live_db_writes=False)

    assert used_db.endswith("verify_mainnet.db")
    assert used_db != sentinel_db
    assert observed_db_paths and all(p == used_db for p in observed_db_paths)
    assert os.environ.get("CONWAY_DB_PATH") == sentinel_db
    assert config.CREATOR_PAYOUT_WALLET == prev_payout


def test_50_pc_swarm_onboarding_and_monthly_xmr_yield(tmp_path):
    """Verify 50 connected PCs through Stratum :3334 onboarding, quittance, and 30-day XMR yield."""
    db_path = str(tmp_path / "swarm_50_pcs.db")
    svc = OnboardingService(db_path=db_path)

    # 10 distinct Solana wallets * 5 machines/wallet = 50 PCs (exact anti-sybil limit)
    sol_wallets = [str(Keypair().pubkey()) for _ in range(10)]
    alpha = MONERO_BASE58_ALPHABET
    miners = []

    for i in range(50):
        xmr_wallet = f"4{alpha[i // 50]}{alpha[i % 50]}" + ("A" * 92)
        sol_wallet = sol_wallets[i // MAX_MACHINES_PER_SOLANA_WALLET]
        reg = svc.register_machine(monero_payout_wallet=xmr_wallet, solana_delivery_wallet=sol_wallet)
        assert reg["status"] == "REGISTRADA"
        assert reg["target_quittance_usd"] == DEFAULT_TARGET_QUOTA_USD == 20.0
        miners.append((reg["miner_id"], xmr_wallet, sol_wallet))

    # 6th machine on the same Solana wallet must fail closed (anti-sybil guard)
    with pytest.raises(OnboardingError, match="Limite"):
        svc.register_machine(
            monero_payout_wallet=f"4{alpha[10]}{alpha[10]}" + ("B" * 92),
            solana_delivery_wallet=sol_wallets[0],
        )

    # Submit x402 test battery + drive share accrual to $20.00 quittance for all 50 PCs
    for idx, (miner_id, xmr_wallet, _sol_wallet) in enumerate(miners):
        bat = svc.submit_test_battery(
            miner_id=miner_id,
            hashrate_hps=5000.0,
            client_version="xmrig/6.21.0",
            latency_ms=14.5,
            payment_signature=f"sig_x402_50pc_test_{idx:03d}_" + ("Z" * 24),
        )
        assert bat["success"] is True
        assert bat["status"] == STATE_PAGANDO
        assert bat["current_stratum_target"] == CONWAY_AGENT_MONERO_WALLET

        # Share 1: difficulty 3,125,000 @ p2pool_diff=30,000,000, reward=0.6 XMR, $160/XMR => $10.00 USD
        s1 = svc.record_share(
            miner_id=miner_id,
            job_id="job_1",
            nonce=f"n1_{idx:03d}",
            difficulty=3_125_000.0,
            p2pool_diff=30_000_000.0,
            xmr_price_usd=160.0,
        )
        assert s1["accepted"] is True
        assert s1["quittance_achieved"] is False
        assert s1["current_status"] == STATE_PAGANDO

        # Share 2: reaches $20.00 USD total => triggers automatic quittance -> MINERAÇÃO LIVRE
        s2 = svc.record_share(
            miner_id=miner_id,
            job_id="job_2",
            nonce=f"n2_{idx:03d}",
            difficulty=3_125_000.0,
            p2pool_diff=30_000_000.0,
            xmr_price_usd=160.0,
        )
        assert s2["accepted"] is True
        assert s2["total_credit_usd"] >= 20.0
        assert s2["quittance_achieved"] is True
        assert s2["current_status"] == STATE_MINERACAO_LIVRE

        # Share 3: post-quittance share must route to miner's own XMR wallet
        s3 = svc.record_share(
            miner_id=miner_id,
            job_id="job_3",
            nonce=f"n3_{idx:03d}",
            difficulty=1_000_000.0,
            p2pool_diff=30_000_000.0,
            xmr_price_usd=160.0,
        )
        assert s3["accepted"] is True
        assert s3["current_status"] == STATE_MINERACAO_LIVRE

    conn = sqlite3.connect(db_path)
    free_count = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(accumulated_credit_usd), 0.0) FROM miner_machines WHERE status = ?",
        (STATE_MINERACAO_LIVRE,),
    ).fetchone()
    pass_rows = conn.execute(
        "SELECT pq_public_key_hex, (expires_at - created_at) FROM sovereign_agent_passports WHERE status = 'ACTIVE'"
    ).fetchall()
    card_rows = conn.execute(
        "SELECT id, card_number FROM x402_native_agent_cards WHERE status = 'ACTIVE'"
    ).fetchall()
    payout_routing_err = conn.execute(
        """
        SELECT COUNT(*) FROM miner_shares_ledger l
        JOIN miner_machines m ON m.miner_id = l.miner_id
        WHERE (l.job_id IN ('job_1', 'job_2') AND l.destination_wallet != ?)
           OR (l.job_id = 'job_3' AND l.destination_wallet != m.monero_payout_wallet)
        """,
        (CONWAY_AGENT_MONERO_WALLET,),
    ).fetchone()[0]
    conn.close()

    assert free_count[0] == 50
    assert free_count[1] >= 1000.0  # 50 * $20 quittance + post-quittance share
    assert len(pass_rows) == 50
    assert len({r[0] for r in pass_rows}) == 50
    assert all(abs(r[1] - (365.25 * 86400 * 25)) < 1.0 for r in pass_rows)
    assert len(card_rows) == 50
    assert len({r[0] for r in card_rows}) == 50
    assert len({r[1] for r in card_rows}) == 50
    assert payout_routing_err == 0

    # Part B: Verify 30-day Monero monthly yield across all 5 CPU tiers for 50 connected PCs
    # Network reference: ~3.0 GH/s global difficulty, 720 blocks/day * 0.6 XMR = 432 XMR/day
    global_hps = 3_000_000_000.0
    daily_emission_xmr = 720 * 0.6
    days = 30
    cpu_tiers_hps = [568.0, 3_000.0, 5_000.0, 8_500.0, 15_000.0]

    monthly_xmr_results = []
    for per_pc_hps in cpu_tiers_hps:
        total_hps = 50.0 * per_pc_hps
        monthly_xmr = (total_hps / global_hps) * daily_emission_xmr * days
        exp_xmr, exp_usd = calculate_share_credit(
            share_difficulty=total_hps * days * 86400.0,
            p2pool_diff=3_000_000_000.0 * 120.0,  # mainnet difficulty (H/s * 120s block time)
            block_reward_xmr=0.6,
            xmr_price_usd=160.0,
        )
        assert abs(monthly_xmr - exp_xmr) < 1e-6
        assert exp_usd > 0.0
        monthly_xmr_results.append(round(monthly_xmr, 4))

    assert monthly_xmr_results == sorted(monthly_xmr_results)
    assert 0.10 <= monthly_xmr_results[0] <= 0.15   # 50 notebooks @ ~568 H/s => ~0.1227 XMR/month
    assert 1.00 <= monthly_xmr_results[2] <= 1.15   # 50 desktops @ ~5,000 H/s => ~1.0800 XMR/month
    assert 3.00 <= monthly_xmr_results[4] <= 3.40   # 50 Ryzen 9 rigs @ ~15,000 H/s => ~3.2400 XMR/month

