"""Unit tests for fail-closed x402 Outbound Buyer (budget, quotes, SSRF, delivery hash)."""

import base64
import hashlib
import io
import json
import socket
import urllib.error
from unittest.mock import patch

from payment_service.x402_buyer import (
    MAX_X402_RESPONSE_BYTES,
    USDC_MAINNET_MINT,
    evaluate_x402_purchase_budget,
    execute_x402_purchase,
    parse_402_payment_required,
)


def test_budget_respects_caps_and_reserves():
    ok = evaluate_x402_purchase_budget(0.10, usdc_balance=0.997953, sol_balance=0.077758)
    assert ok["allowed"] is True
    assert ok["remaining_usdc_after"] == 0.897953

    over_cap = evaluate_x402_purchase_budget(0.50, usdc_balance=5.0, sol_balance=0.1)
    assert over_cap["allowed"] is False
    assert "exceeds_per_buy_cap" in over_cap["reason"]

    low_sol = evaluate_x402_purchase_budget(0.05, usdc_balance=1.0, sol_balance=0.005)
    assert low_sol["allowed"] is False
    assert "below_sol_reserve" in low_sol["reason"]

    low_usdc = evaluate_x402_purchase_budget(0.20, usdc_balance=0.25, sol_balance=0.1)
    assert low_usdc["allowed"] is False
    assert "insufficient_spendable_usdc" in low_usdc["reason"]


def test_parse_402_rejects_devnet_and_accepts_mainnet_usdc():
    dev_doc = {
        "accepts": [{
            "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
            "asset": USDC_MAINNET_MINT,
            "payTo": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "maxAmountRequired": "50000",
        }]
    }
    assert parse_402_payment_required({}, json.dumps(dev_doc).encode()) is None

    main_doc = {
        "accepts": [{
            "network": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
            "scheme": "exact",
            "asset": USDC_MAINNET_MINT,
            "payTo": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "maxAmountRequired": "50000",
        }]
    }
    b64 = base64.b64encode(json.dumps(main_doc).encode()).decode()
    parsed = parse_402_payment_required({"PAYMENT-REQUIRED": b64}, b"")
    assert parsed is not None
    assert parsed["price_usd"] == 0.05


def test_execute_x402_purchase_blocks_ssrf_and_verifies_delivery_hash():
    ssrf = execute_x402_purchase("http://127.0.0.1:8000/api/x402/work", {}, usdc_balance=1.0, sol_balance=0.1)
    assert ssrf["status"] == "BLOCKED"

    main_doc = {
        "accepts": [{
            "network": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
            "scheme": "exact",
            "asset": USDC_MAINNET_MINT,
            "payTo": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "maxAmountRequired": "50000",
        }]
    }
    err_402 = urllib.error.HTTPError(
        "https://api.example.com/x402", 402, "Payment Required", {}, io.BytesIO(json.dumps(main_doc).encode())
    )

    class _FakeResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"insight":"sol-liquidity-ok"}'

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]), \
         patch("payment_service.x402_buyer.urlopen_no_redirect", side_effect=[err_402, _FakeResp()]):
        res = execute_x402_purchase(
            "https://api.example.com/x402",
            {"kind": "analysis"},
            usdc_balance=0.997953,
            sol_balance=0.077758,
            payment_callback=lambda q: "signed_b64_payload",
            allow_live=True,
        )
    assert res["ok"] is True
    assert res["status"] == "PAID_DELIVERED"
    assert res["delivery_sha256"] == hashlib.sha256(b'{"insight":"sol-liquidity-ok"}').hexdigest()


def test_execute_x402_purchase_refuses_redirect():
    """3xx redirects must be refused by urlopen_no_redirect and never followed."""
    redirect_302 = urllib.error.HTTPError(
        "https://api.example.com/x402", 302, "redirect refused (302)",
        {"Location": "http://127.0.0.1:8443/sign"}, io.BytesIO(b""),
    )
    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]), \
         patch("payment_service.x402_buyer.urlopen_no_redirect", side_effect=redirect_302):
        res = execute_x402_purchase(
            "https://api.example.com/x402",
            {"kind": "analysis"},
            usdc_balance=1.0,
            sol_balance=0.1,
        )
    assert res["ok"] is False
    assert res["status"] == "HTTP_ERROR"
    assert res["http_status"] == 302


def test_execute_x402_purchase_blocks_dns_ssrf_and_ipv6():
    """DNS resolving to private/loopback/link-local IPs and IPv6 loopback must be blocked."""
    assert execute_x402_purchase("https://[::1]/x402", {}, usdc_balance=1.0, sol_balance=0.1)["status"] == "BLOCKED"
    assert execute_x402_purchase("https://169.254.169.254/latest", {}, usdc_balance=1.0, sol_balance=0.1)["status"] == "BLOCKED"

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]):
        dns_ssrf = execute_x402_purchase("https://rebind.example.com/x402", {}, usdc_balance=1.0, sol_balance=0.1)
    assert dns_ssrf["ok"] is False
    assert dns_ssrf["status"] == "BLOCKED"


def test_execute_x402_purchase_rejects_oversized_response():
    """Responses exceeding MAX_X402_RESPONSE_BYTES (declared or streaming) must fail closed."""
    class _HeaderTooBig:
        headers = {"Content-Length": str(MAX_X402_RESPONSE_BYTES + 1)}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return b""

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]), \
         patch("payment_service.x402_buyer.urlopen_no_redirect", return_value=_HeaderTooBig()):
        res_hdr = execute_x402_purchase("https://api.example.com/x402", {}, usdc_balance=1.0, sol_balance=0.1)
    assert res_hdr["ok"] is False
    assert res_hdr["status"] == "RESPONSE_TOO_LARGE"

    class _StreamingTooBig:
        headers = {}
        def __init__(self):
            self._calls = 0
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1):
            self._calls += 1
            return b"x" * 65536 if self._calls <= 40 else b""

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]), \
         patch("payment_service.x402_buyer.urlopen_no_redirect", return_value=_StreamingTooBig()):
        res_stream = execute_x402_purchase("https://api.example.com/x402", {}, usdc_balance=1.0, sol_balance=0.1)
    assert res_stream["ok"] is False
    assert res_stream["status"] == "RESPONSE_TOO_LARGE"
