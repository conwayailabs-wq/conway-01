"""Security audit Phase 2 (Lote 1) regression & reproduction test suite."""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time

import pytest


def _step_coro(coro):
    """Run an async coroutine without creating an event loop socketpair."""
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


def test_c01_observer_webhook_fails_closed_without_secret(monkeypatch):
    import api.routes_city as rc

    monkeypatch.delenv("CONWAY_YOUPI_OBSERVER_SECRET", raising=False)
    monkeypatch.delenv("CONWAY_OPERATOR_KEY", raising=False)

    # Attempt to forge using the legacy hardcoded fallback secret
    msg = b"chk_test_1:1001:WISE-TX-123456"
    forged = hmac.new(b"conway-youpi-global-observer-v1", msg, hashlib.sha256).hexdigest()

    req = rc.MerchantObserverWebhookRequest(
        checkout_id="chk_test_1",
        amount_cents=1001,
        reference_id="WISE-TX-123456",
        hmac_signature=forged,
    )
    resp = _step_coro(rc.observer_webhook_merchant_checkout(req))
    assert getattr(resp, "status_code", None) == 503
    body = json.loads(resp.body.decode("utf-8"))
    assert body["status"] == "OBSERVER_SECRET_NOT_CONFIGURED"


def test_c01_observer_webhook_rejects_short_secret(monkeypatch):
    import api.routes_city as rc

    short_secret = "too-short-secret"
    monkeypatch.setenv("CONWAY_YOUPI_OBSERVER_SECRET", short_secret)
    monkeypatch.delenv("CONWAY_OPERATOR_KEY", raising=False)

    msg = b"chk_test_2:1002:WISE-TX-654321"
    sig = hmac.new(short_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    req = rc.MerchantObserverWebhookRequest(
        checkout_id="chk_test_2",
        amount_cents=1002,
        reference_id="WISE-TX-654321",
        hmac_signature=sig,
    )
    resp = _step_coro(rc.observer_webhook_merchant_checkout(req))
    assert getattr(resp, "status_code", None) == 503
    body = json.loads(resp.body.decode("utf-8"))
    assert body["status"] == "OBSERVER_SECRET_NOT_CONFIGURED"


def test_c01_observer_webhook_settles_with_valid_secret_and_rejects_forged_401(tmp_path, monkeypatch):
    import api.routes_city as rc
    import database

    db_file = str(tmp_path / "c01_city.db")
    monkeypatch.setattr(database, "get_db", lambda: sqlite3.connect(db_file))
    monkeypatch.setattr(rc, "get_db", lambda: sqlite3.connect(db_file))

    monkeypatch.setenv("CONWAY_YOUPI_OBSERVER_SECRET", "youpi-unit-" + ("a" * 28))
    monkeypatch.delenv("CONWAY_OPERATOR_KEY", raising=False)

    conn = sqlite3.connect(db_file)
    rc._ensure_city_plots_schema(conn)
    conn.execute(
        """
        INSERT INTO city_merchant_checkouts (
            checkout_id, plot_id, store_name, product_name, amount_usd,
            conway_fee_usd, vendor_amount_usd, fee_bps, payment_rail,
            vendor_payout_wallet, treasury_recipient, return_url,
            status, created_at, base_amount_cents, offset_cents, exact_amount_cents
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_PAYMENT', ?, ?, ?, ?)
        """,
        (
            "chk_c01_ok",
            "lot_1",
            "Store",
            "Item",
            10.0,
            0.25,
            9.75,
            250,
            "global-p2p-link",
            "https://wise.com/pay/me/test",
            "So11111111111111111111111111111111111111112",
            "https://conwayagent.net",
            time.time(),
            1000,
            3,
            1003,
        ),
    )
    conn.commit()
    conn.close()

    # 1. Legacy fallback secret must return 401
    forged = hmac.new(b"conway-youpi-global-observer-v1", b"chk_c01_ok:1003:WISE-OK-1003", hashlib.sha256).hexdigest()
    bad_req = rc.MerchantObserverWebhookRequest(
        checkout_id="chk_c01_ok", amount_cents=1003, reference_id="WISE-OK-1003", hmac_signature=forged
    )
    bad_resp = _step_coro(rc.observer_webhook_merchant_checkout(bad_req))
    assert getattr(bad_resp, "status_code", None) == 401

    # 2. Valid 32+ char secret settles cleanly
    good_sig = rc.compute_youpi_observer_hmac("chk_c01_ok", 1003, "WISE-OK-1003")
    good_req = rc.MerchantObserverWebhookRequest(
        checkout_id="chk_c01_ok", amount_cents=1003, reference_id="WISE-OK-1003", hmac_signature=good_sig
    )
    good_resp = _step_coro(rc.observer_webhook_merchant_checkout(good_req))
    assert isinstance(good_resp, dict)
    assert good_resp["status"] == "SETTLED"
    assert good_resp["release_product"] is True

    # 3. Replay returns 409
    replay_resp = _step_coro(rc.observer_webhook_merchant_checkout(good_req))
    assert getattr(replay_resp, "status_code", None) == 409


def test_c02_stratum_submit_rejects_unverified_difficulty(tmp_path):
    from unittest.mock import MagicMock
    from miner_onboarding.onboarding_service import OnboardingService
    from miner_onboarding.stratum_proxy import StratumClientSession

    dbp = str(tmp_path / "c02_miner.db")
    svc = OnboardingService(db_path=dbp)
    reg = svc.register_machine("4" + "A" * 94, "So11111111111111111111111111111111111111112")
    mid = reg["miner_id"]
    with sqlite3.connect(dbp) as conn:
        conn.execute("UPDATE miner_machines SET status = 'PAGANDO' WHERE miner_id = ?", (mid,))
        conn.commit()

    writer = MagicMock()
    writer.get_extra_info.return_value = ("127.0.0.1", 9999)
    session = StratumClientSession(MagicMock(), writer, svc)
    session.miner_id = mid

    resp = _step_coro(
        session._handle_submit(
            {
                "id": 2,
                "method": "submit",
                "params": {"job_id": "fake", "nonce": "00000000", "result": "00" * 32, "difficulty": 1e15},
            }
        )
    )
    assert "error" in resp and resp["error"]["code"] == -32001
    st = svc.get_miner_public_status(mid)
    assert st["status"] == "PAGANDO"


def test_c02_stratum_server_refuses_to_bind_port_3334():
    from miner_onboarding.stratum_proxy import start_stratum_proxy_server

    with pytest.raises(RuntimeError, match="disabled"):
        _step_coro(start_stratum_proxy_server(host="127.0.0.1", port=3334, db_path=":memory:"))


def test_c03_no_disk_keypair_reads_in_burn_modules():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    burn_engine_src = (root / "economic_core" / "autonomous_burn_engine.py").read_text(encoding="utf-8")
    exec_burn_src = (root / "scripts" / "execute_onchain_burn.py").read_text(encoding="utf-8")
    for src in (burn_engine_src, exec_burn_src):
        assert "signer.key" not in src
        assert "Keypair.from_bytes" not in src


def test_c03_autonomous_burn_disabled_by_default(tmp_path, monkeypatch):
    from economic_core.autonomous_burn_engine import AutonomousBurnEngine, BurnPolicy

    monkeypatch.delenv("CONWAY_AUTONOMOUS_BURN_ENABLED", raising=False)
    engine = AutonomousBurnEngine(
        BurnPolicy(min_burn_tokens=100.0, max_burn_tokens_per_tx=500.0, dry_run=False),
        db_path=str(tmp_path / "burn.db"),
    )
    res = engine.execute_autonomous_cycle(500.0)
    assert res["status"] == "DISABLED"


def test_c03_burn_cooldown_and_idempotency_persist_in_sqlite(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from economic_core.autonomous_burn_engine import AutonomousBurnEngine, BurnPolicy

    db_file = str(tmp_path / "burn_persist.db")
    monkeypatch.setenv("CONWAY_AUTONOMOUS_BURN_ENABLED", "true")
    calls = []

    def fake_execute_burn(tokens_to_burn: float, **kwargs):
        calls.append((tokens_to_burn, kwargs.get("operation_id")))
        return {"signature": f"SIG_{len(calls)}"}

    monkeypatch.setitem(sys.modules, "scripts.execute_onchain_burn", SimpleNamespace(execute_burn=fake_execute_burn))

    pol = BurnPolicy(min_burn_tokens=100.0, max_burn_tokens_per_tx=500.0, cooldown_seconds=3600, dry_run=False, enabled=True)
    eng1 = AutonomousBurnEngine(pol, db_path=db_file)
    r1 = eng1.execute_autonomous_cycle(800.0, operation_id="op_burn_fixed_1")
    assert r1["status"] == "SUCCESS"
    assert len(calls) == 1

    # Restart simulation: new instance with same DB must honor cooldown and idempotency
    eng2 = AutonomousBurnEngine(pol, db_path=db_file)
    r2 = eng2.execute_autonomous_cycle(800.0)
    assert r2["status"] == "SKIPPED"
    assert "Cooldown active" in r2["details"]["reason"]

    r_dup = eng2.execute_autonomous_cycle(800.0, force=True, operation_id="op_burn_fixed_1")
    assert r_dup["status"] == "DUPLICATE_OPERATION"
    assert len(calls) == 1


def test_c03_execute_burn_uses_remote_signer_and_guardrails(monkeypatch):
    import base64
    from unittest.mock import MagicMock
    from solders.hash import Hash
    from solders.transaction import VersionedTransaction
    import scripts.execute_onchain_burn as eb
    from guardrails import SecurityGuardrails
    import economic_core.spend as sp

    # 1. Blocked when agent is paused/killed
    monkeypatch.setattr(
        SecurityGuardrails,
        "_limits_for",
        staticmethod(lambda agent_id="": ({"is_paused": True, "is_killed": False, "status": "PAUSED"}, 5.0, 3.0, 10.0)),
    )
    with pytest.raises(RuntimeError, match="PAUSED"):
        eb.execute_burn(10.0, signer=MagicMock(), operation_id="op_paused_1")

    # 2. Allowed -> delegates signing to RemoteSignerClient (SignOperation spl_burn_checked) & reports outcome
    monkeypatch.setattr(
        SecurityGuardrails,
        "_limits_for",
        staticmethod(lambda agent_id="": ({"is_paused": False, "is_killed": False, "status": "ALIVE"}, 5.0, 3.0, 10.0)),
    )
    monkeypatch.setattr(sp, "check_limit", lambda amt, cat, **kw: {"allowed": True, "reason": "ok"})
    monkeypatch.setattr(eb.time, "sleep", lambda _s: None)

    fake_signer = MagicMock()
    fake_signer.get_public_key.return_value = str(eb.AGENT_PUBKEY)
    seen_ops = []
    outcomes = []

    def fake_sign(tx_bytes, operation=None):
        seen_ops.append(operation)
        tx = VersionedTransaction.from_bytes(tx_bytes)
        return bytes(tx)

    fake_signer.sign_transaction.side_effect = fake_sign
    fake_signer.report_outcome.side_effect = lambda op_id, tx_b, out: outcomes.append((op_id, out))

    fake_bh = str(Hash.default())

    class _Resp:
        def __init__(self, payload):
            self._p = payload

        def json(self):
            return self._p

    def fake_post(url, json=None, timeout=None):
        m = (json or {}).get("method")
        if m == "getRecentPrioritizationFees":
            return _Resp({"result": [{"prioritizationFee": 2000}]})
        if m == "getLatestBlockhash":
            return _Resp({"result": {"value": {"blockhash": fake_bh, "lastValidBlockHeight": 999999}}})
        if m == "simulateTransaction":
            return _Resp({"result": {"value": {"err": None, "unitsConsumed": 5050}}})
        if m == "sendTransaction":
            return _Resp({"result": "FakeTxSig11111111111111111111111111111111111"})
        if m == "getSignatureStatuses":
            return _Resp({"result": {"value": [{"confirmationStatus": "confirmed", "err": None}]}})
        raise AssertionError(f"Unexpected RPC call: {m}")

    monkeypatch.setattr(eb.requests, "post", fake_post)
    monkeypatch.setattr("database.log_audit", lambda *a, **kw: None)
    monkeypatch.setattr("database.autonomy_kv_set", lambda *a, **kw: None)

    out = eb.execute_burn(10.0, signer=fake_signer, operation_id="op_burn_rs_1", estimated_usd=0.01)
    assert out["success"] is True
    assert len(seen_ops) == 1
    assert seen_ops[0].operation_type == "spl_burn_checked"
    assert str(eb.MINT_PUBKEY) in seen_ops[0].mints
    assert outcomes == [("op_burn_rs_1", "BROADCAST")]


def test_a01_check_limit_fails_closed_on_db_error(monkeypatch):
    import economic_core.spend as sp

    monkeypatch.setattr(sp, "get_db", lambda: (_ for _ in ()).throw(RuntimeError("db_locked")))
    res = sp.check_limit(0.01, sp.CATEGORY_TOOL)
    assert res["allowed"] is False
    assert "gate error" in res["reason"]


def test_a03_gateway_drops_operator_token_and_validates_cf_ip():
    from types import SimpleNamespace
    import scripts.public_gateway as pg

    assert "x-operator-token" in pg._DROP_REQUEST_HEADERS
    assert "x-api-key" in pg._DROP_REQUEST_HEADERS

    untrusted_handler = SimpleNamespace(
        client_address=("203.0.113.9", 54321),
        headers={"CF-Connecting-IP": "1.2.3.4"},
    )
    assert pg._client_ip(untrusted_handler) == "203.0.113.9"

    trusted_handler = SimpleNamespace(
        client_address=("127.0.0.1", 54321),
        headers={"CF-Connecting-IP": "1.2.3.4"},
    )
    assert pg._client_ip(trusted_handler) == "1.2.3.4"


def test_a04_airdrop_distribute_operator_only_and_not_in_public_gateway(monkeypatch):
    import api.routes_airdrop as ra
    import scripts.public_gateway as pg
    from security.auth import require_operator

    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", True)
    assert pg._allowed("POST", "/api/solana/airdrop/distribute") is False

    matching = [
        r for r in ra.router.routes
        if getattr(r, "path", None) == "/api/solana/airdrop/distribute"
        and "POST" in (getattr(r, "methods", None) or set())
    ]
    assert len(matching) == 1
    deps = [getattr(d, "dependency", None) for d in getattr(matching[0], "dependencies", [])]
    assert require_operator in deps


def test_a05_lightning_receipt_single_use_blocks_replay(tmp_path, monkeypatch):
    import os
    from contextlib import contextmanager
    import payment_service.lightning_receipts as lr

    db_file = str(tmp_path / "a05_ln.db")

    @contextmanager
    def _test_get_db():
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # Create legacy table without consumed_at to verify online schema migration
    with _test_get_db() as c:
        c.execute(
            """
            CREATE TABLE lightning_invoices (
                payment_hash TEXT PRIMARY KEY,
                amount_sats INTEGER NOT NULL,
                settled INTEGER NOT NULL DEFAULT 0,
                expires_at REAL NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        c.commit()

    monkeypatch.setattr(lr, "get_db", _test_get_db)
    with _test_get_db() as c:
        cur = c.cursor()
        lr.ensure_lightning_invoices_schema(cur)
        cols = {row["name"] for row in cur.execute("PRAGMA table_info(lightning_invoices)").fetchall()}
        assert "consumed_at" in cols

    pre = os.urandom(32).hex()
    ph = hashlib.sha256(bytes.fromhex(pre)).hexdigest()
    lr.register_lightning_invoice(ph, amount_sats=50000, settled=True, ttl_seconds=600)

    # First verification succeeds and consumes invoice atomically
    assert lr.verify_lightning_receipt({"preimage": pre, "payment_hash": ph}, 0.10) is True
    # Replays with dict or str fail closed
    assert lr.verify_lightning_receipt({"preimage": pre, "payment_hash": ph}, 0.10) is False
    assert lr.verify_lightning_receipt(pre, 0.10) is False
    # Re-registering same payment_hash cannot un-consume it
    lr.register_lightning_invoice(ph, amount_sats=50000, settled=True, ttl_seconds=600)
    assert lr.verify_lightning_receipt(pre, 0.10) is False

