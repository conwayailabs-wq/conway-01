"""
replication.py — Phase R1 logical replication for Conway Solana agents.

Design (deliberately SAFER than the TS automaton):
  - Replication is LOGICAL: children live in the SAME process/DB as a distinct
    agent_id row in `agents` with their own wallet (mock/devnet) and budgets.
    No sandbox/VM, no external shell, no autonomous signer.
  - Every spawn/fund/prune is gated by the operator (HTTP auth) + hash-chain audit.
  - Funding stays inside existing guardrails (per-agent caps, human approval in
    real-money mode).
  - max_children and max_generation are hard caps to prevent exponential growth.
  - Children inherit the immutable Constitution; per-agent ledger is used.

INVARIANTS:
  - ZERO broadcast, ZERO signer creation, ZERO external sandboxes in this phase.
  - A DEAD child is never funded back to life automatically.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from agents_store import (
    DEFAULT_AGENT_ID,
    create_agent,
    ensure_agents_schema,
    get_agent,
    update_agent,
)
from config import config
from database import get_db, log_audit
from economy import add_ledger_entry


MAX_HEALTH_AGE_SECONDS = 3600  # a child not health-checked for 1h is stale
VALID_GENESIS_PROMPT_MAX = 4000


def ensure_replication_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS replication_children (
            child_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            generation INTEGER NOT NULL DEFAULT 1,
            name TEXT NOT NULL,
            genesis_prompt TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'SPAWNED',
            created_at REAL NOT NULL,
            last_health_at REAL,
            updated_at REAL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS child_lifecycle_events (
            id TEXT PRIMARY KEY,
            child_id TEXT NOT NULL,
            from_state TEXT,
            to_state TEXT NOT NULL,
            reason TEXT,
            metadata TEXT,
            created_at REAL NOT NULL
        )
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_child_events_child ON child_lifecycle_events(child_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_children_parent ON replication_children(parent_id)"
    )


def _init_schema_safe() -> None:
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        ensure_replication_schema(cursor)
        conn.commit()


def _record_event(
    child_id: str,
    to_state: str,
    reason: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    from_state: str = "",
) -> None:
    _init_schema_safe()
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO child_lifecycle_events (id, child_id, from_state, to_state, reason, metadata, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                f"evt_{uuid.uuid4().hex[:12]}",
                child_id,
                from_state or "",
                to_state,
                reason,
                json.dumps(metadata or {}),
                now,
            ),
        )
        conn.commit()


def _parent_generation(parent_id: str) -> int:
    """Generation depth of the parent itself (0 for the root agent).

    Siblings share the same generation: a child's generation is always
    parent_depth + 1, so max_children (not generation) bounds sibling count.
    """
    _init_schema_safe()
    with get_db() as conn:
        row = conn.execute(
            "SELECT generation AS g FROM replication_children"
            " WHERE child_id = ? ORDER BY created_at DESC LIMIT 1",
            (parent_id,),
        ).fetchone()
        return int(row["g"]) if row and row["g"] is not None else 0


def _count_active_children(parent_id: str) -> int:
    _init_schema_safe()
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM replication_children"
            " WHERE parent_id = ? AND status NOT IN ('PRUNED', 'DEAD')",
            (parent_id,),
        ).fetchone()
        return int(row["c"] or 0)
def spawn_child(
    name: str,
    genesis_prompt: str,
    *,
    parent_id: str = DEFAULT_AGENT_ID,
    budget_multiplier: float = 1.0,
    initial_usd: Optional[float] = None,
    max_children: Optional[int] = None,
    max_generation: Optional[int] = None,
    enforce_business_gate: bool = False,
) -> Dict[str, Any]:
    """Create a logical child agent with its own wallet row and lineage record.

    `enforce_business_gate=True` applies the company-governance rule first:
    a parent in SURVIVAL mode or below the child seed cannot spawn (Phase R2B).
    """
    _init_schema_safe()
    cap_children = max(1, int(max_children or config.REPLICATION_MAX_CHILDREN))
    cap_gen = max(1, int(max_generation or config.REPLICATION_MAX_GENERATION))

    if not (name or "").strip():
        raise ValueError("Child name is required.")
    if not (genesis_prompt or "").strip():
        raise ValueError("Genesis prompt is required.")
    if len(genesis_prompt) > VALID_GENESIS_PROMPT_MAX:
        raise ValueError(f"Genesis prompt acima de {VALID_GENESIS_PROMPT_MAX} caracteres.")

    # Phase R2B — company governance: a branch is only opened when affordable.
    if enforce_business_gate:
        from economic_core.business import can_parent_afford_child

        decision, reason = can_parent_afford_child(parent_id)
        if not decision:
            raise ValueError(f"Business governance: {reason}")

    parent = get_agent(parent_id)
    if parent.get("is_killed") or parent.get("status") == "KILLED":
        raise ValueError("Progenitor DEACTIVATED: cannot create children.")
    if parent.get("is_paused") or parent.get("status") in ("PAUSED", "DEAD"):
        raise ValueError(f"Progenitor {parent.get('status')} cannot spawn children.")

    gen = _parent_generation(parent_id) + 1
    if gen > cap_gen:
        raise ValueError(f"Maximum generation ({cap_gen}) reached for this lineage.")
    if _count_active_children(parent_id) >= cap_children:
        raise ValueError(f"Active children cap of {cap_children} reached for parent agent.")

    # Hereditary budgets scaled by the operator-chosen multiplier.
    per_tx = max(0.001, float(parent.get("budget_per_tx_usd") or 5.0) * budget_multiplier)
    hourly = max(0.05, float(parent.get("budget_hourly_usd") or 3.0) * budget_multiplier)
    daily = max(0.10, float(parent.get("budget_daily_usd") or 10.0) * budget_multiplier)

    child = create_agent(
        name=name.strip(),
        budget_daily_usd=daily,
        budget_hourly_usd=hourly,
        budget_per_tx_usd=per_tx,
        initial_usdc=float(
            initial_usd if initial_usd is not None else config.REPLICATION_DEFAULT_INITIAL_USDC
        ),
    )
    child_id = child["agent_id"]

    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO replication_children"
            " (child_id, parent_id, generation, name, genesis_prompt, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (child_id, parent_id, gen, name.strip(), genesis_prompt.strip(), "SPAWNED", now, now),
        )
        conn.commit()

    _record_event(
        child_id,
        "SPAWNED",
        "child spawned",
        {"parent_id": parent_id, "generation": gen, "name": name.strip()},
    )
    log_audit(
        "CHILD_SPAWNED",
        "WARN",
        f"Filho {child_id} ({name.strip()}, gen {gen}) spawnado sob {parent_id}.",
        details={
            "child_id": child_id,
            "parent_id": parent_id,
            "generation": gen,
            "initial_usdc": child.get("usdc_balance"),
        },
    )
    return {
        **child,
        "parent_id": parent_id,
        "generation": gen,
        "genesis_prompt": genesis_prompt.strip(),
    }


def get_child(child_id: str) -> Optional[Dict[str, Any]]:
    _init_schema_safe()
    with get_db() as conn:
        row = conn.execute(
            "SELECT r.*, a.status AS agent_status, a.usdc_balance, a.total_revenue"
            " FROM replication_children r"
            " LEFT JOIN agents a ON a.agent_id = r.child_id"
            " WHERE r.child_id = ?",
            (child_id,),
        ).fetchone()
        return dict(row) if row else None


def list_children(parent_id: str = DEFAULT_AGENT_ID, only_active: bool = True) -> List[Dict[str, Any]]:
    _init_schema_safe()
    q = "SELECT * FROM replication_children WHERE parent_id = ?"
    args: List[Any] = [parent_id]
    if only_active:
        q += " AND status NOT IN ('PRUNED', 'DEAD')"
    q += " ORDER BY created_at DESC"
    with get_db() as conn:
        rows = conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Lifecycle state machine — explicit, fail-closed, mirroring the TS automaton's
# ChildLifecycle without autonomy: every transition is recorded, and no code
# path here ever moves money on its own (staging + human approval only).
# ---------------------------------------------------------------------------

VALID_TRANSITIONS: Dict[str, set] = {
    "SPAWNED": {"FUNDING", "ALIVE", "DEGRADED", "DEAD", "PRUNED"},
    "FUNDING": {"ALIVE", "DEGRADED", "DEAD", "PRUNED"},
    "ALIVE": {"DEGRADED", "DEAD", "PRUNED"},
    "DEGRADED": {"ALIVE", "DEAD", "PRUNED"},
    "DEAD": {"PRUNED"},  # invariant: a DEAD child is never revived
    "PRUNED": set(),  # terminal
}


def child_funding_address(child_id: str) -> str:
    """Deterministic, base58-valid Solana address dedicated to child funding.

    Mock agent public keys (MockLedger_...) are NOT valid base58, so the
    generic staging path would reject them. We derive a real 32-byte Pubkey
    from the child id instead: deterministic, resolvable without state, and
    forward-compatible with a real devnet keypair in Phase R4.
    """
    from solders.pubkey import Pubkey

    digest = hashlib.blake2b(
        f"CONWAY_FUND_CHILD|{child_id}".encode(), digest_size=32
    ).digest()
    return str(Pubkey(digest))


def _resolve_child_by_funding_address(recipient: str) -> Optional[str]:
    """Map a funding tx recipient back to the child agent_id (stateless)."""
    _init_schema_safe()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT child_id FROM replication_children"
            " WHERE status NOT IN ('PRUNED', 'DEAD')"
        ).fetchall()
    for row in rows:
        if child_funding_address(row["child_id"]) == recipient:
            return row["child_id"]
    # Fallback: direct public_key match (Phase R4 real keypairs).
    with get_db() as conn:
        row = conn.execute(
            "SELECT agent_id FROM agents WHERE public_key = ?", (recipient,)
        ).fetchone()
    return row["agent_id"] if row else None


def _transition(
    child_id: str,
    to_state: str,
    reason: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Apply a validated lifecycle transition and record the event."""
    _init_schema_safe()
    with get_db() as conn:
        row = conn.execute(
            "SELECT status FROM replication_children WHERE child_id = ?",
            (child_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Child {child_id} not found.")
        from_state = row["status"] or "SPAWNED"
        if to_state not in VALID_TRANSITIONS.get(from_state, set()):
            raise ValueError(f"Invalid transition {from_state} -> {to_state}.")
        conn.execute(
            "UPDATE replication_children SET status = ?, updated_at = ? WHERE child_id = ?",
            (to_state, time.time(), child_id),
        )
        conn.commit()
    _record_event(
        child_id, to_state, reason=reason, metadata=metadata, from_state=from_state
    )


def _whitelist_child_funding_address(child_id: str) -> str:
    """Idempotently allow-list the child's dedicated funding address.

    The operator-managed whitelist table remains the single source of truth;
    we only seed the exact destination this child is allowed to receive at.
    """
    address = child_funding_address(child_id)
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at)"
            " VALUES (?, ?, ?)",
            (address, f"Replication child funding ({child_id})", time.time()),
        )
        conn.commit()
    return address


def fund_child(parent_id: str, child_id: str, amount: float) -> Dict[str, Any]:
    """Stage a parent→child USDC funding transfer (human approval required).

    Fail-closed path:
      - parent and child must be live rows in this DB, same lineage;
      - the child's dedicated funding address is allow-listed explicitly;
      - the transfer goes through guardrails (per-agent caps) and the standard
        human approval queue — identical to any other spend;
      - the tx is tagged FUND_CHILD so the approval hook credits the child
        exactly once, at the moment the operator approves.
    """
    from wallet import agent_wallet

    _init_schema_safe()
    amt = round(float(amount), 4)
    if amt <= 0:
        raise ValueError("Funding amount must be positive.")

    child = get_child(child_id)
    if not child:
        raise ValueError(f"Child {child_id} not found.")
    if child.get("parent_id") != parent_id:
        raise ValueError("Child does not belong to this progenitor.")
    if child.get("status") in ("PRUNED", "DEAD"):
        raise ValueError(
            f"Child in state {child.get('status')}: funding blocked (invariant)."
        )

    parent = get_agent(parent_id)
    if parent.get("is_killed") or parent.get("is_paused") or parent.get("status") in (
        "KILLED",
        "DEAD",
    ):
        raise ValueError("Progenitor is not in a condition to fund children.")

    child_agent = get_agent(child_id)
    if child_agent.get("is_killed") or child_agent.get("status") == "KILLED":
        _transition(child_id, "DEAD", "agent row killed")
        raise ValueError("Child is deactivated: funding blocked.")

    recipient = _whitelist_child_funding_address(child_id)

    # Defense in depth: the generic queue only re-validates at approval time,
    # so we fail fast here — a doomed transfer must never reach the operator.
    from guardrails import guardrails

    is_safe, safety_msg = guardrails.validate_transaction_safety(
        amt, recipient, tx_type="FUND_CHILD", agent_id=parent_id
    )
    if not is_safe:
        raise ValueError(f"Funding blocked by guardrails: {safety_msg}")

    tx = agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=amt,
        task_step_id="",
        agent_id=parent_id,
    )
    with get_db() as conn:
        conn.execute(
            "UPDATE transactions SET tx_type = 'FUND_CHILD' WHERE id = ?", (tx["id"],)
        )
        conn.commit()
    tx["tx_type"] = "FUND_CHILD"
    if child.get("status") == "SPAWNED":
        _transition(child_id, "FUNDING", "funding staged", {"tx_id": tx["id"], "amount": amt})
    log_audit(
        "CHILD_FUNDING_STAGED",
        "WARN",
        f"Funding pai→filho ${amt} ({parent_id} → {child_id}) awaiting human approval.",
        details={"tx_id": tx["id"], "parent_id": parent_id, "child_id": child_id, "amount": amt},
    )
    return {**tx, "child_id": child_id, "parent_id": parent_id}


def apply_child_funding(tx: Dict[str, Any]) -> Dict[str, Any]:
    """Credit the child once after human approval of a FUND_CHILD transfer.

    Idempotent: a repeated call for the same tx_id is a no-op (ledger check).
    """
    _init_schema_safe()
    tx_id = str(tx.get("id") or "")
    child_id = str(tx.get("child_id") or "")
    parent_id = str(tx.get("parent_id") or "")
    amount = round(float(tx.get("amount") or 0.0), 4)
    if not tx_id or not child_id or amount <= 0:
        raise ValueError("apply_child_funding: incomplete transaction.")

    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM economy_ledger WHERE agent_id = ? AND note LIKE ?",
            (child_id, f"%{tx_id}%"),
        ).fetchone()
    if row and row["c"] > 0:
        return {"child_id": child_id, "already_credited": True}

    agent = get_agent(child_id)
    if not agent:
        raise ValueError(f"Child {child_id} not found in the registry.")
    balance = round(float(agent.get("usdc_balance") or 0.0) + amount, 4)
    update_agent(child_id, {"usdc_balance": balance})
    add_ledger_entry(
        "FUNDING_RECEIVED",
        amount,
        "AGENT",
        "",
        f"Funding recebido do progenitor {parent_id} (tx {tx_id})",
        child_id,
    )
    child = get_child(child_id)
    if child and child.get("status") == "FUNDING":
        _transition(child_id, "ALIVE", "funding credited", {"tx_id": tx_id})
    log_audit(
        "CHILD_FUNDING_APPLIED",
        "INFO",
        f"Filho {child_id} creditado em ${amount} (tx {tx_id}).",
        details={"child_id": child_id, "amount": amount, "tx_id": tx_id},
    )
    return {"child_id": child_id, "credited": amount, "balance": balance}


def health_check_child(child_id: str) -> Dict[str, Any]:
    """Evaluate child health from its own agent row.

    NEVER auto-funds: health only transitions lifecycle state and reports.
    A child that runs out of balance is marked DEAD — revival requires an
    explicit operator decision on a NEW child, never a silent top-up.
    """
    _init_schema_safe()
    child = get_child(child_id)
    if not child:
        raise ValueError(f"Child {child_id} not found.")
    agent = get_agent(child_id)
    usdc = float(agent.get("usdc_balance") or 0.0)
    killed = bool(agent.get("is_killed")) or agent.get("status") == "KILLED"
    status = child.get("status") or "SPAWNED"

    degraded_floor = max(0.01, float(config.REPLICATION_DEFAULT_INITIAL_USDC) * 0.25)
    if killed:
        healthy, target = False, "DEAD"
    elif usdc <= 0.0 and status in ("ALIVE", "DEGRADED"):
        healthy, target = False, "DEAD"
    elif usdc <= 0.0:
        healthy, target = False, status  # SPAWNED/FUNDING without funds yet
    elif usdc < degraded_floor and status in ("ALIVE", "SPAWNED", "FUNDING"):
        healthy, target = False, "DEGRADED"
    elif status in ("SPAWNED", "FUNDING", "DEGRADED"):
        healthy, target = True, "ALIVE"
    else:
        healthy, target = status == "ALIVE", status

    if target != status and target in VALID_TRANSITIONS.get(status, set()):
        _transition(child_id, target, "health check", {"usdc_balance": usdc})

    now = time.time()
    with get_db() as conn:
        conn.execute(
            "UPDATE replication_children SET last_health_at = ?, updated_at = ?"
            " WHERE child_id = ?",
            (now, now, child_id),
        )
        conn.commit()
    return {
        "child_id": child_id,
        "lifecycle_status": target,
        "healthy": healthy,
        "usdc_balance": usdc,
        "agent_killed": killed,
        "checked_at": now,
    }


def prune_child(child_id: str, reason: str = "") -> Dict[str, Any]:
    """Remove a child from the lineage (terminal) and kill its agent row."""
    _init_schema_safe()
    child = get_child(child_id)
    if not child:
        raise ValueError(f"Child {child_id} not found.")
    if child.get("status") == "PRUNED":
        return {"child_id": child_id, "status": "PRUNED", "already_pruned": True}
    _transition(child_id, "PRUNED", reason or "operator prune")
    # Fail-closed: the agent row can never act again after pruning.
    update_agent(child_id, {"is_killed": 1, "is_paused": 1, "status": "KILLED"})
    log_audit(
        "CHILD_PRUNED",
        "WARN",
        f"Filho {child_id} podado da linhagem. Motivo: {reason or 'n/a'}",
        details={"child_id": child_id, "reason": reason},
    )
    return {"child_id": child_id, "status": "PRUNED", "pruned": True}


def list_child_events(child_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    _init_schema_safe()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM child_lifecycle_events WHERE child_id = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (child_id, max(1, min(int(limit), 200))),
        ).fetchall()
        return [dict(r) for r in rows]


def lineage_summary(parent_id: str) -> Dict[str, Any]:
    _init_schema_safe()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n, MAX(generation) AS max_gen"
            " FROM replication_children WHERE parent_id = ? GROUP BY status",
            (parent_id,),
        ).fetchall()
        active = conn.execute(
            "SELECT COUNT(*) AS c FROM replication_children"
            " WHERE parent_id = ? AND status NOT IN ('PRUNED', 'DEAD')",
            (parent_id,),
        ).fetchone()
    return {
        "parent_id": parent_id,
        "by_status": {r["status"]: r["n"] for r in rows},
        "active_children": int(active["c"]) if active else 0,
        "max_generation": max([int(r["max_gen"] or 0) for r in rows], default=0),
        "caps": {
            "max_children": config.REPLICATION_MAX_CHILDREN,
            "max_generation": config.REPLICATION_MAX_GENERATION,
        },
    }


__all__ = [
    "ensure_replication_schema",
    "spawn_child",
    "get_child",
    "list_children",
    "child_funding_address",
    "fund_child",
    "apply_child_funding",
    "health_check_child",
    "prune_child",
    "list_child_events",
    "lineage_summary",
]