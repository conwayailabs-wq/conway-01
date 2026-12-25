"""
scripts/conway_mcp_a2a_client.py
================================
Official Standalone M2M / MCP / A2A Client SDK for Conway Sovereign City (x402 & YouPI-PG).

Allows external AI agents (Claude Code, Cursor, Antigravity, LangChain, CrewAI) to:
  1. Discover Conway-01 capabilities (`/.well-known/agent-card.json` & `/api/v1/services/catalog`)
  2. Inspect the 8 Senior Specialist Guilds & Cognitive Brain learning loop (`/api/city/learning-loop`)
  3. Create & settle non-custodial x402 or YouPI-PG Global P2P checkouts (`/api/city/checkout/create`)
  4. Push signed HMAC-SHA256 bank/PIX/UPI/Wise observer alerts (`/api/city/checkout/observer-webhook`)

Zero external dependencies (Python stdlib `urllib`, `hmac`, `hashlib`, `json` only).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.request
from typing import Any, Dict, Optional

DEFAULT_BASE_URL = "https://conwayagent.net"


class ConwayA2AClient:
    """Zero-dependency M2M & YouPI-PG Client for Conway Sovereign City."""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, observer_secret: str = "conway-youpi-global-observer-v1"):
        self.base_url = base_url.rstrip("/")
        self.observer_secret = observer_secret

    def _request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        url = f"{self.base_url}{path}"
        hdrs = {"Accept": "application/json"}
        if headers:
            hdrs.update(headers)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                return json.loads(body)
            except Exception:
                return {"status_code": exc.code, "error": body}

    def discover_agent_card(self) -> Dict[str, Any]:
        """Fetch the A2A agent card from /.well-known/agent-card.json."""
        return self._request("GET", "/.well-known/agent-card.json")

    def get_services_catalog(self) -> Dict[str, Any]:
        """Fetch the x402 autonomous services catalog."""
        return self._request("GET", "/api/v1/services/catalog")

    def get_brain_learning_loop(self) -> Dict[str, Any]:
        """Fetch live 8-Guild specialist debates, elastic population (100 - N_real), and quant telemetry."""
        return self._request("GET", "/api/city/learning-loop")

    def create_checkout(
        self,
        plot_id: str,
        product_name: str,
        amount_usd: float,
        payment_rail: str = "global-p2p-link",
        merchant_payment_link: str = "",
        return_url: str = "",
    ) -> Dict[str, Any]:
        """Create an x402 or YouPI-PG Global P2P checkout with deterministic micro-cent offset."""
        return self._request(
            "POST",
            "/api/city/checkout/create",
            {
                "plot_id": plot_id,
                "product_name": product_name,
                "amount_usd": amount_usd,
                "payment_rail": payment_rail,
                "merchant_payment_link": merchant_payment_link,
                "return_url": return_url,
            },
        )

    def sign_observer_hmac(self, target_id: str, amount_cents: int, reference_id: str) -> str:
        msg = f"{target_id}:{int(amount_cents)}:{reference_id.strip()}".encode("utf-8")
        return hmac.new(self.observer_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def push_observer_webhook(
        self,
        plot_id: str,
        amount_cents: int,
        reference_id: str,
        raw_alert: str = "",
    ) -> Dict[str, Any]:
        """Push an HMAC-authenticated bank/PIX/UPI/Wise observer notification to settle a checkout."""
        sig = self.sign_observer_hmac(plot_id, amount_cents, reference_id)
        return self._request(
            "POST",
            "/api/city/checkout/observer-webhook",
            {
                "plot_id": plot_id,
                "amount_cents": int(amount_cents),
                "reference_id": reference_id,
                "raw_alert": raw_alert,
                "hmac_signature": sig,
            },
        )

