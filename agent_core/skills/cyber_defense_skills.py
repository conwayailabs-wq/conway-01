"""
agent_core/skills/cyber_defense_skills.py
==========================================
Autonomous Cyber Defense Skill for Conway-01 (WhiteRabbitNeo Intelligence).

Enables Conway-01 to:
1. Consult the verified cyber defense knowledge base (OWASP API, Solana security, x402 payments).
2. Triage security vulnerabilities into CVSS v3.1 severity scores and safe remediation plans.
3. Inspect inputs for prompt injection and model-control override markers.

INVARIANTS:
- 100% Read-Only and Hermetic.
- No shell execution, no network transmission, no private key access.
- Fail-closed on any validation or parsing failure.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent_core.skills.registry import Skill, SkillRegistry
from security.injection_defense import InjectionDefense
from agent_core.injection_defense import contains_override_markers

_log = logging.getLogger(__name__)


def _find_defense_root() -> Path:
    """Finds the root directory containing skills/conway-cyber-defense/."""
    candidates = [
        Path.cwd() / "skills" / "conway-cyber-defense",
        Path(__file__).resolve().parent.parent.parent / "skills" / "conway-cyber-defense",
    ]
    for c in candidates:
        if (c / "SKILL.md").exists():
            return c
    return candidates[0]


class CyberDefenseNavigator:
    """Lightweight in-process reader for the conway-cyber-defense knowledge & procedures."""

    def __init__(self, root: Optional[Path] = None):
        self.root = root or _find_defense_root()
        self.knowledge_dir = self.root / "knowledge"
        self.procedures_dir = self.root / "procedures"

    def list_topics(self) -> List[Dict[str, str]]:
        topics = []
        if self.knowledge_dir.exists():
            for f in self.knowledge_dir.glob("*.md"):
                topics.append({"id": f.stem, "category": "knowledge", "file": f.name})
        if self.procedures_dir.exists():
            for f in self.procedures_dir.glob("*.md"):
                topics.append({"id": f.stem, "category": "procedure", "file": f.name})
        return topics

    def read_topic(self, topic_id: str) -> Optional[str]:
        if not isinstance(topic_id, str):
            return None
        clean_id = topic_id.strip()
        if not clean_id or "/" in clean_id or "\\" in clean_id or ".." in clean_id:
            return None
        for d in [self.knowledge_dir, self.procedures_dir]:
            base = d.resolve()
            target = (d / f"{clean_id}.md").resolve()
            try:
                target.relative_to(base)
            except ValueError:
                continue
            if target.is_file():
                try:
                    with open(target, "r", encoding="utf-8") as f:
                        return f.read()
                except Exception as exc:
                    _log.error("Failed to read defense topic %s: %s", clean_id, exc)
                    return None
        return None

    def search_topics(self, query: str) -> List[Dict[str, Any]]:
        results = []
        q_lower = query.lower()
        for t in self.list_topics():
            content = self.read_topic(t["id"])
            if not content:
                continue
            if q_lower in t["id"].lower() or q_lower in content.lower():
                # Extract first matching line or title
                first_line = content.splitlines()[0] if content.splitlines() else t["id"]
                results.append({
                    "topic_id": t["id"],
                    "category": t["category"],
                    "title": first_line.lstrip("#").strip(),
                })
        return results


_NAVIGATOR: Optional[CyberDefenseNavigator] = None


def get_defense_navigator() -> CyberDefenseNavigator:
    global _NAVIGATOR
    if _NAVIGATOR is None:
        _NAVIGATOR = CyberDefenseNavigator()
    return _NAVIGATOR


def handler_consult_cyber_defense(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handler for 'consult_cyber_defense'.
    Accepts:
      - topic_id (str, optional): Exact topic ID (e.g. 'solana-security', 'api-security')
      - query (str, optional): Search query keywords
      - max_chars (int, optional): Max snippet chars (default 1500)
    """
    nav = get_defense_navigator()
    topic_id = arguments.get("topic_id")
    query = arguments.get("query")
    raw_max_chars = arguments.get("max_chars", 1500)

    try:
        max_chars = min(max(int(raw_max_chars), 100), 4000)
    except (ValueError, TypeError):
        max_chars = 1500

    if topic_id:
        content = nav.read_topic(topic_id)
        if content:
            snippet = content[:max_chars] + ("\n...[truncated]" if len(content) > max_chars else "")
            return {
                "status": "FOUND",
                "topic_id": topic_id,
                "content": snippet,
                "total_chars": len(content),
            }
        return {"status": "NOT_FOUND", "topic_id": topic_id, "available": [t["id"] for t in nav.list_topics()]}

    if query:
        matches = nav.search_topics(query)
        if matches:
            best = matches[0]
            content = nav.read_topic(best["topic_id"]) or ""
            snippet = content[:max_chars] + ("\n...[truncated]" if len(content) > max_chars else "")
            return {
                "status": "SEARCH_MATCH",
                "query": query,
                "match_count": len(matches),
                "best_match": best,
                "content": snippet,
                "all_matches": matches,
            }
        return {"status": "NO_MATCH", "query": query, "available_topics": [t["id"] for t in nav.list_topics()]}

    return {
        "status": "DEFENSE_INDEX",
        "total_topics": len(nav.list_topics()),
        "topics": nav.list_topics(),
        "message": "Specify 'topic_id' or 'query' to inspect cyber defense knowledge.",
    }


def handler_triage_vulnerability(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handler for 'triage_vulnerability'.
    Accepts:
      - title: Short description
      - component: File path or service name
      - cwe: CWE identifier (e.g., 'CWE-89')
      - reachability: 'public' | 'authenticated' | 'internal' | 'offline'
      - impact: 'fund_loss' | 'rce' | 'info_leak' | 'dos' | 'low'
    """
    title = str(arguments.get("title") or "Unknown Security Finding")
    component = str(arguments.get("component") or "unknown")
    cwe = str(arguments.get("cwe") or "CWE-Other")
    reachability = str(arguments.get("reachability") or "internal").lower()
    impact = str(arguments.get("impact") or "low").lower()

    # Deterministic severity calculation based on reachability & impact
    if impact in ("fund_loss", "rce") and reachability == "public":
        severity = "CRITICAL"
        cvss = 9.8
    elif impact in ("fund_loss", "rce") or (impact == "info_leak" and reachability == "public"):
        severity = "HIGH"
        cvss = 7.5
    elif impact in ("dos", "info_leak") or reachability == "authenticated":
        severity = "MEDIUM"
        cvss = 5.3
    else:
        severity = "LOW"
        cvss = 3.1

    return {
        "title": title,
        "component": component,
        "cwe": cwe,
        "reachability": reachability,
        "impact": impact,
        "severity": severity,
        "cvss_v3_score": cvss,
        "remediation_status": "PENDING_OPERATOR_APPROVAL",
        "action_required": (
            "Immediate hotfix required" if severity in ("CRITICAL", "HIGH")
            else "Address in next maintenance release"
        ),
    }


def handler_validate_prompt_safety(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handler for 'validate_prompt_safety'.
    Inspects candidate prompt text against InjectionDefense and model-control markers.
    """
    text = str(arguments.get("text") or "")
    safe_heuristics, reason = InjectionDefense.validate(text)
    has_override_marker = contains_override_markers(text)

    is_safe = safe_heuristics and not has_override_marker
    detailed_reason = reason if not safe_heuristics else ("Model control marker detected" if has_override_marker else "Safe")

    return {
        "is_safe": is_safe,
        "safe_heuristics": safe_heuristics,
        "has_override_marker": has_override_marker,
        "reason": detailed_reason,
        "text_length": len(text),
    }


def register_cyber_defense_skills(registry_instance: Any = None) -> bool:
    """
    Registers cyber defense skills into Conway-01's SkillRegistry.
    """
    try:
        reg = registry_instance if registry_instance is not None else SkillRegistry()

        # 1. consult_cyber_defense
        if not reg.get_skill("consult_cyber_defense"):
            reg.register(Skill(
                name="consult_cyber_defense",
                version="1.0.0",
                description="Consults Conway-01's cyber defense knowledge base for API security, Solana protections, x402 payment integrity, and incident playbooks.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "topic_id": {"type": "string", "description": "Topic ID (e.g. 'solana-security', 'api-security')"},
                        "query": {"type": "string", "description": "Search keyword query"},
                        "max_chars": {"type": "integer", "description": "Max snippet characters"},
                    },
                },
                output_schema={"type": "object"},
                timeout_sec=3.0,
                permissions=["read_security"],
                handler=handler_consult_cyber_defense,
            ))

        # 2. triage_vulnerability
        if not reg.get_skill("triage_vulnerability"):
            reg.register(Skill(
                name="triage_vulnerability",
                version="1.0.0",
                description="Evaluates a potential security finding, calculating CVSS score, severity tier, and remediation urgency.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "component": {"type": "string"},
                        "cwe": {"type": "string"},
                        "reachability": {"type": "string", "enum": ["public", "authenticated", "internal", "offline"]},
                        "impact": {"type": "string", "enum": ["fund_loss", "rce", "info_leak", "dos", "low"]},
                    },
                    "required": ["title", "component"],
                },
                output_schema={"type": "object"},
                timeout_sec=2.0,
                permissions=["triage_security"],
                handler=handler_triage_vulnerability,
            ))

        # 3. validate_prompt_safety
        if not reg.get_skill("validate_prompt_safety"):
            reg.register(Skill(
                name="validate_prompt_safety",
                version="1.0.0",
                description="Validates candidate input text against prompt injection heuristics and model-control override markers.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Input text to evaluate"},
                    },
                    "required": ["text"],
                },
                output_schema={"type": "object"},
                timeout_sec=2.0,
                permissions=["validate_input"],
                handler=handler_validate_prompt_safety,
            ))

        return True
    except Exception as exc:
        _log.error("Failed to register cyber defense skills: %s", exc)
        return False

