"""Hermetic tests for the Research Skills SSRF guard (DNS-aware).

No real DNS / network is ever touched: `socket.getaddrinfo` is patched so the
suite stays offline-fast and deterministic.
"""
from __future__ import annotations

import socket
from unittest.mock import patch

from agent_core.skills.research_skills import _is_internal_network_url


# ---------------------------------------------------------------------------
# Literal IPs / suffixes (no DNS)
# ---------------------------------------------------------------------------

def test_blocks_literal_loopback_and_private():
    assert _is_internal_network_url("http://127.0.0.1")
    assert _is_internal_network_url("http://10.0.0.1/x")
    assert _is_internal_network_url("http://192.168.1.1")
    assert _is_internal_network_url("http://[::1]")
    assert _is_internal_network_url("http://localhost")


def test_allows_public_literal_ip():
    assert _is_internal_network_url("http://8.8.8.8") is False
    assert _is_internal_network_url("https://1.1.1.1") is False


def test_blocks_local_suffixes():
    assert _is_internal_network_url("http://foo.local")
    assert _is_internal_network_url("http://foo.internal")


def test_non_http_scheme_blocked():
    assert _is_internal_network_url("file:///etc/passwd")
    assert _is_internal_network_url("ftp://example.com")
    assert _is_internal_network_url("//example.com")


def test_empty_or_malformed_url_blocked():
    assert _is_internal_network_url("") is True
    assert _is_internal_network_url("not a url") is True


# ---------------------------------------------------------------------------
# DNS-aware path (getaddrinfo patched — hermetic)
# ---------------------------------------------------------------------------

def _fake_addrinfo(addr: str) -> list:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, 80))]


def test_resolves_hostname_to_internal_ip_and_blocks():
    with patch.object(socket, "getaddrinfo", return_value=_fake_addrinfo("127.0.0.1")):
        assert _is_internal_network_url("http://127.0.0.1.nip.io")
    with patch.object(socket, "getaddrinfo", return_value=_fake_addrinfo("10.1.2.3")):
        assert _is_internal_network_url("http://private.example.org")


def test_resolves_hostname_to_public_ip_and_allows():
    with patch.object(socket, "getaddrinfo", return_value=_fake_addrinfo("8.8.8.8")):
        assert _is_internal_network_url("http://example.com") is False


def test_any_internal_candidate_blocks_despite_public_mix():
    # A rebinding-style answer with one public + one loopback address must block.
    addrinfo = _fake_addrinfo("8.8.8.8") + _fake_addrinfo("127.0.0.1")
    with patch.object(socket, "getaddrinfo", return_value=addrinfo):
        assert _is_internal_network_url("http://rebind.example.net")


def test_unresolvable_hostname_fails_closed():
    def _raise(*_args, **_kwargs):
        raise socket.gaierror(-2, "Name or service not known")

    with patch.object(socket, "getaddrinfo", side_effect=_raise):
        assert _is_internal_network_url("http://no-such-host.invalid")


def test_empty_resolution_result_fails_closed():
    with patch.object(socket, "getaddrinfo", return_value=[]):
        assert _is_internal_network_url("http://host.invalid")