"""Row 22 - interoperability check against the REAL relay (operator-run only).

Skipped unless SOCIAL_INTEROP_RELAY_URL is set. It must pass before the
operator sets SOCIAL_RELAY_INTEROP_CONFIRMED=true. It is read-only: a
throwaway in-memory Ed25519 identity (never the .secrets social key, never a
wallet key) polls once and nothing is stored.

    SOCIAL_INTEROP_RELAY_URL=https://social.conway.tech python -P -m pytest tests/test_social_relay_interop_r22.py

Expected today: FAIL at the protocol step - upstream's relay poll response
carries no per-message `signature` and `nonce` is optional (src/social/client.ts),
so our fail-closed verifier would reject every message.
"""
import os
import socket
import ssl

import pytest

from config import config
from agent_core.social import relay
from agent_core.social.identity import SocialIdentity
from agent_core.social.protocol import iso_utc

URL = os.getenv("SOCIAL_INTEROP_RELAY_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="operator-run: set SOCIAL_INTEROP_RELAY_URL")


@pytest.fixture
def base(monkeypatch):
    monkeypatch.setattr(config, "SOCIAL_RELAY_URL", URL)
    return relay.relay_base_url()


def test_dns_resolves(base):
    host = base.split("://", 1)[1]
    assert socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)


def test_tls_certificate_valid_for_host(base):
    host = base.split("://", 1)[1]
    ctx = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=10) as raw:
        with ctx.wrap_socket(raw, server_hostname=host) as tls:
            assert tls.version() in ("TLSv1.2", "TLSv1.3")
            assert tls.getpeercert()


def test_poll_protocol_compatible(base):
    throwaway = SocialIdentity(os.urandom(32))
    ts = iso_utc(__import__("time").time())
    data = relay._post_json(
        base + relay.POLL_PATH,
        {
            "X-Wallet-Address": throwaway.pubkey,
            "X-Signature": throwaway.sign(f"Conway:poll:{throwaway.pubkey}:{ts}".encode()),
            "X-Timestamp": ts,
        },
        {"cursor": None, "limit": 1},
    )
    assert isinstance(data, dict) and isinstance(data.get("messages"), list)
    for msg in data["messages"]:
        assert msg.get("signature") and msg.get("nonce"), "relay does not carry signature+nonce"
