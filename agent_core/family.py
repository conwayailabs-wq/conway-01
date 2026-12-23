"""agent_core/family.py - Phase FAM-1: the agent family (children of conway-01).

The parent agent spawns CHILD agents that work to bring profit:
  - child gets a mock-ledger wallet + a strict BUDGET CAP (never real money;
    agents_store.create_agent refuses real-money wallets by design)
  - child permissions are RESTRICTED: no transfers, no profit withdrawal,
    only task creation (it earns, it cannot move money)
  - child revenue is split: platform fee -> parent profit share -> child retains
  - the parent can KILL any child at any time (budget cap revoked)

SAFETY / fail-closed:
  - FAMILY_ENABLED=false by default; nothing happens until explicitly enabled
  - hard caps: max children, max child budget, max profit share %
  - parent must be ALIVE and in tier NORMAL or better to spawn
  - every action audit-logged; accounting-only (no on-chain movement)
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from config import config
from database import get_db, log_audit
from agent_core.survival import get_survival_state

FAMILY_TABLE = """
CREATE TABLE IF NOT EXISTS agent_family (
    child_id         TEXT PRIMARY KEY,
    parent_id        TEXT NOT NULL,
    name             TEXT NOT NULL,
    budget_cap_usd   REAL NOT NULL,
    profit_share_pct REAL NOT NULL,
    repaid_usd       REAL NOT NULL DEFAULT 0.0,
    status           TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at       REAL NOT NULL,
    updated_at       REAL
)
"""

CHILD_PERMISSIONS = {
    "can_transfer": False,
    "can_create_tasks": True,
    "can_withdraw_profit": False,
}

_ALLOWED_TIERS = {"NORMAL", "HIGH"}


def ensure_family_schema(cursor) -> None:
    cursor.execute(FAMILY_TABLE)


def _family_row(child_id: str) -> Dict[str, Any]:
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_family_schema(cursor)
        cursor.execute("SELECT * FROM agent_family WHERE child_id = ?", (child_id,))
        row = cursor.fetchone()
        return dict(row) if row else {}


def _children_rows(parent_id: str) -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_family_schema(cursor)
        cursor.execute(
            "SELECT * FROM agent_family WHERE parent_id = ? ORDER BY created_at ASC",
            (parent_id,),
        )
        return [dict(r) for r in cursor.fetchall()]


def spawn_child(
    parent_id: str,
    name: str,
    budget_cap_usd: float,
    profit_share_pct: float,
) -> Dict[str, Any]:
    """Spawn a child agent under a strict budget cap + profit-share contract."""
    if not getattr(config, "FAMILY_ENABLED", False):
        return {"ok": False, "reason": "family disabled (FAMILY_ENABLED=false)"}
    if not name or not str(name).strip():
        return {"ok": False, "reason": "child name required"}

    from agents_store import get_agent

    try:
        parent = get_agent(parent_id)
    except KeyError:
        return {"ok": False, "reason": f"parent {parent_id} not found"}
    if parent.get("is_killed") or parent.get("is_paused"):
        return {"ok": False, "reason": "parent not alive"}

    try:
        tier = str(get_survival_state().get("tier") or "")
    except Exception:
        tier = ""
    if tier not in _ALLOWED_TIERS:
        return {"ok": False, "reason": f"parent tier {tier or 'UNKNOWN'} not fit to spawn (need NORMAL+)"}

    children = _children_rows(parent_id)
    if len([c for c in children if c["status"] == "ACTIVE"]) >= int(getattr(config, "FAMILY_MAX_CHILDREN", 2)):
        return {"ok": False, "reason": f"max active children reached ({config.FAMILY_MAX_CHILDREN})"}

    cap = round(float(budget_cap_usd), 4)
    max_cap = float(getattr(config, "FAMILY_CHILD_MAX_BUDGET_USD", 0.50))
    if cap <= 0 or cap > max_cap:
        return {"ok": False, "reason": f"budget cap must be > 0 and <= {max_cap}"}
    share = round(float(profit_share_pct), 2)
    max_share = float(getattr(config, "FAMILY_MAX_PROFIT_SHARE_PCT", 50.0))
    if share <= 0 or share > max_share:
        return {"ok": False, "reason": f"profit share must be > 0 and <= {max_share}%"}

    # agents_store.create_agent refuses real-money wallets (fail-closed);
    # a RuntimeError here must surface as an error dict, never crash the loop.
    try:
        child = _create_child_agent(name, cap, share)
    except RuntimeError as exc:
        log_audit("CHILD_SPAWN", "WARN", f"[FAMILY] Spawn refused: {exc}")
        return {"ok": False, "reason": f"spawn refused: {str(exc)[:120]}"}

    child_id = child["agent_id"]
    now = time.time()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_family_schema(cursor)
        cursor.execute(
            "INSERT INTO agent_family (child_id, parent_id, name, budget_cap_usd, "
            "profit_share_pct, repaid_usd, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 0.0, 'ACTIVE', ?, ?)",
            (child_id, parent_id, name, cap, share, now, now),
        )
        conn.commit()

    log_audit(
        "CHILD_SPAWN",
        "INFO",
        f"[FAMILY] {name} spawned under {parent_id} (cap ${cap}, share {share}%, mock ledger).",
        details={"child_id": child_id, "parent_id": parent_id, "budget_cap_usd": cap,
                 "profit_share_pct": share, "public_key": child.get("public_key")},
    )
    return {"ok": True, "child_id": child_id, "budget_cap_usd": cap,
            "profit_share_pct": share, "public_key": child.get("public_key")}


def _create_child_agent(name: str, cap: float, share: float) -> Dict[str, Any]:
    import agents_store

    return agents_store.create_agent(
        name,
        budget_daily_usd=cap,
        budget_hourly_usd=round(cap / 4.0, 4),
        budget_per_tx_usd=round(min(cap, 0.10), 4),
        permissions=dict(CHILD_PERMISSIONS),
        initial_usdc=0.0,
    )


def child_report_revenue(child_id: str, gross_usd: float, cost_usd: float = 0.0) -> Dict[str, Any]:
    """Report child earnings; split fee -> parent share -> child retention."""
    row = _family_row(child_id)
    if not row:
        return {"ok": False, "reason": "child not in family registry"}
    if row["status"] != "ACTIVE":
        return {"ok": False, "reason": f"child status {row['status']}"}
    gross = round(float(gross_usd), 6)
    cost = round(float(cost_usd or 0.0), 6)
    if gross < 0 or cost < 0:
        return {"ok": False, "reason": "negative amounts refused"}

    from agents_store import get_agent, update_agent

    profit = round(gross - cost, 6)
    fee_ratio = max(0.0, min(1.0, float(getattr(config, "PLATFORM_FEE_RATIO", 0.0))))
    fee = round(profit * fee_ratio, 6)
    net = round(profit - fee, 6)
    parent_share = round(net * row["profit_share_pct"] / 100.0, 6)
    child_retained = round(net - parent_share, 6)

    if fee > 0:
        from agents_store import credit_platform_fee
        credit_platform_fee(fee)

    parent = update_agent(row["parent_id"], {
        "bucket_agent_profit": round(float(get_agent(row["parent_id"]).get("bucket_agent_profit") or 0.0) + parent_share, 6),
    })
    child = update_agent(child_id, {
        "total_revenue": round(float(get_agent(child_id).get("total_revenue") or 0.0) + gross, 6),
        "bucket_agent_profit": round(float(get_agent(child_id).get("bucket_agent_profit") or 0.0) + child_retained, 6),
    })

    with get_db() as conn:
        cursor = conn.cursor()
        ensure_family_schema(cursor)
        cursor.execute(
            "UPDATE agent_family SET repaid_usd = repaid_usd + ?, updated_at = ? WHERE child_id = ?",
            (parent_share, time.time(), child_id),
        )
        conn.commit()

    split = {"gross": gross, "cost": cost, "profit": profit, "platform_fee": fee,
             "parent_share": parent_share, "child_retained": child_retained}
    log_audit(
        "CHILD_REVENUE",
        "INFO",
        f"[FAMILY] {row['name']} earned ${gross} -> parent +${parent_share} "
        f"(share {row['profit_share_pct']}%), fee ${fee}, child keeps ${child_retained}.",
        details={"child_id": child_id, "parent_id": row["parent_id"], **split},
    )
    return {"ok": True, "split": split, "parent_bucket": parent.get("bucket_agent_profit"),
            "child_bucket": child.get("bucket_agent_profit")}


def parent_kill_child(parent_id: str, child_id: str, reason: str = "") -> Dict[str, Any]:
    """Parent kill-switch: child stops, budget cap revoked, audits everything."""
    row = _family_row(child_id)
    if not row:
        return {"ok": False, "reason": "child not in family registry"}
    if row["parent_id"] != parent_id:
        return {"ok": False, "reason": "only the parent can kill its child"}

    from agents_store import update_agent

    update_agent(child_id, {"is_killed": 1, "status": "KILLED"})
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_family_schema(cursor)
        cursor.execute(
            "UPDATE agent_family SET status = 'KILLED', updated_at = ? WHERE child_id = ?",
            (time.time(), child_id),
        )
        conn.commit()

    log_audit(
        "CHILD_KILLED",
        "WARN",
        f"[FAMILY] {row['name']} killed by parent. Reason: {reason or 'operator decision'}. "
        f"Budget cap ${row['budget_cap_usd']} revoked; repaid ${row['repaid_usd']} so far.",
        details={"child_id": child_id, "parent_id": parent_id, "reason": reason},
    )
    return {"ok": True, "child_id": child_id, "status": "KILLED"}


def family_status(parent_id: str) -> Dict[str, Any]:
    """Read-only snapshot for the dashboard / ops briefing."""
    children = _children_rows(parent_id)
    from agents_store import get_agent

    out = []
    for row in children:
        try:
            agent = get_agent(row["child_id"])
        except Exception:
            agent = {}
        out.append({
            "child_id": row["child_id"],
            "name": row["name"],
            "status": row["status"],
            "budget_cap_usd": row["budget_cap_usd"],
            "profit_share_pct": row["profit_share_pct"],
            "repaid_usd": row["repaid_usd"],
            "total_revenue": agent.get("total_revenue") or 0.0,
            "is_killed": bool(agent.get("is_killed")),
        })
    return {
        "parent_id": parent_id,
        "enabled": bool(getattr(config, "FAMILY_ENABLED", False)),
        "max_children": int(getattr(config, "FAMILY_MAX_CHILDREN", 2)),
        "children": out,
        "active_children": len([c for c in out if c["status"] == "ACTIVE"]),
        "total_repaid_usd": round(sum(c["repaid_usd"] for c in out), 6),
    }


__all__ = [
    "spawn_child",
    "child_report_revenue",
    "parent_kill_child",
    "family_status",
    "ensure_family_schema",
]
