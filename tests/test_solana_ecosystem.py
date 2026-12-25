"""Phase SIGHT-1 — Solana ecosystem sight tests (hermetic: stubbed fetch).

Covers: disabled flag is a no-op, snapshot parses the llama payload
(CEX excluded, top-by-TVL, categories, 7d movers), fetch failure degrades
fail-closed, observation persists to EPISODIC memory + audit.
"""
import time

import pytest

from config import config
from database import get_db, init_db, log_audit
import economic_core.solana_ecosystem as eco


def _llama_payload():
    return [
        {"name": "CEX Big", "category": "CEX", "chains": ["Solana"],
         "tvl": 1e10, "change_7d": 50.0},
        {"name": "Lido", "category": "Liquid Staking", "chains": ["Solana"],
         "tvl": 2.4e10, "change_7d": 2.3},
        {"name": "Kamino Lend", "category": "Lending", "chains": ["Solana"],
         "tvl": 1.3e9, "change_7d": 1.5},
        {"name": "HotGame", "category": "Gamified Mining",
         "chains": ["Solana"], "tvl": 2e6, "change_7d": 45.0},
        {"name": "Raydium AMM", "category": "Dexs", "chains": ["Solana"],
         "tvl": 1.1e9, "change_7d": 1.3},
        {"name": "Ethereum Thing", "category": "Dexs", "chains": ["Ethereum"],
         "tvl": 5e9, "change_7d": 10.0},
    ]


@pytest.fixture(autouse=True)
def _reset_db(monkeypatch):
    init_db()
    with get_db() as conn:
        for table in ["audit_logs", "agent_memory_v3", "solana_sight_state"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()
    monkeypatch.setattr(config, "SOLANA_SIGHT_ENABLED", False)
    monkeypatch.setattr(config, "SOLANA_SIGHT_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(eco, "_fetch_llama_protocols", lambda timeout=20.0: _llama_payload())
    yield


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "SOLANA_SIGHT_ENABLED", False)
    out = eco.run_ecosystem_safe("conway-01")
    assert out["skipped"] == "disabled"


def test_snapshot_excludes_cex_and_non_solana():
    snap = eco.collect_ecosystem_snapshot()
    names = [t["name"] for t in snap["top_by_tvl"]]
    assert "CEX Big" not in names
    assert "Ethereum Thing" not in names
    assert snap["native_count"] == 4
    assert snap["top_by_tvl"][0]["name"] == "Lido"
    assert "Gamified Mining" in snap["categories"]
    # 7d movers: only HotGame (>10%, TVL > $1M) qualifies among natives
    mover_names = [m["name"] for m in snap["movers_7d"]]
    assert mover_names == ["HotGame"]


def test_fetch_failure_fail_closed(monkeypatch):
    def _boom(timeout=20.0):
        return []
    monkeypatch.setattr(eco, "_fetch_llama_protocols", _boom)
    snap = eco.collect_ecosystem_snapshot()
    assert snap.get("error") == "llama_unavailable"
    # Observation still stores an honest (empty) record without raising.
    out = eco.store_ecosystem_observation(snap, "conway-01")
    assert out["memory_id"]


def test_observation_persists_memory_and_audit():
    snap = eco.collect_ecosystem_snapshot()
    out = eco.store_ecosystem_observation(snap, "conway-01")
    assert out["memory_id"]
    assert out["audited"] is True
    with get_db() as conn:
        mem = conn.execute(
            "SELECT COUNT(*) FROM agent_memory_v3 WHERE id=?",
            (out["memory_id"],),
        ).fetchone()
        aud = conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE log_type='SOLANA_SIGHT'"
        ).fetchone()
    assert mem[0] == 1
    assert aud[0] >= 1


def test_run_pipeline_completes(monkeypatch):
    monkeypatch.setattr(config, "SOLANA_SIGHT_ENABLED", True)
    out = eco.run_ecosystem_safe("conway-01")
    assert out["captured"] is True
    assert out["observed"] is True
    assert out["skipped"] == "completed"
    # Second run within cooldown skips.
    out2 = eco.run_ecosystem_safe("conway-01")
    assert out2["skipped"].startswith("cooldown")


def test_latest_snapshot_reads_sight_directly():
    """latest_ecosystem_snapshot returns the stored sight even when newer
    non-ecosystem memories (flood) exist after it."""
    snap = eco.collect_ecosystem_snapshot()
    eco.store_ecosystem_observation(snap, "conway-01")
    # Flood: insert a newer PROCEDURAL memory without the sight kind.
    from database import get_db
    from agent_core.memory import MemoryTier, store as memory_store

    memory_store(
        agent_id="conway-01",
        tier=MemoryTier.PROCEDURAL,
        content="reflection after sight",
        metadata={"kind": "SELF_REFLECTION", "x": 1},
    )
    got = eco.latest_ecosystem_snapshot("conway-01")
    assert got is not None
    assert got["native_count"] == snap["native_count"]
    assert got["top_by_tvl"][0]["name"] == snap["top_by_tvl"][0]["name"]


def test_latest_snapshot_none_when_empty():
    """No stored sight -> None (read-only, fail-closed)."""
    assert eco.latest_ecosystem_snapshot("conway-01") is None