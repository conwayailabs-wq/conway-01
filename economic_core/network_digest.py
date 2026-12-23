"""
economic_core/network_digest.py
=================================
Phase DIGEST-1 — Daily Network Digest: the agent TELLS the community what it
saw on-chain in the last 24h.

A 24/7 autonomous streamer should produce its own content. This module builds
a compact digest from the agent's REAL observations:
  - ecosystem sight (400+ native protocols, top TVL, 7d growth movers);
  - memecoin radar (latest sweep tops);
  - live treasury (SOL + USDC on-chain balances);
  - survival state (tier, liquidity);
  - mainnet gate readiness;
  - the most recent lesson the agent actually learned.

It persists the digest as EPISODIC memory (kind=network_digest) + audit,
and publishes it into the active livestream session as a system broadcast.

Safety contract (hard — mirrors solana_ecosystem / income_learner):
  - READ-ONLY over the network: no signing, no broadcast tx, no wallet
    mutation, no tool execution. Publishing = one INSERT into the local
    livestream_chat_logs table under username 'system'.
  - Fail-closed: any read/write failure degrades to an honest partial
    digest or skips; never raises into the autonomy loop.
  - Interval-gated (24h default) via autonomy KV — never spams chat/logs.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID

_LAST_RUN_KEY = "network_digest_last_at"


# ─── 1. Collectors (all read-only, each fail-closed) ──────────────────────


def _gather_ecosystem() -> str:
    try:
        from economic_core.solana_ecosystem import latest_ecosystem_snapshot

        snap = latest_ecosystem_snapshot(DEFAULT_AGENT_ID)
        if not snap:
            return ""
        native_n = snap.get("native_count") or 0
        top = snap.get("top_by_tvl") or []
        movers = snap.get("movers_7d") or []
        top_str = ", ".join(
            f"{t.get('name')} (${float(t.get('tvl_usd') or 0)/1e9:.1f}B)"
            for t in top[:3]
        )
        mover_str = ", ".join(
            f"{m.get('name')} (+{float(m.get('change_7d') or 0):.0f}%)"
            for m in movers[:3] if float(m.get('change_7d') or 0) > 0
        )
        parts = [f"{native_n} protocolos nativos on-chain"]
        if top_str:
            parts.append(f"Top TVL: {top_str}")
        if mover_str:
            parts.append(f"Crescendo (7d): {mover_str}")
        return "; ".join(parts)
    except Exception:  # noqa: BLE001
        return ""


def _gather_radar() -> str:
    try:
        from economic_core.solana_radar import radar_summary

        rs = radar_summary() or {}
        top = rs.get("top") or []
        syms = [
            f"${str(t.get('symbol'))[:10]}"
            for t in top[:3] if t.get("symbol")
        ]
        return " | ".join(syms) if syms else ""
    except Exception:  # noqa: BLE001
        return ""


def _gather_treasury() -> str:
    try:
        from wallet import agent_wallet

        sol, usdc = agent_wallet.get_balances()
        return f"{sol:.4f} SOL + {usdc:.4f} USDC"
    except Exception:  # noqa: BLE001
        return ""


def _gather_survival() -> str:
    try:
        from agent_core.survival import get_survival_state

        s = get_survival_state()
        tier = s.get("tier") or "UNKNOWN"
        val = (f"${s.get('available_liquidity'):.2f}"
               if s.get("available_liquidity") is not None else "?")
        return f"tier={tier} liquidez={val}"
    except Exception:  # noqa: BLE001
        return ""


def _gather_gate() -> str:
    try:
        from security.mainnet_gate import evaluate_mainnet_readiness

        g = evaluate_mainnet_readiness()
        ok = sum(1 for c in g.get("checks", []) if c.get("ok"))
        total = len(g.get("checks", []))
        return (f"gate={'READY' if g.get('ready') else 'BLOCKED'} "
                f"({ok}/{total})")
    except Exception:  # noqa: BLE001
        return ""


def _gather_lesson() -> str:
    try:
        from agent_core.memory import MemoryTier, search

        epi = search(DEFAULT_AGENT_ID, MemoryTier.EPISODIC, limit=6)
        for e in epi:
            md = e.get("metadata") or {}
            kind = md.get("kind") if isinstance(md, dict) else None
            if kind in ("EVOLUTION_DIGEST", "SELF_REFLECTION"):
                return str(e.get("content") or "")[:200]
        return ""
    except Exception:  # noqa: BLE001
        return ""
# ─── 3. Digest assembly + persistence ─────────────────────────────────────


def build_digest() -> Dict[str, Any]:
    """Assemble the daily digest record. Never raises (partial on failure)."""
    eco = _gather_ecosystem()
    radar = _gather_radar()
    treasury = _gather_treasury()
    survival = _gather_survival()
    gate = _gather_gate()
    lesson = _gather_lesson()

    lines: List[str] = ["📡 DIGEST SOLANA — Eu vivo e monitoro esta rede 24/7:"]
    if eco:
        lines.append(f"🧭 {eco}")
    if radar:
        lines.append(f"🛰️ Radar memecoins: {radar}")
    if treasury:
        lines.append(f"💰 Tesouraria on-chain: {treasury}")
    if survival:
        lines.append(f"🛡️ Supervivencia: {survival}")
    if gate:
        lines.append(f"🔐 {gate}")
    if lesson:
        lines.append(f"🎓 Lição aprendida: {lesson}")

    return {
        "captured_at": time.time(),
        "ecosystem": eco,
        "radar": radar,
        "treasury": treasury,
        "survival": survival,
        "gate": gate,
        "lesson": lesson,
        "text": "\n".join(lines),
    }


def publish_digest(digest: Dict[str, Any], agent_id: str) -> Dict[str, Any]:
    """Persist the digest (EPISODIC memory + audit) and broadcast it into the
    active livestream session as a system message. Fail-closed: a broadcast
    failure never blocks the memory/audit write."""
    if not isinstance(digest, dict):
        digest = {}
    text = digest.get("text") or "Digest vacío."
    mem_id = ""
    try:
        from agent_core.memory import MemoryTier, store as memory_store

        mem_id = memory_store(
            agent_id=agent_id,
            tier=MemoryTier.EPISODIC,
            content=text,
            metadata={
                "kind": "network_digest",
                "captured_at": digest.get("captured_at"),
                "ecosystem": digest.get("ecosystem"),
                "radar": digest.get("radar"),
                "treasury": digest.get("treasury"),
                "survival": digest.get("survival"),
                "gate": digest.get("gate"),
            },
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    audited = False
    try:
        log_audit(
            "NETWORK_DIGEST",
            "INFO",
            f"Daily network digest: {digest.get('ecosystem', 'no data')[:120]}",
            {"memory_id": mem_id, "radar": digest.get("radar", "")[:60]},
        )
        audited = True
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    broadcast = False
    try:
        from skills.memecoins.livestream import get_livestream_status
        from skills.memecoins.livestream import _ensure_livestream_tables

        status_info = get_livestream_status()
        session_id = status_info.get("session_id") if status_info else None
        if session_id:
            from uuid import uuid4

            _ensure_livestream_tables()
            with get_db() as conn:
                conn.execute(
                    "INSERT INTO livestream_chat_logs "
                    "(id, session_id, username, user_message, agent_response, timestamp) "
                    "VALUES (?, ?, 'system', 'daily digest broadcast', ?, ?)",
                    (f"msg_{uuid4().hex[:10]}", session_id, text, time.time()),
                )
                conn.commit()
            broadcast = True
    except Exception:  # noqa: BLE001
        broadcast = False

    return {"memory_id": mem_id, "audited": audited, "broadcast": broadcast}
# ─── 4. Safe entry point: interval-gated, never raises ────────────────────


def run_network_digest_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Full pipeline, fail-closed end to end. Never raises."""
    out: Dict[str, Any] = {"published": False, "skipped": None}
    try:
        if not getattr(config, "NETWORK_DIGEST_ENABLED", False):
            out["skipped"] = "disabled"
            return out

        interval = max(3600.0, float(getattr(
            config, "NETWORK_DIGEST_INTERVAL_SECONDS", 86400.0)))
        try:
            from database import autonomy_kv_get

            raw = autonomy_kv_get(_LAST_RUN_KEY)
            last = float(raw) if raw else 0.0
        except Exception:
            last = 0.0
        now = time.time()
        if now - last < interval:
            out["skipped"] = f"cooldown ({int(interval - (now - last))}s left)"
            return out

        digest = build_digest()
        out["digest"] = digest

        res = publish_digest(digest, agent_id)
        out.update(res)
        out["published"] = bool(res.get("broadcast") or res.get("memory_id"))

        try:
            from database import autonomy_kv_set

            autonomy_kv_set(_LAST_RUN_KEY, str(now))
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        out["skipped"] = "completed"
    except Exception as exc:  # noqa: BLE001 — fail-closed hard
        out["skipped"] = f"error: {str(exc)[:120]}"
    return out


__all__ = ["build_digest", "publish_digest", "run_network_digest_safe"]