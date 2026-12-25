"""Security audit Phase 2 (Lote 3) regression & reproduction test suite."""

from __future__ import annotations

import ast
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def test_lote1_polish_burn_records_spend_and_uses_finalized_expiry(monkeypatch):
    from solders.hash import Hash
    from solders.transaction import VersionedTransaction
    import scripts.execute_onchain_burn as eb
    from guardrails import SecurityGuardrails
    import economic_core.spend as sp

    root = Path(__file__).resolve().parents[1]
    x402_src = (root / "api" / "routes_x402.py").read_text(encoding="utf-8")
    assert 'row["order_key_hash"] == key_digest(order_key)' not in x402_src

    burn_src = (root / "scripts" / "execute_onchain_burn.py").read_text(encoding="utf-8")
    assert '"getBlockHeight", "params": [{"commitment": "finalized"}]' in burn_src

    monkeypatch.setattr(
        SecurityGuardrails,
        "_limits_for",
        staticmethod(lambda agent_id="": ({"is_paused": False, "is_killed": False, "status": "ALIVE"}, 5.0, 3.0, 10.0)),
    )
    monkeypatch.setattr(sp, "check_limit", lambda amt, cat, **kw: {"allowed": True, "reason": "ok"})
    recorded = []
    monkeypatch.setattr(
        sp,
        "record_spend",
        lambda cat, amt, task_id="", agent_id="conway-01", metadata=None: recorded.append((cat, amt, task_id, metadata)),
    )
    monkeypatch.setattr(eb.time, "sleep", lambda _s: None)

    fake_signer = MagicMock()
    fake_signer.get_public_key.return_value = str(eb.AGENT_PUBKEY)
    fake_signer.sign_transaction.side_effect = lambda tx_bytes, operation=None: bytes(
        VersionedTransaction.from_bytes(tx_bytes)
    )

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
            return _Resp({"result": "FakeTxSigPolish1111111111111111111111111111"})
        if m == "getSignatureStatuses":
            return _Resp({"result": {"value": [{"confirmationStatus": "confirmed", "err": None}]}})
        raise AssertionError(f"Unexpected RPC call: {m}")

    monkeypatch.setattr(eb.requests, "post", fake_post)
    monkeypatch.setattr("database.log_audit", lambda *a, **kw: None)
    monkeypatch.setattr("database.autonomy_kv_set", lambda *a, **kw: None)

    out = eb.execute_burn(10.0, signer=fake_signer, operation_id="op_burn_polish_1", estimated_usd=0.02)
    assert out["success"] is True
    assert len(recorded) == 1
    assert recorded[0][0] == sp.CATEGORY_ONCHAIN_FEE
    assert recorded[0][1] == 0.02
    assert recorded[0][2] == "op_burn_polish_1"


def test_m03_audit_hash_chain_streams_batches_and_dynamic_mode(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import hashlib
    import audit.hash_chain as hc
    from config import config

    root = Path(__file__).resolve().parents[1]
    hc_src = (root / "audit" / "hash_chain.py").read_text(encoding="utf-8")
    assert "fetchall()" not in hc_src
    assert "fetchmany(" in hc_src

    db_file = str(tmp_path / "m03_audit.db")

    @contextmanager
    def _test_db():
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    with _test_db() as c:
        c.execute(
            """
            CREATE TABLE audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                log_type TEXT NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL,
                details_json TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                log_hash TEXT NOT NULL
            )
            """
        )
        prev = "GENESIS"
        for i in range(1, 6):
            ts = 1700000000.0 + i
            lt, lv, msg, det = f"EVT_{i}", "INFO", f"msg {i}", "{}"
            payload = f"{prev}|{lt}|{lv}|{msg}|{det}|{ts:.6f}"
            lh = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            c.execute(
                "INSERT INTO audit_logs (timestamp, log_type, level, message, details_json, previous_hash, log_hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ts, lt, lv, msg, det, prev, lh),
            )
            prev = lh
        c.commit()

    monkeypatch.setattr(hc, "get_db", _test_db)
    res = hc.verify_audit_chain(batch_size=2)
    assert res["ok"] is True
    assert res["count"] == 5
    assert res["first_hash"] and res["last_hash"]

    # Tamper with row 3
    with _test_db() as c:
        c.execute("UPDATE audit_logs SET message = 'tampered' WHERE id = 3")
        c.commit()
    bad = hc.verify_audit_chain(batch_size=2)
    assert bad["ok"] is False
    assert bad["broken_at"] == 3
    assert bad["count"] == 5

    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True, raising=False)
    b_main = hc.export_audit_bundle([])
    assert b_main["mode"] == "mainnet-autonomous"

    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False, raising=False)
    monkeypatch.setattr(config, "SIMULATION_MODE", True, raising=False)
    b_sim = hc.export_audit_bundle([])
    assert b_sim["mode"] == "mock-devnet-sim"


def test_m05_sql_identifier_allowlist_guard():
    import database
    import finance.signing as fs

    assert hasattr(database, "assert_sql_identifier")
    assert database.assert_sql_identifier("status", {"status", "energy"}) == "status"

    with pytest.raises(ValueError, match="Disallowed SQL identifier"):
        database.assert_sql_identifier("status = 1; DROP TABLE agents--", {"status", "energy"})

    with pytest.raises(ValueError, match="Disallowed SQL identifier"):
        database.assert_sql_identifier("unknown_col", {"status", "energy"})

    with pytest.raises(ValueError, match="Disallowed SQL identifier"):
        fs._set_state("op1", "BROADCAST", **{"bad_col; --": "x"})


def test_b01_b02_b04_gateway_cors_and_city_advanced_math(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import database
    import agent_core.skills.city_advanced_math as cam

    root = Path(__file__).resolve().parents[1]

    # B-01: no duplicate tuples in _ALLOWED_EXACT set literal in scripts/public_gateway.py
    pg_src = (root / "scripts" / "public_gateway.py").read_text(encoding="utf-8")
    tree = ast.parse(pg_src)
    allowed_exact_elts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "_ALLOWED_EXACT":
                    call = node.value
                    if isinstance(call, ast.Call) and call.args and isinstance(call.args[0], ast.Set):
                        for elt in call.args[0].elts:
                            allowed_exact_elts.append(ast.literal_eval(elt))
    assert len(allowed_exact_elts) > 20
    assert len(allowed_exact_elts) == len(set(allowed_exact_elts)), "Duplicate tuples in _ALLOWED_EXACT"
    assert "X-Operator-Token" in pg_src

    # B-02: no plain http://conwayagent.net or http://conwayai.net in main.py CORS
    main_src = (root / "main.py").read_text(encoding="utf-8")
    assert '"http://conwayagent.net"' not in main_src
    assert '"http://conwayai.net"' not in main_src
    assert '"https://conwayagent.net"' in main_src

    # B-04: unit coverage for agent_core/skills/city_advanced_math.py
    assert cam._wilson_lower_bound(0, 10) == 0.0
    w_lb = cam._wilson_lower_bound(8, 10)
    assert 0.4 < w_lb < 0.8

    hhi_empty = cam._compute_hhi_and_entropy([])
    assert hhi_empty["diversification_grade"] == "UNCONSTRUCTED_ZERO_FLOW"
    hhi_eq = cam._compute_hhi_and_entropy([10.0, 10.0, 10.0, 10.0])
    assert hhi_eq["hhi_0_1"] == 0.25
    assert hhi_eq["normalized_shannon_entropy_0_1"] == 1.0

    mc1 = cam._run_monte_carlo_90d(100.0, 0.5, 4, 30.0, 0.05, 25.0, 0.005, paths=50, horizon_days=30, seed=42)
    mc2 = cam._run_monte_carlo_90d(100.0, 0.5, 4, 30.0, 0.05, 25.0, 0.005, paths=50, horizon_days=30, seed=42)
    assert mc1 == mc2
    assert 0.0 <= mc1["survival_probability_90d_pct"] <= 100.0

    pr = cam._compute_price_elasticity_and_auction_reserve(6, 25.0)
    assert pr["recommended_dynamic_price_usd"] >= 25.0
    assert pr["optimal_p2p_auction_reserve_usd"] > 0.0

    kelly = cam._compute_fractional_kelly_guard()
    assert 0.0 <= kelly["quarter_kelly_safe_cap_pct"] <= 15.0

    pid = cam._compute_pid_urban_controller(70.0, 85.0, 65.0)
    assert pid["error_e"] == 15.0
    assert "recommended_control_mode" in pid

    db_file = str(tmp_path / "b04_math.db")

    @contextmanager
    def _math_db():
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    monkeypatch.setattr(database, "get_db", _math_db)
    props = cam.score_community_proposals_quant({"quorum_votes": 2})
    assert props["total_proposals"] == 0
    sim = cam.run_heavy_city_simulations_quant({"paths": 100, "starting_cash_usd": 50.0})
    assert "monte_carlo_90d" in sim and "kelly_treasury_guard" in sim
