"""Phase 7 GitHub/GitLab market standards integration tests (SChernykh/p2pool, x402, ERC-8004 / A2A)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from miner_onboarding.onboarding_service import OnboardingService


def test_p2pool_local_stratum_schema_compatibility(tmp_path, monkeypatch):
    """verify_pplns_window_inclusion supports both local/p2pool and SChernykh/p2pool local/stratum JSON."""
    db_path = str(tmp_path / "miner_p7.db")
    svc = OnboardingService(db_path=db_path)
    xmr = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
    miner_id = svc.register_machine(xmr, sol)["miner_id"]
    svc.submit_test_battery(miner_id, 2000.0, "XMRig 6.22.2", 15.0, "sig_x402_phase7_p2pool_stratum_test_001_valid")
    svc.record_share(miner_id, "job_1", "nonce_1", difficulty=50_000.0)

    # 1. Official SChernykh/p2pool --local-api writes <data-api>/local/stratum
    data_api = tmp_path / "p2pool-data"
    local_dir = data_api / "local"
    local_dir.mkdir(parents=True)
    stratum_file = local_dir / "stratum"
    stratum_file.write_text(
        json.dumps({"shares_found": 5, "shares_failed": 0, "current_effort": 85.2}),
        encoding="utf-8",
    )

    res_stratum = svc.verify_pplns_window_inclusion(miner_id, p2pool_data_dir=str(data_api))
    assert res_stratum["included"] is True
    assert res_stratum["window_shares"] == 5
    assert res_stratum["pplns_weight"] == 85.2

    # Zero-effort initial state with shares_found > 0 must still credit shares_found weight cleanly
    stratum_file.write_text(
        json.dumps({"shares_found": 3, "shares_failed": 0, "current_effort": 0.0}),
        encoding="utf-8",
    )
    res_zero_effort = svc.verify_pplns_window_inclusion(miner_id, p2pool_data_dir=str(data_api))
    assert res_zero_effort["included"] is True
    assert res_zero_effort["window_shares"] == 3
    assert res_zero_effort["pplns_weight"] == 3.0

    # 2. Legacy local/p2pool JSON takes priority when present
    p2pool_file = local_dir / "p2pool"
    p2pool_file.write_text(json.dumps({"shares": 12, "pplns_weight": 240.0}), encoding="utf-8")
    res_p2pool = svc.verify_pplns_window_inclusion(miner_id, p2pool_data_dir=str(data_api))
    assert res_p2pool["included"] is True
    assert res_p2pool["window_shares"] == 12
    assert res_p2pool["pplns_weight"] == 240.0


def test_supervisor_script_has_local_api_and_pid_process_name_guard():
    """Verify conway_supervisor.ps1 enables P2Pool --local-api, sets P2POOL_DATA_API_DIR, and checks PS PID name."""
    ps_path = Path(__file__).resolve().parents[1] / "scripts" / "conway_supervisor.ps1"
    src = ps_path.read_text(encoding="utf-8")
    assert '--local-api' in src
    assert 'P2POOL_DATA_API_DIR' in src
    assert 'pwsh|powershell' in src
    assert __import__("re").search(r"mode\s*=\s*\$syncedRandomxMode", src)
    assert 'OllamaUnresponsiveCount' in src
    assert '-ge 3' in src
    assert 'lockPid -ne $PID' in src


def test_agent_card_erc8004_a2a_and_x402_discovery_fields():
    """Agent card exposes A2A / ERC-8004 / x402 V2 discovery fields while keeping backward compatibility."""
    from main import app

    client = TestClient(app)
    for route in ("/.well-known/agent-card.json", "/.well-known/x402.json"):
        resp = client.get(route)
        assert resp.status_code == 200
        card = resp.json()
        assert card["x402Support"] is True
        assert card["active"] is True
        assert card["defaultInputModes"] == ["application/json"]
        assert card["defaultOutputModes"] == ["application/json"]
        assert card["capabilities"]["x402"] is True
        assert card["capabilities"]["erc8004"] is True
        assert "x402-exact-svm" in card["supportedTrust"]
        assert "fips204-mldsa65-envelope" in card["supportedTrust"]
        service_names = {s["name"] for s in card["services"]}
        assert {"agentWallet", "paidWork", "cognitiveReasoningIndex"} <= service_names
