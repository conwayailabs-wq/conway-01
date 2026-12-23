"""Row 22 - read-only relay client (phase 1: poll and store, never send).

Endpoint and poll-auth format follow upstream `src/social/client.ts` and
`signing.ts` (POST {base}/v1/messages/poll, headers X-Wallet-Address /
X-Signature / X-Timestamp, canonical `Conway:poll:{address}:{iso_ts}`, base58
Ed25519 signature) - signed with the SOCIAL key, never the treasury.

Gates (all must pass, otherwise nothing touches the DB or the network):
SOCIAL_ENABLED, SOCIAL_RELAY_INTEROP_CONFIRMED, an explicit SOCIAL_RELAY_URL
(https, host in SOCIAL_RELAY_HOSTS, no path/query/userinfo, no fallback), and
on Mainnet SOCIAL_MAINNET_ACK. No caller schedules this: the operator runs
scripts/social_poll_once.py.
"""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Dict
from urllib.parse import urlsplit

from agent_core.social import inbox
from agent_core.social.identity import load_social_identity
from agent_core.social.protocol import iso_utc
from config import config
from database import log_audit
from security.network import is_mainnet, urlopen_no_redirect

POLL_PATH = "/v1/messages/poll"
POLL_LIMIT = 50
_MAX_RESPONSE_BYTES = 1024 * 1024
_TIMEOUT_SECONDS = 15.0


class SocialRelayError(RuntimeError):
    """Relay unreachable or answered something we do not accept."""


def relay_base_url() -> str:
    url = (config.SOCIAL_RELAY_URL or "").strip()
    if not url:
        raise inbox.SocialConfigError("SOCIAL_RELAY_URL not set (no default relay)")
    parts = urlsplit(url)
    allowed = {h.strip().lower() for h in (config.SOCIAL_RELAY_HOSTS or "").split(",") if h.strip()}
    if parts.scheme != "https":
        raise inbox.SocialConfigError("SOCIAL_RELAY_URL must be https")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise inbox.SocialConfigError("SOCIAL_RELAY_URL must be a bare https origin")
    if (parts.hostname or "").lower() not in allowed or parts.port not in (None, 443):
        raise inbox.SocialConfigError("SOCIAL_RELAY_URL host not in SOCIAL_RELAY_HOSTS")
    return f"https://{parts.hostname.lower()}"


def _post_json(url: str, headers: Dict[str, str], body: Dict[str, Any]) -> Any:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", **headers},
    )
    # https origin validated by relay_base_url(); redirects refused.
    with urlopen_no_redirect(req, timeout=_TIMEOUT_SECONDS) as resp:  # nosec B310
        raw = resp.read(_MAX_RESPONSE_BYTES + 1)
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise SocialRelayError("relay response too large")
    return json.loads(raw.decode("utf-8"))


def _gate() -> str:
    """Empty string when polling is allowed, otherwise the refusal reason."""
    if not config.SOCIAL_ENABLED:
        return "SOCIAL_ENABLED=false"
    if not config.SOCIAL_RELAY_INTEROP_CONFIRMED:
        return "SOCIAL_RELAY_INTEROP_CONFIRMED=false (DNS/TLS/protocol not confirmed)"
    if is_mainnet(str(config.NETWORK or ""), str(config.SOLANA_RPC_URL or "")) and not config.SOCIAL_MAINNET_ACK:
        return "Mainnet requires SOCIAL_MAINNET_ACK=true"
    return ""


def poll_once() -> Dict[str, Any]:
    refusal = _gate()
    if refusal:
        return {"polled": False, "reason": refusal}
    base = relay_base_url()
    peers = inbox.allowed_peers()
    identity = load_social_identity()
    inbox.ensure_social_schema()
    cursor = inbox.get_cursor()

    timestamp = iso_utc(time.time())
    auth = identity.sign(f"Conway:poll:{identity.pubkey}:{timestamp}".encode("utf-8"))
    try:
        data = _post_json(
            base + POLL_PATH,
            {"X-Wallet-Address": identity.pubkey, "X-Signature": auth, "X-Timestamp": timestamp},
            {"cursor": cursor, "limit": POLL_LIMIT},
        )
    except (OSError, ValueError) as exc:
        raise SocialRelayError(f"relay poll failed: {type(exc).__name__}") from exc
    messages = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(messages, list) or len(messages) > POLL_LIMIT:
        raise SocialRelayError("relay response malformed")
    next_cursor = data.get("next_cursor")

    result = inbox.ingest_batch(messages, own_pubkey=identity.pubkey, peers=peers,
                                next_cursor=next_cursor)
    log_audit("SOCIAL_POLL", "INFO", "social relay batch stored for audit", {
        "received": len(messages),
        "stored": result["stored"],
        "rejected": result["rejected"],
        "samples": result["samples"],
    })
    return {"polled": True, "received": len(messages), **result}
