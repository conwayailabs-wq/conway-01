"""Agent Work Inbox (Phase 35b) — the agent's passive receiver of work.

The original Conway automaton polls a social inbox every 2 minutes and wakes
to process task_assignments / customer_requests / peer_queries. This module
brings the same concept to Conway-01 in a safe, fail-closed way:

  - a ``work_inbox`` SQLite table stores inbound messages (status, priority);
  - ``poll_inbox`` is called by the autonomy loop and returns messages ready
    to process (never crashes the loop on empty/error);
  - messages are typed (CUSTOMER_REQUEST / TASK_ASSIGNMENT / PEER_QUERY /
    SYSTEM_NOTE) and carry a payload dict (e.g. agreed price in USDC).

SAFETY:
  - No wallet / chain / signing access here — processing a message MAY suggest
    the agent create work/invoices via earn_skills, but never touches money.
  - Reading the inbox never blocks or raises: fail-closed returns [].
"""
from __future__ import annotations

import time
import uuid
import json as _json
from typing import Any, Dict, List

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID

VALID_TYPES = frozenset(
    {"CUSTOMER_REQUEST", "TASK_ASSIGNMENT", "PEER_QUERY", "SYSTEM_NOTE"}
)


def ensure_inbox_schema() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS work_inbox (
                id          TEXT PRIMARY KEY,
                agent_id    TEXT NOT NULL DEFAULT 'conway-01',
                msg_type    TEXT NOT NULL,
                priority    INTEGER NOT NULL DEFAULT 3,
                status      TEXT NOT NULL DEFAULT 'PENDING',
                payload     TEXT NOT NULL DEFAULT '{}',
                created_at  REAL NOT NULL,
                consumed_at REAL
            )
            """
        )
        conn.commit()
def submit_message(
    msg_type: str,
    payload: dict | None = None,
    *,
    agent_id: str = DEFAULT_AGENT_ID,
    priority: int = 3,
) -> dict:
    """Insert a message into the inbox. Returns the created message."""
    ensure_inbox_schema()
    msg_type = (msg_type or "").upper()
    if msg_type not in VALID_TYPES:
        raise ValueError(f"Invalid message type: {msg_type}")
    if priority < 1 or priority > 5:
        raise ValueError("priority must be in 1..5")
    mid = f"inbox_{uuid.uuid4().hex[:12]}"
    now = time.time()
    payload_json = _json.dumps(dict(payload or {}))
    with get_db() as conn:
        conn.execute(
            "INSERT INTO work_inbox (id, agent_id, msg_type, priority, status,"
            " payload, created_at)"
            " VALUES (?, ?, ?, ?, 'PENDING', ?, ?)",
            (mid, agent_id, msg_type, priority, payload_json, now),
        )
        conn.commit()
    return {
        "id": mid,
        "agent_id": agent_id,
        "msg_type": msg_type,
        "priority": priority,
        "status": "PENDING",
        "payload": payload_json,
        "created_at": now,
    }


def poll_inbox(
    agent_id: str = DEFAULT_AGENT_ID, limit: int = 5, consume: bool = True
) -> list:
    """Return PENDING messages oldest-first, optionally marking them consumed.

    Fail-closed: any DB error returns [] (never raises, never blocks the loop).
    """
    try:
        ensure_inbox_schema()
        with get_db() as conn:
            rows = conn.execute(
                "SELECT * FROM work_inbox WHERE agent_id = ? AND status = 'PENDING'"
                " ORDER BY priority ASC, created_at ASC LIMIT ?",
                (agent_id, int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                if isinstance(d.get("payload"), str):
                    try:
                        d["payload"] = _json.loads(d["payload"])
                    except Exception:
                        d["payload"] = {}
                out.append(d)
            if consume and out:
                ids = [r["id"] for r in out]
                placeholders = ",".join("?" * len(ids))
                conn.execute(
                    f"UPDATE work_inbox SET status='CONSUMED', consumed_at=? "
                    f"WHERE id IN ({placeholders})",
                    (time.time(), *ids),
                )
                conn.commit()
        return out
    except Exception:  # pylint: disable=broad-except  # inbox must never break the loop
        return []


def process_customer_request(msg: dict) -> dict:
    """Handle a CUSTOMER_REQUEST: summarize it for the agent's decision loop.

    This purely maps the payload into a deliverable suggestion; the actual
    creation of work/invoice is done by earn_skills (never here).
    """
    payload = msg.get("payload") or {}
    service = str(payload.get("service") or "on-chain research")
    budget = float(payload.get("max_price_usd") or 0.0)
    return {
        "suggested_service": service,
        "suggested_budget_usd": round(budget, 2),
        "message_id": msg.get("id"),
    }


def run_inbox_safe(agent_id: str = DEFAULT_AGENT_ID) -> list:
    """Poll + process a batch for the autonomy loop. Never raises.

    Phase 35d fix: messages are now BRIDGED to the task engine so the
    production_runner can claim them in claim_task() and the LLM gets real
    work to execute instead of defaulting to noop.
    """
    try:
        msgs = poll_inbox(agent_id)
        results = []
        for m in msgs:
            if m.get("msg_type") == "CUSTOMER_REQUEST":
                suggestion = process_customer_request(m)
                # Bridge: enqueue a real task so claim_task() picks it up.
                try:
                    from agent_core.task_engine import enqueue_task
                    service = suggestion.get("suggested_service", "on-chain research")
                    budget = suggestion.get("suggested_budget_usd", 0.0)
                    task_id = enqueue_task(
                        "KNOWLEDGE_WORK",
                        {
                            "description": f"Deliver: {service}",
                            "service": service,
                            "max_price_usd": budget,
                            "inbox_msg_id": m.get("id"),
                            "source": (m.get("payload") or {}).get("source", "inbox"),
                        },
                        priority=10,  # high priority — this IS survival work
                    )
                    results.append({
                        "type": "customer_request",
                        "task_queued": task_id,
                        **suggestion,
                    })
                except Exception as enq_exc:  # pylint: disable=broad-except
                    log_audit("INBOX_POLLED", "WARN",
                              f"Failed to enqueue task from inbox msg {m.get('id')}: {enq_exc}")
                    results.append({"type": "customer_request", **suggestion})
            elif m.get("msg_type") == "TASK_ASSIGNMENT":
                label = (m.get("payload") or {}).get("task_label", "assigned task")
                try:
                    from agent_core.task_engine import enqueue_task
                    task_id = enqueue_task(
                        "TASK_ASSIGNMENT",
                        {"description": label, "inbox_msg_id": m.get("id")},
                        priority=10,
                    )
                    results.append({
                        "type": "task_assignment",
                        "task": label,
                        "task_queued": task_id,
                        "message_id": m.get("id"),
                    })
                except Exception as enq_exc:  # pylint: disable=broad-except
                    log_audit("INBOX_POLLED", "WARN",
                              f"Failed to enqueue task assignment {m.get('id')}: {enq_exc}")
                    results.append({
                        "type": "task_assignment",
                        "task": label,
                        "message_id": m.get("id"),
                    })
            else:
                results.append({"type": m.get("msg_type"), "message_id": m.get("id")})
        if results:
            log_audit(
                "INBOX_POLLED",
                "INFO",
                f"Polled {len(results)} inbox message(s) → {sum(1 for r in results if r.get('task_queued'))} task(s) queued.",
                details={"results": results[:5], "agent_id": agent_id},
            )
        return results
    except Exception as exc:  # pylint: disable=broad-except  # loop must survive
        log_audit("INBOX_POLLED", "WARN", f"Inbox poll failed (non-fatal): {exc}")
        return []



__all__ = [
    "poll_inbox",
    "process_customer_request",
    "run_inbox_safe",
    "submit_message",
    "ensure_inbox_schema",
]