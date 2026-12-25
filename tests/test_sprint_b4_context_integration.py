"""
tests/test_sprint_b4_context_integration.py
===========================================
Sprint B-4 — ContextManager integration with multi-signal retrieval
(agent_core/context_manager.py using memory_retrieval.retrieve_scored).

Contract under test:
  - Scored selection: a memory matching the task query outranks a fresher
    non-matching one (recency-only order would invert this).
  - Guaranteed fallback: recency search is used when there is no query,
    when nothing clears the relevance gate, or when retrieval raises —
    the context is never less populated than the legacy behavior.
  - Procedural task_type filter preserved (legacy guarantee).
  - Fail-closed: a broken search layer yields empty enrichment.
  - Prompt section format unchanged (phase25 headers still present).
"""
from __future__ import annotations

from unittest.mock import patch

from agent_core.context import AgentContext, AgentIdentity, TaskContext
from agent_core.context_manager import ContextManager
from agent_core.memory import MemoryTier, record_outcome, store

AGENT = "conway-b4"


def _ctx(description: str = "", task_id: str = "t-b4", payload=None) -> AgentContext:
    return AgentContext(
        identity=AgentIdentity(agent_id=AGENT),
        task=TaskContext(task_id=task_id, description=description,
                         payload=payload or {}),
    )


def _working_content(ctx: AgentContext, marker: str) -> int:
    """Line index of the working-memory entry containing `marker`, else -1."""
    text = ctx.memory[0].content if ctx.memory else ""
    lines = text.splitlines()
    start = next(
        (i for i, l in enumerate(lines) if l.startswith("[WORKING MEMORY")), -1
    )
    if start < 0:
        return -1
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("["):
            break
        if marker in lines[i]:
            return i
    return -1


# ── Scored selection ────────────────────────────────────────────────────────


def test_matching_memory_outranks_fresher_noise():
    # Older memory matches the query; newer one is noise. Recency-only would
    # print the newer first — the scored path must invert that.
    store(AGENT, MemoryTier.WORKING, "solana market report drafted for client")
    store(AGENT, MemoryTier.WORKING, "zzz unrelated chatter qwx")

    ctx = _ctx(description="Prepare solana market report")
    out = ContextManager(AGENT).assemble_context(ctx)

    assert out.memory, "expected enrichment"
    idx_match = _working_content(out, "solana market report drafted")
    idx_noise = _working_content(out, "unrelated chatter")
    assert idx_match >= 0, "matching memory must be present"
    assert idx_noise >= 0, "noise must still be present (never regress)"
    assert idx_match < idx_noise, "relevance must outrank recency"


def test_payload_objective_enriches_query():
    store(AGENT, MemoryTier.WORKING, "jupiter swap pricing cached route")
    store(AGENT, MemoryTier.WORKING, "aaa filler noise plm")

    ctx = _ctx(description="Type: research_market",
               payload={"objective": "jupiter swap pricing"})
    out = ContextManager(AGENT).assemble_context(ctx)

    idx_match = _working_content(out, "jupiter swap pricing")
    idx_noise = _working_content(out, "filler noise")
    assert idx_match >= 0 and idx_noise >= 0
    assert idx_match < idx_noise


# ── Guaranteed fallback ─────────────────────────────────────────────────────


def test_empty_scored_result_falls_back_to_recency():
    store(AGENT, MemoryTier.WORKING, "fallback recency entry alpha")

    ctx = _ctx(description="Prepare solana market report")
    # Simulate the relevance gate filtering everything out.
    with patch("agent_core.context_manager.retrieve_scored",
               return_value={"entries": [], "total_tokens": 0,
                             "truncated": False}):
        out = ContextManager(AGENT).assemble_context(ctx)

    assert out.memory, "fallback must still enrich the context"
    assert "fallback recency entry alpha" in out.memory[0].content


def test_retrieval_crash_falls_back_to_recency():
    store(AGENT, MemoryTier.WORKING, "crash fallback entry beta")

    ctx = _ctx(description="Prepare solana market report")
    with patch("agent_core.context_manager.retrieve_scored",
               side_effect=RuntimeError("scorer down")):
        out = ContextManager(AGENT).assemble_context(ctx)

    assert out.memory, "fallback must survive scorer crash"
    assert "crash fallback entry beta" in out.memory[0].content


def test_no_query_uses_recency_path():
    store(AGENT, MemoryTier.WORKING, "no query entry gamma")

    ctx = _ctx(description="")  # empty description -> empty query
    out = ContextManager(AGENT).assemble_context(ctx)

    assert out.memory, "recency path must enrich even without a query"
    assert "no query entry gamma" in out.memory[0].content


# ── Procedural legacy guarantee ─────────────────────────────────────────────


def test_procedural_task_type_filter_preserved():
    record_outcome(AGENT, "task-p1", "audit_balances", ["audit_wallet"],
                   True, 0.0)

    ctx = _ctx(description="Type: audit_balances", task_id="task-p2")
    out = ContextManager(AGENT).assemble_context(ctx)

    assert out.memory, "expected enrichment"
    content = out.memory[0].content
    assert "[PROCEDURAL MEMORY - Learned approaches for this task]" in content
    assert "Success rate" in content


def test_procedural_survives_scored_pool_exclusion():
    record_outcome(AGENT, "task-p3", "audit_wallet", ["audit_wallet"],
                   True, 0.0)

    ctx = _ctx(description="Type: audit_wallet", task_id="task-other")
    # Scored path returns an unrelated pool (no task_type match) — the
    # legacy fallback must still surface the procedural entry.
    unrelated = [{"id": "m1", "content": "unrelated proc",
                  "metadata": {"task_type": "other"}, "created_at": 1.0}]
    with patch("agent_core.context_manager.retrieve_scored",
               return_value={"entries": unrelated, "total_tokens": 0,
                             "truncated": False}):
        out = ContextManager(AGENT).assemble_context(ctx)

    content = out.memory[0].content if out.memory else ""
    assert "[PROCEDURAL MEMORY" in content
    assert "Success rate" in content


# ── Fail-closed + format invariants ─────────────────────────────────────────


def test_fail_closed_when_search_layer_down():
    ctx = _ctx(description="Type: audit")
    with patch("agent_core.context_manager.search",
               side_effect=RuntimeError("db down")):
        out = ContextManager(AGENT).assemble_context(ctx)
    assert out.memory == []


def test_prompt_section_format_unchanged():
    store(AGENT, MemoryTier.WORKING, "format check entry")
    store(AGENT, MemoryTier.SEMANTIC, "format semantic fact")
    store(AGENT, MemoryTier.EPISODIC, "format episodic event")

    out = ContextManager(AGENT).assemble_context(_ctx(description="format"))

    content = out.memory[0].content if out.memory else ""
    assert "[SEMANTIC MEMORY - Known facts]" in content
    assert "[EPISODIC MEMORY - Past events]" in content
    assert "[WORKING MEMORY - Recent events]" in content