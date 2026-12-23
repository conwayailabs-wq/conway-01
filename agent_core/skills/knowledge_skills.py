"""
agent_core/skills/knowledge_skills.py
======================================
Canonical Knowledge Library skill for Conway-01.

Enables the autonomous agent to deterministically consult approved operational
procedures, epistemic standards, Solana runtime rules, DeFi protocol specs
(Raydium, Orca), x402 payment specifications, and RPC failover playbooks.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent_core.skills.registry import Skill, SkillRegistry

_log = logging.getLogger(__name__)


def _find_library_root() -> Path:
    """Finds the root directory containing library_index.json."""
    candidates = [
        Path.cwd() / ".agents" / "skills" / "conway-cognitive-skill",
        Path.cwd() / "knowledge_library",
        Path.cwd(),
        Path(__file__).resolve().parent.parent.parent / ".agents" / "skills" / "conway-cognitive-skill",
    ]
    for candidate in candidates:
        if (candidate / "library_index.json").exists():
            return candidate
    return candidates[0]


class KnowledgeNavigator:
    """Lightweight in-process reader for the canonical knowledge catalog."""

    def __init__(self, root: Optional[Path] = None):
        self.root = root or _find_library_root()
        self.catalog_path = self.root / "library_index.json"
        self._catalog = self._load_catalog()

    def _load_catalog(self) -> Dict[str, Any]:
        if not self.catalog_path.exists():
            _log.warning("Knowledge library catalog not found at: %s", self.catalog_path)
            return {"domains": [], "topics": []}
        try:
            with open(self.catalog_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:
            _log.error("Failed to parse knowledge library catalog: %s", exc)
            return {"domains": [], "topics": []}

    def list_domains(self) -> List[Dict[str, str]]:
        return self._catalog.get("domains", [])

    def list_topics(self) -> List[Dict[str, Any]]:
        return self._catalog.get("topics", [])

    def get_topic_metadata(self, topic_id: str) -> Optional[Dict[str, Any]]:
        for topic in self.list_topics():
            if topic.get("id") == topic_id:
                return dict(topic)
        return None

    def read_topic_content(self, topic_id: str) -> Optional[str]:
        meta = self.get_topic_metadata(topic_id)
        if not meta:
            return None
        rel_path = meta.get("relative_path", "")
        file_path = self.root / rel_path
        if not file_path.exists():
            return None
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as exc:
            _log.warning("Error reading topic file '%s': %s", file_path, exc)
            return None

    def search_topics(
        self, query: str, domain: Optional[str] = None, limit: int = 3
    ) -> List[Dict[str, Any]]:
        query_words = set(re.findall(r"\w+", query.lower()))
        if not query_words:
            return []

        scored_topics = []
        for topic in self.list_topics():
            if domain and topic.get("domain") != domain:
                continue

            score = 0.0
            tid = topic.get("id", "").lower()
            title = topic.get("title", "").lower()
            summary = topic.get("summary", "").lower()
            tags = [t.lower() for t in topic.get("tags", [])]

            for word in query_words:
                if word in tid:
                    score += 5.0
                if word in title:
                    score += 4.0
                if any(word in tag for tag in tags):
                    score += 3.0
                if word in summary:
                    score += 1.0

            if score > 0.0:
                scored = dict(topic)
                scored["search_relevance"] = round(score, 2)
                scored_topics.append(scored)

        scored_topics.sort(key=lambda x: x.get("search_relevance", 0.0), reverse=True)
        return scored_topics[:limit]


_NAVIGATOR: Optional[KnowledgeNavigator] = None


def get_navigator() -> KnowledgeNavigator:
    global _NAVIGATOR
    if _NAVIGATOR is None:
        _NAVIGATOR = KnowledgeNavigator()
    return _NAVIGATOR


def handler_consult_knowledge_library(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handler for 'consult_knowledge_library'.
    Accepts:
      - query (str, optional): Search query keywords
      - topic_id (str, optional): Exact topic ID
      - domain (str, optional): Domain filter
      - max_chars (int, optional): Max chars to truncate snippet (default 1500, max 4000)
    """
    nav = get_navigator()
    topic_id = arguments.get("topic_id")
    query = arguments.get("query")
    domain = arguments.get("domain")
    raw_max_chars = arguments.get("max_chars", 1500)
    try:
        max_chars = min(max(int(raw_max_chars), 100), 4000)
    except (ValueError, TypeError):
        max_chars = 1500

    # Path 1: Exact topic ID
    if topic_id:
        content = nav.read_topic_content(topic_id)
        if content:
            meta = nav.get_topic_metadata(topic_id) or {}
            snippet = content[:max_chars] + ("\n...[truncated]" if len(content) > max_chars else "")
            return {
                "status": "FOUND",
                "topic_id": topic_id,
                "title": meta.get("title", topic_id),
                "domain": meta.get("domain", ""),
                "epistemic_class": meta.get("epistemic_class", "A"),
                "content": snippet,
            }
        return {
            "status": "NOT_FOUND",
            "topic_id": topic_id,
            "error": f"Topic '{topic_id}' not found in canonical library.",
        }

    # Path 2: Keyword search
    if query:
        hits = nav.search_topics(query, domain=domain, limit=3)
        if not hits:
            return {
                "status": "NO_MATCH",
                "query": query,
                "message": "Nenhum tópico correspondente encontrado na biblioteca canónica.",
            }

        top_hit = hits[0]
        top_content = nav.read_topic_content(top_hit["id"]) or ""
        snippet = top_content[:max_chars] + ("\n...[truncated]" if len(top_content) > max_chars else "")

        return {
            "status": "MATCHES_FOUND",
            "matched_topics": [
                {
                    "id": h["id"],
                    "title": h["title"],
                    "domain": h["domain"],
                    "relevance": h.get("search_relevance", 0.0),
                }
                for h in hits
            ],
            "top_topic_content": {
                "id": top_hit["id"],
                "title": top_hit["title"],
                "epistemic_class": top_hit.get("epistemic_class", "A"),
                "content": snippet,
            },
        }

    # Path 3: Empty query -> return catalog overview
    return {
        "status": "LIBRARY_INDEX",
        "domains": nav.list_domains(),
        "total_topics": len(nav.list_topics()),
        "message": "Forneça 'query' ou 'topic_id' para consultar tópicos canónicos.",
    }


def register_knowledge_skills(registry_instance: Any = None) -> bool:
    """
    Idempotently registers 'consult_knowledge_library' into Conway-01's SkillRegistry.
    """
    try:
        reg = registry_instance if registry_instance is not None else SkillRegistry()

        if reg.get_skill("consult_knowledge_library"):
            return True

        skill = Skill(
            name="consult_knowledge_library",
            version="1.0.0",
            description=(
                "Consults Conway-01's canonical knowledge library for approved operational procedures, "
                "Solana DeFi specs (Raydium, Orca), x402 payment protocols, and error recovery playbooks."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query keywords (e.g. 'raydium slippage', 'blockhash expired')",
                    },
                    "topic_id": {
                        "type": "string",
                        "description": "Specific topic ID to read (e.g. 'solana_runtime_rules')",
                    },
                    "domain": {
                        "type": "string",
                        "description": "Optional domain filter ('core', 'solana_defi', 'monetization_x402', 'error_recovery')",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Max length of content snippet returned (default 1500)",
                    },
                },
            },
            output_schema={"type": "object"},
            timeout_sec=3.0,
            permissions=["read_knowledge"],
            handler=handler_consult_knowledge_library,
        )
        reg.register(skill)
        return True
    except Exception as exc:
        _log.error("Failed to register knowledge skills: %s", exc)
        return False
