"""alerting.py — optional operational webhook (Phase R-Autonomo).

Sends a small JSON payload to ``AUTONOMOUS_NOTIFY_WEBHOOK`` when a
security-critical event happens (APPROVE / KILL / RESET / autonomous spend /
quarantine count). Fail-open by design: alerting must NEVER block the action
itself, so every failure is silently swallowed after one audit log line.
"""

import json
import time
from typing import Any, Dict, Optional

from config import config
from database import log_audit


def send_alert(event: str, message: str, details: Optional[Dict[str, Any]] = None) -> bool:
    """POST a compact alert to the configured webhook. Always safe to call."""
    url = (config.AUTONOMOUS_NOTIFY_WEBHOOK or "").strip()
    if not url:
        return False  # no webhook configured → no-op

    payload = {
        "event": event,
        "message": message[:500],
        "details": details or {},
        "ts": time.time(),
    }
    try:
        import requests

        resp = requests.post(url, json=payload, timeout=5.0)
        if resp.status_code >= 300:
            log_audit("ALERT_FAIL", "WARN", f"Webhook {event} -> HTTP {resp.status_code}.", details=payload)
            return False
        return True
    except Exception as exc:  # noqa: BLE001 — alerting never blocks critical paths
        log_audit("ALERT_FAIL", "WARN", f"Webhook {event} falhou ({exc}).", details=payload)
        return False

import os

PAGERDUTY_ROUTING_KEY = os.getenv("PAGERDUTY_ROUTING_KEY", "")

def trigger_pagerduty_incident(summary: str, source: str = "conway-agent"):
    if not PAGERDUTY_ROUTING_KEY:
        log_audit("ALERT_SKIP", "INFO", f"PD alert skipped (no routing key): {summary}")
        return

    payload = {
        "routing_key": PAGERDUTY_ROUTING_KEY,
        "event_action": "trigger",
        "payload": {
            "summary": summary,
            "source": source,
            "severity": "critical"
        }
    }
    try:
        import requests
        requests.post("https://events.pagerduty.com/v2/enqueue", json=payload, timeout=5)
    except Exception as e:
        log_audit("ALERT_FAIL", "WARN", f"Failed to trigger PagerDuty: {e}")

def alert_spend_cap_hit(amount: float, limit: float):
    msg = f"🚨 SPEND CAP HIT: Attempted to spend {amount} but limit is {limit}"
    send_alert("SPEND_CAP_HIT", msg)

def alert_wallet_near_empty(asset: str, balance: float):
    msg = f"⚠️ WALLET NEAR EMPTY: {asset} balance is {balance}"
    send_alert("WALLET_NEAR_EMPTY", msg)
    if balance <= 0:
        trigger_pagerduty_incident(f"Wallet empty for {asset}!")

def alert_rental_unpaid(grace_days_left: int):
    msg = f"🔴 RENTAL UNPAID: Agent dies in {grace_days_left} days if rent not paid."
    send_alert("RENTAL_UNPAID", msg)
    trigger_pagerduty_incident(f"Agent Rent Unpaid - {grace_days_left} days to death")
