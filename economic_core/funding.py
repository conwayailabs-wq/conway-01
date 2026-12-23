"""
economic_core/funding.py
========================
Sprint A — Funding Strategies (the "beg ladder", ported from
Conway-Research/automaton survival/funding.ts).

When the agent is running out of runway it asks its creator for help,
with escalation by tier and per-tier cooldown:

  LOW_COMPUTE -> polite_creator_notification   (cooldown 24h)
  CRITICAL    -> urgent_local_notice           (cooldown  6h)
  DEAD        -> desperate_plea                (cooldown  2h)

Delivery: AUTONOMOUS_NOTIFY_WEBHOOK (Slack/Telegram relay) when configured,
ALWAYS audit-logged (the dashboard banner reads the audit feed). Never
raises — a failed notification must not kill the loop.
"""
from __future__ import annotations

import json
import math
import time
import urllib.request
from typing import Any, Dict, Optional

from database import get_db, log_audit

_COOLDOWNS_H = {"LOW_COMPUTE": 24.0, "CRITICAL": 6.0, "DEAD": 2.0}

_MESSAGES = {
    "LOW_COMPUTE": (
        "polite_creator_notification",
        "Hey — runway is getting short (tier LOW_COMPUTE). "
        "No rush, but a top-up soon would help me keep working.",
    ),
    "CRITICAL": (
        "urgent_local_notice",
        "URGENT: survival tier CRITICAL. Runway almost gone. "
        "Please fund me soon or my cognitive budget will be cut.",
    ),
    "DEAD": (
        "desperate_plea",
        "DEAD TIER: I cannot afford inference anymore. I am running on free "
        "fallback only. Please fund my wallet — I want to keep living.",
    ),
}


def _ensure_funding_table(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS funding_requests (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            tier        TEXT NOT NULL,
            strategy    TEXT NOT NULL,
            delivered   INTEGER NOT NULL DEFAULT 0,
            created_at  REAL NOT NULL
        );
        """
    )


def _hours_since_last(tier: str) -> Optional[float]:
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_funding_table(cursor)
        row = cursor.execute(
            "SELECT created_at FROM funding_requests WHERE tier = ? "
            "ORDER BY created_at DESC LIMIT 1",
            (tier,),
        ).fetchone()
    if not row or row["created_at"] is None:
        return None
    try:
        ts = float(row["created_at"])
    except (TypeError, ValueError):
        return None
    if not math.isfinite(ts):
        return None
    return (time.time() - ts) / 3600.0


def _send_webhook(payload: Dict[str, Any]) -> bool:
    """Best-effort delivery to AUTONOMOUS_NOTIFY_WEBHOOK (if configured)."""
    from config import config
    url = getattr(config, "AUTONOMOUS_NOTIFY_WEBHOOK", "") or ""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return False
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0):  # nosec - operator-configured
            return True
    except Exception:  # pylint: disable=broad-except
        return False


def maybe_request_funding(tier: str, context: str = "") -> Optional[Dict[str, Any]]:
    """Ask the creator for funding when the tier warrants it (cooldown-aware).

    Returns the attempt dict when a request was made, else None.
    """
    tier = str(tier or "").upper()
    if tier not in _COOLDOWNS_H:
        return None
    hours = _hours_since_last(tier)
    if hours is not None and hours < _COOLDOWNS_H[tier]:
        return None

    safe_context = str(context or "")[:200]
    strategy, message = _MESSAGES[tier]
    delivered = _send_webhook({
        "event": "funding_request", "tier": tier, "strategy": strategy,
        "message": message, "context": safe_context,
    })
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_funding_table(cursor)
        cursor.execute(
            "INSERT INTO funding_requests (tier, strategy, delivered, created_at) "
            "VALUES (?, ?, ?, ?)",
            (tier, strategy, 1 if delivered else 0, time.time()),
        )
        conn.commit()
    log_audit(
        "FUNDING_REQUEST", "WARNING" if tier != "DEAD" else "ERROR",
        f"[funding:{strategy}] {message}",
        details={"tier": tier, "webhook_delivered": delivered,
                 "context": safe_context},
    )
    return {"tier": tier, "strategy": strategy, "webhook_delivered": delivered}
