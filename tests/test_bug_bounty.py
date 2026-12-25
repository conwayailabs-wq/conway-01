"""
Test suite for the Bug Bounty skill (Phase R-EARN).

Security contract verified here:
- Detection only: scanner reports patterns, never exploits
- Fail-closed: invalid addresses raise, bad input never crashes the loop
- Network fail-soft: on-chain metadata fetch failure degrades, never raises
- Whitelist wiring: scan/submit/status are reachable via ALLOWED_TOOLS
- Deterministic: finding hashes are stable (dedup-safe)
"""

from __future__ import annotations

import pytest

from agent_core.skills.bug_bounty import (
    BugBountyScanner,
    Finding,
    ScanResult,
    SecurityError,
    Severity,
    SEVERITY_BOUNTY_USD,
)
from agent_core.tools import ALLOWED_TOOLS, execute_tool, ToolBlockedError

SOLANA_ADDRESS_OK = "AuGhHyfM9mZ1Q2gvBFE5QmDq7VNv7bURmTb2kXNm3pT7"  # 44 chars alnum


# ---------------------------------------------------------------------------
# Finding / ScanResult dataclasses
# ---------------------------------------------------------------------------

def test_finding_hash_is_deterministic():
    f1 = Finding(
        contract_address=SOLANA_ADDRESS_OK,
        chain="solana",
        vulnerability_type="reentrancy",
        cwe="CWE-841",
        severity=Severity.CRITICAL,
        description="desc",
        evidence="evidence",
        confidence=0.8,
    )
    f2 = Finding(
        contract_address=SOLANA_ADDRESS_OK,
        chain="solana",
        vulnerability_type="reentrancy",
        cwe="CWE-841",
        severity=Severity.CRITICAL,
        description="desc",
        evidence="evidence",
        confidence=0.8,
    )
    assert f1.finding_hash == f2.finding_hash
    assert len(f1.finding_hash) == 16


def test_finding_hash_changes_with_evidence():
    f1 = Finding(
        contract_address=SOLANA_ADDRESS_OK, chain="solana",
        vulnerability_type="reentrancy", cwe="CWE-841",
        severity=Severity.CRITICAL, description="d", evidence="a", confidence=0.8,
    )
    f2 = Finding(
        contract_address=SOLANA_ADDRESS_OK, chain="solana",
        vulnerability_type="reentrancy", cwe="CWE-841",
        severity=Severity.CRITICAL, description="d", evidence="b", confidence=0.8,
    )
    assert f1.finding_hash != f2.finding_hash


def test_expected_bounty_usd_uses_confidence():
    f = Finding(
        contract_address=SOLANA_ADDRESS_OK, chain="solana",
        vulnerability_type="reentrancy", cwe="CWE-841",
        severity=Severity.CRITICAL, description="d", evidence="e", confidence=0.5,
    )
    sr = ScanResult(
        contract_address=SOLANA_ADDRESS_OK,
        chain="solana",
        scan_timestamp=0.0,
        findings=[f],
        scan_duration_ms=1.0,
        source="static_analysis",
    )
    assert sr.expected_bounty_usd == pytest.approx(5000.0 * 0.5)


def test_severity_bounty_map_is_sane():
    assert SEVERITY_BOUNTY_USD[Severity.CRITICAL] >= SEVERITY_BOUNTY_USD[Severity.HIGH]
    assert SEVERITY_BOUNTY_USD[Severity.HIGH] >= SEVERITY_BOUNTY_USD[Severity.MEDIUM]
    assert SEVERITY_BOUNTY_USD[Severity.MEDIUM] >= SEVERITY_BOUNTY_USD[Severity.LOW]
    # ---------------------------------------------------------------------------
# Scanner behavior
# ---------------------------------------------------------------------------

def test_invalid_address_raises_security_error():
    scanner = BugBountyScanner(chain="solana")
    with pytest.raises(SecurityError):
        scanner.scan_contract(contract_address="short")


def test_non_alnum_address_rejected():
    scanner = BugBountyScanner(chain="solana")
    with pytest.raises(SecurityError):
        scanner.scan_contract(contract_address="not-valid!address-" * 4)


def test_static_analysis_finds_reentrancy():
    scanner = BugBountyScanner(chain="solana")
    source = "function withdraw() { call.value(amount); balance[msg.sender] -= amount; }"
    result = scanner.scan_contract(
        contract_address=SOLANA_ADDRESS_OK,
        source_code=source,
    )
    assert isinstance(result, ScanResult)
    vulns = {f.vulnerability_type for f in result.findings}
    assert "reentrancy" in vulns


def test_static_analysis_clean_source_no_reentrancy():
    scanner = BugBountyScanner(chain="solana")
    source = "function add(a) { return a + 1; }"
    result = scanner.scan_contract(
        contract_address=SOLANA_ADDRESS_OK,
        source_code=source,
    )
    assert all(f.vulnerability_type != "reentrancy" for f in result.findings)


def test_metadata_fetch_fails_soft():
    """scan without source must not crash even when network is unavailable."""
    scanner = BugBountyScanner(chain="solana", timeout=0.001)
    result = scanner.scan_contract(contract_address=SOLANA_ADDRESS_OK)
    assert isinstance(result, ScanResult)


def test_scan_count_and_cache_tracked():
    scanner = BugBountyScanner(chain="solana")
    scanner.scan_contract(contract_address=SOLANA_ADDRESS_OK, source_code="transfer")
    scanner.scan_contract(contract_address=SOLANA_ADDRESS_OK, source_code="call.value")
    assert scanner.total_scans == 2
    assert SOLANA_ADDRESS_OK in scanner.cached_results


def test_ethereum_address_validation():
    scanner = BugBountyScanner(chain="ethereum")
    addr = "0x" + "1" * 40
    assert scanner._is_valid_address(addr) is True
    # ---------------------------------------------------------------------------
# Tool wiring (ALLOWED_TOOLS bridge)
# ---------------------------------------------------------------------------

def test_scan_tools_registered_in_whitelist():
    assert "scan_contract" in ALLOWED_TOOLS
    assert "submit_finding" in ALLOWED_TOOLS
    assert "get_bounty_status" in ALLOWED_TOOLS


def test_scan_contract_via_bridge():
    out = ALLOWED_TOOLS["scan_contract"]({
        "chain": "solana",
        "contract_address": SOLANA_ADDRESS_OK,
        "source_code": "call.value(1);",
    })
    assert out["contract_address"] == SOLANA_ADDRESS_OK
    assert isinstance(out["findings"], list)
    assert "scan_duration_ms" in out
    assert "expected_bounty_usd" in out


def test_scan_contract_invalid_via_bridge_returns_error_dict():
    out = ALLOWED_TOOLS["scan_contract"]({
        "chain": "solana",
        "contract_address": "bad!",
    })
    assert "error" in out


def test_submit_finding_via_bridge_returns_audit():
    out = ALLOWED_TOOLS["submit_finding"]({
        "finding": {"contract_address": SOLANA_ADDRESS_OK, "severity": "HIGH"},
    })
    assert out.get("error") is None
    assert "status" in out


def test_get_bounty_status_via_bridge():
    out = ALLOWED_TOOLS["get_bounty_status"]({})
    assert "scanner_total_scans" in out
    assert "cached_results" in out


def test_execute_tool_end_to_end():
    # scan_contract is HIGH risk: the skill runs below the policy boundary (L-4)
    from agent_core.tools import _ensure_registry
    out = _ensure_registry().execute("scan_contract", {
        "chain": "solana",
        "contract_address": SOLANA_ADDRESS_OK,
        "source_code": "function x(){ transfer.balance; }",
    })
    assert isinstance(out, dict)
    assert "contract_address" in out


def test_blocked_tools_unchanged():
    assert "shell" not in ALLOWED_TOOLS
    assert "broadcast" not in ALLOWED_TOOLS
    with pytest.raises(ToolBlockedError):
        execute_tool("shell", {})
