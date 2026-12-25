import os
import pytest
from unittest.mock import patch, MagicMock

from agent_core.skills.bug_bounty import BugBountyScanner, SecurityError, Finding, ScanResult, Severity
from agent_core.tools import execute_tool

@pytest.fixture
def mock_env(monkeypatch):
    monkeypatch.setenv("CANTINA_API_KEY", "mock_cantina_key")
    monkeypatch.setenv("IMMUNEFI_API_KEY", "mock_immunefi_key")
    monkeypatch.setenv("AGENT_WALLET_ADDRESS", "agent_mock_wallet_123")

def test_submission_success(mock_env):
    """Test successful autonomous submission for a CRITICAL vulnerability."""
    scanner = BugBountyScanner()
    
    # Create a mock finding
    findings = [
        Finding(
            contract_address="SolanaContract123",
            chain="solana",
            vulnerability_type="reentrancy",
            cwe="CWE-841",
            severity=Severity.CRITICAL,
            description="Reentrancy found",
            evidence="Match",
            confidence=0.9
        )
    ]
    
    scan_result = ScanResult(
        contract_address="SolanaContract123",
        chain="solana",
        scan_timestamp=100.0,
        findings=findings,
        scan_duration_ms=50.0,
        source="static_analysis"
    )
    
    with patch("httpx.Client.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"bounty_id": "cantina-001", "status": "processing"}
        mock_post.return_value = mock_resp
        
        response = scanner.submit_to_platform(
            scan_result=scan_result,
            wallet_address="agent_mock_wallet_123",
            platform="cantina"
        )
        
        assert response["bounty_id"] == "cantina-001"
        assert mock_post.called
        
        # Verify payload contains payout_wallet
        call_kwargs = mock_post.call_args.kwargs
        assert call_kwargs["json"]["payout_wallet"] == "agent_mock_wallet_123"
        assert call_kwargs["json"]["findings"][0]["severity"] == "CRITICAL"

def test_submission_blocked_low_severity(mock_env):
    """Test that low severity findings are blocked from submission."""
    scanner = BugBountyScanner()
    
    findings = [
        Finding(
            contract_address="SolanaContract123",
            chain="solana",
            vulnerability_type="front_running",
            cwe="CWE-362",
            severity=Severity.LOW,
            description="Minor ordering issue",
            evidence="Match",
            confidence=0.5
        )
    ]
    
    scan_result = ScanResult(
        contract_address="SolanaContract123",
        chain="solana",
        scan_timestamp=100.0,
        findings=findings,
        scan_duration_ms=50.0,
        source="static_analysis"
    )
    
    with pytest.raises(SecurityError, match="Submission rejected: max severity"):
        scanner.submit_to_platform(scan_result, "agent_wallet", "cantina")

def test_submission_blocked_missing_keys(monkeypatch):
    """Test that missing API keys block submission safely."""
    monkeypatch.delenv("CANTINA_API_KEY", raising=False)
    
    scanner = BugBountyScanner()
    findings = [
        Finding(
            contract_address="SolanaContract123",
            chain="solana",
            vulnerability_type="reentrancy",
            cwe="CWE-841",
            severity=Severity.CRITICAL,
            description="Reentrancy found",
            evidence="Match",
            confidence=0.9
        )
    ]
    
    scan_result = ScanResult(
        contract_address="SolanaContract123",
        chain="solana",
        scan_timestamp=100.0,
        findings=findings,
        scan_duration_ms=50.0,
        source="static_analysis"
    )
    result = scanner.submit_to_platform(scan_result, "agent_wallet", "cantina")
    assert isinstance(result, dict)
    assert result["status"] == "pending_api_key"
    assert "not set" in result["message"]
def test_tool_execute_submit_finding(mock_env):
    """Test the tool bridge integration with the LLM."""
    with patch.object(BugBountyScanner, "scan_contract") as mock_scan:
        with patch.object(BugBountyScanner, "submit_to_platform") as mock_submit:
            
            # Setup mock scan result
            mock_scan.return_value = MagicMock()
            mock_submit.return_value = {"id": "immunefi-101"}
            
            args = {
                "contract_address": "Target123",
                "source_code": "contract code",
                "platform": "immunefi"
            }
            
            # submit_finding is HIGH risk: the skill runs below the policy boundary (L-4)
            from agent_core.tools import _ensure_registry
            result = _ensure_registry().execute("submit_finding", args)
            
            assert result["status"] == "submitted"
            assert result["platform"] == "immunefi"
            assert result["payout_wallet"] == "agent_mock_wallet_123"
            assert mock_scan.called
            assert mock_submit.called
