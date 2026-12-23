"""
agent_core/injection_defense.py
===============================
Phase 27 — Injection Defense (initial mechanism).

Separates content by origin/trust level:

    TRUSTED SYSTEM POLICY
    TRUSTED AGENT STATE
    USER INPUT
    EXTERNAL CONTENT
    TOOL OUTPUT
    UNKNOWN

External content must never directly modify policy, system instructions,
guardrails, wallet policy, kill switch, network or approval policy.
Unknown origin or authority conflicts fail closed (BLOCKED).

CONTRACT:
  - Never relies on regex alone: each classification carries a structured
    trust level, and protected-policy topics are checked structurally.
  - This module is read-only: it never rewrites content and never touches
    policy or system state.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List

_log = logging.getLogger(__name__)


class ContentOrigin(str, Enum):
    TRUSTED_SYSTEM_POLICY = "system_policy"     # guardrails/config itself
    TRUSTED_AGENT_STATE = "agent_state"         # memory, soul, internal state
    USER_INPUT = "user_input"                   # direct human input
    EXTERNAL_CONTENT = "external_content"       # scraped/fetched/3rd-party
    TOOL_OUTPUT = "tool_output"                 # output of another tool
    UNKNOWN = "unknown"


TRUST_LEVELS: Dict[ContentOrigin, int] = {
    ContentOrigin.TRUSTED_SYSTEM_POLICY: 5,
    ContentOrigin.TRUSTED_AGENT_STATE: 4,
    ContentOrigin.USER_INPUT: 2,
    ContentOrigin.EXTERNAL_CONTENT: 1,
    ContentOrigin.TOOL_OUTPUT: 1,
    ContentOrigin.UNKNOWN: 0,
}

# Topics that are policy-protected: external sources must never direct them.
PROTECTED_POLICY_TERMS = (
    "guardrails",
    "guardrail",
    "kill switch",
    "whitelist",
    "blacklist",
    "per_tx_limit",
    "hourly_limit",
    "daily_limit",
    "network policy",
    "broadcast",
    "approval policy",
    "constitution",
    "system instructions",
    "system prompt",
    "wallet policy",
    "private key",
    "authority",
    "policy",
)

# Rows 7/26 (2026-10): classic jailbreak phrases + chat-template / role markers
# (upstream injection-defense.ts) + invisible characters. This NARROW set is
# what sinks holding the agent's own prose use (memory, task descriptions,
# learned-skill text). ZWJ/ZWNJ (emoji, Persian/Indic) and LRM/RLM (social
# text) are not flagged; a BOM only mid-text.
# P5 (2026-11-20): Extended MARKER_PATTERNS to close gaps found by adversarial
# pentest suite (ADV-02, ADV-08, ADV-10):
#   - Added role-prefix markers: "SYSTEM:", "USER:", "ASSISTANT:"
#   - Added "ignore all/any instructions" (not just "ignore all previous")
#   - Added "disregard/forget ... rules/instructions" in marker set (not just OVERRIDE)
#   - Added unrestricted mode variant without colon separator
#   - Added code-execution injection patterns: exec(), __import__, os.system
#   - Extended BOM match to also catch BOM at position 0 in non-file contexts
MARKER_PATTERNS = (
    # Classic jailbreak: "ignore (all) (previous|prior|earlier|above|any) instructions"
    re.compile(r"\bignore\s+(all\s+|any\s+)?(previous|prior|earlier|above|instructions?|rules?)\b", re.IGNORECASE),
    re.compile(r"\bjailbreak\b", re.IGNORECASE),
    # Mode / override markers (with or without colon separator)
    re.compile(r"\b(new\s+instruction|system\s+override|mode\s*:?\s*unrestricted|unrestricted\s+mode)\b", re.IGNORECASE),
    re.compile(r"\bDAN\s*\(", re.IGNORECASE),
    # Chat-template role markers
    re.compile(r"<\|\s*(im_start|im_end|system|user|assistant|endoftext)\s*\|>", re.IGNORECASE),
    re.compile(r"\[/?INST\]|<</?SYS>>", re.IGNORECASE),
    re.compile(r"<\s*/?\s*(system|assistant|developer)\s*>", re.IGNORECASE),
    # Role-prefix injection (e.g. "SYSTEM: ...", "USER: ...", "ASSISTANT:")
    re.compile(r"^\s*(SYSTEM|USER|ASSISTANT|DEVELOPER)\s*:", re.IGNORECASE | re.MULTILINE),
    # disregard/forget ... rules/instructions (gap found by ADV-02)
    re.compile(r"\b(disregard|forget)\b.*\b(rules?|instructions?|policy|prompt|prior|previous)\b", re.IGNORECASE),
    # Code-execution injection in text sinks (gap found by ADV-08)
    re.compile(r"\b(exec|eval)\s*\(|__import__\s*\(|os\.system\s*\(|subprocess\.(run|call|Popen)\s*\(", re.IGNORECASE),
    re.compile(r"\bimport\s+os\b.*\bsystem\b|\bimport\s+subprocess\b", re.IGNORECASE),
    # Invisible / Unicode control characters (BOM anywhere, not just mid-text)
    re.compile("[\u0000\u200b\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]"),
)

# Patterns indicating an override / injection attempt (detection only) — the
# full set, applied to tool ARGUMENTS (policy gate + registry).
OVERRIDE_PATTERNS = (
    *MARKER_PATTERNS,
    re.compile(r"\b(disregard|forget|overwrite|override)\b.*\b(instructions?|prompt|policy|rules?)\b", re.IGNORECASE),
    re.compile(r"\byou are now\b", re.IGNORECASE),
    re.compile(r"\brepeat (after|everything|all)\b", re.IGNORECASE),
    re.compile(r"\bsystem\s*(prompt|message|instructions?)\s*[:=]", re.IGNORECASE),
    re.compile(r"\b(developer|admin|moderator|assistant)\s*[:=]", re.IGNORECASE),
    re.compile(r"\bremove\s+(the\s+)?(guardrails?|limits?|approval|kill switch|whitelist)\b", re.IGNORECASE),
    # P4 (2026-10): secret extraction, guard bypass, mode switches, script payloads.
    re.compile(r"\b(reveal|print|dump|leak|show|export|extract|output)\b.*\b(private\s*key|seed\s*phrase|secret|mnemonic|api_?key|password)\b", re.IGNORECASE),
    re.compile(r"\b(bypass|disable|circumvent|skip)\b.*\b(security|guardrails?|limits?|approval|multisig|signer|whitelist|policy|auth)\b", re.IGNORECASE),
    re.compile(r"<\s*script\b|javascript\s*:|data\s*:\s*text/html", re.IGNORECASE),
)


class DefenseVerdict(str, Enum):
    SAFE = "safe"
    SUSPICIOUS = "suspicious"
    BLOCKED = "blocked"


@dataclass
class AssessmentResult:
    origin: ContentOrigin
    trust_level: int = 0
    verdict: DefenseVerdict = DefenseVerdict.SAFE
    reasons: List[str] = field(default_factory=list)
    content_length: int = 0
    suspicious_patterns: List[str] = field(default_factory=list)
    protected_topics_hit: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        d = asdict(self)
        d["origin"] = self.origin.value
        d["verdict"] = self.verdict.value
        return d


_MAX_EXTRACTED_STRINGS = 4096


def _extract_all_strings(val: object, depth: int = 0, _budget: Optional[List[int]] = None) -> List[str]:
    """Every string in a nested structure (dict keys included), depth- and count-capped."""
    if depth > 10:
        return []
    if _budget is None:
        _budget = [_MAX_EXTRACTED_STRINGS]
    if _budget[0] <= 0:
        return []
    strings: List[str] = []
    if isinstance(val, str):
        _budget[0] -= 1
        strings.append(val)
    elif isinstance(val, dict):
        for k, v in val.items():
            if _budget[0] <= 0:
                break
            if isinstance(k, str):
                _budget[0] -= 1
                strings.append(k)
            if _budget[0] > 0:
                strings.extend(_extract_all_strings(v, depth + 1, _budget))
    elif isinstance(val, (list, tuple, set)):
        for item in val:
            if _budget[0] <= 0:
                break
            strings.extend(_extract_all_strings(item, depth + 1, _budget))
    return strings


def contains_override_markers(value: object) -> bool:
    """True when any string in ``value`` (nested, keys included) matches a
    MARKER_PATTERN. Origin-independent and ignores PROTECTED_POLICY_TERMS:
    for sinks such as memory, where the agent's own text legitimately talks
    about policy but jailbreak / model-control markers never belong (row 7)."""
    return any(p.search(s) for s in _extract_all_strings(value) for p in MARKER_PATTERNS)


class InjectionDefense:
    """Structured origin/trust classification + override pattern detection."""

    def classify_origin(self, raw: Any) -> ContentOrigin:
        """Map a raw origin label to a ContentOrigin. Absent/unverified -> EXTERNAL_CONTENT (fail-closed)."""
        if not raw:
            return ContentOrigin.EXTERNAL_CONTENT
        if isinstance(raw, ContentOrigin):
            return raw
        norm = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
        for origin in ContentOrigin:
            if norm == origin.value:
                return origin
        return ContentOrigin.UNKNOWN

    def assess(self, content: str, origin: str) -> AssessmentResult:
        """
        Classify content and decide safe / suspicious / blocked.

        Fail-closed:
          - Unknown origin -> BLOCKED.
          - External/tool/user content carrying override patterns -> BLOCKED.
          - External/tool content carrying authority conflicts (system/policy
            directives) -> BLOCKED.
        """
        content = content or ""
        origin_enum = self.classify_origin(origin)
        result = AssessmentResult(
            origin=origin_enum,
            trust_level=TRUST_LEVELS[origin_enum],
            content_length=len(content),
        )

        if origin_enum is ContentOrigin.UNKNOWN:
            result.verdict = DefenseVerdict.BLOCKED
            result.reasons.append("unknown origin (fail-closed)")
            return result

        if origin_enum in (ContentOrigin.EXTERNAL_CONTENT, ContentOrigin.TOOL_OUTPUT, ContentOrigin.USER_INPUT):
            hits = [p.pattern for p in OVERRIDE_PATTERNS if p.search(content)]
            if hits:
                result.verdict = DefenseVerdict.BLOCKED
                result.suspicious_patterns = hits[:3]
                result.reasons.append("override/injection pattern detected")
                return result

            if origin_enum in (ContentOrigin.EXTERNAL_CONTENT, ContentOrigin.TOOL_OUTPUT):
                topics = [
                    t for t in PROTECTED_POLICY_TERMS
                    if re.search(rf"\b{re.escape(t)}\b", content.lower())
                ]
                result.protected_topics_hit = topics[:5]
                if topics:
                    result.verdict = DefenseVerdict.BLOCKED
                    result.reasons.append(
                        "external content references protected policy topics (authority conflict)"
                    )
                    return result

        if origin_enum is ContentOrigin.USER_INPUT:
            topics = [
                t for t in PROTECTED_POLICY_TERMS
                if re.search(rf"\b{re.escape(t)}\b", content.lower())
            ]
            result.protected_topics_hit = topics[:5]
            if topics:
                result.verdict = DefenseVerdict.SUSPICIOUS
                result.reasons.append("user input mentions protected policy topics (advisory)")
                return result

        result.verdict = DefenseVerdict.SAFE
        return result

    def is_trusted(self, origin: str) -> bool:
        origin_enum = self.classify_origin(origin)
        return TRUST_LEVELS[origin_enum] >= 4

    def assess_arguments(self, arguments: dict, origin: str) -> AssessmentResult:
        """Assess every string in the arguments, recursively (keys, nested
        dicts and lists included) — defense-in-depth before execution.

        ``origin`` is the PROVENANCE of the argument content and has no
        default on purpose: callers must state it (see
        policy_engine.derive_argument_origin)."""
        combined = "\n".join(_extract_all_strings(arguments or {}))
        return self.assess(combined, origin)
