"""
test_knowledge_bridge.py
========================
Tests the knowledge_skill_bridge integration with Conway's SkillRegistry.
"""
import os
import sys
import unittest

curr_dir = os.path.dirname(os.path.abspath(__file__))
skill_root = os.path.dirname(curr_dir)
REPO_ROOT = os.path.abspath(os.path.join(skill_root, "..", "..", ".."))

sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, skill_root)

from knowledge_skill_bridge import (
    handler_consult_knowledge_library,
    register_knowledge_skill,
)
from agent_core.skills.registry import SkillRegistry


class TestKnowledgeBridge(unittest.TestCase):
    def test_handler_query_search(self):
        # 1. Search for Raydium
        res = handler_consult_knowledge_library({"query": "raydium slippage"})
        self.assertEqual(res["status"], "MATCHES_FOUND")
        self.assertGreater(len(res["matched_topics"]), 0)
        self.assertIn("top_topic_content", res)
        self.assertIn("0.5", res["top_topic_content"]["content"])

    def test_handler_exact_topic_fetch(self):
        # 2. Exact topic read
        res = handler_consult_knowledge_library({"topic_id": "x402_protocol_spec"})
        self.assertEqual(res["status"], "FOUND")
        self.assertEqual(res["topic_id"], "x402_protocol_spec")
        self.assertEqual(res["epistemic_class"], "A")
        self.assertIn("ExactSvmScheme", res["content"])

    def test_handler_empty_catalog_listing(self):
        # 3. Empty args -> library index
        res = handler_consult_knowledge_library({})
        self.assertEqual(res["status"], "LIBRARY_INDEX")
        self.assertGreaterEqual(len(res["domains"]), 4)

    def test_handler_no_match(self):
        # 4. Nonexistent search
        res = handler_consult_knowledge_library({"query": "nonsensequery123456789"})
        self.assertEqual(res["status"], "NO_MATCH")

    def test_skill_registry_execution(self):
        # 5. Test real registration and execution through SkillRegistry
        reg = SkillRegistry()
        # Reset if needed or register
        ok = register_knowledge_skill(reg)
        self.assertTrue(ok)
        self.assertIsNotNone(reg.get_skill("consult_knowledge_library"))

        # Execute through SkillRegistry.execute()
        exec_res = reg.execute("consult_knowledge_library", {"query": "orca tick array"})
        self.assertEqual(exec_res["status"], "MATCHES_FOUND")
        self.assertIn("top_topic_content", exec_res)
        self.assertEqual(exec_res["top_topic_content"]["id"], "orca_whirlpools")


if __name__ == '__main__':
    unittest.main()
