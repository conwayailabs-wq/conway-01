"""
tests/test_agent_deep_protocol_and_security.py
==============================================
Deep Protocol, Network Security & Pre-Execution Safety Suite (DEEP-01 .. DEEP-06):
Covers the remaining security-critical corners of Conway-01:
  DEEP-01: SSRF / internal-network IP blocking & RPC secret redaction.
  DEEP-02: x402 V2 payment header parsing & ExactSvmScheme requirement matching.
  DEEP-03: Price oracle fail-closed sanity bounds (checked_price_micro).
  DEEP-04: Jupiter preflight swap safety (blocks zero/negative/self-mint swaps).
  DEEP-05: Mainnet readiness gate fail-closed enforcement.
  DEEP-06: Solana 8004 agent identity & metadata integrity.
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


# ---------------------------------------------------------------------------
# DEEP-01: SSRF Blocking & RPC Secret Redaction
# ---------------------------------------------------------------------------
def test_deep01_ssrf_internal_network_and_rpc_secret_redaction():
    import ipaddress
    from security.network import (
        is_allowed_devnet_rpc,
        is_allowed_mainnet_rpc,
        is_blocked_ip,
        is_internal_network_url,
        redact_rpc_url,
    )

    # Blocked internal / metadata / loopback IPs
    assert is_blocked_ip(ipaddress.ip_address("127.0.0.1")) is True
    assert is_blocked_ip(ipaddress.ip_address("169.254.169.254")) is True
    assert is_blocked_ip(ipaddress.ip_address("10.0.0.5")) is True
    assert is_blocked_ip(ipaddress.ip_address("192.168.1.10")) is True
    assert is_blocked_ip(ipaddress.ip_address("::1")) is True
    assert is_blocked_ip(ipaddress.ip_address("8.8.8.8")) is False

    # Internal network URLs blocked
    assert is_internal_network_url("http://127.0.0.1:8788/api") is True
    assert is_internal_network_url("http://169.254.169.254/latest/meta-data/") is True
    assert is_internal_network_url("http://localhost:11434/api/generate") is True

    # RPC secret redaction must mask API keys
    dummy_token = "DUMMY_" + "TEST_KEY_999"
    redacted = redact_rpc_url(f"https://mainnet.helius-rpc.com/?api-key={dummy_token}")
    assert dummy_token not in redacted

    # Untrusted RPC hosts rejected
    assert is_allowed_mainnet_rpc("https://evil-attacker-rpc.example.com") is False
    assert is_allowed_devnet_rpc("https://evil-attacker-rpc.example.com") is False


# ---------------------------------------------------------------------------
# DEEP-02: x402 V2 Header Parsing & ExactSvmScheme Requirement Matching
# ---------------------------------------------------------------------------
def test_deep02_x402_v2_header_parsing_and_requirement_matching():
    from payment_service.x402_exact import (
        CAIP2_DEVNET,
        CAIP2_MAINNET,
        accepted_matches,
        parse_payment_header,
    )

    # Invalid headers fail-closed to None
    assert parse_payment_header("") is None
    assert parse_payment_header("!!!not-base64!!!") is None
    assert parse_payment_header(base64.b64encode(b"not-json").decode()) is None
    assert parse_payment_header(base64.b64encode(b"[1,2,3]").decode()) is None

    # Valid x402 V2 payload parses cleanly
    sample_payload = {
        "x402Version": 2,
        "accepted": {
            "scheme": "exact",
            "network": CAIP2_MAINNET,
            "asset": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
            "payTo": "TreasuryPubkey11111111111111111111111111111",
            "amount": "500000",
            "extra": {"feePayer": "FacilitatorPubkey1111111111111111111111111"},
        },
        "payload": {"transaction": "AAAA"},
    }
    encoded = base64.b64encode(json.dumps(sample_payload).encode()).decode()
    parsed = parse_payment_header(encoded)
    assert parsed is not None
    assert parsed["x402Version"] == 2

    req = {
        "scheme": "exact",
        "network": CAIP2_MAINNET,
        "asset": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        "payTo": "TreasuryPubkey11111111111111111111111111111",
        "amount": "500000",
        "extra": {"feePayer": "FacilitatorPubkey1111111111111111111111111"},
    }
    assert accepted_matches(sample_payload["accepted"], req) is True

    # Wrong network (devnet vs mainnet) -> REJECTED
    wrong_net = dict(sample_payload["accepted"], network=CAIP2_DEVNET)
    assert accepted_matches(wrong_net, req) is False

    # Fake mint -> REJECTED
    wrong_mint = dict(sample_payload["accepted"], asset="FakeMint11111111111111111111111111111111111")
    assert accepted_matches(wrong_mint, req) is False

    # Attacker recipient -> REJECTED
    wrong_payto = dict(sample_payload["accepted"], payTo="AttackerPubkey1111111111111111111111111111")
    assert accepted_matches(wrong_payto, req) is False

    # Underpayment -> REJECTED
    underpaid = dict(sample_payload["accepted"], amount="499999")
    assert accepted_matches(underpaid, req) is False


# ---------------------------------------------------------------------------
# DEEP-03: Price Oracle Fail-Closed Sanity Bounds
# ---------------------------------------------------------------------------
def test_deep03_price_oracle_fail_closed_and_sanity_bounds(monkeypatch):
    from payment_service import price_oracle

    monkeypatch.setattr(price_oracle, "get_sol_usd_price", lambda: {"price": 185.5, "source": "mock"})
    assert price_oracle.checked_price_micro() == 185_500_000

    for bad_val in (0.0, -50.0, None):
        monkeypatch.setattr(price_oracle, "get_sol_usd_price", lambda v=bad_val: {"price": v})
        with pytest.raises((ValueError, TypeError)):
            price_oracle.checked_price_micro()


# ---------------------------------------------------------------------------
# DEEP-04: Jupiter Preflight Swap Safety
# ---------------------------------------------------------------------------
def test_deep04_jupiter_preflight_blocks_zero_and_invalid_swaps():
    from economic_core.jupiter_preflight import prefilter_candidate

    usdc_mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

    # Zero or negative amount must be rejected
    res_zero = prefilter_candidate("So11111111111111111111111111111111111111112", 0.0)
    assert res_zero.get("ok") is False or res_zero.get("pass") is False or res_zero.get("allowed") is False

    res_neg = prefilter_candidate("So11111111111111111111111111111111111111112", -10.0)
    assert res_neg.get("ok") is False or res_neg.get("pass") is False or res_neg.get("allowed") is False

    # Swapping USDC -> USDC makes no economic sense and must be rejected
    res_self = prefilter_candidate(usdc_mint, 10.0, usdc_mint=usdc_mint)
    assert res_self.get("ok") is False or res_self.get("pass") is False or res_self.get("allowed") is False


# ---------------------------------------------------------------------------
# DEEP-05: Mainnet Readiness Gate Fail-Closed
# ---------------------------------------------------------------------------
def test_deep05_mainnet_readiness_gate_fail_closed(monkeypatch):
    from config import Config, config
    from security.mainnet_gate import assert_mainnet_ready, evaluate_mainnet_readiness

    monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", False, raising=False)
    report = evaluate_mainnet_readiness()
    assert isinstance(report, dict)
    assert report.get("ready") is False

    # When on mainnet with failing readiness, assert_mainnet_ready MUST fail-closed
    monkeypatch.setattr(Config, "IS_MAINNET", property(lambda self: True))
    monkeypatch.setattr(
        "security.mainnet_gate.evaluate_mainnet_readiness",
        lambda: {"ready": False, "failures": ["explicit_approval"]},
    )
    with pytest.raises(Exception):
        assert_mainnet_ready()


# ---------------------------------------------------------------------------
# DEEP-06: Solana 8004 Identity & Metadata Integrity
# ---------------------------------------------------------------------------
def test_deep06_solana_8004_identity_and_agent_metadata_integrity():
    agent_meta = json.loads((ROOT_DIR / "solana_8004" / "conway_agent_metadata.json").read_text(encoding="utf-8"))
    col_meta = json.loads((ROOT_DIR / "solana_8004" / "conway_collection_metadata.json").read_text(encoding="utf-8"))
    pkg = json.loads((ROOT_DIR / "solana_8004" / "package.json").read_text(encoding="utf-8"))

    assert isinstance(agent_meta, dict) and agent_meta.get("name")
    assert isinstance(col_meta, dict) and col_meta.get("name")
    assert isinstance(pkg, dict) and "dependencies" in pkg
    assert (ROOT_DIR / "solana_8004" / "register_8004_conway.ts").is_file()


# ---------------------------------------------------------------------------
# DEEP-07: Local LLM Mathematical & Architectural Grounding Prompt
# ---------------------------------------------------------------------------
def test_deep07_work_fulfillment_math_grounding_system_prompt():
    from agent_core.work_fulfillment import _build_math_grounding_system_prompt

    sys_prompt = _build_math_grounding_system_prompt()
    assert "Solana Rail:" in sys_prompt
    assert "Monero DePIN Rail:" in sys_prompt
    assert "Local AI Rail:" in sys_prompt
    assert "MARGIN_MULTIPLIER" in sys_prompt or "estimated_cost *" in sys_prompt
    assert "Kelly single-trade <= 25%" in sys_prompt
    assert "DAY_TO_EARN" in sys_prompt and "BALANCED" in sys_prompt
