"""
agent_core/self_knowledge.py
=============================
Phase LEARN-3 — Self-Knowledge: the agent LEARNS ABOUT ITSELF and its own
system, continuously, from its real observed state (read-only).

Safety contract (hard — mirrors self_improve.py / lesson_skills.py):
  - READ-ONLY over finance: the ONLY wallet call is agent_wallet.get_balances()
    which is documented read-only (never signs, never broadcasts).
  - No shell/exec/eval, no network writes, no signing, no broadcast.
  - Learns DATA, never CODE: observations are structured JSON memory entries;
    no policy, key, wallet or balance can be mutated from here.
  - Fail-closed: every failure path degrades to a deterministic, honest
    result dict; exceptions never escape into the autonomy loop.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Optional

from config import config
from database import get_db, log_audit
from agent_core.memory import MemoryTier, store as memory_store

logger = logging.getLogger("agent_core.self_knowledge")

_STATE_TABLE = """
CREATE TABLE IF NOT EXISTS self_knowledge_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
)
"""

_SNAPSHOT_KINDS = ("system_snapshot", "self_observation", "behavior_summary")


def _state_get(key: str, default: str = "") -> str:
    try:
        with get_db() as conn:
            conn.execute(_STATE_TABLE)
            row = conn.execute(
                "SELECT value FROM self_knowledge_state WHERE key = ?", (key,)
            ).fetchone()
        return row[0] if row else default
    except Exception:
        return default


def _state_set(key: str, value: str) -> None:
    try:
        with get_db() as conn:
            conn.execute(_STATE_TABLE)
            conn.execute(
                "INSERT INTO self_knowledge_state (key, value, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, time.time()),
            )
            conn.commit()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


# ─── 1. System snapshot (PURE READ-ONLY) ─────────────────────────────────


def capture_system_snapshot(
    agent_id: str = "conway-01", window_seconds: float = 86400.0
) -> Dict[str, Any]:
    """Consolidate the agent's current observable state. NEVER raises."""
    snapshot: Dict[str, Any] = {
        "captured_at": time.time(),
        "network": getattr(config, "NETWORK", "?"),
        "simulation_mode": bool(getattr(config, "SIMULATION_MODE", False)),
        "wallet": {"sol": None, "usdc": None, "source": "unread"},
        "agent_state": {},
        "audit": {"total_recent": 0, "ok": 0, "warn": 0, "error": 0,
                  "types": [], "recent_log_hash": None},
        "inventory": {"memories": 0, "lessons": 0},
        "city_management": {},
        "subsystems": [
            "autonomy_loop",
            "conway_city_3d_plots_auctions",
            "x402_merchant_checkouts",
            "aac402_digital_notary",
            "cri_2pl_irt_benchmark",
            "monero_p2pool_energy",
            "telegram_community_bot",
            "city_quant_math_engine",
            "mainnet_readiness_gate",
            "prediction_ctf_shadow_scanner",
            "prediction_maker_paper_sim",
        ],
        "prediction_shadow": {"mode": "SHADOW_READ_ONLY", "live_execution": False, "cycles": 0},
    }
    # -- Wallet (READ-ONLY: get_balances never signs/broadcasts) ----------
    try:
        from wallet import agent_wallet
        sol, usdc = agent_wallet.get_balances(agent_id)
        snapshot["wallet"] = {
            "sol": round(float(sol or 0.0), 6),
            "usdc": round(float(usdc or 0.0), 4),
            "source": "onchain" if (float(sol or 0.0) or float(usdc or 0.0)) else "rpc_unread",
        }
    except Exception as exc:  # noqa: BLE001 — fail-closed, honest
        snapshot["wallet"]["source"] = f"unread: {exc.__class__.__name__}"

    # -- Agent persisted state ---------------------------------------------
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT agent_name, status, energy, total_spent, total_revenue, "
                "is_paused, is_killed, updated_at FROM agent_state "
                "WHERE LOWER(agent_name) = LOWER(?) OR id = 1 ORDER BY id ASC LIMIT 1",
                (agent_id,),
            ).fetchone()
            if row:
                snapshot["agent_state"] = {
                    "status": row["status"],
                    "energy": row["energy"],
                    "total_spent": row["total_spent"],
                    "total_revenue": row["total_revenue"],
                    "is_paused": bool(row["is_paused"]),
                    "is_killed": bool(row["is_killed"]),
                }
    except Exception as exc:  # noqa: BLE001
        logger.warning("self-knowledge agent_state read failed: %s", exc)

    # -- Recent hash-chained audit trail (success AND failure) -------------
    try:
        since = time.time() - max(60.0, float(window_seconds))
        with get_db() as conn:
            rows = conn.execute(
                "SELECT log_type, level, log_hash FROM audit_logs "
                "WHERE timestamp >= ? ORDER BY timestamp DESC, id DESC LIMIT 200",
                (since,),
            ).fetchall()
        counts = {"ok": 0, "warn": 0, "error": 0}
        types = {}
        latest_hash = None
        for log_type, level, log_hash in rows:
            lvl = str(level or "").upper()
            if lvl in ("WARN", "WARNING"):
                counts["warn"] += 1
            elif lvl in ("ERROR", "CRITICAL"):
                counts["error"] += 1
            else:
                counts["ok"] += 1
            types[str(log_type)] = types.get(str(log_type), 0) + 1
            if latest_hash is None and log_hash:
                latest_hash = log_hash
        snapshot["audit"] = {
            "total_recent": len(rows),
            "ok": counts["ok"],
            "warn": counts["warn"],
            "error": counts["error"],
            "types": sorted(types.items(), key=lambda kv: -kv[1])[:8],
            "recent_log_hash": latest_hash,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("self-knowledge audit read failed: %s", exc)

    # -- Inventory: what has the agent learned so far ----------------------
    try:
        with get_db() as conn:
            try:
                mem = conn.execute(
                    "SELECT COUNT(*) FROM agent_memory_v3 WHERE agent_id = ?", (agent_id,)
                ).fetchone()
                snapshot["inventory"]["memories"] = int(mem[0] or 0)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            try:
                les = conn.execute("SELECT COUNT(*) FROM lessons").fetchone()
                snapshot["inventory"]["lessons"] = int(les[0] or 0)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("self-knowledge inventory read failed: %s", exc)

    # -- Conway Sovereign City Quantitative Self-Audit (read-only) ---------
    try:
        from agent_core.skills.city_quant_skills import compute_city_quantitative_report

        rep = compute_city_quantitative_report()
        h = rep.get("city_health") or {}
        cf = rep.get("cash_flow_usd") or {}
        ue = rep.get("unit_economics") or {}
        eff = rep.get("low_fee_efficiency") or {}
        levers = rep.get("actionable_levers") or []

        curr_score = float(h.get("score_0_100", 0.0))
        prev_raw = _state_get("last_city_health_score", "")
        prev_score = float(prev_raw) if prev_raw else None
        delta = round(curr_score - prev_score, 2) if prev_score is not None else 0.0
        if prev_score is None:
            trend = "BASELINE"
        elif delta > 0.05:
            trend = "IMPROVED"
        elif delta < -0.05:
            trend = "REGRESSED"
        else:
            trend = "STAGNANT"

        agenda_items = [
            f"P{lv.get('priority', 1)}:{lv.get('lever')} ({lv.get('math_reason')})"
            for lv in levers[:3]
        ]
        snapshot["city_management"] = {
            "motto": rep.get("motto", "Com cálculos pesados eu resolvo"),
            "health_score": curr_score,
            "previous_score": prev_score,
            "delta_score": delta,
            "trend": trend,
            "grade": h.get("grade", "UNKNOWN"),
            "verdict": h.get("management_verdict", "UNKNOWN"),
            "next_milestone": h.get("next_milestone_score", 25.0),
            "gap_to_milestone": h.get("gap_to_next_milestone", 0.0),
            "occupied_plots": ue.get("occupied_plots", 0),
            "net_city_revenue_usd": cf.get("net_city_revenue_usd", 0.0),
            "fee_savings_vs_cards_pct": eff.get("cost_reduction_pct", 0.0),
            "agenda": agenda_items,
        }
    except Exception as exc:  # noqa: BLE001 — fail-closed
        logger.debug("self-knowledge city_management read failed: %s", exc)

    # -- Polymarket CTF Shadow Telemetry & Paper Maker Sim (read-only) -----
    try:
        from pathlib import Path
        from skills.finance.prediction_arb_scanner import simulate_maker_parity_from_logs

        shadow_log = Path(__file__).resolve().parents[1] / "data" / "prediction_arb_shadow.jsonl"
        if shadow_log.is_file():
            sim = simulate_maker_parity_from_logs(shadow_log)
            cycles = 0
            taker_hits = 0
            maker_cycles = 0
            with shadow_log.open("r", encoding="utf-8") as fh:
                for line in fh:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        rec = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict):
                        cycles += 1
                        if int(rec.get("net_profitable_taker") or 0) > 0:
                            taker_hits += 1
                        if int(rec.get("maker_opportunities") or 0) > 0:
                            maker_cycles += 1
            snapshot["prediction_shadow"] = {
                "mode": "SHADOW_READ_ONLY",
                "live_execution": False,
                "cycles": cycles,
                "taker_net_hits": taker_hits,
                "maker_opp_cycles": maker_cycles,
                "maker_sim_windows_entered": sim["windows_entered"],
                "maker_sim_both_filled": sim["both_filled"],
                "maker_sim_one_leg_stranded": sim["one_leg_stranded"],
                "maker_sim_locked_profit_usd": sim["locked_merge_profit_usd"],
            }
    except Exception as exc:  # noqa: BLE001 — fail-closed
        logger.debug("self-knowledge prediction_shadow read failed: %s", exc)

    return snapshot


# ─── 2. Persist the observation (memory + audit) ─────────────────────────


def store_self_observation(
    snapshot: Dict[str, Any],
    agent_id: str = "conway-01",
    kind: str = "system_snapshot",
) -> Dict[str, Any]:
    """Persist a self-observation: EPISODIC memory + hash-chained AUDIT.

    kind must be one of _SNAPSHOT_KINDS. Returns {"memory_id", "audited"}.
    Fail-closed: any error returns the partial result without raising.
    """
    if kind not in _SNAPSHOT_KINDS:
        kind = "system_snapshot"
    city_m = snapshot.get("city_management") or {}
    city_note = ""
    if city_m:
        city_note = (
            f" City health={city_m.get('health_score', 0.0)}/100 "
            f"(trend={city_m.get('trend', 'BASELINE')}, delta={city_m.get('delta_score', 0.0):+.2f}, "
            f"target={city_m.get('next_milestone', 25.0)})."
        )
    pred_s = snapshot.get("prediction_shadow") or {}
    pred_note = ""
    if int(pred_s.get("cycles") or 0) > 0:
        pred_note = (
            f" Polymarket shadow(READ_ONLY, live_exec=False): cycles={pred_s.get('cycles')}, "
            f"taker_net={pred_s.get('taker_net_hits', 0)}, "
            f"maker_sim=({pred_s.get('maker_sim_both_filled', 0)} both / "
            f"{pred_s.get('maker_sim_one_leg_stranded', 0)} stranded)."
        )
    summary_note = (
        "Self-knowledge: relay on-chain, "
        f"{snapshot.get('audit', {}).get('ok', 0)} ok / "
        f"{snapshot.get('audit', {}).get('warn', 0)} warn / "
        f"{snapshot.get('audit', {}).get('error', 0)} errors in the window; "
        f"{snapshot.get('inventory', {}).get('lessons', 0)} lessons stored."
        f"{city_note}"
        f"{pred_note}"
    )
    mem_id = memory_store(
        agent_id=agent_id,
        tier=MemoryTier.EPISODIC,
        content=summary_note,
        metadata={
            "kind": kind,
            "network": snapshot.get("network"),
            "simulation_mode": snapshot.get("simulation_mode"),
            "wallet_sol": snapshot.get("wallet", {}).get("sol"),
            "wallet_usdc": snapshot.get("wallet", {}).get("usdc"),
            "source": snapshot.get("wallet", {}).get("source"),
            "audit_error_count": snapshot.get("audit", {}).get("error"),
            "audit_recent_hash": snapshot.get("audit", {}).get("recent_log_hash"),
            "lessons_count": snapshot.get("inventory", {}).get("lessons"),
            "captured_at": snapshot.get("captured_at"),
        },
    )
    out: Dict[str, Any] = {"memory_id": mem_id, "audited": False,
                           "kind": kind, "summary": summary_note}
    try:
        log_audit(
            "SELF_KNOWLEDGE", "INFO",
            f"Self-knowledge snapshot ({kind}): {summary_note}",
            {"kind": kind, "wallet": snapshot.get("wallet"),
             "audit_window": snapshot.get("audit", {}).get("total_recent"),
             "memory_id": mem_id},
        )
        out["audited"] = True
    except Exception as exc:  # noqa: BLE001
        logger.warning("self-knowledge audit write failed: %s", exc)
    return out


# ─── 3. Learning: turn observed Deltas into durable lessons ─────────────


def derive_behavior_lesson(
    snapshot: Dict[str, Any], agent_id: str = "conway-01"
) -> Dict[str, Any]:
    """From the snapshot, write ONE declarative lesson (data, never code).

    Uses the Phase 40 lesson API (lesson_skills.store_lesson) so the lesson
    cites REAL audit log hashes as provenance. Only materializes when the
    agent actually observed a meaningful signal (errors, state, activity).
    """
    audit = snapshot.get("audit", {})
    recent_hash = audit.get("recent_log_hash")
    errors = int(audit.get("error", 0) or 0)
    warns = int(audit.get("warn", 0) or 0)
    total = int(audit.get("total_recent", 0) or 0)

    if total <= 0 or not recent_hash:
        return {"state": "skipped", "reason": "no_recent_audit_signal"}
    if errors == 0 and warns == 0:
        return {"state": "skipped", "reason": "healthy_window_no_lesson"}

    lesson_name = "observe_own_system"
    if errors > warns:
        summary = (
            f"Self-observation: the audit trail showed {errors} ERROR level "
            f"entries vs {warns} warnings in the last window. I must keep "
            f"operating within my caps and re-read the trail before acting."
        )
    else:
        summary = (
            f"Self-observation: {warns} warnings and {errors} errors occurred "
            f"recently. I reflect before acting and do not exceed my caps."
        )
    try:
        # System-originated lesson: the validated store_lesson handler, called
        # directly (the LLM tool boundary enforces the per-tool policy, L-4).
        from agent_core.skills.lesson_skills import store_lesson_internal

        result = store_lesson_internal(lesson_name, summary[:480], [recent_hash])
        if isinstance(result, dict) and result.get("status") in ("STORED", "ALREADY_STORED"):
            result["kind"] = "lesson"
            return result
        return {"state": "skipped", "reason": f"store_lesson_reply: {result}"}
    except Exception as exc:  # noqa: BLE001 — grounded provenance required
        return {"state": "skipped",
                "reason": f"lesson_materialization_failed: {exc.__class__.__name__}"}


# ─── 4. Safe entry point: interval-gated, never raises ───────────────────


def run_self_knowledge_safe(agent_id: str = "conway-01") -> Dict[str, Any]:
    """Full pipeline, fail-closed end to end. Never raises.

    Interval gate: at most one capture+observe per
    SELF_KNOWLEDGE_INTERVAL_SECONDS (persisted in DB so restarts respect it).
    """
    out: Dict[str, Any] = {
        "captured": False, "observed": False, "lesson": {"state": "skipped"},
        "skipped": None, "reason": "",
    }
    try:
        if not getattr(config, "SELF_KNOWLEDGE_ENABLED", False):
            out["skipped"] = "disabled"
            return out
        interval = max(300.0, float(getattr(
            config, "SELF_KNOWLEDGE_INTERVAL_SECONDS", 3600.0)))
        last = float(_state_get("last_run_ts", "0") or 0)
        now = time.time()
        if now - last < interval:
            out["skipped"] = f"cooldown ({int(interval - (now - last))}s left)"
            return out

        snapshot = capture_system_snapshot(agent_id)
        out["snapshot"] = snapshot
        out["captured"] = True

        observed = store_self_observation(snapshot, agent_id, "system_snapshot")
        out["observed"] = bool(observed.get("memory_id"))
        out["memory_id"] = observed.get("memory_id")

        lesson = derive_behavior_lesson(snapshot, agent_id)
        out["lesson"] = lesson

        # Persist City Health score & live management agenda for continuous evolution
        city_m = snapshot.get("city_management") or {}
        if city_m and "health_score" in city_m:
            _state_set("last_city_health_score", str(city_m["health_score"]))
            _state_set(
                "city_management_agenda",
                json.dumps(
                    {
                        "score": city_m.get("health_score"),
                        "trend": city_m.get("trend"),
                        "delta": city_m.get("delta_score"),
                        "next_milestone": city_m.get("next_milestone"),
                        "agenda": city_m.get("agenda") or [],
                        "updated_at": now,
                    },
                    ensure_ascii=False,
                ),
            )

        _state_set("last_run_ts", str(now))
        out["skipped"] = "completed"
    except Exception as exc:  # noqa: BLE001 — fail-closed hard
        logger.warning("self-knowledge loop failed (non-fatal): %s", exc)
        out["reason"] = f"{exc.__class__.__name__}: {exc}"
        out["skipped"] = "error"
    return out