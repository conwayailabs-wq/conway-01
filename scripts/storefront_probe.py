"""
scripts/storefront_probe.py
===========================
Phase WF-2 — Storefront reachability probe.

Answers ONE question with evidence: "is the agent's paid-work storefront
actually BUYABLE from the outside right now?"

Checks:
  1. GET  /.well-known/agent-card.json   -> discovery (machines can find it)
  2. GET  /api/x402/payto                -> payment requirements exist
  3. POST /api/x402/work without payment -> MUST answer 402 (price enforced)
  4. POST /api/x402/work with a fake sig -> MUST answer 402 (no free work)

Client contract (both facts were MISSING here until 2026-09-18, which made the
probe report 400s for a healthy storefront):
  - the paid route requires the client-held ``X-Order-Key`` header
    (32-128 URL-safe chars) that binds the payment memo to one order;
  - ``kind`` must be a sellable tariff ("analysis" | "report" | "summary").
  The probe therefore acts as a real client: it generates a fresh order key and
  buys the cheapest supported kind.

A probe NEVER creates a work order (steps 3/4 are rejected) and NEVER signs
anything: it is a pure read-only verification of the sales funnel.

Usage:
    python scripts/storefront_probe.py http://127.0.0.1:8000
    python scripts/storefront_probe.py https://conway.example.trycloudflare.com

Exit code 0 = storefront buyable end-to-end; 1 = broken link found.
Result is audit-logged (STOREFRONT_PROBE) so the income-learner can see it.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

TIMEOUT_S = 10
_UA = "ConwayStorefrontProbe/1.0"
# Client-held secret the paid route requires (see api/routes_x402.py).
_ORDER_KEY_HEADER = "X-Order-Key"
# Cheapest sellable tariff kind — an unsupported kind is a 400, not a 402.
_PROBE_KIND = "analysis"


def _order_key() -> str:
    """Fresh client-held order key (43 URL-safe chars = within 32-128)."""
    return secrets.token_urlsafe(32)


def _hint(result: Dict[str, Any], message: str) -> str:
    """Attach the server's own error text so a broken funnel self-explains."""
    detail = ""
    try:
        detail = str(json.loads(result.get("body") or "{}").get("error") or "")[:140]
    except Exception:  # noqa: BLE001 — diagnosis must never break the probe
        detail = (result.get("body") or "")[:140]
    return f"{message} (server said: {detail})" if detail else message


def _fetch(url: str, method: str = "GET", payload: Optional[dict] = None,
           headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """One HTTP call; never raises — returns {ok, status, body, error}."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", _UA)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return {"ok": True, "status": resp.status,
                    "body": resp.read(65536).decode("utf-8", "replace")}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code,
                "body": exc.read(65536).decode("utf-8", "replace"), "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 — probe must always finish
        return {"ok": False, "status": 0, "body": "", "error": str(exc)}


def probe_storefront(base_url: str) -> Dict[str, Any]:
    base = base_url.rstrip("/")
    checks: List[Dict[str, Any]] = []

    # 1 — discovery card (x402 agent directories index this)
    r = _fetch(f"{base}/.well-known/agent-card.json")
    card_ok = r["ok"] and r["status"] == 200
    services = 0
    if card_ok:
        try:
            services = len(json.loads(r["body"]).get("services") or [])
        except Exception:  # noqa: BLE001
            card_ok = False
    checks.append({"check": "agent_card_discovery", "ok": card_ok,
                   "status": r["status"], "services_listed": services,
                   "hint": "" if card_ok else "card missing — machine clients cannot find the agent"})

    # 2 — payment requirements
    r = _fetch(f"{base}/api/x402/payto")
    payto: Dict[str, Any] = {}
    payto_ok = r["ok"] and r["status"] == 200
    if payto_ok:
        try:
            payto = json.loads(r["body"])
            payto_ok = bool(payto.get("payToAddress") or payto.get("payTo"))
        except Exception:  # noqa: BLE001
            payto_ok = False
    checks.append({"check": "payto_requirements", "ok": payto_ok,
                   "status": r["status"],
                   "pay_to": payto.get("payTo") or payto.get("payToAddress"),
                   "network": payto.get("network"),
                   "hint": "" if payto_ok else "no wallet advertised — clients cannot pay"})

    # 3 — unpaid POST must be refused with 402 (price is enforced)
    # Real-client shape: order key + a supported tariff kind.
    order_key = _order_key()
    r = _fetch(f"{base}/api/x402/work", method="POST",
               payload={"request": "probe unpaid", "kind": _PROBE_KIND},
               headers={_ORDER_KEY_HEADER: order_key})
    unpaid_ok = (not r["ok"]) and r["status"] == 402
    checks.append({"check": "unpaid_post_rejected_402", "ok": unpaid_ok,
                   "status": r["status"],
                   "hint": "" if unpaid_ok else _hint(
                       r, "expected 402 — work must never be free by accident")})

    # 4 — fake payment signature must be refused (no work without real money)
    r = _fetch(f"{base}/api/x402/work", method="POST",
               payload={"request": "probe fake pay", "kind": _PROBE_KIND},
               headers={_ORDER_KEY_HEADER: order_key,
                        "X-Payment": "probe_invalid_signature_deadbeef"})
    fake_ok = (not r["ok"]) and r["status"] == 402
    checks.append({"check": "fake_payment_rejected_402", "ok": fake_ok,
                   "status": r["status"],
                   "hint": "" if fake_ok else _hint(
                       r, "expected 402 — unconfirmed payments must not create orders")})

    passed = sum(1 for c in checks if c["ok"])
    return {
        "base_url": base,
        "buyable": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "checks": checks,
        "probed_at": time.time(),
    }


def _audit(result: Dict[str, Any]) -> None:
    """Best-effort audit + episodic memory; probe result must never crash."""
    try:
        from database import log_audit

        log_audit(
            "STOREFRONT_PROBE",
            "INFO",
            f"storefront probe buyable={result['buyable']} "
            f"({result['passed']}/{result['total']}) @ {result['base_url']}",
            details={"buyable": result["buyable"],
                     "passed": result["passed"],
                     "total": result["total"],
                     "base_url": result["base_url"]},
        )
        from agent_core import memory
        from agents_store import DEFAULT_AGENT_ID

        memory.store(
            agent_id=DEFAULT_AGENT_ID,
            tier=memory.MemoryTier.EPISODIC,
            content=json.dumps(result, ensure_ascii=False),
            metadata={"kind": "storefront_probe",
                      "buyable": result["buyable"]},
            confidence=0.9,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] audit/memory skipped: {exc}")


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    result = probe_storefront(base)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    _audit(result)
    return 0 if result["buyable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

