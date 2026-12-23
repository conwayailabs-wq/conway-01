"""
api/routes_cognitive.py
=======================
Phase COGN-01 — Cognitive IQ & Memory Metrics API
"""
from __future__ import annotations

import asyncio
import json
import time
import logging
import math
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from security.roles import require_operator

router = APIRouter(prefix="/api/cognitive", tags=["cognitive"])


async def _run_blocking_in_thread(fn, *args, **kwargs):
    """Offload blocking SQLite work from Uvicorn's loop while staying sync-steppable in tests."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return fn(*args, **kwargs)
    return await asyncio.to_thread(fn, *args, **kwargs)
_log = logging.getLogger(__name__)
_ALLOWED_MEMORY_TIERS = frozenset({"WORKING", "EPISODIC", "SEMANTIC", "PROCEDURAL", "RELATIONSHIP"})

ROOT = Path(__file__).resolve().parent.parent
LESSONS_FILE = ROOT / "memory" / "learned_lessons.json"


def _get_db():
    try:
        from database import get_db
        return get_db()
    except Exception as exc:
        _log.warning("cognitive: cannot open canonical DB: %s", exc)
        return None


def _lessons_data() -> List[dict]:
    try:
        if LESSONS_FILE.exists():
            raw = LESSONS_FILE.read_text(encoding="utf-8").strip()
            data = json.loads(raw) if raw else []
            return data if isinstance(data, list) else []
    except Exception as exc:
        _log.warning("cognitive: lessons read failed: %s", exc)
    return []


def _memory_counts() -> Dict[str, Any]:
    out = {"total": 0, "tiers": {}, "error": None}
    ctx = _get_db()
    if ctx is None:
        out["error"] = "db_unavailable"
        return out
    try:
        with ctx as conn:
            total = conn.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()[0]
            out["total"] = int(total)
            rows = conn.execute(
                "SELECT tier, COUNT(*) as cnt FROM agent_memory_v3 GROUP BY tier ORDER BY cnt DESC"
            ).fetchall()
            out["tiers"] = {r[0]: r[1] for r in rows}
    except Exception as exc:
        out["error"] = str(exc)
    return out


def _skills_data() -> Dict[str, Any]:
    skills_dir = ROOT / "agent_core" / "skills"
    py_files = sorted([
        f for f in os.listdir(skills_dir)
        if f.endswith(".py") and f != "__init__.py"
    ]) if skills_dir.is_dir() else []

    db_skills = []
    ctx = _get_db()
    if ctx:
        try:
            with ctx as conn:
                try:
                    from agent_core.skills.earn_skills import ensure_learned_skills_schema
                    ensure_learned_skills_schema(conn.cursor())
                except Exception as exc:
                    _log.debug("cognitive: learned_skills schema check skipped: %s", exc)
                rows = conn.execute(
                    "SELECT name, description, learned_at, times_used FROM learned_skills ORDER BY learned_at DESC"
                ).fetchall()
                db_skills = [dict(r) for r in rows]
        except Exception as exc:
            _log.warning("cognitive: learned_skills read: %s", exc)

    return {
        "module_files": py_files,
        "module_count": len(py_files),
        "db_skills": db_skills,
        "db_skill_count": len(db_skills),
    }


def _policy_decisions_count() -> int:
    ctx = _get_db()
    if ctx is None:
        return 0
    try:
        with ctx as conn:
            return int(conn.execute("SELECT COUNT(*) FROM policy_decisions").fetchone()[0])
    except Exception:
        return 0


def _compute_iq(lessons: List[dict], mem: Dict, skills: Dict, alive: bool, energy: float) -> Dict:
    n_lessons = len(lessons)
    n_memory = mem.get("total", 0)
    n_modules = skills.get("module_count", 0)
    n_db_skills = skills.get("db_skill_count", 0)

    lesson_pts  = min(n_lessons / 10, 50)
    memory_pts  = min(n_memory / 1000, 20)
    module_pts  = min(n_modules * 3, 15)
    db_skill_pt = min(n_db_skills * 2, 10)
    alive_pts   = 10.0 if alive else 0.0
    energy_pts  = energy / 20

    raw = min(lesson_pts + memory_pts + module_pts + db_skill_pt + alive_pts + energy_pts, 100)
    iq_norm = int(70 + (raw / 100) * 60)

    if iq_norm >= 128:
        label = "GENIO"
    elif iq_norm >= 120:
        label = "SUPERDOTADO"
    elif iq_norm >= 110:
        label = "MUITO_ALTO"
    elif iq_norm >= 100:
        label = "ACIMA_DA_MEDIA"
    elif iq_norm >= 90:
        label = "MEDIO"
    else:
        label = "ABAIXO"

    return {
        "iq_normalized": iq_norm,
        "classification": label,
        "raw_score": round(raw, 2),
        "max_score": 100,
        "dimensions": {
            "lessons_aprendidas": {"value": n_lessons, "points": round(lesson_pts, 2), "max": 50},
            "memoria_episodica":  {"value": n_memory,  "points": round(memory_pts, 2), "max": 20},
            "modulos_skill":      {"value": n_modules, "points": round(module_pts, 2), "max": 15},
            "skills_db":          {"value": n_db_skills,"points": round(db_skill_pt, 2), "max": 10},
            "status_vivo":        {"value": alive,     "points": alive_pts, "max": 10},
            "energia":            {"value": energy,    "points": round(energy_pts, 2), "max": 5},
        },
    }


_BALANCE_CACHE: Dict[str, Any] = {"ts": 0.0, "sol": None, "usdc": None}
_BALANCE_CACHE_TTL_SEC = 15.0
_LIVE_BALANCE_TIMEOUT_SEC = 1.5
_BALANCE_PROBE_SEM = threading.Semaphore(4)


async def _run_daemon_probe(fn: Any, timeout: float) -> Any:
    """Run blocking balance RPC on a bounded daemon thread so loop shutdown never stalls."""
    if not _BALANCE_PROBE_SEM.acquire(blocking=False):
        raise TimeoutError("live balance probe concurrency cap reached")
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[Any] = loop.create_future()

    def _finish(val: Any = None, err: Optional[BaseException] = None) -> None:
        if fut.done():
            return
        if err is not None:
            fut.set_exception(err)
        else:
            fut.set_result(val)

    def _worker() -> None:
        try:
            res = fn()
            try:
                loop.call_soon_threadsafe(_finish, res, None)
            except RuntimeError as exc:
                _log.debug("cognitive: event loop closed delivering balance result: %s", exc)
        except Exception as exc:  # noqa: BLE001
            try:
                loop.call_soon_threadsafe(_finish, None, exc)
            except RuntimeError as loop_exc:
                _log.debug("cognitive: event loop closed delivering balance error: %s", loop_exc)
        finally:
            _BALANCE_PROBE_SEM.release()

    threading.Thread(target=_worker, name="cog-balance-probe", daemon=True).start()
    return await asyncio.wait_for(fut, timeout=timeout)


async def _get_live_balances_nonblocking(state: Dict[str, Any]) -> tuple[float, float]:
    """Query wallet balances off the event loop with short timeout and DB fallback."""
    fallback_sol = float(state.get("sol_balance") or 0.0)
    fallback_usdc = float(state.get("usdc_balance") or 0.0)
    in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
    now = time.time()
    if (
        not in_pytest
        and _BALANCE_CACHE["sol"] is not None
        and (now - float(_BALANCE_CACHE["ts"])) < _BALANCE_CACHE_TTL_SEC
    ):
        return float(_BALANCE_CACHE["sol"]), float(_BALANCE_CACHE["usdc"])

    from wallet import agent_wallet
    try:
        sol_bal, usdc_bal = await _run_daemon_probe(
            agent_wallet.get_balances,
            _LIVE_BALANCE_TIMEOUT_SEC,
        )
        sol = float(sol_bal if sol_bal is not None else fallback_sol)
        usdc = float(usdc_bal if usdc_bal is not None else fallback_usdc)
        if not in_pytest:
            _BALANCE_CACHE.update({"ts": time.time(), "sol": sol, "usdc": usdc})
        return sol, usdc
    except Exception as exc:
        _log.warning("cognitive: live balance RPC fallback (%s: %s)", type(exc).__name__, exc)
        if _BALANCE_CACHE["sol"] is not None and not in_pytest:
            return float(_BALANCE_CACHE["sol"]), float(_BALANCE_CACHE["usdc"])
        return fallback_sol, fallback_usdc


async def _run_sync_offloaded(fn, *args, **kwargs):
    import asyncio
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return fn(*args, **kwargs)
    return await asyncio.to_thread(fn, *args, **kwargs)


@router.get("/metrics")
async def cognitive_metrics() -> Dict[str, Any]:
    lessons = await _run_sync_offloaded(_lessons_data)
    lesson_cats: Dict[str, int] = {}
    for l in lessons:
        c = str(l.get("category", l.get("type", l.get("event_type", "unknown"))))
        lesson_cats[c] = lesson_cats.get(c, 0) + 1

    recent_lessons = []
    for l in lessons[-5:]:
        ts = str(l.get("timestamp", l.get("date", "")))[:10]
        sit = l.get("situation", l.get("lesson", l.get("description", "")))
        if isinstance(sit, dict):
            sit = sit.get("text", str(sit))
        recent_lessons.append({"date": ts, "situation": str(sit)[:120]})

    mem = await _run_sync_offloaded(_memory_counts)
    skills = await _run_sync_offloaded(_skills_data)

    alive = False
    energy = 0.0
    sol = 0.0
    usdc = 0.0
    try:
        from database import get_agent_state
        state = await _run_sync_offloaded(get_agent_state)
        alive = state.get("status") == "ALIVE"
        energy = float(state.get("energy", 100.0 if alive else 0.0))
        sol, usdc = await _get_live_balances_nonblocking(state)
    except Exception as exc:
        _log.warning("cognitive: state/balance query error: %s", exc)

    policy_decisions = await _run_sync_offloaded(_policy_decisions_count)
    iq = _compute_iq(lessons, mem, skills, alive, energy)

    return {
        "agent": "Conway-01",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "iq": iq,
        "lessons": {
            "total": len(lessons),
            "categories": lesson_cats,
            "recent": recent_lessons,
        },
        "memory": {
            **mem,
            "policy_decisions": policy_decisions,
        },
        "acceleration": _get_accel_info(),
        "skills": skills,
        "live": {
            "status": "ALIVE" if alive else "OFFLINE",
            "energy_pct": energy,
            "sol_balance": sol,
            "usdc_balance": usdc,
        },
    }


def _get_accel_info() -> Dict[str, Any]:
    try:
        from agent_core.simd_accel import get_hardware_acceleration_info
        return get_hardware_acceleration_info()
    except Exception as exc:
        return {"status": "ERROR", "detail": str(exc)}


@router.get("/acceleration")
async def cognitive_acceleration() -> Dict[str, Any]:
    """Returns detected hardware SIMD acceleration tier (AVX-512 VNNI / AVX2 / Scalar)."""
    return _get_accel_info()


@router.get("/memory")
async def cognitive_memory(
    tier: Optional[str] = Query(None, max_length=32),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0, le=100000),
) -> Dict[str, Any]:
    def _sync():
        clean_tier: Optional[str] = None
        if tier is not None and tier.strip():
            clean_tier = tier.strip().upper()
            if clean_tier not in _ALLOWED_MEMORY_TIERS:
                raise HTTPException(400, detail="invalid memory tier")
        ctx = _get_db()
        if ctx is None:
            raise HTTPException(503, detail="Canonical DB unavailable")
        try:
            with ctx as conn:
                if clean_tier:
                    total = conn.execute(
                        "SELECT COUNT(*) FROM agent_memory_v3 WHERE tier = ?",
                        (clean_tier,),
                    ).fetchone()[0]
                    rows = conn.execute(
                        "SELECT id, agent_id, tier, content, confidence, created_at "
                        "FROM agent_memory_v3 WHERE tier = ? "
                        "ORDER BY created_at DESC LIMIT ? OFFSET ?",
                        (clean_tier, limit, offset),
                    ).fetchall()
                else:
                    total = conn.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()[0]
                    rows = conn.execute(
                        "SELECT id, agent_id, tier, content, confidence, created_at "
                        "FROM agent_memory_v3 "
                        "ORDER BY created_at DESC LIMIT ? OFFSET ?",
                        (limit, offset),
                    ).fetchall()
            memories = [{"id": r[0], "tier": r[2], "content": (r[3] or "")[:200], "confidence": r[4], "created_at": r[5]} for r in rows]
            return {"total": int(total), "limit": limit, "offset": offset, "tier_filter": clean_tier, "memories": memories}
        except Exception as exc:
            raise HTTPException(500, detail=str(exc))

    return await _run_blocking_in_thread(_sync)


@router.get("/lessons")
async def cognitive_lessons(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
) -> Dict[str, Any]:
    lessons = _lessons_data()
    total = len(lessons)
    page = list(reversed(lessons))[offset: offset + limit]
    return {"total": total, "limit": limit, "offset": offset, "lessons": page}


class EpisodicMemoryIn(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    tier: str = Field("EPISODIC", max_length=32)
    confidence: float = Field(1.0, ge=0.0, le=1.0)
    task_id: Optional[str] = Field(None, max_length=128)
    metadata: Optional[Dict[str, Any]] = None


@router.post("/episodic", dependencies=[Depends(require_operator)])
async def store_episodic_memory(body: EpisodicMemoryIn) -> Dict[str, Any]:
    clean_content = (body.content or "").strip()
    if not clean_content:
        raise HTTPException(400, detail="content must not be empty")
    if not math.isfinite(float(body.confidence)) or not (0.0 <= float(body.confidence) <= 1.0):
        raise HTTPException(400, detail="confidence must be finite and in [0.0, 1.0]")
    meta = body.metadata or {}
    if len(json.dumps(meta, default=str)) > 8192:
        raise HTTPException(400, detail="metadata exceeds 8KB limit")
    tier_key = (body.tier or "EPISODIC").strip().upper()
    if tier_key not in _ALLOWED_MEMORY_TIERS:
        raise HTTPException(400, detail="invalid memory tier")
    try:
        from agent_core.memory import store, MemoryTier
        tier_map = {
            "WORKING": MemoryTier.WORKING,
            "EPISODIC": MemoryTier.EPISODIC,
            "SEMANTIC": MemoryTier.SEMANTIC,
            "PROCEDURAL": MemoryTier.PROCEDURAL,
            "RELATIONSHIP": MemoryTier.RELATIONSHIP,
        }
        tier_enum = tier_map[tier_key]
        mem_id = store(
            agent_id="conway-01",
            tier=tier_enum,
            content=clean_content,
            task_id=body.task_id,
            metadata=meta,
            confidence=float(body.confidence),
        )
        if not mem_id:
            raise HTTPException(400, detail="Memory store refused")
        return {"status": "ok", "mem_id": mem_id, "tier": tier_key}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, detail=str(exc))


@router.post("/consolidate", dependencies=[Depends(require_operator)])
async def consolidate_skills_endpoint(
    agent_id: str = "conway-01",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Trigger skill consolidation: mine repeated PROCEDURAL memories into
    learned_skills table (the EVO-1 pipeline). Bypasses cooldown timer.
    """
    try:
        from agent_core.skill_evolution import consolidate_skills, recall_skills
        result = consolidate_skills(agent_id, dry_run=dry_run)
        top_skills = recall_skills(agent_id, limit=10) if not dry_run else []
        return {
            "status": "ok",
            "agent_id": agent_id,
            "dry_run": dry_run,
            "consolidation": result,
            "top_skills": top_skills,
        }
    except Exception as exc:
        raise HTTPException(500, detail=str(exc))


@router.get("/skills")
async def cognitive_skills(
    limit: int = Query(20, ge=1, le=100),
) -> Dict[str, Any]:
    """Return consolidated skills from learned_skills table (EVO-1 pipeline)."""
    def _sync():
        ctx = _get_db()
        if ctx is None:
            raise HTTPException(503, detail="DB unavailable")
        try:
            with ctx as conn:
                try:
                    from agent_core.skills.earn_skills import ensure_learned_skills_schema
                    ensure_learned_skills_schema(conn.cursor())
                except Exception as exc:
                    _log.debug("cognitive: learned_skills schema init skipped on list: %s", exc)
                count_row = conn.execute("SELECT COUNT(*) FROM learned_skills").fetchone()
                total = int(count_row[0]) if count_row else 0
                raw_rows = conn.execute(
                    "SELECT name, description, recipe_json, times_used, learned_at "
                    "FROM learned_skills ORDER BY learned_at DESC LIMIT ?",
                    (limit,)
                ).fetchall()
                skills = []
                for r in raw_rows:
                    # Support both sqlite3.Row (index access) and psycopg2 DictRow (list)
                    try:
                        if hasattr(r, 'keys'):
                            row_name = r['name']
                            row_desc = r['description']
                            row_rj   = r['recipe_json']
                            row_used = r['times_used']
                            row_at   = r['learned_at']
                        else:
                            row_name, row_desc, row_rj, row_used, row_at = r[0], r[1], r[2], r[3], r[4]
                    except Exception:
                        row_name, row_desc, row_rj, row_used, row_at = str(r), "", "{}", 0, None
                    try:
                        recipe = json.loads(str(row_rj) if not isinstance(row_rj, str) else (row_rj or "{}"))
                    except Exception:
                        recipe = {}
                    skills.append({
                        "name": str(row_name or ""),
                        "label": str(recipe.get("label", row_name) or "")[:64],
                        "description": str(row_desc or "")[:160],
                        "occurrences": recipe.get("occurrences"),
                        "avg_confidence": recipe.get("avg_confidence"),
                        "times_used": int(row_used or 0),
                        "learned_at": row_at,
                    })
            return {
                "total": total,
                "limit": limit,
                "skills": skills,
            }
        except Exception as exc:
            raise HTTPException(500, detail=str(exc))

    return await _run_blocking_in_thread(_sync)


# ---------------------------------------------------------------------------
# Semantic Memory Search (COGN-02)
# ---------------------------------------------------------------------------

class SemanticSearchQuery(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    k: int = Field(20, ge=1, le=200)
    min_similarity: float = Field(0.05, ge=0.0, le=1.0)
    tier: Optional[str] = Field(None, max_length=32)
    agent_id: str = Field("conway-01", min_length=1, max_length=64)


@router.post("/search")
async def cognitive_semantic_search(body: SemanticSearchQuery) -> Dict[str, Any]:
    """
    Searches agent memories using the SIMD-accelerated semantic encoder.

    The encoder produces deterministic 128-dim INT8 vectors via hash-based
    random projection (no model downloads) and ranks candidates by cosine
    similarity. Results are annotated with semantic_score and semantic_rank.
    """
    def _sync():
        from agent_core.semantic_encoder import semantic_search_memories

        clean_query = (body.query or "").strip()
        if not clean_query or len(clean_query) > 2000:
            raise HTTPException(400, detail="query must be between 1 and 2000 non-whitespace characters")
        if not math.isfinite(float(body.min_similarity)) or not (0.0 <= float(body.min_similarity) <= 1.0):
            raise HTTPException(400, detail="min_similarity must be finite and between 0.0 and 1.0")
        if not (1 <= int(body.k) <= 200):
            raise HTTPException(400, detail="k must be between 1 and 200")
        clean_tier: Optional[str] = None
        if body.tier is not None and body.tier.strip():
            clean_tier = body.tier.strip().upper()
            if clean_tier not in _ALLOWED_MEMORY_TIERS:
                raise HTTPException(400, detail="invalid memory tier")

        t0 = time.time()

        ctx = _get_db()
        if ctx is None:
            raise HTTPException(503, detail="DB unavailable")

        try:
            with ctx as conn:
                if clean_tier:
                    rows = conn.execute(
                        "SELECT id, agent_id, tier, content, confidence, created_at "
                        "FROM agent_memory_v3 WHERE tier = ? ORDER BY created_at DESC LIMIT 500",
                        (clean_tier,)
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, agent_id, tier, content, confidence, created_at "
                        "FROM agent_memory_v3 ORDER BY created_at DESC LIMIT 500"
                    ).fetchall()
        except Exception as exc:
            raise HTTPException(500, detail=str(exc))

        candidates = [
            {
                "id": r[0], "agent_id": r[1], "tier": r[2],
                "content": (r[3] or "")[:400], "confidence": r[4], "created_at": r[5],
            }
            for r in rows
        ]

        ranked = semantic_search_memories(
            query_text=clean_query,
            memories=candidates,
            k=int(body.k),
            min_similarity=float(body.min_similarity),
        )

        elapsed_ms = round((time.time() - t0) * 1000, 2)

        return {
            "query": clean_query,
            "total_candidates": len(candidates),
            "returned": len(ranked),
            "min_similarity": float(body.min_similarity),
            "elapsed_ms": elapsed_ms,
            "results": ranked,
        }

    return await _run_blocking_in_thread(_sync)


@router.get("/search")
async def cognitive_semantic_search_get(
    q: str = Query(..., min_length=1, max_length=2000, description="Search query text"),
    k: int = Query(20, ge=1, le=200),
    min_similarity: float = Query(0.05, ge=0.0, le=1.0),
    tier: Optional[str] = Query(None, max_length=32),
    agent_id: str = Query("conway-01", min_length=1, max_length=64),
) -> Dict[str, Any]:
    """
    GET alias for semantic memory search — convenient for browser/curl testing.
    Accepts query params instead of JSON body. Same logic as POST /search.
    """
    body = SemanticSearchQuery(
        query=q, k=k, min_similarity=min_similarity,
        tier=tier, agent_id=agent_id,
    )
    return await cognitive_semantic_search(body)


@router.get("/encoder")
async def cognitive_encoder_info() -> Dict[str, Any]:
    """Returns telemetry for the SIMD semantic encoder (COGN-02)."""
    from agent_core.semantic_encoder import encoder_info
    return encoder_info()


# ---------------------------------------------------------------------------
# Phase BRAIN-01: Unified Cognitive Brain Engine (UCBE) Endpoints
# ---------------------------------------------------------------------------

class DeliberationRequest(BaseModel):
    goal: str = Field(..., min_length=1, max_length=2000)
    context: Dict[str, Any] = Field(default_factory=dict)


class AssociativeQueryRequest(BaseModel):
    concept_ids: List[str]
    max_hops: int = 2


@router.get("/brain/metrics")
async def cognitive_brain_metrics() -> Dict[str, Any]:
    """Returns real-time telemetry from the Unified Cognitive Brain Engine (UCBE)."""
    from agent_core.cognitive.brain import cognitive_brain
    return cognitive_brain.get_cognitive_health_metrics()


@router.post("/brain/deliberate", dependencies=[Depends(require_operator)])
async def cognitive_brain_deliberate(req: DeliberationRequest) -> Dict[str, Any]:
    """Executes deliberate Tree-of-Thought planning and returns optimal trajectory."""
    import json
    if len(json.dumps(req.context, default=str)) > 16384:
        raise HTTPException(400, detail="context exceeds 16KB limit")
    from agent_core.cognitive.brain import cognitive_brain
    trajectory = cognitive_brain.deliberate(goal=req.goal, context=req.context)
    return {
        "status": "ok",
        "trajectory_id": trajectory.trajectory_id,
        "goal": trajectory.goal,
        "nodes": [
            {
                "id": n.id,
                "step_index": n.step_index,
                "statement": n.thought_statement,
                "action_type": n.action_type,
                "score": round(n.composite_score, 4),
            }
            for n in trajectory.nodes
        ],
        "total_expected_cost": trajectory.total_expected_cost,
        "max_risk": trajectory.max_risk_encountered,
        "confidence": trajectory.confidence,
        "branches_explored": trajectory.alternative_branches_preserved + len(trajectory.nodes),
    }


@router.post("/brain/consolidate", dependencies=[Depends(require_operator)])
async def cognitive_brain_consolidate(max_episodes: int = 300) -> Dict[str, Any]:
    """Triggers dual-store cognitive memory consolidation pass."""
    if not 1 <= int(max_episodes) <= 2000:
        raise HTTPException(400, detail="max_episodes must be between 1 and 2000")
    from agent_core.cognitive.brain import cognitive_brain
    report = cognitive_brain.consolidate_memory(max_episodes=max_episodes)
    return {
        "status": "ok",
        "episodes_scanned": report.episodes_scanned,
        "semantic_rules_distilled": report.semantic_rules_distilled,
        "procedural_skills_updated": report.procedural_skills_updated,
        "stale_memories_pruned": report.stale_memories_pruned,
        "mean_stability_score": report.mean_stability_score,
        "distilled_rules_sample": [
            {"id": dk.concept_id, "domain": dk.domain, "rule": dk.summary_rule, "confidence": dk.confidence}
            for dk in report.distilled_knowledge[:5]
        ],
        "elapsed_ms": report.elapsed_ms,
    }


@router.get("/brain/associative")
async def cognitive_brain_associative(
    seeds: str = Query("solana_settlement,x402_protocol", max_length=512, description="Comma-separated concept IDs"),
    max_hops: int = Query(2, ge=1, le=4),
) -> Dict[str, Any]:
    """Runs Spreading Activation over the associative semantic knowledge graph."""
    from agent_core.cognitive.brain import cognitive_brain
    seed_list = [s.strip() for s in seeds.split(",") if s.strip()]
    if len(seed_list) > 20:
        raise HTTPException(400, detail="at most 20 seed concepts allowed")
    activated = cognitive_brain.recall_associative(seed_list, max_hops=max_hops)
    return {
        "status": "ok",
        "seeds": seed_list,
        "activated_concepts_count": len(activated),
        "activated_network": activated,
    }


@router.get("/brain/benchmark")
async def cognitive_brain_benchmark() -> Dict[str, Any]:
    """Executes the 11-dimension empirical A/B intelligence benchmark (Baseline vs UCBE v2.5)."""
    from agent_core.cognitive.brain import cognitive_brain
    return cognitive_brain.run_ab_benchmark()


@router.post("/brain/simulate-city", dependencies=[Depends(require_operator)])
async def cognitive_brain_simulate_city(num_agents: int = 100) -> Dict[str, Any]:
    """Simulates N autonomous agents across Conway City and feeds outcomes into UCBE ER-EWC + Cognitive Sleep."""
    if not 1 <= int(num_agents) <= 500:
        raise HTTPException(400, detail="num_agents must be between 1 and 500")
    from agent_core.cognitive.brain import cognitive_brain
    return cognitive_brain.run_city_multi_agent_simulation(num_agents=num_agents)



