"""Phase 5 multi-stack critical systems hardening tests (Items 5.1 through 5.8)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import json
import logging
import secrets
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from solders.keypair import Keypair
from solders.signature import Signature

from config import config


def test_item5_1_work_receipts_allows_none_memo_for_exact_settlement(monkeypatch):
    """exact settlements omit SPL Memo; verify_receipt(..., memo=None) must verify credit without false timeout."""
    from payment_service import work_receipts as receipts

    owner = str(Keypair().pubkey())
    signature = str(Signature.new_unique())
    ata = receipts._derive_treasury_usdc_ata(owner, config.USDC_MINT)
    tx_no_memo = {
        "blockTime": int(time.time()),
        "transaction": {
            "signatures": [signature],
            "message": {
                "accountKeys": [ata],
                "instructions": [
                    {"programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "parsed": {}}
                ],
            },
        },
        "meta": {
            "err": None,
            "preTokenBalances": [],
            "postTokenBalances": [
                {
                    "accountIndex": 0,
                    "mint": config.USDC_MINT,
                    "owner": owner,
                    "uiTokenAmount": {"amount": "50000", "decimals": 6},
                }
            ],
        },
    }
    monkeypatch.setattr(receipts, "_rpc_get_transaction", lambda *_: tx_no_memo)

    # 1. Exact settlement path passes memo=None -> succeeds
    assert receipts.verify_receipt(signature, 0.05, owner, None) is True

    # 2. Empty string memo="" is NOT None -> still rejected fail-closed
    assert receipts.verify_receipt(signature, 0.05, owner, "") is False
    diag_empty = receipts.get_last_receipt_diagnostic(signature)
    assert diag_empty and diag_empty["refusal_reason"] == "invalid_memo_format"

    # 3. Exact settlement path with wrong amount still fails fail-closed
    tx_no_memo["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "49999"
    assert receipts.verify_receipt(signature, 0.05, owner, None) is False
    diag_amt = receipts.get_last_receipt_diagnostic(signature)
    assert diag_amt and diag_amt["refusal_reason"] == "amount_mismatch"


def test_item5_2_lightning_preimage_case_permutation_replay_blocked(monkeypatch):
    """Hex case permutations (upper/mixed) of the same 32-byte Lightning preimage must hit 409 Conflict."""
    from database import get_db, init_db
    from main import app
    from payment_service.lightning_receipts import (
        ensure_lightning_invoices_schema,
        register_lightning_invoice,
    )
    from payment_service.work_orders import ensure_work_orders_schema

    init_db()
    with get_db() as conn:
        cur = conn.cursor()
        ensure_work_orders_schema(cur)
        ensure_lightning_invoices_schema(cur)
        conn.execute("DELETE FROM work_orders")
        conn.execute("DELETE FROM lightning_invoices")
        conn.commit()

    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "", raising=False)
    monkeypatch.setattr(config, "LIGHTNING_ADDRESS", "conwayailabs@coinos.io", raising=False)
    monkeypatch.setattr(config, "BTC_USD_PRICE_APPROX", 100_000.0, raising=False)

    preimage_bytes = secrets.token_bytes(32)
    pre_lower = preimage_bytes.hex().lower()
    pre_upper = preimage_bytes.hex().upper()
    pre_mixed = "".join(c.upper() if idx % 2 == 0 else c.lower() for idx, c in enumerate(pre_lower))
    payment_hash = hashlib.sha256(preimage_bytes).hexdigest()
    register_lightning_invoice(payment_hash, amount_sats=50, settled=True, ttl_seconds=600)

    client = TestClient(app)
    r1 = client.post(
        "/api/x402/work",
        json={"request": "first paid work", "kind": "analysis"},
        headers={"X-Payment": pre_lower, "X-Order-Key": "a" * 40},
    )
    assert r1.status_code == 202, r1.text

    # Replay attempt 1: raw uppercase hex + different X-Order-Key -> 409
    r2 = client.post(
        "/api/x402/work",
        json={"request": "replay upper", "kind": "analysis"},
        headers={"X-Payment": pre_upper, "X-Order-Key": "b" * 40},
    )
    assert r2.status_code == 409, r2.text

    # Replay attempt 2: V2 base64 PAYMENT-SIGNATURE with mixed-case hex + different X-Order-Key -> 409
    v2_mixed = base64.b64encode(
        json.dumps(
            {
                "x402Version": 2,
                "scheme": "lightning",
                "payload": {"preimage": pre_mixed, "payment_hash": payment_hash.upper()},
            }
        ).encode()
    ).decode("ascii")
    r3 = client.post(
        "/api/x402/work",
        json={"request": "replay v2 mixed", "kind": "analysis"},
        headers={"PAYMENT-SIGNATURE": v2_mixed, "X-Order-Key": "c" * 40},
    )
    assert r3.status_code == 409, r3.text


def test_item5_3_routes_x402_facilitator_calls_offloaded_to_thread(monkeypatch):
    """Blocking facilitator HTTP calls inside request_work must not block the running asyncio event loop."""
    from types import SimpleNamespace
    from starlette.datastructures import Headers
    import api.routes_x402 as rx
    from database import get_db, init_db
    from payment_service import x402_exact as xe
    from payment_service.work_orders import ensure_work_orders_schema

    init_db()
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        conn.execute("DELETE FROM work_orders")
        conn.commit()

    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "https://facilitator.payai.network", raising=False)
    monkeypatch.setattr(rx, "_payment_address", lambda: "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7")
    monkeypatch.setattr(xe, "fee_payer", lambda: "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7")
    monkeypatch.setattr(xe, "accepted_matches", lambda *a: True)
    monkeypatch.setattr(xe, "check_transaction", lambda *a: True)
    monkeypatch.setattr(xe, "wait_for_receipt", lambda *a, **k: asyncio.sleep(0, result=True))

    settled_sig = str(Signature.new_unique())

    def slow_sync_settle(*_a, **_k):
        time.sleep(0.18)
        return settled_sig

    monkeypatch.setattr(xe, "settle", slow_sync_settle)

    payload = base64.b64encode(
        json.dumps({"x402Version": 2, "accepted": {}, "payload": {"transaction": "AAAA"}}).encode()
    ).decode()
    fake_req = SimpleNamespace(
        headers=Headers({"PAYMENT-SIGNATURE": payload, "X-Order-Key": "k" * 40}),
        url="http://testserver/api/x402/work",
        json=lambda: asyncio.sleep(0, result={"request": "analyze SOL"}),
    )

    ticks = 0

    async def ticker():
        nonlocal ticks
        for _ in range(5):
            await asyncio.sleep(0.025)
            ticks += 1

    async def run_both():
        resp, _ = await asyncio.gather(rx.request_work(fake_req), ticker())
        return resp

    resp = asyncio.run(run_both())
    assert resp.status_code == 202
    assert ticks >= 2, f"Event loop blocked during slow synchronous settle (ticks={ticks})"


def test_item5_4_claim_next_order_atomic_under_race():
    """Only one concurrent worker may claim a single PAID_PENDING work order."""
    from database import get_db, init_db
    from payment_service.work_orders import (
        claim_next_order,
        create_paid_work_order,
        ensure_work_orders_schema,
    )

    init_db()
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        conn.execute("DELETE FROM work_orders")
        conn.commit()

    create_paid_work_order(
        request="concurrent claim check",
        price_usd=0.05,
        payment_signature="sig_race_" + secrets.token_hex(8),
        order_key_hash="h" * 64,
    )

    n_workers = 4
    barrier = threading.Barrier(n_workers)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=5.0)
        res = claim_next_order()
        with lock:
            results.append(res)

    threads = [threading.Thread(target=worker) for _ in range(n_workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)

    claimed = [r for r in results if r is not None]
    assert len(claimed) == 1, f"Expected exactly 1 winner, got {len(claimed)}: {results}"
    assert claimed[0]["status"] == "PROCESSING"


def test_item5_5_gateway_and_signer_timeouts_and_rate_limit_order(monkeypatch, caplog):
    """Gateway & Signer must set socket timeouts, prune stale rate buckets before eviction, and rate-limit before auth."""
    import scripts.public_gateway as pg

    assert 10 <= pg.GatewayHandler.timeout <= 30

    with pg._rate_lock:
        saved_rate = dict(pg._rate)
        pg._rate.clear()
    try:
        monkeypatch.setattr(pg, "_RATE_MAX_KEYS", 3)
        monkeypatch.setattr(pg, "RATE_PER_MIN", 2)

        now = time.time()
        with pg._rate_lock:
            from collections import deque
            # Attacker hit cap recently
            pg._rate["198.51.100.1"] = deque([now - 5.0, now - 4.0], maxlen=4)
            # Two old stale entries (>60s ago)
            pg._rate["198.51.100.2"] = deque([now - 120.0], maxlen=4)
            pg._rate["198.51.100.3"] = deque([now - 130.0], maxlen=4)

        # Adding a brand-new IP must purge stale entries and NOT evict the active attacker
        assert pg._rate_ok("198.51.100.4") is True
        assert pg._rate_ok("198.51.100.1") is False, "Active attacker must stay rate-limited after stale eviction"
    finally:
        with pg._rate_lock:
            pg._rate.clear()
            pg._rate.update(saved_rate)

    # Check remote_signer_server timeout + rate-limit before auth check
    srv_path = Path(__file__).resolve().parents[1] / "scripts" / "remote_signer_server.py"
    spec = importlib.util.spec_from_file_location("remote_signer_server_phase5_test", srv_path)
    srv = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", lambda *a, **k: False):
        spec.loader.exec_module(srv)

    assert srv.SignerHandler.timeout == 10
    deps = srv.SignerDeps(
        auth_token="secret-test-token",
        load_policy=lambda: None,
        replay_store=None,
        load_keypair=lambda: None,
        rate_limited=lambda _ip: True,
        key_acl_ok=lambda: False,
    )
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        code, raw = srv.process_sign_request({"Authorization": "Bearer wrong"}, b"{}", "127.0.0.1", deps)
    assert code == 429
    assert json.loads(raw)["error"] == "rate limited"
    assert "autenticacao invalida" not in caplog.text


def test_item5_6_memory_search_throttles_expired_cleanup(monkeypatch, tmp_path):
    """memory.search() must throttle cleanup_expired writes and SessionStore connections must configure busy_timeout."""
    import agent_core.memory as mem
    from cognitive_index.session_store import PersistentRateLimiter, SessionStore
    from database import init_db

    init_db()
    mem._LAST_SEARCH_CLEANUP_TS.clear()

    cleanup_calls = []
    orig_cleanup = mem.cleanup_expired

    def spy_cleanup(agent_id=None):
        cleanup_calls.append(agent_id)
        return orig_cleanup(agent_id)

    monkeypatch.setattr(mem, "cleanup_expired", spy_cleanup)
    for _ in range(5):
        mem.search("agent_throttle_check", limit=5)

    assert len(cleanup_calls) == 1, f"Expected throttled cleanup (1 call), saw {len(cleanup_calls)}"

    store = SessionStore(db_path=str(tmp_path / "s.db"), calibration_db_path=str(tmp_path / "c.db"))
    limiter = PersistentRateLimiter(db_path=str(tmp_path / "s.db"))
    with store._connect() as c1:
        assert int(c1.execute("PRAGMA busy_timeout").fetchone()[0]) == 10000
    with limiter._connect() as c2:
        assert int(c2.execute("PRAGMA busy_timeout").fetchone()[0]) == 10000


def test_item5_7_simd_avx2_dim32_and_signed_dot_product_exact():
    """Native SIMD AVX2 kernel must match signed scalar arithmetic without stack overread or i16 saturation."""
    from agent_core.simd_accel import fast_dot_product, fast_nn_128_inference

    # 1. Worst-case u8*i8 dot product that triggers vpmaddubsw i16 saturation on buggy AVX2
    vec_a = bytes([255] * 32)
    vec_b = bytes([0x80] * 32)  # -128 in signed two's-complement i8
    expected_dot = 255 * (-128) * 32  # -1_044_480 (old buggy AVX2 returned -524_288)
    assert fast_dot_product(vec_a, vec_b) == expected_dot

    # 2. 128-neuron inference with dim=32 & dim=64 (triggers AVX2 path) and negative weights
    for dim in (32, 64):
        inputs = bytes([(i * 3 + 5) % 256 for i in range(dim)])
        biases = [(-50 + o * 7) for o in range(128)]
        # Signed i8 weights in [-100, +100]
        raw_weights = [((i * 17 + o * 13) % 201) - 100 for i in range(dim) for o in range(128)]
        weights_bytes = bytes(w & 0xFF for w in raw_weights)

        got = fast_nn_128_inference(inputs, biases, weights_bytes)
        ref = []
        for o in range(128):
            acc = biases[o]
            for i in range(dim):
                acc += inputs[i] * raw_weights[i * 128 + o]
            ref.append(acc)
        assert got == ref, f"SIMD mismatch on dim={dim}: first diffs {[(i, g, r) for i, (g, r) in enumerate(zip(got, ref)) if g != r][:5]}"


def test_item5_8_miner_snapshot_requires_operator_and_cri_simulation_rate_limited(tmp_path, monkeypatch):
    """POST /api/miner/snapshot requires operator auth; CRI simulation routes honor persistent rate limit."""
    from api import routes_cognitive_index as cri_routes
    from cognitive_index.session_store import PersistentRateLimiter, SessionStore
    from main import app
    from miner_onboarding import routes_miner
    from security.auth import require_operator

    # Verify dependency wiring on POST /api/miner/snapshot
    deps = [
        d.call
        for r in routes_miner.router.routes
        if getattr(r, "path", None) == "/api/miner/snapshot" and "POST" in getattr(r, "methods", set())
        for d in r.dependant.dependencies
    ]
    assert require_operator in deps

    sess_db = str(tmp_path / "cri_sim_rl.db")
    cal_db = str(tmp_path / "cri_cal_rl.db")
    store = SessionStore(db_path=sess_db, calibration_db_path=cal_db)
    limiter = PersistentRateLimiter(db_path=sess_db, max_requests=2, window_sec=60.0)
    monkeypatch.setattr(cri_routes, "_store", store)
    monkeypatch.setattr(cri_routes, "_rate_limiter", limiter)

    client = TestClient(app)

    # Unauthenticated snapshot trigger must be denied (401/403)
    snap_resp = client.post("/api/miner/snapshot")
    assert snap_resp.status_code in (401, 403)

    # First 2 simulation calls succeed; 3rd hits 429 Too Many Requests
    assert client.get("/api/cri/calibration/simulation?n_respondents=100&seed=1").status_code == 200
    assert client.get("/api/cri/calibration/misspecified?n_respondents=100&seed=1").status_code == 200
    assert client.get("/api/cri/calibration/simulation?n_respondents=100&seed=1").status_code == 429

