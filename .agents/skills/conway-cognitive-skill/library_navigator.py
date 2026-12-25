"""
library_navigator.py
====================
Standalone navigator and query engine for Conway-01 Knowledge Library & Skills.

Provides deterministic, lightweight retrieval of canonical procedures and
governance rules without bloating the LLM prompt context.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional


class KnowledgeLibraryNavigator:
    def __init__(self, library_root: Optional[str] = None):
        if library_root is None:
            self.root = os.path.dirname(os.path.abspath(__file__))
        else:
            self.root = library_root
            
        self.catalog_path = os.path.join(self.root, "library_index.json")
        self._catalog = self._load_catalog()

    def _load_catalog(self) -> Dict[str, Any]:
        if not os.path.exists(self.catalog_path):
            raise FileNotFoundError(f"Library catalog not found at: {self.catalog_path}")
        with open(self.catalog_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def list_domains(self) -> List[Dict[str, str]]:
        """Returns all registered knowledge domains."""
        return self._catalog.get("domains", [])

    def list_topics_by_domain(self, domain_id: str) -> List[Dict[str, Any]]:
        """Returns all topic descriptors belonging to a given domain."""
        return [
            t for t in self._catalog.get("topics", [])
            if t.get("domain") == domain_id
        ]

    def get_topic_metadata(self, topic_id: str) -> Optional[Dict[str, Any]]:
        """Fetches metadata for a given topic ID."""
        for t in self._catalog.get("topics", []):
            if t.get("id") == topic_id:
                return dict(t)
        return None

    def read_topic_content(self, topic_id: str) -> Optional[str]:
        """Reads and returns the markdown content of a topic."""
        meta = self.get_topic_metadata(topic_id)
        if not meta:
            return None
        rel_path = meta.get("relative_path", "")
        abs_path = os.path.join(self.root, rel_path)
        if not os.path.exists(abs_path):
            return None
        with open(abs_path, "r", encoding="utf-8") as f:
            return f.read()

    def search_topics(
        self,
        query: str,
        domain: Optional[str] = None,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """
        Deterministic, ranked search across topic titles, tags, and summaries.
        Scores hits based on exact tag matches and keyword overlap.
        """
        if not query or not isinstance(query, str):
            return []

        raw_terms = re.findall(r"[a-zA-Z0-9_\-]+", query.lower())
        terms = [t for t in raw_terms if len(t) >= 2]
        if not terms:
            return []

        scored_results: List[Dict[str, Any]] = []
        topics = self._catalog.get("topics", [])

        for t in topics:
            if domain and t.get("domain") != domain:
                continue

            score = 0.0
            title_lower = t.get("title", "").lower()
            summary_lower = t.get("summary", "").lower()
            tags_lower = [str(tag).lower() for tag in t.get("tags", [])]

            for term in terms:
                # High priority: exact tag match (+3.0)
                if term in tags_lower:
                    score += 3.0
                # Medium priority: title hit (+2.0)
                if term in title_lower:
                    score += 2.0
                # Normal priority: summary hit (+1.0)
                if term in summary_lower:
                    score += 1.0

            if score > 0:
                item = dict(t)
                item["search_relevance"] = round(score, 2)
                scored_results.append(item)

        scored_results.sort(key=lambda x: x["search_relevance"], reverse=True)
        return scored_results[:limit]

    def validate_library_integrity(self) -> Dict[str, Any]:
        """
        Audits the knowledge library catalog against the filesystem.
        Confirms all referenced files exist, are readable, and non-empty.
        """
        topics = self._catalog.get("topics", [])
        total_topics = len(topics)
        missing_files = []
        empty_files = []
        valid_topics = 0

        for t in topics:
            tid = t.get("id", "unknown")
            rel_path = t.get("relative_path", "")
            abs_path = os.path.join(self.root, rel_path)

            if not os.path.exists(abs_path):
                missing_files.append({"id": tid, "path": rel_path})
            else:
                try:
                    size = os.path.getsize(abs_path)
                    if size < 50:
                        empty_files.append({"id": tid, "path": rel_path, "size_bytes": size})
                    else:
                        valid_topics += 1
                except Exception as exc:
                    missing_files.append({"id": tid, "path": rel_path, "error": str(exc)})

        is_healthy = (len(missing_files) == 0 and len(empty_files) == 0)
        return {
            "library_healthy": is_healthy,
            "total_topics": total_topics,
            "valid_topics": valid_topics,
            "missing_files": missing_files,
            "empty_files": empty_files
        }


if __name__ == '__main__':
    nav = KnowledgeLibraryNavigator()
    audit = nav.validate_library_integrity()
    print("Library Integrity Status:", json.dumps(audit, indent=2))
    
    # Example search
    query = "raydium slippage"
    hits = nav.search_topics(query)
    print(f"\nSearch for '{query}':")
    for h in hits:
        print(f" - [{h['search_relevance']}] {h['id']}: {h['title']}")
