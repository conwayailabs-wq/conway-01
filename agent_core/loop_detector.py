"""
agent_core/loop_detector.py
===========================
Sprint A — Loop Detector (ported from Conway-Research/automaton
agent/loop-detector.ts).

Detects when the agent repeats the SAME action with the SAME arguments
consecutively — the classic stuck-agent signature that burns cognitive
budget without progress. When a loop is detected the ACT phase blocks the
step (TOOL_BLOCKED) and the agent is forced to change strategy.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, Optional

MAX_IDENTICAL_REPEATS = 3
NOOP_MAX_REPEATS = 5  # Idle diagnostic threshold; noop is never loop-blocked.

# Rows 5/6 (2026-10), upstream loop-detector.ts on our one-action-per-step model:
# the same tool with varied arguments PATTERN_THRESHOLD times => warning, one
# more consecutive call => block. PATTERN_THRESHOLD consecutive
# status-only reads => warning only (never a block, never a spend trigger).
PATTERN_THRESHOLD = 3
IDLE_ONLY_TOOLS = frozenset({
    "audit_balance", "calculate_runway", "check_earnings",
    "get_cognitive_cost_summary", "get_own_token_status", "get_bounty_status",
    "list_lessons", "list_skills", "read_market_signal",
})


def _safe_bound_int(value: Any, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return default
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(parsed, high))


class LoopDetector:
    """Consecutive-identical-action detector (per-agent, in-memory)."""

    def __init__(self, max_repeats: int = MAX_IDENTICAL_REPEATS,
                 noop_max_repeats: int = NOOP_MAX_REPEATS) -> None:
        self.max_repeats = _safe_bound_int(max_repeats, MAX_IDENTICAL_REPEATS, 2, 100)
        self.noop_max_repeats = _safe_bound_int(noop_max_repeats, NOOP_MAX_REPEATS, 3, 1000)
        self._last_key: Optional[str] = None
        self._last_action: Optional[str] = None
        self._count = 0
        self._same_tool = 0
        self._pattern_warned = False
        self._status_only = 0
        self.warning: Optional[str] = None            # "pattern" | "idle_only" | None
        self.last_block_reason: Optional[str] = None  # "identical" | "pattern" | None

    def reset(self) -> None:
        """Clear detector state.

        REQUIRED PUBLIC API: ``ProductionRunner`` calls this once per autonomy
        cycle so that idle ticks (repeated ``noop``) never accumulate across
        wakes and produce a false loop block at the start of a later cycle.
        """
        self._last_key = None
        self._last_action = None
        self._count = 0
        self._same_tool = 0
        self._pattern_warned = False
        self._status_only = 0
        self.warning = None
        self.last_block_reason = None

    @property
    def repeats(self) -> int:
        """How many times the CURRENT (action, arguments) repeated consecutively.

        REQUIRED PUBLIC API: ``AgentCore.act()`` uses this for the
        ``LOOP_DETECTED`` audit message and the step's error text.
        """
        return self._count

    @staticmethod
    def _fingerprint(action: str, arguments: Optional[Dict[str, Any]]) -> str:
        try:
            args_json = json.dumps(arguments or {}, sort_keys=True, default=str)
        except (TypeError, ValueError):
            args_json = str(arguments)
        raw = f"{action}|{args_json}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def record(self, action: str,
               arguments: Optional[Dict[str, Any]] = None) -> bool:
        """Record an action attempt. Returns True when a loop is detected.

        noop é isento de bloqueio — 'nada a fazer' é um estado legítimo do
        agente (não um bug de repetição). O detector ainda conta as repetições
        para fins de log, mas só bloqueia actions que realmente queimam orçamento
        cognitivo (web_research, call_tools, etc.).
        """
        key = self._fingerprint(action, arguments)
        if key == self._last_key:
            self._count += 1
        else:
            self._last_key = key
            self._count = 1
        if action == self._last_action:
            self._same_tool += 1
        else:
            self._same_tool = 1
            self._pattern_warned = False
        self._last_action = action
        self.warning = None
        self.last_block_reason = None
        self._status_only = self._status_only + 1 if action in IDLE_ONLY_TOOLS else 0
        # Isentar noop: não bloqueia, apenas conta
        if action == "noop":
            return False
        if self._count >= self.max_repeats:
            self.last_block_reason = "identical"
            return True
        # Warn on the PATTERN_THRESHOLD-th consecutive call, block the next one:
        # a turn has at most MAX_STEPS_ABSOLUTE (5) steps and the detector is
        # reset per turn, so a later block would never fire.
        if self._pattern_warned and self._same_tool > PATTERN_THRESHOLD:
            self.last_block_reason = "pattern"
            return True
        if self._same_tool == PATTERN_THRESHOLD:
            self._pattern_warned = True
            self.warning = "pattern"
        if self._status_only >= PATTERN_THRESHOLD:
            self._status_only = 0
            self.warning = self.warning or "idle_only"
        return False

    def noop_repeats(self) -> int:
        """How many times ``noop`` ran consecutively (0 if the last action was
        something else). Used by the ACT phase to detect a genuinely idle turn.
        """
        return self._count if self._last_action == "noop" else 0

    def is_idle(self) -> bool:
        """True when the agent has consecutively decided 'nothing to do' at or
        beyond ``noop_max_repeats``. A legitimate idle state — NOT a loop bug.
        """
        return self.noop_repeats() >= self.noop_max_repeats
