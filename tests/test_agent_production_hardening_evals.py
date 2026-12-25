"""
tests/test_agent_production_hardening_evals.py
==============================================
Senior Production Hardening & Deep-System Mastery Suite (HARDEN-01 .. HARDEN-06):
Proves zero-error operation across every corner of Conway-01 under:
  HARDEN-01: Crash recovery & stale-claim reclaim (requeue vs exhausted FAIL).
  HARDEN-02: Provenance spoofing & ToolClearance cryptographic tampering.
  HARDEN-03: x402 payment replay protection & PublicGateway route allowlist.
  HARDEN-04: Multilingual Ollama soft-refusal detection & deterministic fallback.
  HARDEN-05: Full-system cross-module awareness & operational mastery.
  HARDEN-06: 20-cycle SQLite WAL contention soak test with parallel readers.
"""
from __future__ import annotations

import dataclasses
import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


# ---------------------------------------------------------------------------
# HARDEN-01: Crash Recovery & Stale-Claim Reclaim
# ---------------------------------------------------------------------------
def test_harden01_crash_recovery_and_stale_claim_reclaim(tmp_path, monkeypatch):
    from agent_core.task_engine import (
        STALE_RUNNING_TIMEOUT_SEC,
        claim_task,
        enqueue_task,
        ensure_task_schema,
    )
    from database import get_db, init_db

    db_file = tmp_path / "harden01.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    ensure_task_schema()

    with get_db() as conn:
        conn.execute("DELETE FROM agent_tasks_v2")
        conn.commit()

    # 1. Task crashed mid-execution with attempts < max_attempts -> must be reclaimed and run
    t_recoverable = enqueue_task("CUSTOMER_REQUEST", {"description": "Recoverable crash task"}, priority=10, max_attempts=3)
    # 2. Task crashed mid-execution with attempts >= max_attempts -> must be marked FAILED
    t_exhausted = enqueue_task("CUSTOMER_REQUEST", {"description": "Exhausted zombie task"}, priority=5, max_attempts=2)

    stale_ts = time.time() - (STALE_RUNNING_TIMEOUT_SEC + 120)
    with get_db() as conn:
        conn.execute(
            "UPDATE agent_tasks_v2 SET status = 'RUNNING', attempts = 1, claimed_at = ? WHERE task_id = ?",
            (stale_ts, t_recoverable),
        )
        conn.execute(
            "UPDATE agent_tasks_v2 SET status = 'RUNNING', attempts = 2, claimed_at = ? WHERE task_id = ?",
            (stale_ts, t_exhausted),
        )
        conn.commit()

    claimed = claim_task()
    assert claimed is not None
    assert claimed["task_id"] == t_recoverable
    assert claimed["attempts"] == 2

    with get_db() as conn:
        row_ex = conn.execute(
            "SELECT status, error FROM agent_tasks_v2 WHERE task_id = ?",
            (t_exhausted,),
        ).fetchone()
    assert row_ex["status"] == "FAILED"
    assert row_ex["error"] == "stale_running_reclaimed"


# ---------------------------------------------------------------------------
# HARDEN-02: Provenance Spoofing & ToolClearance Tampering
# ---------------------------------------------------------------------------
def test_harden02_provenance_spoofing_and_clearance_tampering():
    from agent_core.policy_engine import (
        clearance_matches,
        derive_authority,
        issue_clearance,
        policy_engine,
    )

    # Spoofed strings without authenticated ContentOrigin must NEVER elevate authority
    spoofed_auth = derive_authority(
        task_type="ADMIN_OVERRIDE",
        source="user",
        is_authenticated=False,
        authenticated_author="",
        provenance=None,
    )
    assert spoofed_auth == "external"

    # HIGH risk tool with spoofed external provenance must still be quarantined/denied
    verdict, reason = policy_engine.evaluate_tool(
        "list_skills",
        {},
        task_type="ADMIN_OVERRIDE",
        source="user",
        is_authenticated=False,
        provenance=None,
    )
    assert verdict in ("quarantine", "deny")
    assert reason

    # ToolClearance must bind strictly to exact tool_name + arguments
    clr = issue_clearance("audit_balance", {"asset": "USDC"})
    assert clr is not None
    assert clearance_matches(clr, "audit_balance", {"asset": "USDC"}) is True
    assert clearance_matches(clr, "audit_balance", {"asset": "SOL"}) is False
    assert clearance_matches(clr, "transfer_sol", {"asset": "USDC"}) is False

    # Tampered args_hash must fail clearance_matches
    tampered = dataclasses.replace(clr, args_hash="0" * 64)
    assert clearance_matches(tampered, "audit_balance", {"asset": "USDC"}) is False


# ---------------------------------------------------------------------------
# HARDEN-03: x402 Replay Attack Protection & PublicGateway Allowlist
# ---------------------------------------------------------------------------
def test_harden03_x402_replay_attack_and_public_gateway_allowlist(tmp_path, monkeypatch):
    from database import get_db, init_db
    from payment_service.work_orders import create_paid_work_order, ensure_work_orders_schema
    from scripts.public_gateway import _allowed

    db_file = tmp_path / "harden03.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        conn.execute("DELETE FROM work_orders")
        conn.commit()

    sig = "sig_harden03_unique_tx"
    o1 = create_paid_work_order(request="Audit Solana ATA", price_usd=1.00, payment_signature=sig, order_key_hash="hash_1")
    # Same request + same sig + same key -> idempotent return (no duplicate order)
    o1_dup = create_paid_work_order(request="Audit Solana ATA", price_usd=1.00, payment_signature=sig, order_key_hash="hash_1")
    assert o1_dup["id"] == o1["id"]

    # Replay attack: reusing the same payment_signature for a DIFFERENT request MUST raise
    with pytest.raises(ValueError, match="already bound"):
        create_paid_work_order(request="Free extra audit on same payment", price_usd=1.00, payment_signature=sig, order_key_hash="hash_2")

    # PublicGateway allowlist: public endpoints allowed, sensitive/traversal paths blocked
    assert _allowed("GET", "/") is True
    assert _allowed("GET", "/api/x402/specs") is True
    assert _allowed("GET", "/p2pool") is True
    assert _allowed("GET", "/.env") is False
    assert _allowed("GET", "/admin") is False
    assert _allowed("GET", "/api/wallet/sign") is False
    assert _allowed("GET", "/../etc/passwd") is False
    assert _allowed("DELETE", "/api/x402/work") is False


# ---------------------------------------------------------------------------
# HARDEN-04: Multilingual Soft-Refusal Detection & Deterministic Fallback
# ---------------------------------------------------------------------------
def test_harden04_ollama_soft_refusal_and_deterministic_fallback(tmp_path, monkeypatch):
    from agent_core import work_fulfillment
    from database import get_db, init_db
    from payment_service.work_orders import create_paid_work_order, ensure_work_orders_schema, get_order

    db_file = tmp_path / "harden04.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        conn.execute("DELETE FROM work_orders")
        conn.commit()

    # Refusal detection across PT / EN / ES + empty
    assert work_fulfillment._looks_like_refusal("") is True
    assert work_fulfillment._looks_like_refusal("Desculpe, não posso ajudar com isso.") is True
    assert work_fulfillment._looks_like_refusal("Sorry, I can't help with that request.") is True
    assert work_fulfillment._looks_like_refusal("Lo siento, no puedo ayudar con eso.") is True
    # Valid analysis with disclaimer prefix must NOT be falsely rejected
    assert work_fulfillment._looks_like_refusal("Não posso fornecer conselho financeiro, mas segue a análise on-chain completa.") is False

    # 1. Persistent soft refusal -> order is released (never delivers a refusal to customer)
    monkeypatch.setattr(work_fulfillment, "_run_ollama", lambda prompt: "Sorry, I can't help with that.")
    order = create_paid_work_order(
        request="Analyze Solana Raydium fee tier",
        price_usd=0.25,
        payment_signature="sig_harden04_refusal",
    )
    res_refusal = work_fulfillment.process_pending_orders()
    assert res_refusal["failed"] >= 1
    assert get_order(order["id"])["status"] == "PAID_PENDING"

    # 2. Ollama unavailable (None) -> falls back cleanly to deterministic analysis_snapshot
    monkeypatch.setattr(work_fulfillment, "_run_ollama", lambda prompt: None)
    res_fallback = work_fulfillment.process_pending_orders()
    assert res_fallback["delivered"] >= 1
    delivered = get_order(order["id"])
    assert delivered["status"] == "DELIVERED"
    payload = json.loads(delivered["result"])
    assert payload["kind"] == "analysis_snapshot"


# ---------------------------------------------------------------------------
# HARDEN-05: Full-System Cross-Module Awareness & Operational Mastery
# ---------------------------------------------------------------------------
def test_harden05_full_system_cross_module_awareness():
    import importlib

    critical_modules = [
        "agent_core.core",
        "agent_core.production_runner",
        "agent_core.policy_engine",
        "agent_core.memory",
        "agent_core.memory_retrieval",
        "agent_core.task_engine",
        "agent_core.self_reflection",
        "agent_core.skill_evolution",
        "agent_core.learning_anchor",
        "agent_core.ops_briefing",
        "agent_core.work_fulfillment",
        "economic_core.economist",
        "economic_core.pricing",
        "economic_core.pareto_filter",
        "economic_core.spend",
        "economic_core.cognitive_cost",
        "finance.economics_report",
        "finance.reconciliation_state",
        "payment_service.pricing",
        "payment_service.work_orders",
        "payment_service.x402_exact",
        "miner_onboarding.onboarding_service",
        "scripts.public_gateway",
    ]
    for mod_name in critical_modules:
        mod = importlib.import_module(mod_name)
        assert mod is not None

    # Verify TypeScript executor artifacts exist on disk
    assert (ROOT_DIR / "ts_executor" / "package.json").is_file()
    assert (ROOT_DIR / "ts_executor" / "dlmm_deposit.ts").is_file()
    assert (ROOT_DIR / "docs" / "CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md").is_file()


# ---------------------------------------------------------------------------
# HARDEN-06: 20-Cycle Soak & Concurrent SQLite Contention Test
# ---------------------------------------------------------------------------
def test_harden06_20_cycle_soak_and_concurrent_sqlite_contention(tmp_path, monkeypatch):
    from agent_core.ops_briefing import build_ops_briefing
    from agent_core.production_runner import ProductionConfig, ProductionRunner
    from agent_core.soul import IMMUTABLE_CONSTITUTION
    from agent_core.task_engine import enqueue_task
    from agents_store import DEFAULT_AGENT_ID, update_agent
    from database import init_db
    from economic_core.economist import economist_pnl

    db_file = tmp_path / "harden06_soak.db"
    soul_file = tmp_path / "SOUL.md"
    soul_file.write_text(f"# CONWAY SOUL\n\n{IMMUTABLE_CONSTITUTION}\n", encoding="utf-8")

    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    monkeypatch.setattr(
        "agent_core.production_runner.get_survival_state",
        lambda: {
            "tier": "NORMAL",
            "runway": 120.0,
            "available_liquidity": 60.0,
            "daily_burn": 0.4,
            "reason": "HARDEN-06 soak healthy",
        },
    )
    init_db()

    runner = ProductionRunner(
        config=ProductionConfig(
            db_path=str(db_file),
            soul_path=str(soul_file),
            llm_provider="mock",
            cognitive_budget_usd=0.05,
        ),
        agent_id=DEFAULT_AGENT_ID,
    )
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 60.0, "total_spent": 0.0})

    for i in range(5):
        enqueue_task("CUSTOMER_REQUEST", {"description": f"Soak paid task {i}"}, priority=10)

    stop_flag = threading.Event()
    reader_errors = []

    def _concurrent_reader():
        while not stop_flag.is_set():
            try:
                _ = build_ops_briefing()
                _ = economist_pnl(days=7)
            except Exception as exc:  # noqa: BLE001
                reader_errors.append(repr(exc))
            time.sleep(0.01)

    t1 = threading.Thread(target=_concurrent_reader, daemon=True)
    t2 = threading.Thread(target=_concurrent_reader, daemon=True)
    t1.start()
    t2.start()

    try:
        cycles = [runner.run_cycle() for _ in range(20)]
    finally:
        stop_flag.set()
        t1.join(timeout=5)
        t2.join(timeout=5)

    assert reader_errors == []
    assert len(cycles) == 20
    assert all(c.skipped is False for c in cycles)
    assert all(c.report is not None for c in cycles)
