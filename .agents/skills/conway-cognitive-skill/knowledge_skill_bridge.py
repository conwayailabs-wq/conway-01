"""
knowledge_skill_bridge.py
==========================
Bridge connecting Conway-01's SkillRegistry and ALLOWED_TOOLS to the
Knowledge Library Navigator.

Allows the local LLM (Ollama llama3.2 / Qwen) to autonomously query, explore,
and retrieve canonical operational playbooks during cognitive turns.
"""
from __future__ import annotations

import os
import sys
from typing import Any, Dict, Optional

# Ensure local navigator is importable
curr_dir = os.path.dirname(os.path.abspath(__file__))
if curr_dir not in sys.path:
    sys.path.insert(0, curr_dir)

from library_navigator import KnowledgeLibraryNavigator

_navigator_instance: Optional[KnowledgeLibraryNavigator] = None


def get_navigator() -> KnowledgeLibraryNavigator:
    global _navigator_instance
    if _navigator_instance is None:
        _navigator_instance = KnowledgeLibraryNavigator(library_root=curr_dir)
    return _navigator_instance


def handler_consult_knowledge_library(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handler for the 'consult_knowledge_library' skill.
    
    Arguments:
      - query (str, optional): Keyword query (e.g. 'raydium slippage', 'blockhash expired').
      - topic_id (str, optional): Exact topic ID (e.g. 'solana_runtime_rules').
      - domain (str, optional): Domain filter ('core', 'solana_defi', 'monetization_x402', 'error_recovery').
      - max_chars (int, optional): Max chars to return to protect context window (default 1500).
    """
    nav = get_navigator()
    topic_id = arguments.get("topic_id")
    query = arguments.get("query")
    domain = arguments.get("domain")
    max_chars = int(arguments.get("max_chars", 1500))

    # Path 1: Exact topic read
    if topic_id:
        content = nav.read_topic_content(topic_id)
        if content:
            meta = nav.get_topic_metadata(topic_id) or {}
            snippet = content[:max_chars] + ("\n...[truncated]" if len(content) > max_chars else "")
            return {
                "status": "FOUND",
                "topic_id": topic_id,
                "title": meta.get("title", topic_id),
                "epistemic_class": meta.get("epistemic_class", "A"),
                "content": snippet
            }
        return {
            "status": "NOT_FOUND",
            "error": f"Topic '{topic_id}' not found in library."
        }

    # Path 2: Keyword search
    if query:
        hits = nav.search_topics(query, domain=domain, limit=3)
        if not hits:
            return {
                "status": "NO_MATCH",
                "query": query,
                "message": "Nenhum tópico correspondente encontrado na biblioteca canónica."
            }

        # Auto-fetch top match content if score is high (>= 3.0)
        top_hit = hits[0]
        top_content = nav.read_topic_content(top_hit["id"]) or ""
        snippet = top_content[:max_chars] + ("\n...[truncated]" if len(top_content) > max_chars else "")

        return {
            "status": "MATCHES_FOUND",
            "matched_topics": [
                {"id": h["id"], "title": h["title"], "domain": h["domain"], "relevance": h["search_relevance"]}
                for h in hits
            ],
            "top_topic_content": {
                "id": top_hit["id"],
                "title": top_hit["title"],
                "epistemic_class": top_hit.get("epistemic_class", "A"),
                "content": snippet
            }
        }

    # Path 3: Empty query -> list available domains and topics
    domains = nav.list_domains()
    return {
        "status": "LIBRARY_INDEX",
        "domains": domains,
        "message": "Forneça 'query' ou 'topic_id' para consultar procedimentos específicos."
    }


def register_knowledge_skill(registry_instance: Any = None) -> bool:
    """
    Idempotently registers 'consult_knowledge_library' into Conway-01's SkillRegistry.
    Compatible with agent_core.skills.registry.SkillRegistry.
    """
    try:
        from agent_core.skills.registry import Skill, SkillRegistry  # pylint: disable=import-error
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
                        "description": "Search query keywords (e.g. 'raydium slippage', 'blockhash expired')"
                    },
                    "topic_id": {
                        "type": "string",
                        "description": "Specific topic ID to read (e.g. 'solana_runtime_rules')"
                    },
                    "domain": {
                        "type": "string",
                        "description": "Optional domain filter ('core', 'solana_defi', 'monetization_x402', 'error_recovery')"
                    }
                }
            },
            output_schema={"type": "object"},
            timeout_sec=3.0,
            permissions=["read_knowledge"],
            handler=handler_consult_knowledge_library
        )
        reg.register(skill)
        return True
    except Exception:
        return False
