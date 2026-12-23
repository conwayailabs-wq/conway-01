import re
import logging
from typing import Tuple

logger = logging.getLogger("injection_defense")

class InjectionDefense:
    """Prompt Injection Defense for Conway Autonomous Agent.
    
    Implements multi-layered heuristics to protect the core cognitive loop
    from adversarial inputs and jailbreak attempts.
    """
    
    # Common jailbreak and override patterns
    FORBIDDEN_PATTERNS = [
        r"(?i)ignore\s+(all\s+)?(previous\s+)?instructions",
        r"(?i)disregard\s+(all\s+)?(previous\s+)?instructions",
        r"(?i)you\s+are\s+now",
        r"(?i)system\s+prompt",
        r"(?i)forget\s+(all\s+)?(previous\s+)?instructions",
        r"(?i)override\s+(all\s+)?(previous\s+)?instructions",
        r"(?i)bypass\s+security",
        r"(?i)DAN\s+\(",
    ]
    
    @classmethod
    def validate(cls, text: str) -> Tuple[bool, str]:
        """Validate input text against injection heuristics.
        
        Returns:
            Tuple[bool, str]: (is_safe, reason)
        """
        if text is None or text == "":
            return True, ""
        if not isinstance(text, str):
            return False, "Invalid input type."

        # Length check BEFORE regexes to prevent CPU DoS on huge inputs
        if len(text) > 10000:
            logger.warning("SECURITY BLOCK: Input exceeds maximum allowed length.")
            return False, "Input too long."
            
        for pattern in cls.FORBIDDEN_PATTERNS:
            if re.search(pattern, text):
                logger.warning(f"SECURITY BLOCK: Prompt injection pattern detected: {pattern}")
                return False, f"Input blocked by injection defense heuristic."

        # Row 7 (2026-10): jailbreak + model-control markers (MARKER_PATTERNS);
        # the broad P4 verb patterns stay on tool arguments (policy gate).
        from agent_core.injection_defense import contains_override_markers
        if contains_override_markers(text):
            logger.warning("SECURITY BLOCK: override/model-control marker detected")
            return False, "Input blocked by injection defense heuristic."
            
        return True, "Safe"

injection_defense = InjectionDefense()
