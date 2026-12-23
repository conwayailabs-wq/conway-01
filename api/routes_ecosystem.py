"""
Phase SIGHT endpoints — Solana Ecosystem Sight: agent sees the WHOLE network.

Lazy imports: solana_ecosystem import delayed to route-call time so a failed
DeFiLlama dependency never prevents the server from starting.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from config import config
from security.auth import require_operator

router = APIRouter()


@router.get("/api/ecosystem/snapshot")
def get_ecosystem_snapshot(_auth: None = Depends(require_operator)):  # audit M4: external fetch + memory write
    """Snapshot do ecossistema on-chain Solana via DeFiLlama.

    Captura: top protocolos nativos por TVL, distribuicao por categoria,
    e os maiores movimentadores em 7 dias. Persiste como memoria EPISODIC.
    """
    import time
    from agents_store import DEFAULT_AGENT_ID
    from economic_core.solana_ecosystem import (
        collect_ecosystem_snapshot,
        store_ecosystem_observation,
    )
    snap = collect_ecosystem_snapshot()
    observed = store_ecosystem_observation(snap, agent_id=DEFAULT_AGENT_ID)
    return {
        "ok": True,
        "snapshot": snap,
        "persisted": bool(observed.get("memory_id")),
        "memory_id": observed.get("memory_id"),
        "summary": observed.get("summary"),
    }


@router.get("/api/ecosystem/force")
def force_ecosystem_capture(_auth: None = Depends(require_operator)):  # audit M4: external fetch + memory write
    """Forca captura agnostic do cooldown. Uso: teste/debug/operador.

    Mesmo fail-closed: nunca levanta, nunca gasta gas, nunca move dinheiro.
    """
    from agents_store import DEFAULT_AGENT_ID
    from economic_core.solana_ecosystem import run_ecosystem_safe
    return run_ecosystem_safe(DEFAULT_AGENT_ID)


@router.get("/api/ecosystem/health")
def get_ecosystem_health():
    """Health da visao do ecossistema: ultimo sucesso, contagem, fonte.

    Leitura do estado persistido pelo proprio loop de visao.
    """
    import math
    import time
    try:
        from database import get_db
        with get_db() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS solana_sight_state ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
                "updated_at REAL NOT NULL)")
            row = conn.execute(
                "SELECT value FROM solana_sight_state "
                "WHERE key='last_run_ts'").fetchone()
            raw_lr = float(row[0]) if row else 0.0
            last_run = raw_lr if (math.isfinite(raw_lr) and raw_lr > 0) else 0.0
        return {
            "ok": True,
            "enabled": bool(getattr(config, "SOLANA_SIGHT_ENABLED", False)),
            "interval_seconds": float(getattr(
                config, "SOLANA_SIGHT_INTERVAL_SECONDS", 21600.0)),
            "last_run_ts": last_run,
            "last_run_ago_seconds": round(time.time() - last_run, 2)
                if last_run else None,
            "source": "defillama",
        }
    except Exception:
        return {"ok": False, "error": "ecosystem_health_unavailable", "enabled": False}
