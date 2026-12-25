"""Phase 6 senior architecture, DB retention, observability, and multi-stack hardening tests."""

from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import time

from fastapi.testclient import TestClient
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.transaction import VersionedTransaction


def test_item6_1_db_maintenance_uses_canonical_path_and_prunes_telemetry(tmp_path, monkeypatch):
    """db_maintenance resolves CONWAY_DB_PATH, prunes old telemetry, and preserves audit_logs."""
    from agent_core.db_maintenance import (
        _resolve_db_path,
        prune_telemetry_tables,
        run_full_maintenance,
    )

    tmp_db = str(tmp_path / "canon_maint.db")
    monkeypatch.setenv("CONWAY_DB_PATH", tmp_db)
    assert _resolve_db_path(None) == tmp_db

    now = time.time()
    conn = sqlite3.connect(tmp_db)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE runway_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, val REAL);")
    conn.execute("CREATE TABLE radar_sweeps (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL);")
    conn.execute("CREATE TABLE agent_memory_v3 (id TEXT PRIMARY KEY, expires_at REAL);")
    conn.execute(
        "CREATE TABLE audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, log_type TEXT, level TEXT, message TEXT, timestamp REAL, details TEXT, prev_hash TEXT, hash TEXT);"
    )
    for i in range(20):
        conn.execute("INSERT INTO runway_snapshots (val) VALUES (?)", (float(i),))
    for i in range(15):
        conn.execute("INSERT INTO radar_sweeps (ts) VALUES (?)", (now + i,))
    conn.execute("INSERT INTO agent_memory_v3 VALUES ('exp_1', ?)", (now - 60,))
    conn.execute("INSERT INTO agent_memory_v3 VALUES ('live_1', ?)", (now + 3600,))
    for i in range(5):
        conn.execute(
            "INSERT INTO audit_logs (log_type, level, message, timestamp, details, prev_hash, hash) VALUES ('TEST', 'INFO', 'ok', ?, '{}', '0', ?)",
            (now, f"h{i}"),
        )
    conn.commit()
    conn.close()

    pruned = prune_telemetry_tables(max_runway_rows=5, max_radar_rows=4, batch_size=100)
    assert pruned["expired_memory"] == 1
    assert pruned["runway_snapshots"] == 15
    assert pruned["radar_sweeps"] == 11

    conn = sqlite3.connect(tmp_db)
    try:
        remaining_runway = [r[0] for r in conn.execute("SELECT val FROM runway_snapshots ORDER BY rowid ASC").fetchall()]
        assert remaining_runway == [15.0, 16.0, 17.0, 18.0, 19.0]
        assert conn.execute("SELECT COUNT(*) FROM radar_sweeps").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 5
    finally:
        conn.close()

    summary = run_full_maintenance()
    assert summary["integrity_ok"] is True
    assert summary["checkpoint"]["success"] is True
    assert "pruned" in summary


def test_item6_2_telemetry_stale_flag_and_x402_funnel_metrics(monkeypatch):
    """Solana telemetry flags synthetic fallbacks as stale; x402 quotes and paid orders track funnel metrics."""
    import hashlib
    import api.routes_storefront_api as sf
    from config import config
    from database import get_db, init_db
    from main import app
    from monitoring.prometheus import get_x402_funnel_metrics
    from payment_service.lightning_receipts import (
        ensure_lightning_invoices_schema,
        register_lightning_invoice,
    )
    from payment_service.work_orders import ensure_work_orders_schema

    sf._TELEMETRY_CACHE.update({"data": None, "ts": 0.0})
    monkeypatch.setattr(sf, "_fetch_slot_sync", lambda _url: (_ for _ in ()).throw(TimeoutError("rpc down")))
    fallback_res = asyncio.run(sf.get_solana_telemetry())
    assert fallback_res["stale"] is True
    assert fallback_res["source"] == "rpc_unavailable"
    assert fallback_res["tps"] is None and fallback_res["epoch"] is None

    sf._TELEMETRY_CACHE.update({"data": None, "ts": 0.0})
    monkeypatch.setattr(sf, "_fetch_slot_sync", lambda _url: 987654321)
    monkeypatch.setattr(sf, "_fetch_network_metrics_sync", lambda _url: {"epoch": 700, "tps": 3000.0, "priority_fee": 10})
    live_res = asyncio.run(sf.get_solana_telemetry())
    assert live_res["stale"] is False
    assert live_res["source"] == "rpc_live"
    assert live_res["slot"] == 987654321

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

    before = get_x402_funnel_metrics()
    client = TestClient(app)
    r_402 = client.post("/api/x402/work", json={"request": "analyze SOL", "kind": "report"})
    assert r_402.status_code == 402

    preimage_bytes = secrets.token_bytes(32)
    register_lightning_invoice(hashlib.sha256(preimage_bytes).hexdigest(), amount_sats=100, settled=True, ttl_seconds=600)
    r_202 = client.post(
        "/api/x402/work",
        json={"request": "analyze SOL", "kind": "report"},
        headers={"X-Payment": preimage_bytes.hex(), "X-Order-Key": "q" * 40},
    )
    assert r_202.status_code == 202

    after = get_x402_funnel_metrics()
    assert after["quotes_402_issued"] >= before["quotes_402_issued"] + 1
    assert after["orders_paid"] >= before["orders_paid"] + 1
    assert after["by_rail"].get("lightning", 0) >= before["by_rail"].get("lightning", 0) + 1


def test_item6_3_unified_catalog_and_discover_ollama_loopback(monkeypatch):
    """unified_catalog_summary aggregates all commercial surfaces; discover_ollama_models uses _loopback_urlopen."""
    from api.routes_x402 import TARIFFS
    from agent_core import llm_adapter
    from product.plans import unified_catalog_summary

    cat = unified_catalog_summary()
    assert len(cat["saas_plans"]) >= 4
    assert cat["x402_tariffs"] == dict(TARIFFS)
    assert len(cat["marketplace_capabilities"]) >= 1

    class _FakeTagsResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, *_args):
            return json.dumps({"models": [{"name": "llama3.2:1b"}]}).encode("utf-8")

    monkeypatch.setattr(llm_adapter, "_loopback_urlopen", lambda req, timeout=None: _FakeTagsResp())
    models = llm_adapter.discover_ollama_models("http://127.0.0.1:11434")
    assert models == ["llama3.2:1b"]


def test_item6_4_cognitive_memory_filter_routes_work_without_fstring_sql():
    """GET /api/cognitive/memory supports filtered and unfiltered queries cleanly without f-string SQL."""
    from agent_core.memory import MemoryTier, store
    from database import init_db
    from main import app

    init_db()
    store("conway-01", MemoryTier.EPISODIC, "Phase 6 SQL static path check", confidence=0.9)

    client = TestClient(app)
    r_all = client.get("/api/cognitive/memory?limit=5")
    assert r_all.status_code == 200
    assert r_all.json()["total"] >= 1

    r_filtered = client.get("/api/cognitive/memory?tier=EPISODIC&limit=5")
    assert r_filtered.status_code == 200
    assert all(m["tier"] == "EPISODIC" for m in r_filtered.json()["memories"])


def test_item6_5_remote_signer_decodes_spl_approve_instructions():
    """describe_transaction must capture delegate targets and amounts for SPL Approve and ApproveChecked."""
    from security.remote_signer import describe_transaction

    signer = Keypair()
    token_prog = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
    src_ata = Pubkey.new_unique()
    delegate = Pubkey.new_unique()
    mint = Pubkey.new_unique()

    approve_ix = Instruction(
        token_prog,
        bytes([4]) + (999_000).to_bytes(8, "little"),
        [
            AccountMeta(src_ata, False, True),
            AccountMeta(delegate, False, False),
            AccountMeta(signer.pubkey(), True, False),
        ],
    )
    msg1 = MessageV0.try_compile(signer.pubkey(), [approve_ix], [], Hash.new_unique())
    tx1 = VersionedTransaction.populate(msg1, [signer.sign_message(bytes(msg1))])
    d1 = describe_transaction(bytes(tx1))
    assert str(delegate) in d1["destinations"]
    assert d1["amounts"].get("UNKNOWN") == 999_000

    approve_checked_ix = Instruction(
        token_prog,
        bytes([13]) + (555_000).to_bytes(8, "little") + bytes([6]),
        [
            AccountMeta(src_ata, False, True),
            AccountMeta(mint, False, False),
            AccountMeta(delegate, False, False),
            AccountMeta(signer.pubkey(), True, False),
        ],
    )
    msg2 = MessageV0.try_compile(signer.pubkey(), [approve_checked_ix], [], Hash.new_unique())
    tx2 = VersionedTransaction.populate(msg2, [signer.sign_message(bytes(msg2))])
    d2 = describe_transaction(bytes(tx2))
    assert str(mint) in d2["mints"]
    assert str(delegate) in d2["destinations"]
    assert d2["amounts"].get(str(mint)) == 555_000

