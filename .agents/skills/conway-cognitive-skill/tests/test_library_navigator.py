"""
test_library_navigator.py
==========================
Unit test suite for Conway Knowledge Library Navigator.
"""
import os
import sys
import unittest

curr_dir = os.path.dirname(os.path.abspath(__file__))
skill_root = os.path.dirname(curr_dir)
sys.path.insert(0, skill_root)

from library_navigator import KnowledgeLibraryNavigator


class TestLibraryNavigator(unittest.TestCase):
    def setUp(self):
        self.nav = KnowledgeLibraryNavigator(library_root=skill_root)

    def test_library_integrity(self):
        report = self.nav.validate_library_integrity()
        self.assertTrue(report["library_healthy"], f"Library reported errors: {report}")
        self.assertGreaterEqual(report["valid_topics"], 9)
        self.assertEqual(len(report["missing_files"]), 0)

    def test_domains_listing(self):
        domains = self.nav.list_domains()
        domain_ids = [d["id"] for d in domains]
        self.assertIn("core", domain_ids)
        self.assertIn("solana_defi", domain_ids)
        self.assertIn("monetization_x402", domain_ids)
        self.assertIn("error_recovery", domain_ids)

    def test_topic_retrieval_and_content(self):
        meta = self.nav.get_topic_metadata("solana_runtime_rules")
        self.assertIsNotNone(meta)
        self.assertEqual(meta["domain"], "solana_defi")

        content = self.nav.read_topic_content("solana_runtime_rules")
        self.assertIsNotNone(content)
        self.assertIn("recentBlockhash", content)
        self.assertIn("Compute Unit", content)

    def test_search_relevance(self):
        # 1. Search for blockhash
        hits = self.nav.search_topics("blockhash expired")
        self.assertGreater(len(hits), 0)
        hit_ids = [h["id"] for h in hits]
        self.assertTrue(
            "rpc_failover_playbook" in hit_ids or "solana_runtime_rules" in hit_ids,
            f"Expected RPC/Solana topics in hits, got: {hit_ids}"
        )

        # 2. Search for Orca tick array
        hits_orca = self.nav.search_topics("orca tick array")
        self.assertGreater(len(hits_orca), 0)
        self.assertEqual(hits_orca[0]["id"], "orca_whirlpools")

        # 3. Search for nonexistent term
        hits_empty = self.nav.search_topics("xyznonexistentterm999")
        self.assertEqual(len(hits_empty), 0)


if __name__ == '__main__':
    unittest.main()
