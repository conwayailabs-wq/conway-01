import pytest
from llm.models import TaskPlan, TaskStepPlan, LLMResponse
from llm.pricing import calculate_cost
from llm.mock_provider import MockProvider
from llm.openai_provider import OpenAIProvider
from llm.client import get_llm_provider
from config import config

def test_pricing_calculation():
    # 5.00/1M in, 15.00/1M out
    cost = calculate_cost("gpt-4o", 1000000, 2000000)
    assert cost == 5.0 + 30.0
    
    # Unknown model fails closed
    with pytest.raises(ValueError, match="CONFIGURATION_ERROR"):
        calculate_cost("unknown-model-xyz", 100, 100)

def test_mock_provider():
    provider = MockProvider()
    response = provider.generate_completion(
        system_prompt="sys", 
        user_prompt="I want to scrape data",
        response_format=TaskPlan
    )
    
    assert response.provider == "mock"
    assert response.model == "mock-model-1"
    assert response.input_tokens == 150
    assert response.output_tokens == 250
    
    plan = TaskPlan.model_validate_json(response.content)
    assert len(plan.steps) == 3
    assert plan.steps[0].tool_name == "WebScraperTool"

def test_mock_provider_transfer_intent():
    provider = MockProvider()
    response = provider.generate_completion(
        system_prompt="sys", 
        user_prompt="Transfer 20 USDC",
        response_format=TaskPlan
    )
    plan = TaskPlan.model_validate_json(response.content)
    tools = [s.tool_name for s in plan.steps]
    assert "SolanaUSDCTransferTool" in tools

def test_openai_provider_missing_key():
    with pytest.raises(ValueError, match="CONFIGURATION_ERROR"):
        OpenAIProvider(api_key="")

def test_client_factory_configuration_error(monkeypatch):
    # The LLM policy (llm/local_llm_gate.py) reads LLM_PROVIDER from the
    # environment — the single source every LLM caller shares.
    monkeypatch.setenv("LLM_PROVIDER", "unknown")
    with pytest.raises(ValueError, match="CONFIGURATION_ERROR"):
        get_llm_provider()

def test_malformed_json_validation():
    bad_json = '{"steps": [{"description": "bad tool", "tool_name": 123}]}'
    with pytest.raises(Exception):
        TaskPlan.model_validate_json(bad_json)
