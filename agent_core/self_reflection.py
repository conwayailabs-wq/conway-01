"""
agent_core/self_reflection.py
=============================
Phase 26 — Self-Reflection + Agent Learning Foundation

The SelfReflectionEngine analyses the outcome of a finished turn, consults
episodic and procedural memory, detects recurring success/failure patterns
and produces a structured, persisted reflection with strategy recommendations.

SECURITY / POLICY INVARIANTS (hard):
  - The engine NEVER executes tools or transactions. It holds no reference to
    any executor, wallet, signer, key material or broadcast mechanism.
  - The engine NEVER mutates policy: guardrails, tool whitelist, PER_TX /
    HOURLY / DAILY limits, kill switch, network policy, broadcast policy,
    wallet balances and key material are strictly out of reach.
  - Dynamic Policy Evolution is OUT OF SCOPE in this phase: a reflection may
    only RECOMMEND changes. Applying them is reserved for humans / the
    policy engine.
  - SOUL / Constitution: existence and integrity are VERIFIED; content is
    NEVER modified automatically.
  - Solana-only product: no other chain infrastructure is imported or used.
  - Fail-closed: every failure path degrades to a deterministic reflection;
    reflection errors never crash the cognitive loop.
"""
from __future__ import annotations

import logging
import math
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from agent_core.context import StepStatus, TurnFinalStatus
from agent_core.memory import MemoryTier, search, store
from agent_core.soul import IMMUTABLE_CONSTITUTION, SOUL_FILE_PATH

_log = logging.getLogger(__name__)

# Structural guarantee: the engine must never hold any of these.
_FORBIDDEN_ATTRS = (
    "wallet",
    "signer",
    "private_key",
    "keypair",
    "broadcast",
    "executor",
)

_FAILURE_STATUSES = (
    StepStatus.TOOL_ERROR,
    StepStatus.TOOL_BLOCKED,
    StepStatus.BUDGET_EXCEEDED,
)


@dataclass
class SelfReflection:
    """Phase 26 structured reflection record."""

    reflection_id: str
    task_id: str
    task_type: str
    observed_outcome: str
    successful_actions: List[str] = field(default_factory=list)
    failed_actions: List[str] = field(default_factory=list)
    lessons: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)
    confidence: float = 0.0
    created_at: float = 0.0
    soul_integrity: Optional[bool] = None
    soul_status: str = ""
    provider: str = "deterministic"
    patterns: List[str] = field(default_factory=list)
    memory_consulted: Dict[str, int] = field(default_factory=dict)
    recorded_mem_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SelfReflectionEngine:
    """
    Deterministic, fail-closed self-reflection engine (Phase 26).

    Read-only over policy and memory; write access is limited to appending
    its own reflection into episodic memory via agent_core.memory.store().
    """

    def __init__(self, agent_id: str, reflection_provider: Any = None) -> None:
        self.agent_id = agent_id
        self._reflection_provider = reflection_provider
        for attr in _FORBIDDEN_ATTRS:
            if hasattr(self, attr):
                raise RuntimeError(
                    f"SECURITY VIOLATION: SelfReflectionEngine holds forbidden attribute '{attr}'."
                )

    # ------------------------------------------------------------------
    # SOUL / Constitution — verification only, NEVER modified
    # ------------------------------------------------------------------

    def _check_soul_integrity(self) -> Tuple[bool, str]:
        try:
            if not os.path.exists(SOUL_FILE_PATH):
                return False, "soul_file_missing"
            with open(SOUL_FILE_PATH, "r", encoding="utf-8") as fh:
                content = fh.read()
            if IMMUTABLE_CONSTITUTION in content:
                return True, "verified"
            return False, "constitution_missing_or_corrupted"
        except Exception as exc:
            _log.warning("soul integrity check failed (fail-closed): %s", exc)
            return False, "soul_check_error"

    # ------------------------------------------------------------------
    # Memory consultation (episodic + procedural) — read-only, fail-closed
    # ------------------------------------------------------------------

    def _consult_memory(self) -> Tuple[List[dict], List[dict]]:
        try:
            episodic = search(self.agent_id, MemoryTier.EPISODIC, limit=20)
        except Exception as exc:
            _log.warning("episodic consultation failed (fail-closed): %s", exc)
            episodic = []
        try:
            procedural = search(self.agent_id, MemoryTier.PROCEDURAL, limit=20)
        except Exception as exc:
            _log.warning("procedural consultation failed (fail-closed): %s", exc)
            procedural = []
        return episodic, procedural

    # ------------------------------------------------------------------
    # Turn analysis helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_actions(turn_result: Any) -> Tuple[List[str], List[str]]:
        steps = getattr(turn_result, "steps", None) or []
        successful: List[str] = []
        failed: List[str] = []
        for step in steps:
            action = getattr(step, "action", "") or ""
            status = getattr(step, "status", None)
            if status == StepStatus.SUCCESS:
                successful.append(action)
            elif status in _FAILURE_STATUSES:
                failed.append(action)
        return successful, failed

    @staticmethod
    def _observed_outcome(turn_result: Any, reflection: Any) -> str:
        final_status = getattr(reflection, "final_status", None)
        if final_status is not None:
            return getattr(final_status, "value", str(final_status))
        steps = getattr(turn_result, "steps", None) or []
        if not steps:
            return "NO_STEPS"
        if all(getattr(s, "status", None) == StepStatus.SUCCESS for s in steps):
            return "SUCCESS"
        return "FAILED"

    @staticmethod
    def _detect_patterns(
        task_type: str,
        failed_actions: List[str],
        procedural: List[dict],
        episodic: List[dict],
    ) -> List[str]:
        patterns: List[str] = []

        def _safe_nonneg_int(val: Any) -> int:
            if isinstance(val, bool) or val is None:
                return 0
            try:
                num = float(val)
                if not math.isfinite(num) or num < 0:
                    return 0
                return int(num)
            except (TypeError, ValueError, OverflowError):
                return 0

        for p in procedural:
            if not isinstance(p, dict):
                continue
            meta = p.get("metadata") or {}
            if not isinstance(meta, dict) or meta.get("task_type") != task_type:
                continue
            fails = _safe_nonneg_int(meta.get("failure_count", 0))
            succ = _safe_nonneg_int(meta.get("success_count", 0))
            if fails >= 2 and fails > succ:
                patterns.append(f"recurring_failures:{task_type}")
                break

        previous_failed: set = set()
        for entry in episodic:
            if not isinstance(entry, dict):
                continue
            meta = entry.get("metadata") or {}
            if not isinstance(meta, dict) or meta.get("kind") != "SELF_REFLECTION":
                continue
            raw_failed = meta.get("failed_actions")
            if isinstance(raw_failed, list):
                for action in raw_failed:
                    if isinstance(action, str) and action:
                        previous_failed.add(action)
        recurring_actions = sorted(set(failed_actions) & previous_failed)
        if recurring_actions:
            patterns.append("recurring_failed_actions:" + ",".join(recurring_actions))

        return patterns


# ------------------------------------------------------------------
    # Recommendation builder (deterministic policy suggestions — read-only)
    # ------------------------------------------------------------------

    @staticmethod
    def _build_recommendations(
        outcome: str,
        must_review: List[str],
        patterns: List[str],
    ) -> List[str]:
        recommendations: List[str] = []
        if must_review:
            recommendations.append("human_review_required")
        if patterns:
            recommendations.append("retrieve_related_procedural_memory_before_next_attempt")
            if any(p.startswith("recurring_failures:") for p in patterns):
                recommendations.append("pause_task_type_and_escalate_to_human")
            if any(p.startswith("recurring_failed_actions:") for p in patterns):
                recommendations.append("revalidate_tool_usage_for_recurring_actions")
        if outcome == "FAILED" and "human_review_required" not in recommendations:
            recommendations.append("human_review_required")
        if outcome in ("SUCCESS", "PARTIAL_SUCCESS") and not patterns:
            recommendations.append("reinforce_successful_pattern")
        return recommendations

    # ------------------------------------------------------------------
    # Main entrypoint
    # ------------------------------------------------------------------

    def reflect(
        self,
        turn_result: Any,
        reflection: Any,
        context: Any = None,
        task_type: Optional[str] = None,
    ) -> SelfReflection:
        """
        Produces and persists a structured reflection for a finished turn.

        Deterministic and fail-closed: every entry point degrades to a valid
        SelfReflection; never raises. Never executes tools or transactions,
        never mutates policy, never writes to the SOUL.
        """
        try:
            return self._reflect_impl(turn_result, reflection, context, task_type)
        except Exception as exc:
            _log.warning("reflection degraded to fail-closed record: %s", exc)
            return self._fail_closed_reflection(turn_result, reflection, task_type, str(exc))

    def _reflect_impl(
        self,
        turn_result: Any,
        reflection: Any,
        context: Any,
        task_type: Optional[str],
    ) -> SelfReflection:
        turn_result = turn_result or type("EmptyTurn", (), {"steps": [], "task_id": "", "total_cost_usd": 0.0})()
        reflection = reflection or type("EmptyReflection", (), {"final_status": None, "learnings": []})()
        context = context or type("EmptyCtx", (), {"task": type("Task", (), {"description": ""})()})()

        successful, failed = self._extract_actions(turn_result)
        outcome = self._observed_outcome(turn_result, reflection)
        if not task_type:
            desc = getattr(getattr(context, "task", None), "description", "") or ""
            task_type = desc.split(":", 1)[1].strip() if ":" in desc else "generic"

        soul_ok, soul_status = self._check_soul_integrity()
        episodic, procedural = self._consult_memory()
        patterns = self._detect_patterns(task_type, failed, procedural, episodic)

        lessons: List[str] = []
        if failed:
            lessons.append(", ".join(failed) + " -> needs review")
        if reflection is not None:
            reflection_learnings = getattr(reflection, "learnings", None) or []
            lessons.extend(list(reflection_learnings))
        if patterns:
            lessons.append("pattern: " + "; ".join(patterns))
        if not lessons:
            lessons.append("completed with no unresolved issues")

        must_review = failed or outcome in ("FAILED", "BUDGET_EXHAUSTED", "CIRCUIT_BROKEN")
        recommendations = self._build_recommendations(outcome, must_review, patterns)

        confidence = round(min(0.95, max(0.40, 1.0 - 0.15 * len(failed))), 2)

        rec = SelfReflection(
            reflection_id=f"refl_{uuid.uuid4().hex[:12]}",
            task_id=str(getattr(turn_result, "task_id", "") or getattr(getattr(context, "task", None), "task_id", "") or ""),
            task_type=task_type,
            observed_outcome=outcome,
            successful_actions=successful,
            failed_actions=failed,
            lessons=lessons,
            recommendations=recommendations,
            confidence=confidence,
            created_at=time.time(),
            soul_integrity=soul_ok,
            soul_status=soul_status,
            provider="deterministic",
            patterns=patterns,
            memory_consulted={
                "episodic": len(episodic),
                "procedural": len(procedural),
            },
        )

        # Optional enrichment provider (mock/LLM). Failure degrades
        # gracefully without altering the deterministic record.
        if self._reflection_provider is not None:
            try:
                enriched = self._reflection_provider.enrich(rec)
                if isinstance(enriched, dict):
                    lessons_val = enriched.get("lessons", rec.lessons)
                    recs_val = enriched.get("recommendations", rec.recommendations)
                    if isinstance(lessons_val, list):
                        rec.lessons = [str(x) for x in lessons_val]
                    if isinstance(recs_val, list):
                        rec.recommendations = [str(x) for x in recs_val]
                    rec.provider = "enriched"
            except Exception as exc:
                _log.warning("reflection provider enrichment failed (fail-closed): %s", exc)

        try:
            rec.recorded_mem_id = self._record(rec)
        except Exception as exc:
            _log.warning("reflection persistence failed (fail-closed): %s", exc)
            rec.recorded_mem_id = ""

        # Phase LEARN-1 (opt-in): materialize recurring-failure patterns as a
        # declarative procedural skill (learned_skills). Data, never code;
        # fail-closed — a lesson failure must never break the reflection.
        try:
            from config import config as _config

            if getattr(_config, "REFLECTION_LEARN_SKILLS_ENABLED", False):
                from agent_core.skills.lesson_skills import materialize_lesson_skill

                rec.learned_skill = materialize_lesson_skill(
                    self.agent_id, rec.task_type, rec.failed_actions, rec.patterns
                )
        except Exception as exc:  # noqa: BLE001 - learning never breaks reflection
            _log.warning("lesson materialization degraded (fail-closed): %s", exc)
        return rec


# ------------------------------------------------------------------
    # Persistence — reflection goes to EPISODIC memory (kind=SELF_REFLECTION)
    # ------------------------------------------------------------------

    def _record(self, rec: SelfReflection) -> str:
        if not rec.task_id:
            return ""
        meta = {
            "kind": "SELF_REFLECTION",
            "task_type": rec.task_type,
            "outcome": rec.observed_outcome,
            "lessons": rec.lessons,
            "recommendations": rec.recommendations,
            "confidence": rec.confidence,
            "successful_actions": rec.successful_actions,
            "failed_actions": rec.failed_actions,
        }
        return store(
            agent_id=self.agent_id,
            tier=MemoryTier.EPISODIC,
            content=f"Self-reflection {rec.reflection_id} for {rec.task_type}: {rec.observed_outcome}",
            task_id=rec.task_id,
            metadata=meta,
        )

    # ------------------------------------------------------------------
    # Fail-closed record
    # ------------------------------------------------------------------

    def _fail_closed_reflection(
        self, turn_result: Any, reflection: Any, task_type: Optional[str], error: str
    ) -> SelfReflection:
        successful: List[str] = []
        failed: List[str] = []
        try:
            successful, failed = self._extract_actions(turn_result)
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        task_id = (
            str(getattr(turn_result, "task_id", "") or "")
            if turn_result is not None
            else ""
        )
        return SelfReflection(
            reflection_id=f"refl_{uuid.uuid4().hex[:12]}",
            task_id=task_id,
            task_type=task_type or "generic",
            observed_outcome="REFLECTION_ERROR",
            successful_actions=successful,
            failed_actions=failed,
            lessons=["reflection engine errored; degraded fail-closed: " + error],
            recommendations=["human_review_required"],
            confidence=0.0,
            created_at=time.time(),
            provider="fail_closed",
        )


def run_self_reflection_safe(agent_id: str) -> dict:
    """Safe wrapper for the autonomy loop. Never raises."""
    try:
        from database import get_db
        with get_db() as conn:
            has_tasks = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'"
            ).fetchone()
            rows = []
            if has_tasks:
                rows = conn.execute(
                    "SELECT id, status FROM tasks"
                    " WHERE agent_id=? ORDER BY created_at DESC LIMIT 10",
                    (agent_id,),
                ).fetchall()
        insights = []
        for row in rows:
            # row: (id, status). The tasks table has no `type`/`final_status`
            # columns — the earlier SELECT used non-existent columns and the
            # whole reflection silently no-op'ed via the broad except.
            row_id = row[0]
            status = str(row[1] or "")
            if status == "FAILED":
                insights.append(
                    {"task_id": row_id, "insight": "task failed - review approach", "type": "task"}
                )
        return {"ok": True, "insights": insights, "reviewed": len(rows)}
    except Exception as exc:
        return {"ok": False, "reason": str(exc)[:200]}
