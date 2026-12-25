"""
tests/test_sec03_resilient_rpc.py
=================================
Automated test proving SEC-03: Transparent RPC fallback on HTTP 429 and timeouts.
"""
from __future__ import annotations

import io
import json
import urllib.error
from unittest.mock import patch, MagicMock
import pytest

from security.resilient_rpc import rpc_call_with_fallback, ResilientRPCError


def test_rpc_fallback_on_429():
    """Simula RPC 1 retornando HTTP 429 (Rate Limit) e RPC 2 respondendo 200 OK com dados válidos."""
    mock_endpoints = [
        "https://primary-rpc.example.com",
        "https://secondary-backup-rpc.example.com"
    ]

    # Resposta de sucesso do segundo RPC
    success_payload = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"value": 12345}}).encode("utf-8")
    mock_resp_2 = MagicMock()
    mock_resp_2.read.return_value = success_payload
    mock_resp_2.__enter__.return_value = mock_resp_2

    calls = []

    def mock_urlopen(req, timeout=10):
        url = req.full_url
        calls.append(url)
        if "primary-rpc" in url:
            # Lança HTTP 429
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO(b"Rate limited"))
        elif "secondary-backup-rpc" in url:
            return mock_resp_2
        raise RuntimeError("Unexpected URL")

    with patch("security.resilient_rpc.urlopen_no_redirect", side_effect=mock_urlopen):
        res = rpc_call_with_fallback("getBalance", ["dummy_account"], endpoints=mock_endpoints)

    # Verificações
    assert len(calls) == 2
    assert "primary-rpc.example.com" in calls[0]
    assert "secondary-backup-rpc.example.com" in calls[1]
    assert res.get("result", {}).get("value") == 12345


def test_rpc_all_fallbacks_fail_closed():
    """Comprova que se todos os provedores falharem, levanta ResilientRPCError (fail-closed)."""
    mock_endpoints = [
        "https://rpc-1.example.com",
        "https://rpc-2.example.com"
    ]

    def mock_urlopen(req, timeout=10):
        raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b"Offline"))

    with patch("security.resilient_rpc.urlopen_no_redirect", side_effect=mock_urlopen):
        with pytest.raises(ResilientRPCError, match="Todos os provedores RPC falharam"):
            rpc_call_with_fallback("getSlot", [], endpoints=mock_endpoints)

