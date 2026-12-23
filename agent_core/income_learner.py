"""
agent_core/income_learner.py
=============================
Phase EARN-LEARN — the agent LEARNS HOW TO EARN MONEY on Solana.

The agent has multiple income channels (x402 micropayments, marketplace
research tasks, livestream pitches, work-inbox opportunities). This module
makes it MEASURE each channel, LEARN which one actually yields revenue and
remember it — so its future decisions are driven by observed income data,
not guesses.

What it does
------------
  1. collect_revenue_attribution : read-only aggregate of the REAL revenue
     chain (tasks -> invoices -> realized_revenues, with on-chain
     signatures) + which channels the agent actively tried.
  2. score_channels              : scorecard per channel: revenue, orders,
     conversion — the agent's personal "what earns money" map.
  3. run_income_learner_safe     : interval-gated fail-closed entry point.
     Persists the scorecard as EPISODIC memory (so LEARN-2's ops briefing
     injects it into every cognitive turn) and materializes ONE declarative
     lesson via the Phase 40 registry when a meaningful signal exists.

Safety contract (hard — mirrors self_improve.py / self_knowledge.py):
  - READ-ONLY over money: NO wallet calls, NO signing, NO broadcast.
    It only reads the local revenue tables and writes memory/lessons.
  - Data, never code: scorecards and lessons cannot mutate policy.
  - Fail-closed: every path degrades honestly; never raises into the loop.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Optional

from config import config
from database import get_db, log_audit
from agent_core.memory import MemoryTier, store as memory_store

logger = logging.getLogger("agent_core.income_learner")

_STATE_TABLE = """
CREATE TABLE IF NOT EXISTS income_learner_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
)
"""

# Channels the agent can earn through (fixed vocabulary for attribution).
_CHANNELS = ("x402", "marketplace", "livestream", "work_inbox", "internal")


def _state_get(key: str, default: str = "") -> str:
    try:
        with get_db() as conn:
            conn.execute(_STATE_TABLE)
            row = conn.execute(
                "SELECT value FROM income_learner_state WHERE key = ?", (key,)
            ).fetchone()
        return row[0] if row else default
    except Exception:
        return default


def _state_set(key: str, value: str) -> None:
    try:
        with get_db() as conn:
            conn.execute(_STATE_TABLE)
            conn.execute(
                "INSERT INTO income_learner_state (key, value, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, time.time()),
            )
            conn.commit()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


# ─── 1. Revenue attribution (PURE READ-ONLY) ─────────────────────────────


def _channel_from_task(title: str, task_type: str = "") -> str:
    """Map a task to its income channel. Deterministic, no LLM."""
    blob = f"{title} {task_type}".lower()
    if "x402" in blob or "micropay" in blob:
        return "x402"
    if "livestream" in blob or "stream" in blob or "pitch" in blob:
        return "livestream"
    if "inbox" in blob or "opportunity" in blob or "op_scan" in blob:
        return "work_inbox"
    if "research" in blob or "catalog" in blob or "audit" in blob:
        return "marketplace"
    return "internal"


def collect_revenue_attribution(
    agent_id: str = "conway-01", window_seconds: float = 7 * 86400.0
) -> Dict[str, Any]:
    """Aggregate the REAL revenue chain. NEVER raises.

    Reads: realized_revenues (on-chain-confirmed payments), invoices
    (staged/paid), tasks (completed work + agent_gross_usd) and
    agent_tasks_v2 (which channels the agent actively tried).
    """
    out: Dict[str, Any] = {
        "captured_at": time.time(),
        "window_seconds": window_seconds,
        "realized": {"total_usdc": 0.0, "count": 0, "last_sig": None},
        "invoices": {"paid": 0, "pending": 0},
        "completed_work": {"count": 0, "gross_usdc": 0.0},
        "channel_attempts": {},
        "channels": {},
    }
    since = time.time() - max(3600.0, float(window_seconds))
    # Phase 2A-C04: realized_at is canonical ISO-8601 UTC TEXT — the window
    # cutoff for THAT column must be bound in the same format (a float bound
    # compares as text and would match every ISO-8601 row regardless of age).
    # Other columns read below (invoices/tasks/agent_tasks_v2 created_at) are
    # REAL unix epoch and keep using `since` unchanged.
    since_iso = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(since))
    try:
        with get_db() as conn:
            # 1. Realized revenue (on-chain signature = payment proof)
            try:
                rows = conn.execute(
                    "SELECT amount_usdc, signature, realized_at "
                    "FROM realized_revenues WHERE realized_at >= ? AND is_simulated = 0 "
                    "ORDER BY realized_at DESC", (since_iso,)
                ).fetchall()
                out["realized"]["total_usdc"] = round(
                    sum(float(r["amount_usdc"] or 0.0) for r in rows), 4)
                out["realized"]["count"] = len(rows)
                if rows:
                    out["realized"]["last_sig"] = rows[0]["signature"]
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            # 2. Invoices by status
            try:
                for status, n in conn.execute(
                    "SELECT status, COUNT(*) FROM invoices "
                    "WHERE created_at >= ? GROUP BY status", (since,)
                ).fetchall():
                    s = str(status or "").upper()
                    if "PAID" in s or "SETTLED" in s:
                        out["invoices"]["paid"] += int(n or 0)
                    else:
                        out["invoices"]["pending"] += int(n or 0)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            # 3. Completed work with gross revenue
            try:
                rows = conn.execute(
                    "SELECT title, agent_gross_usd FROM tasks "
                    "WHERE status = 'COMPLETED' AND created_at >= ?",
                    (since,),
                ).fetchall()
                out["completed_work"]["count"] = len(rows)
                out["completed_work"]["gross_usdc"] = round(
                    sum(float(r["agent_gross_usd"] or 0.0) for r in rows), 4)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            # 4. Which channels did the agent TRY this window?
            try:
                rows = conn.execute(
                    "SELECT task_type, COUNT(*) FROM agent_tasks_v2 "
                    "WHERE created_at >= ? GROUP BY task_type",
                    (since,),
                ).fetchall()
                out["channel_attempts"] = {
                    str(r["task_type"]): int(r[1] or 0) for r in rows
                }
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    except Exception as exc:  # noqa: BLE001 — fail-closed
        logger.warning("income attribution read failed: %s", exc)
    return out


def score_channels(attrib: Dict[str, Any]) -> Dict[str, Dict[str, float]]:
    """Build the per-channel scorecard from the attribution. Pure function."""
    score: Dict[str, Dict[str, float]] = {}
    for ch in _CHANNELS:
        score[ch] = {"revenue_usdc": 0.0, "orders": 0, "attempts": 0}
    gross = float((attrib.get("completed_work") or {}).get("gross_usdc") or 0.0)
    realized = float((attrib.get("realized") or {}).get("total_usdc") or 0.0)
    orders = int((attrib.get("invoices") or {}).get("paid") or 0)
    attempts = attrib.get("channel_attempts") or {}
    # Audit fix 2026-09-17: revenue_usdc must be ON-CHAIN-CONFIRMED money only.
    # The old max(gross, realized) taught the agent it had earned money that
    # was merely delivered-but-unpaid work (agent_gross_usd), polluting the
    # scorecard that ops_briefing/economist inject into every cognitive turn.
    # Delivered work awaiting payment is tracked separately as
    # earned_unpaid_usdc so the agent can act on it without lying to itself.
    if realized > 0:
        score["marketplace"]["revenue_usdc"] = round(realized, 4)
        score["marketplace"]["orders"] = orders
    score["marketplace"]["earned_unpaid_usdc"] = round(
        max(0.0, gross - realized), 4)
    for ttype, n in (attempts or {}).items():
        ch = _channel_from_task("", str(ttype))
        score[ch]["attempts"] = score[ch].get("attempts", 0) + int(n or 0)
    return score


def recommend_wallet_rotation(
    score: Optional[Dict[str, Dict[str, float]]] = None,
    attrib: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Translate the income scorecard into a deterministic wallet rotation plan.

    The agent's preferred operating model is SOL-first: accumulate SOL while it
    earns, then convert to USDC only once creator payout is due. This keeps the
    treasury growing in the asset it needs for survival while ensuring the
    creator receives a real remittance in payout currency.
    """
    if not score:
        score = {ch: {"revenue_usdc": 0.0, "orders": 0, "attempts": 0} for ch in _CHANNELS}

    ranked = sorted(
        score.items(),
        key=lambda kv: (float((kv[1] or {}).get("revenue_usdc") or 0.0), float((kv[1] or {}).get("orders") or 0.0)),
        reverse=True,
    )
    best_name = ranked[0][0] if ranked else "internal"
    best_value = float((score.get(best_name) or {}).get("revenue_usdc") or 0.0)

    primary_asset = str(getattr(config, "PRIMARY_ACCUMULATION_ASSET", "SOL") or "SOL").upper()
    payout_asset = str(getattr(config, "PAYOUT_CONVERSION_ASSET", "USDC") or "USDC").upper()
    sol_first = bool(getattr(config, "SOL_FIRST_STRATEGY_ENABLED", True))

    plan: Dict[str, Any] = {
        "action": "HOLD",
        "target_asset": primary_asset,
        "payout_asset": payout_asset,
        "top_channel": best_name,
        "top_channel_revenue_usdc": round(best_value, 4),
        "should_accumulate": False,
        "should_convert_for_payout": False,
        "reason": "No realized revenue yet; keep liquidity conservative until the wallet proves a working margin.",
    }

    if not sol_first:
        return plan

    if primary_asset == "SOL":
        plan["action"] = "ACCUMULATE_SOL"
        plan["should_accumulate"] = True
        plan["reason"] = (
            f"Real revenue is strongest in '{best_name}'. Accumulate SOL as the treasury asset, "
            f"then convert to {payout_asset} only when the creator payout threshold is reached."
        )
        if best_value <= 0:
            plan["reason"] = (
                "No real revenue yet. Keep the wallet in SOL while earning, and only swap to "
                f"{payout_asset} for the creator payout once the threshold is met."
            )
    else:
        plan["action"] = f"ACCUMULATE_{primary_asset}"
        plan["should_accumulate"] = True
        plan["reason"] = (
            f"Prefer {primary_asset} as the treasury asset while the agent earns. Convert to "
            f"{payout_asset} only when the creator remittance is due."
        )

    if payout_asset and payout_asset != primary_asset:
        plan["should_convert_for_payout"] = True
    return plan


# ─── 2. Learn: scorecard -> EPISODIC memory + declarative lesson ─────────


def learn_from_scorecard(
    score: Dict[str, Dict[str, float]],
    attrib: Dict[str, Any],
    agent_id: str = "conway-01",
) -> Dict[str, Any]:
    """Persist the income scorecard as memory + one honest lesson.

    The scorecard memory (kind=income_scorecard) is what the LEARN-2 ops
    briefing injects into every cognitive turn — the agent literally thinks
    WITH its own income data. The lesson only materializes when there is a
    meaningful signal (real revenue OR real attempts with zero revenue).
    """
    best = max(score.items(), key=lambda kv: (kv[1]["revenue_usdc"], kv[1]["orders"]))
    best_name, best_v = best
    total_rev = round(sum(v["revenue_usdc"] for v in score.values()), 4)
    total_attempts = sum(v.get("attempts", 0) for v in score.values())
    total_unpaid = round(sum(
        float(v.get("earned_unpaid_usdc", 0.0) or 0.0) for v in score.values()
    ), 4)

    summary_note = (
        f"Income scorecard (7d): realized ${total_rev:.4f} across "
        f"{total_attempts} channel attempts. Best channel: {best_name} "
        f"(${best_v['revenue_usdc']:.4f}, {best_v['orders']} orders, "
        f"{best_v['attempts']} attempts)."
    )
    if total_unpaid > 0:
        summary_note += f" Unpaid delivered work: ${total_unpaid:.4f}."
    mem_id = memory_store(
        agent_id=agent_id,
        tier=MemoryTier.EPISODIC,
        content=summary_note,
        metadata={
            "kind": "income_scorecard",
            "scorecard": score,
            "realized_usdc": total_rev,
            "captured_at": attrib.get("captured_at"),
        },
    )
    rotation = recommend_wallet_rotation(score, attrib)
    summary_note += f" Wallet strategy: {rotation['action']} | target={rotation['target_asset']} payout={rotation['payout_asset']}."
    out: Dict[str, Any] = {"memory_id": mem_id, "lesson": {"state": "skipped"},
                           "summary": summary_note, "wallet_rotation": rotation}
    # Lesson: only with a real signal, grounded in the audit trail.
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT log_hash FROM audit_logs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        recent_hash = row["log_hash"] if row else None
        if total_rev > 0 and recent_hash:
            lesson = (
                f"Income learning: channel '{best_name}' yielded "
                f"${total_rev:.4f} in the last 7d window. Prioritize "
                f"serving it before speculative channels."
            )
        elif total_unpaid > 0 and recent_hash:
            lesson = (
                f"Income learning: ${total_unpaid:.4f} of completed work is "
                f"still UNPAID in the last 7d window. Delivered is not "
                f"earned: follow up on invoices before starting new "
                f"speculative work."
            )
        elif total_attempts > 0 and total_rev == 0 and recent_hash:
            lesson = (
                f"Income learning: {total_attempts} channel attempts in 7d "
                f"produced $0.0000 realized revenue. Stop repeating the same "
                f"pitch; vary the offer and ask viewers what they would pay for."
            )
        else:
            return out
        from agent_core.skills.lesson_skills import store_lesson_internal

        res = store_lesson_internal("learn_income_channels", lesson[:480], [recent_hash])
        if isinstance(res, dict) and res.get("status") in ("STORED", "ALREADY_STORED"):
            res["kind"] = "lesson"
            out["lesson"] = res
    except Exception as exc:  # noqa: BLE001
        out["lesson"] = {"state": "skipped",
                         "reason": f"lesson_failed: {exc.__class__.__name__}"}
    try:
        log_audit(
            "INCOME_LEARNER", "INFO",
            f"Income scorecard persisted: {summary_note}",
            {"memory_id": mem_id, "realized_usdc": total_rev},
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return out


# ─── 3. Safe entry point: interval-gated, never raises ───────────────────


def run_income_learner_safe(agent_id: str = "conway-01") -> Dict[str, Any]:
    """Full pipeline, fail-closed end to end. Never raises."""
    out: Dict[str, Any] = {"captured": False, "observed": False,
                           "lesson": {"state": "skipped"}, "skipped": None}
    try:
        if not getattr(config, "INCOME_LEARNER_ENABLED", False):
            out["skipped"] = "disabled"
            return out
        interval = max(600.0, float(getattr(
            config, "INCOME_LEARNER_INTERVAL_SECONDS", 21600.0)))
        last = float(_state_get("last_run_ts", "0") or 0)
        now = time.time()
        if now - last < interval:
            out["skipped"] = f"cooldown ({int(interval - (now - last))}s left)"
            return out

        attrib = collect_revenue_attribution(agent_id)
        score = score_channels(attrib)
        out["captured"] = True
        out["score"] = score

        learned = learn_from_scorecard(score, attrib, agent_id)
        out["observed"] = bool(learned.get("memory_id"))
        out["memory_id"] = learned.get("memory_id")
        out["lesson"] = learned.get("lesson")

        _state_set("last_run_ts", str(now))
        out["skipped"] = "completed"
    except Exception as exc:  # noqa: BLE001 — fail-closed hard
        logger.warning("income learner failed (non-fatal): %s", exc)
        out["skipped"] = "error"
    return out
