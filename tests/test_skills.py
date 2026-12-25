"""
tests/test_skills.py
====================
Phase 13H — Unit tests for the Skill Registry and local skills
"""
from __future__ import annotations

import pytest
from agent_core.skills.registry import SkillRegistry, Skill, SkillBlockedError, SkillSchemaValidationError
from agent_core.skills.local_skills import register_local_skills

def _fresh_registry():
    # Singleton reset for testing
    SkillRegistry._instance = None
    registry = SkillRegistry()
    register_local_skills()
    return registry

def test_tch06_skill_registry_load():
    registry = _fresh_registry()
    schemas = registry.get_all_schemas()
    assert "system_status" in schemas
    assert "calculator" in schemas
    
def test_tch07_unknown_skill_blocked():
    registry = _fresh_registry()
    with pytest.raises(SkillBlockedError):
        registry.execute("malicious_shell", {})

def test_tch08_schema_validation():
    registry = _fresh_registry()
    
    # Missing arg
    with pytest.raises(SkillSchemaValidationError):
        registry.execute("calculator", {"operation": "add", "a": 5})
        
    # Wrong type
    with pytest.raises(SkillSchemaValidationError):
        registry.execute("calculator", {"operation": "add", "a": "5", "b": 10})
        
def test_tch09_calculator_execution():
    registry = _fresh_registry()
    res = registry.execute("calculator", {"operation": "add", "a": 5, "b": 10})
    assert res["result"] == 15

def test_tch10_no_forbidden_imports():
    # Check that skills modules do not import wallet or Keypair
    with open("agent_core/skills/local_skills.py") as f:
        content = f.read()
    assert "wallet" not in content
    assert "Keypair" not in content
    assert "send_and_confirm" not in content
