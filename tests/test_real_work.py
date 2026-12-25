"""
Phase 7A: Real Work Adversarial Tests (A through T).
"""
import pytest
import time
import json
import uuid
import requests
from unittest.mock import patch
from database import get_db, init_db
from tools import ReadonlyResearchTool
from agent import ConwayAutomatonAgent
from economic_core.persistence import _ensure_schema as _ensure_runway_schema
from metering.persistence import _ensure_schema as _ensure_metering
from economic_core.forecast_persistence import _ensure_schema as _ensure_forecast_schema

def _reset_db():
    init_db()
    _ensure_runway_schema()
    _ensure_metering()
    _ensure_forecast_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM work_products")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM task_authorizations")
        conn.execute("DELETE FROM task_steps")
        conn.execute("UPDATE treasury_allocations SET total_balance_bu = 500000000, operating_budget_bu = 500000000, updated_at = ?", (time.time(),))
        conn.execute("UPDATE agent_state SET is_killed = 0, is_paused = 0")
        conn.execute("UPDATE agents SET is_killed = 0, is_paused = 0")
        conn.execute("DELETE FROM economic_policies")
        conn.execute("""
            INSERT INTO economic_policies (
                policy_id, autonomy_level, min_margin_percent, 
                max_task_budget_base_units, daily_spending_limit_base_units, 
                min_operating_reserve_base_units, updated_at
            ) VALUES ('default_policy', 2, 0.10, 50000000, 100000000, 100000000, ?)
        """, (time.time(),))
        conn.commit()

@pytest.fixture(autouse=True)
def reset(monkeypatch):
    import socket
    _orig_getaddrinfo = socket.getaddrinfo

    def _hermetic_getaddrinfo(host, port, *args, **kwargs):
        if host in ("example.com", "jsonplaceholder.typicode.com"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        return _orig_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", _hermetic_getaddrinfo)
    _reset_db()
    yield

# --- Tool Level Tests ---

def test_A_real_research_retrieval():
    tool = ReadonlyResearchTool()
    # Mock requests to simulate public GET
    with patch('requests.get') as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.iter_content.return_value = [b"Real data response"]
        res_str, cost = tool.execute({"url": "http://example.com"})
        res = json.loads(res_str)
        assert res["status"] == "SUCCESS"
        assert "Real data" in res["data"]
        assert "content_hash" in res

def test_B_readonly_http_enforcement():
    tool = ReadonlyResearchTool()
    res_str, cost = tool.execute({"url": "http://example.com", "method": "POST"})
    res = json.loads(res_str)
    assert res["status"] == "FAILED"
    assert "Only HTTP GET" in res["error"]

def test_C_post_put_delete_rejection():
    tool = ReadonlyResearchTool()
    for method in ["POST", "PUT", "DELETE", "PATCH"]:
        res_str, cost = tool.execute({"url": "http://example.com", "method": method})
        assert "FAILED" in json.loads(res_str)["status"]

def test_D_timeout_handling():
    tool = ReadonlyResearchTool()
    with patch('requests.get', side_effect=requests.exceptions.Timeout("Timeout")):
        res_str, cost = tool.execute({"url": "http://example.com"})
        res = json.loads(res_str)
        assert res["status"] == "FAILED"
        assert "Timeout" in res["error"]

def test_E_malformed_source_handling():
    tool = ReadonlyResearchTool()
    with patch('requests.get', side_effect=requests.exceptions.ConnectionError("Bad DNS")):
        res_str, cost = tool.execute({"url": "http://invalid-url.local"})
        res = json.loads(res_str)
        assert res["status"] == "FAILED"

# --- Agent Level Tests ---

def test_F_G_LLM_token_accounting():
    agent = ConwayAutomatonAgent()
    with patch('requests.get') as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.iter_content.return_value = [b"Data"]
        res = agent.execute_research_task("Test objective")
        assert res["status"] == "SUCCESS"
        assert res["llm_cost_usd"] > 0
        
        with get_db() as conn:
            wp = conn.execute("SELECT * FROM work_products WHERE task_id = ?", (res["task_id"],)).fetchone()
            assert wp["input_tokens"] > 0
            assert wp["output_tokens"] > 0
            assert wp["llm_cost_usd"] > 0

def test_H_resourcemeter_integration():
    agent = ConwayAutomatonAgent()
    with patch('requests.get') as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.iter_content.return_value = [b"Data"]
        res = agent.execute_research_task("Test resource meter")
        assert res["status"] == "SUCCESS"
        
        with get_db() as conn:
            # Check resource meters were recorded in task_resource_usage
            usage = conn.execute("SELECT COUNT(*) FROM task_resource_usage WHERE task_id = ?", (res["task_id"],)).fetchone()[0]
            # Planning + Tool (wrapped in execute_timed) + Synthesis
            assert usage >= 2

def test_I_policy_rejection():
    # Lower max task budget
    with get_db() as conn:
        conn.execute("UPDATE economic_policies SET max_task_budget_base_units = 1")
        conn.commit()
    
    agent = ConwayAutomatonAgent()
    res = agent.execute_research_task("Test policy")
    assert res["status"] == "FAILED"
    assert "POLICY_REJECTED" in res["reason"]

def test_J_budget_rejection():
    # Exhaust daily budget
    with get_db() as conn:
        conn.execute("UPDATE economic_policies SET daily_spending_limit_base_units = 1")
        conn.commit()
        
    agent = ConwayAutomatonAgent()
    res = agent.execute_research_task("Test budget")
    assert res["status"] == "FAILED"
    assert "POLICY_REJECTED" in res["reason"]

def test_K_kill_switch_rejection():
    with get_db() as conn:
        conn.execute("UPDATE agents SET is_killed = 1")
        conn.commit()
        
    agent = ConwayAutomatonAgent()
    res = agent.execute_research_task("Test kill switch")
    assert res["status"] == "FAILED"
    assert "POLICY_REJECTED" in res["reason"]

def test_L_failed_research_no_fabricated_output():
    agent = ConwayAutomatonAgent()
    with patch('requests.get', side_effect=requests.exceptions.ConnectionError("Fail")):
        res = agent.execute_research_task("Test failed research")
        assert res["status"] == "FAILED"
        
        # Check DB to ensure WP is marked failed and no synthesized output
        with get_db() as conn:
            wp = conn.execute("SELECT * FROM work_products ORDER BY created_at DESC LIMIT 1").fetchone()
            assert wp["status"] == "FAILED"
            import json
            output = json.loads(wp["output_json"])
            assert "error" in output
            assert "TOOL_EXECUTION_FAILED" in output["error"]

def test_M_failed_llm_no_fabricated_output():
    agent = ConwayAutomatonAgent()
    with patch('llm.mock_provider.MockProvider.generate_completion', side_effect=Exception("LLM down")):
        res = agent.execute_research_task("Test failed LLM")
        assert res["status"] == "FAILED"
        assert "LLM_PLANNING_FAILED" in res["reason"]

def test_N_work_product_persistence():
    agent = ConwayAutomatonAgent()
    with patch('requests.get') as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.iter_content.return_value = [b"Persisted Data"]
        res = agent.execute_research_task("Test persistence")
        assert res["status"] == "SUCCESS"
        
        with get_db() as conn:
            wp = conn.execute("SELECT * FROM work_products WHERE id = ?", (res["work_product_id"],)).fetchone()
            assert wp is not None
            assert wp["objective"] == "Test persistence"
            assert wp["status"] == "COMPLETED"

def test_O_restart_recovery():
    agent = ConwayAutomatonAgent()
    with patch('requests.get') as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.iter_content.return_value = [b"Data"]
        res = agent.execute_research_task("Test restart")
        assert res["status"] == "SUCCESS"
        
    # Simulate DB reconnect / new instance
    conn2 = get_db()
    wp = conn2.execute("SELECT * FROM work_products WHERE task_id = ?", (res["task_id"],)).fetchone()
    assert wp is not None
    conn2.close()

def test_P_duplicate_execution_prevention():
    agent = ConwayAutomatonAgent()
    with patch('requests.get') as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.iter_content.return_value = [b"Data"]
        res1 = agent.execute_research_task("Idempotent objective")
        assert res1["status"] == "SUCCESS"
        
        res2 = agent.execute_research_task("Idempotent objective")
        assert res2["status"] == "FAILED"
        assert res2["reason"] == "DUPLICATE_EXECUTION_PREVENTED"

def test_Q_virtual_seed_no_extra_auth():
    # Massive virtual seed shouldn't bypass budget policy
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET virtual_seed_bu = 9999999999999")
        conn.execute("UPDATE economic_policies SET daily_spending_limit_base_units = 1")
        conn.commit()
        
    agent = ConwayAutomatonAgent()
    res = agent.execute_research_task("Test virtual seed")
    assert res["status"] == "FAILED"
    assert "POLICY_REJECTED" in res["reason"]

# --- Regression & Security Tests ---

def test_R_phase_5b_regression():
    import payment_service.listener as listener_mod
    import inspect
    src = inspect.getsource(listener_mod)
    assert "getSignaturesForAddress" in src
    for banned in ["sendTransaction", "sendRawTransaction", "sign_transaction"]:
        assert banned not in src

def test_S_phase_6_accounting_regression():
    from economic_core.forecasting import generate_forecast
    # Ensure it doesn't crash and returns proper objects
    f = generate_forecast()
    assert hasattr(f, "baseline")

def test_T_zero_broadcast_spending():
    import tools as tools_mod
    import agent as agent_mod
    import inspect
    for mod in [tools_mod, agent_mod]:
        src = inspect.getsource(mod)
        for banned in [
            "sendTransaction", "sendRawTransaction",
            "Keypair(", "private_key", "secret_key"
        ]:
            assert banned not in src
