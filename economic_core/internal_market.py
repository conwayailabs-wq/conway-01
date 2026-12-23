"""
economic_core/internal_market.py — Phase M2.5-C: internal credit market.

Replicates the TS automaton's internal economy WITHOUT external customers:
the agent earns compute credits by completing INTERNAL jobs of value to its
own survival (self-health report, budget review, reflection digest, survival
replan). Earning credits keeps ``credits_state.credits_cents`` high, which
keeps the survival tier high, which keeps the agent thinking.

    _after_cycle ──> INTERNAL_MARKET_ENABLED ──> run_internal_job_safe(job)
                          │
                          └──> job handler (LOCAL-DB only) ──> earn credits
                                                                 │
                                                    tier preserved / raised

SAFETY CONTRACT (fail-closed, mirrors the codebase):
  - ``INTERNAL_MARKET_ENABLED`` explicitly true (double-gated in the loop);
  - jobs come from a FIXED registry (no arbitrary code from the LLM);
  - per-job cooldown + daily earn cap prevent credit farming;
  - credits are SIMULATION-ONLY: no money, no chain, no wallet, no signing;
  - every earning is append-only in ``credits_ledger`` and hash-chained
    via ``log_audit``;
  - the safe wrapper never raises (the autonomy loop must survive).
"""
from __future__ import annotations

import math
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID

__all__ = [
    "INTERNAL_JOBS",
    "run_internal_job",
    "run_internal_job_safe",
    "_earn_credits",
]


# ---------------------------------------------------------------------------
# Job registry (fixed — the agent cannot invent jobs, only execute these)
# ---------------------------------------------------------------------------

def _job_health_report(agent_id: str) -> Dict[str, Any]:
    """Produce a self health/economic summary (read-only, local DB)."""
    from economic_core.credits import get_credits_state

    state = get_credits_state(agent_id)
    return {
        "job": "health_report",
        "agent_id": agent_id,
        "credits_cents": float(state.get("credits_cents") or 0.0),
        "tier": str(state.get("current_tier") or "UNKNOWN"),
        "low_compute_mode": bool(state.get("low_compute_mode")),
        "output": "health_report:ok",
    }


def _job_budget_review(agent_id: str) -> Dict[str, Any]:
    """Review spend vs daily caps (read-only, local DB + ledger)."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(amount_cents),0) AS total FROM credits_ledger"
            " WHERE agent_id=? AND entry_type='SPEND'",
            (agent_id,),
        ).fetchone()
    spent = float(row["total"] if row else 0.0)
    return {
        "job": "budget_review",
        "agent_id": agent_id,
        "total_spent_cents": spent,
        "output": "budget_review:ok",
    }


def _job_reflection_digest(agent_id: str) -> Dict[str, Any]:
    """Produce an EVOLUTION digest: consolidate recent learnings + trade
    outcomes into durable memory (Phase LEARN-1; read-only DB + store).

    Fail-closed: any read failure degrades the digest, never crashes the
    internal market (which pays for reflection_digest job).
    """
    from agent_core.memory import MemoryTier, search, store

    recent_proc = 0
    recent_epi = 0
    insights: List[str] = []
    try:
        proc = search(agent_id, MemoryTier.PROCEDURAL, limit=8)
        recent_proc = len(proc)
        for p in proc[:4]:
            text = str(p.get("content") or "")[:160]
            if text:
                insights.append(f"proc:{text}")
    except Exception:  # noqa: BLE001 - digest degrades gracefully
        proc = []
    try:
        epi = search(agent_id, MemoryTier.EPISODIC, limit=8)
        recent_epi = len(epi)
        for e in epi[:4]:
            text = str(e.get("content") or "")[:160]
            if text:
                insights.append(f"epi:{text}")
    except Exception:  # noqa: BLE001
        epi = []

    # Phase LEARN-1: trade outcome memory (never raises).
    trade = {"exec": 0, "fail": 0, "exits": 0}
    try:
        from economic_core.trade_memory import recall_recent_exits, recall_mint_history

        trade = _trade_outcome_summary(agent_id)
        exits = recall_recent_exits(agent_id, limit=3)
        for x in exits:
            insights.append(f"exit:{x.get('mint')}:{x.get('reason')}:pnl{x.get('pnl')}")
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    digest = (
        f"EVOLUTION_DIGEST proc={recent_proc} epi={recent_epi} "
        f"trades_exec={trade['exec']} trades_fail={trade['fail']} "
        f"exits={trade['exits']} | "
        + ("; ".join(insights[:8]) or "no recent lessons")
    )[:500]
    try:
        store(
            agent_id, MemoryTier.EPISODIC, digest,
            task_id=None, confidence=0.95,
            metadata={"kind": "EVOLUTION_DIGEST", "recurring_failures": trade["fail"]},
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return {
        "job": "reflection_digest",
        "agent_id": agent_id,
        "recent_procedurals": recent_proc,
        "recent_episodic": recent_epi,
        "recent_exits": trade["exits"],
        "digest": digest,
        "output": "reflection_digest:ok",
    }


def _trade_outcome_summary(agent_id: str) -> Dict[str, int]:
    """Count EXECUTED vs FAILED/QUARANTINED proposals (read-only)."""
    out = {"exec": 0, "fail": 0, "exits": 0}
    try:
        with get_db() as conn:
            for (status, n) in conn.execute(
                "SELECT status, COUNT(*) FROM trade_proposals "
                "WHERE agent_id = ? GROUP BY status",
                (agent_id,),
            ).fetchall():
                if status == "EXECUTED":
                    out["exec"] += int(n)
                elif status in ("FAILED", "QUARANTINED"):
                    out["fail"] += int(n)
            try:
                out["exits"] = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM position_exits WHERE mint IN "
                        "(SELECT mint FROM trade_proposals WHERE agent_id = ?)",
                        (agent_id,),
                    ).fetchone()[0]
                )
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return out


def _job_survival_plan(agent_id: str) -> Dict[str, Any]:
    """Propose a survival plan based on credits + funding state (read-only)."""
    from economic_core.credits import get_credits_state

    state = get_credits_state(agent_id)
    credits = float(state.get("credits_cents") or 0.0)
    recommendation = (
        "topup needed" if credits < 500.0
        else "steady" if credits < 2000.0
        else "healthy"
    )
    return {
        "job": "survival_plan",
        "agent_id": agent_id,
        "credits_cents": credits,
        "plan": recommendation,
        "output": "survival_plan:ok",
    }


# ---------------------------------------------------------------------------
# Registry: fixed catalog with reward + cooldown per job
# ---------------------------------------------------------------------------

INTERNAL_JOBS: Dict[str, Dict[str, Any]] = {
    "health_report": {
        "reward_cents": 40.0,
        "cooldown_seconds": 1800.0,
        "handler": _job_health_report,
    },
    "budget_review": {
        "reward_cents": 60.0,
        "cooldown_seconds": 3600.0,
        "handler": _job_budget_review,
    },
    "reflection_digest": {
        "reward_cents": 30.0,
        "cooldown_seconds": 900.0,
        "handler": _job_reflection_digest,
    },
    "survival_plan": {
        "reward_cents": 50.0,
        "cooldown_seconds": 7200.0,
        "handler": _job_survival_plan,
    },
}

_JOB_CYCLE_ORDER = ("health_report", "budget_review", "reflection_digest", "survival_plan")
_KV_PREFIX = "internal_market_last_"


def _last_run_key(job: str) -> str:
    return f"{_KV_PREFIX}{job}"


def _end_of_day_ts() -> float:
    """Timestamp for the NEXT local midnight (used to park a job until tomorrow)."""
    now = time.localtime()
    return time.mktime(
        (now.tm_year, now.tm_mon, now.tm_mday + 1, 0, 0, 0, 0, 0, -1)
    )


def _cooldown_passed(job: str) -> bool:
    from database import autonomy_kv_get

    raw = autonomy_kv_get(_last_run_key(job))
    try:
        last = float(raw) if raw else 0.0
    except (TypeError, ValueError):
        last = 0.0
    cooldown = float(INTERNAL_JOBS[job]["cooldown_seconds"])
    return (time.time() - last) >= cooldown


def _earn_credits(
    agent_id: str,
    amount_cents: float,
    category: str,
    note: str,
) -> Dict[str, Any]:
    """Credit compute credits for an internal job (append-only ledger).

    Fail-closed: amount invalid / daily cap exceeded / DB error → no credit.
    """
    if isinstance(amount_cents, bool):
        return {"success": False, "reason": "invalid amount"}
    try:
        amount_cents = float(amount_cents)
    except (TypeError, ValueError):
        return {"success": False, "reason": "invalid amount"}
    if not math.isfinite(amount_cents) or amount_cents <= 0:
        return {"success": False, "reason": "invalid amount"}
    safe_category = str(category or "")[:40]
    safe_note = str(note or "")[:200]

    from economic_core.credits import ensure_credits_schema, get_credits_state

    max_daily = float(getattr(config, "CREDITS_MAX_EARN_DAILY_CENTS", 500.00))
    day = time.strftime("%Y-%m-%d")
    now = time.time()

    with get_db() as conn:
        cursor = conn.cursor()
        ensure_credits_schema(cursor)
        row = cursor.execute(
            "SELECT COALESCE(SUM(amount_cents),0) AS total FROM credits_ledger"
            " WHERE agent_id=? AND entry_type='EARN' AND window_day=?",
            (agent_id, day),
        ).fetchone()
        earned_today = float(row["total"] if row else 0.0)
        if earned_today + amount_cents > max_daily:
            return {
                "success": False,
                "reason": "daily earn cap exceeded",
                "earned_today": round(earned_today, 2),
            }

        leid = f"cr_earn_{uuid.uuid4().hex[:10]}"
        cursor.execute(
            "INSERT INTO credits_ledger"
            " (id, agent_id, entry_type, amount_cents, category, note, window_hour, window_day, timestamp)"
            " VALUES (?, ?, 'EARN', ?, ?, ?, ?, ?, ?)",
            (
                leid, agent_id, amount_cents, safe_category,
                safe_note, time.strftime("%Y-%m-%dT%H"), day, now,
            ),
        )
        conn.commit()

    state = get_credits_state(agent_id)
    new_balance = float(state.get("credits_cents") or 0.0) + amount_cents
    with get_db() as conn:
        conn.execute(
            "UPDATE credits_state SET credits_cents=?, updated_at=? WHERE agent_id=?",
            (new_balance, now, agent_id),
        )
        conn.commit()

    log_audit(
        "CREDITS_EARNED",
        "INFO",
        f"[M2.5-C] Agent {agent_id} earned {amount_cents:.0f}¢ from {category}.",
        details={"agent_id": agent_id, "amount_cents": amount_cents, "category": category},
    )
    return {"success": True, "credits_cents": new_balance, "amount_cents": amount_cents}


def _eligible_job(exclude: Optional[str] = None) -> Optional[str]:
    """Pick the next job (rotation order) whose cooldown has passed."""
    for job in _JOB_CYCLE_ORDER:
        if job == exclude:
            continue
        if _cooldown_passed(job):
            return job
    return None


def run_internal_job(
    agent_id: str = DEFAULT_AGENT_ID,
    job_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Run ONE internal job and credit the reward (fail-closed, never raises here)."""
    if not getattr(config, "INTERNAL_MARKET_ENABLED", False):
        return {"ok": False, "reason": "disabled"}

    job = job_name or _eligible_job()
    if job is None or job not in INTERNAL_JOBS:
        return {"ok": False, "reason": "no eligible job"}

    if job_name and not _cooldown_passed(job):
        return {"ok": False, "reason": "cooldown", "job": job}

    try:
        handler: Callable[[str], Dict[str, Any]] = INTERNAL_JOBS[job]["handler"]
        work = handler(agent_id)
    except Exception as exc:  # noqa: BLE001 - a broken job must not crash the loop
        log_audit("INTERNAL_JOB", "WARN", f"Internal job '{job}' failed: {exc}")
        return {"ok": False, "reason": f"job error: {str(exc)[:120]}", "job": job}

    reward = float(INTERNAL_JOBS[job]["reward_cents"])
    earned = _earn_credits(
        agent_id, reward, category=f"internal_{job}", note=f"internal job completed ({job})"
    )
    if not earned.get("success"):
        reason = earned.get("reason", "earn failed")
        # Daily cap exhausted -> park this job until END OF DAY so the rotation
        # does not retry it every cycle (a future timestamp blocks the cooldown
        # check). The job frees itself automatically at the next local midnight.
        if "cap" in str(reason):
            from database import autonomy_kv_set

            autonomy_kv_set(_last_run_key(job), str(_end_of_day_ts()))
        return {"ok": False, "reason": reason, "job": job}

    from database import autonomy_kv_set

    autonomy_kv_set(_last_run_key(job), str(time.time()))

    return {
        "ok": True,
        "job": job,
        "reward_cents": reward,
        "credits_cents": earned.get("credits_cents"),
        "work": work,
    }


def run_internal_job_safe(
    agent_id: str = DEFAULT_AGENT_ID, job_name: Optional[str] = None
) -> Dict[str, Any]:
    """Guarded wrapper — never raises, never crashes the autonomy loop."""
    try:
        return run_internal_job(agent_id, job_name)
    except Exception as exc:  # noqa: BLE001 - loop must survive
        log_audit("INTERNAL_JOB", "WARN", f"Internal market job failed (non-fatal): {exc}")
        return {"ok": False, "reason": f"error: {str(exc)[:120]}"}