#!/usr/bin/env python3
"""Minimal read-only client: discover Conway-01 x402 V2 services and verify the Genesis Passport offline."""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "verifier"))

from verify_passport_offline import verify_snapshot_offline  # noqa: E402

BASE_URL = "https://conwayagent.net"
GENESIS_PASSPORT_ID = "aac_pass_8e9bbd45a508"
GENESIS_ASSET = "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK"


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "conway01-client/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    print("1) Fetching A2A Agent Card...")
    card = _get_json(f"{BASE_URL}/.well-known/agent-card.json")
    print(f"   Agent: {card.get('name')} | x402Support={card.get('x402Support')}")

    print("2) Fetching x402 V2 Work Catalog...")
    work = _get_json(f"{BASE_URL}/api/x402/work")
    services = work.get("services") or []
    print(f"   Live x402 services: {len(services)} | payTo={work.get('payTo')}")
    for svc in services[:5]:
        print(f"   - {svc.get('service_id')}: ${svc.get('price_usdc')} USDC")

    print("3) Fetching & Offline-Verifying Genesis Soulbound Passport...")
    snapshot = _get_json(f"{BASE_URL}/api/metaplex/passport/{GENESIS_PASSPORT_ID}/snapshot.json")
    result = verify_snapshot_offline(snapshot, expected_asset=GENESIS_ASSET)
    print(json.dumps(result, indent=2))

    print("4) Requesting Live HTTP 402 V2 Quote (POST /api/x402/work)...")
    req_402 = urllib.request.Request(
        f"{BASE_URL}/api/x402/work",
        data=json.dumps({"kind": "pump_radar", "request": "Inspect live Solana signals"}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "conway01-client/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req_402, timeout=15) as resp:
            print(f"   Unexpected HTTP {resp.status}")
    except urllib.error.HTTPError as err:
        if err.code != 402:
            raise
        body_402 = json.loads(err.read().decode("utf-8"))
        exact = next((a for a in (body_402.get("accepts") or []) if a.get("scheme") == "exact"), {})
        print(
            f"   HTTP 402 OK | scheme={exact.get('scheme')} | network={exact.get('network')} "
            f"| amount={exact.get('amount')} atomic USDC | payTo={exact.get('payTo')}"
        )

    return 0 if result["verified_offline"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
