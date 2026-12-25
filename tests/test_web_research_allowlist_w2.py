"""W-2 (2026-10-13): web_research egress is closed by default and SSRF checks
cover non-global and IPv4-embedding IPv6 destinations.

Before: any public host was fetchable (the LLM picks the URL) and the SSRF guard
let through CGNAT 100.64/10 (cloud metadata on some providers) and NAT64
64:ff9b::/96 addresses that map to 127.0.0.1. Hermetic: urlopen and DNS stubbed.
"""
import ipaddress

import pytest

from agent_core.skills import research_skills as rs
from config import config
from security.network import is_blocked_ip, is_internal_network_url


class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"page"


@pytest.fixture
def fetched(monkeypatch):
    calls = []
    monkeypatch.setattr(rs, "urlopen_no_redirect",
                        lambda req, timeout=None: calls.append(req.full_url) or _Resp())
    monkeypatch.setattr(rs, "_is_internal_network_url", lambda u: False)  # DNS not under test here
    return calls


def test_empty_allowlist_blocks_everything(monkeypatch, fetched):
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "")
    out = rs._handler_web_research({"url": "https://example.com/page"})
    assert "error" in out and "allowlist" in out["error"]
    assert fetched == []


def test_unset_attribute_blocks_everything(monkeypatch, fetched):
    monkeypatch.delattr(type(config), "WEB_RESEARCH_ALLOWED_HOSTS", raising=False)
    monkeypatch.delattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", raising=False)
    assert "error" in rs._handler_web_research({"url": "https://example.com/page"})
    assert fetched == []


@pytest.mark.parametrize("url, allowed", [
    ("https://docs.solana.com/x", True),           # exact entry
    ("https://api.example.org/x", True),           # *.example.org -> subdomain
    ("https://example.org/x", False),              # wildcard does not cover the apex
    ("https://evilexample.org/x", False),          # suffix without dot boundary
    ("https://docs.solana.com.evil.io/x", False),  # allowlisted name as a prefix
    ("https://solana.com/x", False),               # not listed
    ("https://DOCS.SOLANA.COM./x", True),          # case / trailing dot normalized
])
def test_allowlist_matching(monkeypatch, fetched, url, allowed):
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "docs.solana.com, *.example.org")
    out = rs._handler_web_research({"url": url})
    assert (out.get("status") == "SUCCESS") is allowed
    assert (fetched != []) is allowed


def test_non_string_url_is_refused(monkeypatch, fetched):
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "docs.solana.com")
    assert "error" in rs._handler_web_research({"url": ["https://docs.solana.com"]})
    assert fetched == []


def test_allowlisted_host_resolving_to_private_ip_is_still_blocked(monkeypatch):
    """The allowlist never bypasses the DNS-aware SSRF check."""
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "docs.solana.com")
    import socket
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))])
    called = []
    monkeypatch.setattr(rs, "urlopen_no_redirect", lambda *a, **k: called.append(1) or _Resp())
    out = rs._handler_web_research({"url": "https://docs.solana.com/x"})
    assert "error" in out and called == []


@pytest.mark.parametrize("addr", [
    "100.64.0.1", "100.100.100.200",   # CGNAT / shared address space
    "64:ff9b::7f00:1",                  # NAT64 -> 127.0.0.1
    "64:ff9b::a9fe:a9fe",               # NAT64 -> 169.254.169.254
    "64:ff9b::a00:1",                   # NAT64 -> 10.0.0.1
    "64:ff9b::6440:1",                  # NAT64 -> 100.64.0.1 (CGNAT)
    "64:ff9b:1::7f00:1",                # local-use NAT64 (RFC 8215), not global
    "2002:7f00:1::",                    # 6to4 -> 127.0.0.1
    "::ffff:169.254.169.254",           # IPv4-mapped metadata
    "198.18.0.1", "240.0.0.1", "192.0.2.1",
])
def test_non_global_destinations_are_blocked(addr):
    assert is_blocked_ip(ipaddress.ip_address(addr)) is True


@pytest.mark.parametrize("addr", ["8.8.8.8", "1.1.1.1", "2606:4700::1111",
                                  "64:ff9b::808:808",     # NAT64 -> 8.8.8.8
                                  "64:ff9b::4c4c:153d"])  # NAT64 -> 76.76.21.61 (docs.solana.com)
def test_public_destinations_are_not_blocked(addr):
    assert is_blocked_ip(ipaddress.ip_address(addr)) is False


def test_hostname_resolving_to_nat64_loopback_is_internal(monkeypatch):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::7f00:1", 0, 0, 0))])
    assert is_internal_network_url("https://looks-public.example/x") is True


def test_hostname_resolving_to_public_nat64_is_not_internal(monkeypatch):
    """Phase 1 soak (2026-10-13): on a NAT64/DNS64 network docs.solana.com also
    resolves to 64:ff9b::/96. ip.is_reserved flagged those and blocked every
    dual-stack host before the embedded IPv4 was ever checked."""
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::4c4c:153d", 0, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("76.76.21.61", 0)),
    ])
    assert is_internal_network_url("https://docs.solana.com/x") is False


def test_mixed_public_and_nat64_private_resolution_is_internal(monkeypatch):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("76.76.21.61", 0)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::a9fe:a9fe", 0, 0, 0)),
    ])
    assert is_internal_network_url("https://docs.solana.com/x") is True
