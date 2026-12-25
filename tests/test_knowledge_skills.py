"""
tests/test_knowledge_skills.py
==============================
Unit tests for canonical Knowledge Library skills (Phase COGN).

Verifies that Conway-01 can deterministically query and retrieve canonical
operational playbooks, DeFi specifications, and error recovery procedures
through the SkillRegistry and ALLOWED_TOOLS whitelist.
"""
from __future__ import annotations

import pytest

from agent_core.policy_engine import PolicyEngine, tool_risk_level
from agent_core.skills.registry import SkillRegistry
from agent_core.tools import ALLOWED_TOOLS, execute_tool, _ensure_registry
from agent_core.skills.knowledge_skills import (
    register_knowledge_skills,
    handler_consult_knowledge_library,
    KnowledgeNavigator,
)


@pytest.fixture(autouse=True)
def _ensure_skills_registered():
    _ensure_registry()


def test_knowledge_skill_registered_in_registry():
    reg = SkillRegistry()
    skill = reg.get_skill("consult_knowledge_library")
    assert skill is not None
    assert skill.name == "consult_knowledge_library"
    assert skill.version == "1.0.0"
    assert "read_knowledge" in skill.permissions


def test_knowledge_skill_in_allowed_tools():
    assert "consult_knowledge_library" in ALLOWED_TOOLS
    assert callable(ALLOWED_TOOLS["consult_knowledge_library"])


def test_knowledge_skill_policy_risk_level():
    risk = tool_risk_level("consult_knowledge_library")
    assert risk == "LOW"

    # Evaluated by PolicyEngine with benign args -> allow
    verdict, reason = PolicyEngine.evaluate_tool(
        "consult_knowledge_library",
        {"query": "raydium slippage"},
    )
    assert verdict == "allow"



def test_consult_knowledge_empty_args_lists_catalog():
    res = execute_tool("consult_knowledge_library", {})
    assert res["status"] == "LIBRARY_INDEX"
    assert "domains" in res
    assert len(res["domains"]) >= 4
    domain_ids = [d["id"] for d in res["domains"]]
    assert "solana_defi" in domain_ids
    assert "core" in domain_ids


def test_consult_knowledge_search_query():
    res = execute_tool("consult_knowledge_library", {"query": "raydium slippage"})
    assert res["status"] == "MATCHES_FOUND"
    assert "matched_topics" in res
    matched_ids = [t["id"] for t in res["matched_topics"]]
    assert "raydium_clmm_cpmm" in matched_ids
    assert "top_topic_content" in res
    assert "content" in res["top_topic_content"]
    assert len(res["top_topic_content"]["content"]) > 0


def test_consult_knowledge_exact_topic():
    res = execute_tool("consult_knowledge_library", {"topic_id": "solana_runtime_rules"})
    assert res["status"] == "FOUND"
    assert res["topic_id"] == "solana_runtime_rules"
    assert "content" in res
    assert "blockhash" in res["content"].lower() or "slot" in res["content"].lower()


def test_consult_knowledge_nonexistent_topic():
    res = execute_tool("consult_knowledge_library", {"topic_id": "nonexistent_procedure_xyz"})
    assert res["status"] == "NOT_FOUND"
    assert "error" in res


def test_consult_knowledge_no_match():
    res = execute_tool(
        "consult_knowledge_library",
        {"query": "xyzzy_unrelated_nonsense_word_12345"}
    )
    assert res["status"] == "NO_MATCH"
    assert "message" in res


def test_consult_knowledge_max_chars_truncation():
    res = execute_tool(
        "consult_knowledge_library",
        {"topic_id": "solana_runtime_rules", "max_chars": 200}
    )
    assert res["status"] == "FOUND"
    assert len(res["content"]) <= 250


def test_no_forbidden_imports_in_knowledge_skills():
    with open("agent_core/skills/knowledge_skills.py", "r", encoding="utf-8") as f:
        code = f.read()
    assert "wallet" not in code.lower() or "agent_wallet" not in code
    assert "keypair" not in code.lower()
    assert "broadcast" not in code.lower()
