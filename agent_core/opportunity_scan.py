"""Opportunity Scan (Phase 35c) — the ROOT of the agent hunting for survival income.

Mirrors the automaton's system-prompt rule: *"If idle, think about survival,
check credits, consider revenue opportunities, create a goal if you identify
one."* This is the PROACTIVE counterpart to the work_inbox (which is passive).

Mechanics (fail-closed, no money movement):
  - When the agent is idle + solvent, it checks its earnings/runway and builds
    an "opportunity" ticket (a real customer_request-style refund on the work
    inbox, so the same pipeline that handles incoming work can handle the
    agent's own proposal).
  - Cooldown-gated: at most one opportunity ticket per OP_SCAN_COOLDOWN_SECONDS
    (so it never spams its own inbox).
  - It NEVER touches wallet/chain/signing. It only writes a suggestion row.
"""

from __future__ import annotations

import time
from typing import Any, Dict

from config import config
from database import autonomy_kv_get, autonomy_kv_set, log_audit
from agents_store import DEFAULT_AGENT_ID, get_agent
from agent_core.work_inbox import submit_message

_LAST_SCAN_KEY = "opportunity_scan_last_at"


def _recent_scan_ok() -> bool:
    raw = autonomy_kv_get(_LAST_SCAN_KEY)
    try:
        last = float(raw) if raw else 0.0
    except (TypeError, ValueError):
        last = 0.0
    return (time.time() - last) >= float(config.OP_SCAN_COOLDOWN_SECONDS)


def _revenue_opportunities(agent_id: str) -> list:
    """Suggest rev-ops based on current earnings state (read-only)."""
    agent = get_agent(agent_id)
    usdc = float(agent.get("usdc_balance") or 0.0)
    revenue = float(agent.get("total_revenue") or 0.0)
    profit = float(agent.get("bucket_agent_profit") or 0.0)
    out = []

    # Core survival logic: if solvent and idle, suggest selling research/monitoring
    if usdc > 0.05:  # Survival mode: suggest services even with near-zero balance
        out.append({
            "service": "on-chain market research",
            "max_price_usd": 2.0,
            "reason": "agent idle + solvent — offer a paid research/monitoring deliverable via x402",
        })
    if profit < 5.0 and usdc > 2.0:
        out.append({
            "service": "devnet reliability monitoring",
            "max_price_usd": 1.0,
            "reason": "profit low — offer monitoring subscription (recurring survival income)",
        })
    if revenue == 0.0:
        out.append({
            "service": "on-chain due-diligence report",
            "max_price_usd": 1.0,
            "reason": "no revenue yet — first-sale price to boot the pipeline",
        })
    return out


def scan_opportunities(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Build an opportunity ticket into the work inbox (cooldown-gated)."""
    if not config.OP_SCAN_ENABLED:
        return {"ticket_created": False, "reason": "disabled"}

    if not _recent_scan_ok():
        return {"ticket_created": False, "reason": "cooldown"}

    # ANTI-LOOP GUARD: if there is already an OPEN or unprocessed
    # opportunity ticket of this service type in the inbox,
    # skip creating a duplicate. This prevents the 490x/day flood.
    try:
        from database import get_db
        with get_db() as _conn:
            _pending = _conn.execute(
                "SELECT COUNT(*) FROM work_inbox WHERE status NOT IN ('PROCESSED', 'FAILED', 'REJECTED') "
                "AND payload LIKE '%opportunity_scan%' AND agent_id = ?",
                (agent_id,)
            ).fetchone()
            if _pending and _pending[0] > 0:
                return {"ticket_created": False, "reason": "opportunity_already_pending"}
    except Exception:
        pass  # fail-open: if we can't check, proceed normally

    ops = _revenue_opportunities(agent_id)
    if not ops:
        return {"ticket_created": False, "reason": "no opportunities"}

    # Pick the highest-budget opportunity (survival maximization heuristics).
    best = max(ops, key=lambda o: float(o.get("max_price_usd", 0) or 0))

    # Submit to the SAME pipeline as external customers (the work_inbox).
    msg = submit_message(
        "CUSTOMER_REQUEST",
        payload={
            "service": best["service"],
            "max_price_usd": best["max_price_usd"],
            "reason": best["reason"],
            "source": "opportunity_scan",
        },
        agent_id=agent_id,
        priority=1,
    )

    autonomy_kv_set(_LAST_SCAN_KEY, str(time.time()))
    summary = {
        "ticket_created": True,
        "message_id": msg["id"],
        "service": best["service"],
        "suggested_price_usd": best["max_price_usd"],
        "agent_id": agent_id,
    }
    log_audit(
        "OPPORTUNITY_SCAN",
        "INFO",
        f"[R4] Suggested survival work '{best['service']}' (up to "
        f"${best['max_price_usd']}) — inbox ticket {msg['id']}.",
        details=summary,
    )
    return summary


def run_opportunity_scan_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Guarded wrapper — never raises, never crashes the autonomy loop."""
    try:
        return scan_opportunities(agent_id)
    except Exception as exc:  # pylint: disable=broad-except  # loop must survive
        log_audit("OPPORTUNITY_SCAN", "WARN", f"Opportunity scan failed: {exc}")
        return {"ticket_created": False, "reason": f"error: {str(exc)[:120]}"}


__all__ = ["scan_opportunities", "run_opportunity_scan_safe"]