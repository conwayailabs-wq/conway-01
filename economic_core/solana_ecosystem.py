"""
economic_core/solana_ecosystem.py
=================================
Phase SIGHT-1 — Solana Ecosystem Sight: the agent SEES the whole network
it lives in. Not just memecoins (the radar's job) — the entire on-chain
economy: DEXs, lending, liquid staking, RWA, derivatives, bridges,
launchpads, prediction markets, gamified mining (on-chain games).

Data source: DeFiLlama public API (free, no key, read-only). CEXs are
excluded — the agent lives ON-CHAIN, exchanges are not network protocols.

What it does
------------
  1. collect_ecosystem_snapshot : top Solana-native protocols by TVL,
     category distribution, and 7d-growth movers (TVL > $1M, +10%/week).
  2. store_ecosystem_observation: persists the snapshot as EPISODIC memory
     (kind=solana_ecosystem) so the LEARN-2 ops briefing injects it into
     every cognitive turn — the agent decides with the full network map.
  3. run_ecosystem_safe         : interval-gated, fail-closed loop entry.

Safety contract (hard — mirrors self_knowledge / income_learner):
  - READ-ONLY: outbound GET to a public stats API only. No signing, no
    broadcast, no wallet access, no money movement, no tool execution.
  - Data, never code: observations cannot mutate policy.
  - Fail-closed: any fetch/parse failure degrades to an honest result;
    never raises into the autonomy loop.
  - This is SIGHT, not ACTION: acting on an opportunity still goes through
    the existing gates (radar, trading engine stage-only, guardrails caps).
"""
from __future__ import annotations

import json
import logging
import math
import time
import urllib.request
from typing import Any, Dict, List, Optional

from config import config
from database import get_db, log_audit
from agent_core.memory import MemoryTier, store as memory_store

logger = logging.getLogger("economic_core.solana_ecosystem")

_LLAMA_URL = "https://api.llama.fi/protocols"
_MAX_LLAMA_BYTES = 16 * 1024 * 1024
_EXCLUDE_CATEGORIES = {"CEX"}  # not on-chain network protocols
_TOP_N = 15
_GROWTH_MIN_TVL_USD = 1e6
_GROWTH_MIN_PCT = 10.0
_TOP_MOVERS_N = 8


def _finite_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _fetch_llama_protocols(timeout: float = 20.0) -> List[Dict[str, Any]]:
    """GET the public DeFiLlama protocol registry. Fail-closed -> []."""
    try:
        req = urllib.request.Request(
            _LLAMA_URL,
            headers={"User-Agent": "conway-agent/1.0 (read-only sight)"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(_MAX_LLAMA_BYTES).decode("utf-8"))
        return data if isinstance(data, list) else []
    except Exception as exc:  # noqa: BLE001 — fail-closed
        logger.warning("llama fetch failed (non-fatal): %s", exc)
        return []


def collect_ecosystem_snapshot() -> Dict[str, Any]:
    """Snapshot the Solana on-chain economy. NEVER raises.

    Returns: top native protocols by TVL, category distribution, 7d movers.
    """
    snap: Dict[str, Any] = {
        "captured_at": time.time(),
        "source": "defillama",
        "native_count": 0,
        "top_by_tvl": [],
        "categories": {},
        "movers_7d": [],
    }
    protocols = _fetch_llama_protocols()
    if not protocols:
        snap["error"] = "llama_unavailable"
        return snap
    try:
        native = [
            p for p in protocols
            if isinstance(p, dict)
            and any(c == "Solana" for c in (p.get("chains") or []))
            and str(p.get("category") or "Other") not in _EXCLUDE_CATEGORIES
        ]
        snap["native_count"] = len(native)
        native.sort(key=lambda p: _finite_float(p.get("tvl"), 0.0), reverse=True)

        top: List[Dict[str, Any]] = []
        cats: Dict[str, int] = {}
        for p in native:
            cat = str(p.get("category") or "Other")
            cats[cat] = cats.get(cat, 0) + 1
            if len(top) < _TOP_N:
                top.append({
                    "name": str(p.get("name") or "?")[:24],
                    "category": cat[:20],
                    "tvl_usd": round(_finite_float(p.get("tvl"), 0.0)),
                    "change_7d": round(_finite_float(p.get("change_7d"), 0.0), 2),
                })
        snap["top_by_tvl"] = top
        snap["categories"] = dict(sorted(
            cats.items(), key=lambda kv: -kv[1])[:16])

        movers = [
            p for p in native
            if _finite_float(p.get("tvl"), 0.0) >= _GROWTH_MIN_TVL_USD
            and _finite_float(p.get("change_7d"), 0.0) > _GROWTH_MIN_PCT
        ]
        movers.sort(key=lambda p: _finite_float(p.get("change_7d"), 0.0), reverse=True)
        snap["movers_7d"] = [
            {
                "name": str(p.get("name") or "?")[:24],
                "category": str(p.get("category") or "?")[:20],
                "tvl_usd": round(_finite_float(p.get("tvl"), 0.0)),
                "change_7d": round(_finite_float(p.get("change_7d"), 0.0), 2),
            }
            for p in movers[:_TOP_MOVERS_N]
        ]
    except Exception as exc:  # noqa: BLE001 — fail-closed
        snap["error"] = f"parse: {exc.__class__.__name__}"
        logger.warning("ecosystem parse failed (non-fatal): %s", exc)
    return snap


# ─── 2. Persist: EPISODIC memory + audit ──────────────────────────────────


def store_ecosystem_observation(
    snap: Dict[str, Any], agent_id: str = "conway-01"
) -> Dict[str, Any]:
    """Persist the ecosystem sight as EPISODIC memory + audit. Fail-closed."""
    top = snap.get("top_by_tvl") or []
    movers = snap.get("movers_7d") or []
    native_n = snap.get("native_count") or 0
    top3 = ", ".join(f"{t['name']} (${t['tvl_usd']/1e6:.0f}M)" for t in top[:3])
    mover_str = ", ".join(
        f"{m['name']} (+{m['change_7d']:.0f}%)" for m in movers[:3])
    summary = (
        f"Solana sight: {native_n} native on-chain protocols. Top: {top3}. "
        + (f"7d movers: {mover_str}." if movers else "No big 7d movers.")
    )
    mem_id = memory_store(
        agent_id=agent_id,
        tier=MemoryTier.EPISODIC,
        content=summary,
        metadata={
            "kind": "solana_ecosystem",
            "native_count": native_n,
            "top_by_tvl": top,
            "movers_7d": movers,
            "categories": snap.get("categories"),
            "captured_at": snap.get("captured_at"),
        },
    )
    out: Dict[str, Any] = {"memory_id": mem_id, "summary": summary,
                           "audited": False}
    try:
        log_audit(
            "SOLANA_SIGHT", "INFO",
            f"Ecosystem sight: {summary}",
            {"native_count": native_n, "movers": len(movers),
             "memory_id": mem_id},
        )
        out["audited"] = True
    except Exception as exc:  # noqa: BLE001
        logger.warning("ecosystem audit write failed: %s", exc)
    return out


# ─── 2b. Read back: latest stored snapshot (robust vs memory flood) ──────────


def latest_ecosystem_snapshot(agent_id: str = "conway-01") -> Optional[Dict[str, Any]]:
    """Return the most recent stored ecosystem sight, or None.

    The autonomy loop writes reflection/turn memories at high frequency, so a
    generic EPISODIC search (even limit=40) can bury the 6h snapshot under
    hundreds of newer rows. This queries directly for kind=solana_ecosystem
    metadata instead. Read-only, fail-closed -> None.
    """
    try:
        import json as _json
        from database import get_db

        with get_db() as conn:
            row = conn.execute(
                "SELECT metadata_json, created_at FROM agent_memory_v3 "
                "WHERE agent_id=? AND metadata_json LIKE '%solana_ecosystem%' "
                "ORDER BY created_at DESC LIMIT 1",
                (agent_id,),
            ).fetchone()
        if not row:
            return None
        md = _json.loads(row[0] or "{}")
        if not isinstance(md, dict) or md.get("kind") != "solana_ecosystem":
            return None
        return {
            "native_count": md.get("native_count") or 0,
            "top_by_tvl": md.get("top_by_tvl") or [],
            "movers_7d": md.get("movers_7d") or [],
            "categories": md.get("categories") or {},
            "captured_at": md.get("captured_at") or row[1],
        }
    except Exception:  # noqa: BLE001 — read-only fail-closed
        return None


# ─── 3. Safe entry point: interval-gated, never raises ────────────────────


def run_ecosystem_safe(agent_id: str = "conway-01") -> Dict[str, Any]:
    """Full pipeline, fail-closed end to end. Never raises."""
    out: Dict[str, Any] = {"captured": False, "observed": False,
                           "skipped": None}
    try:
        if not getattr(config, "SOLANA_SIGHT_ENABLED", False):
            out["skipped"] = "disabled"
            return out
        interval = max(1800.0, float(getattr(
            config, "SOLANA_SIGHT_INTERVAL_SECONDS", 21600.0)))
        try:
            with get_db() as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS solana_sight_state ("
                    "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
                    "updated_at REAL NOT NULL)")
                row = conn.execute(
                    "SELECT value FROM solana_sight_state "
                    "WHERE key='last_run_ts'").fetchone()
            last = float(row[0]) if row else 0.0
        except Exception:
            last = 0.0
        now = time.time()
        if now - last < interval:
            out["skipped"] = f"cooldown ({int(interval - (now - last))}s left)"
            return out

        snap = collect_ecosystem_snapshot()
        out["captured"] = not snap.get("error")
        out["snapshot"] = snap

        observed = store_ecosystem_observation(snap, agent_id)
        out["observed"] = bool(observed.get("memory_id"))
        out["memory_id"] = observed.get("memory_id")

        try:
            with get_db() as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS solana_sight_state ("
                    "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
                    "updated_at REAL NOT NULL)")
                conn.execute(
                    "INSERT INTO solana_sight_state (key, value, updated_at) "
                    "VALUES ('last_run_ts', ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                    "updated_at=excluded.updated_at",
                    (str(now), now))
                conn.commit()
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        out["skipped"] = "completed"
    except Exception as exc:  # noqa: BLE001 — fail-closed hard
        logger.warning("ecosystem sight failed (non-fatal): %s", exc)
        out["skipped"] = "error"
    return out