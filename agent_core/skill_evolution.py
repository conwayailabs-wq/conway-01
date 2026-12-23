"""agent_core/skill_evolution.py - Phase EVO-1: experience becomes skill.

The agent accumulates thousands of PROCEDURAL memories (lessons from
autonomy cycles, reflections, incidents). Most repeat: the same lesson
re-learned dozens of times is NOT evolution - a consolidated, recallable
SKILL is. This module mines repeated procedural lessons into the
``learned_skills`` table so the agent (chat, ops briefing, future task
engine) can recall "what I know how to do" instead of raw memories.

Clustering is deterministic, zero LLM cost: normalized content prefix as
cluster key; clusters with >= EVO_SKILLS_MIN_CLUSTER occurrences become
skills. Idempotent (name is the key). SAFETY: local SQLite only - no
money, no network, no chain. Fail-closed on any error.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List

from config import config
from database import get_db, log_audit

_SKILL_KEY = "evo_skills_last_at"
_NORM_RE = re.compile(r"[^a-z0-9]+")
_STOPWORDS = {
    "the", "a", "an", "de", "da", "do", "para", "com", "em", "que", "e",
    "of", "to", "in", "on", "is", "was", "and", "or",
}


def _norm_key(content: str) -> str:
    """Normalized cluster key: alnum words minus stopwords, first 64 chars."""
    low = str(content or "").lower()
    words = [w for w in _NORM_RE.split(low) if w and w not in _STOPWORDS]
    return "".join(words)[:64]


def _skill_name(key: str) -> str:
    """Human-readable skill name from the cluster key."""
    return (str(key or "skill")[:48] or "unnamed_skill")


def _mine(agent_id: str, min_cluster: int = 5) -> Dict[str, Dict[str, Any]]:
    """Cluster PROCEDURAL memories by normalized key + Stage 2 semantic distillation."""
    clusters: Dict[str, Dict[str, Any]] = {}
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT content, confidence, created_at, metadata_json FROM agent_memory_v3 "
            "WHERE agent_id = ? AND tier = 'PROCEDURAL' ORDER BY created_at ASC",
            (agent_id,),
        )
        from agent_core.injection_defense import contains_override_markers
        for content, confidence, created_at, metadata_json in cursor.fetchall():
            if contains_override_markers(content):
                continue  # row 7: legacy injected memory never becomes a skill
            key = _norm_key(content)
            if not key:
                continue
            weight = 1
            if metadata_json:
                try:
                    m = json.loads(metadata_json)
                    if isinstance(m, dict):
                        occ = int(m.get("occurrences") or 0)
                        sc = int(m.get("success_count") or 0) + int(m.get("failure_count") or 0)
                        weight = max(1, occ, sc)
                except Exception:
                    weight = 1
            cl = clusters.setdefault(key, {
                "count": 0, "first_seen": created_at, "last_seen": created_at,
                "latest": content, "conf_sum": 0.0, "samples": [],
            })
            cl["count"] += weight
            cl["last_seen"] = max(cl["last_seen"] or 0.0, created_at or 0.0)
            cl["conf_sum"] += float(confidence or 0.0) * weight
            if created_at and created_at >= (cl.get("last_seen") or 0.0):
                cl["latest"] = content
            if len(cl["samples"]) < 3:
                cl["samples"].append(str(content or "")[:160])

    # Stage 2: Semantic distillation merges paraphrased sub-threshold clusters (cos >= 0.80).
    if len(clusters) > 1:
        try:
            from agent_core.semantic_encoder import cosine_sim_int8, embed

            sorted_keys = sorted(
                clusters.keys(),
                key=lambda k: (-clusters[k]["count"], clusters[k]["first_seen"] or 0.0),
            )
            canonical_vecs: Dict[str, bytes] = {}
            for k in sorted_keys:
                cl = clusters[k]
                vec = embed(str(cl.get("latest") or ""))
                merged_target: str | None = None
                if cl["count"] < min_cluster:
                    best_sim = 0.0
                    for ck, cvec in canonical_vecs.items():
                        sim = cosine_sim_int8(vec, cvec)
                        if sim >= 0.80 and sim > best_sim:
                            best_sim = sim
                            merged_target = ck
                if merged_target is not None:
                    dst = clusters[merged_target]
                    dst["count"] += cl["count"]
                    dst["conf_sum"] += cl["conf_sum"]
                    if cl["first_seen"] and (not dst["first_seen"] or cl["first_seen"] < dst["first_seen"]):
                        dst["first_seen"] = cl["first_seen"]
                    if cl["last_seen"] and (not dst["last_seen"] or cl["last_seen"] > dst["last_seen"]):
                        dst["last_seen"] = cl["last_seen"]
                        dst["latest"] = cl["latest"]
                    for s in cl["samples"]:
                        if len(dst["samples"]) < 3 and s not in dst["samples"]:
                            dst["samples"].append(s)
                    del clusters[k]
                else:
                    canonical_vecs[k] = vec
        except Exception:
            pass  # fail-open to exact lexical clusters if encoder unavailable

    return clusters


_SKILL_TABLE = """
CREATE TABLE IF NOT EXISTS learned_skills (
    name        TEXT PRIMARY KEY,
    version     INTEGER DEFAULT 1,
    description TEXT DEFAULT '',
    recipe_json TEXT DEFAULT '{}',
    learned_at  REAL,
    times_used  INTEGER DEFAULT 0
)
"""


def _ensure_schema(cursor) -> None:
    cursor.execute(_SKILL_TABLE)


def consolidate_skills(agent_id: str, *, dry_run: bool = False) -> Dict[str, Any]:
    """Mine repeated procedural lessons into learned_skills. Idempotent."""
    if not getattr(config, "EVO_SKILLS_ENABLED", True):
        return {"ok": False, "reason": "skill evolution disabled (EVO_SKILLS_ENABLED=false)"}

    min_cluster = max(2, int(getattr(config, "EVO_SKILLS_MIN_CLUSTER", 5)))
    clusters = _mine(agent_id, min_cluster=min_cluster)
    eligible = [c for c in clusters.values() if c["count"] >= min_cluster]
    preview = [
        {"occurrences": c["count"]}
        for k, c in sorted(clusters.items(), key=lambda kv: -kv[1]["count"])[:10]
        if c["count"] >= min_cluster
    ]
    if dry_run:
        return {"ok": True, "dry_run": True, "candidates": len(eligible), "top": preview}

    now = time.time()
    written = 0
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            _ensure_schema(cursor)
            for k, c in clusters.items():
                if c["count"] < min_cluster:
                    continue
                name = _skill_name(k)
                description = str(c["latest"] or "")[:400]
                # Readable display label (kept OUT of the PK so idempotency
                # stays intact even as the cluster's latest content evolves).
                label = " ".join(str(c["latest"] or "").split()[:6])[:48] or name
                recipe = json.dumps({
                    "label": label,
                    "occurrences": c["count"],
                    "first_seen": c["first_seen"],
                    "last_seen": c["last_seen"],
                    "avg_confidence": round(c["conf_sum"] / max(1, c["count"]), 3),
                    "samples": c["samples"],
                })
                cursor.execute("DELETE FROM learned_skills WHERE name = ?", (name,))
                cursor.execute(
                    "INSERT INTO learned_skills (name, version, description, "
                    "recipe_json, learned_at, times_used) VALUES (?, 1, ?, ?, ?, 0)",
                    (name, description, recipe, now),
                )
                written += 1
            conn.commit()
    except Exception as exc:  # pylint: disable=broad-except
        log_audit("SKILL_EVOLUTION", "WARN", f"[EVO] Consolidation failed: {exc}")
        return {"ok": False, "reason": f"error: {str(exc)[:120]}"}

    log_audit(
        "SKILL_CONSOLIDATED",
        "INFO",
        f"[EVO] {written} skill(s) consolidated from {len(clusters)} memory clusters "
        f"(min cluster {min_cluster}).",
        details={"agent_id": agent_id, "written": written, "top": preview},
    )
    return {"ok": True, "written": written, "candidates": len(eligible), "top": preview}


def recall_skills(agent_id: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Top skills for chat / ops briefing recall."""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            _ensure_schema(cursor)
            cursor.execute(
                "SELECT name, description, recipe_json, times_used FROM learned_skills "
                "ORDER BY times_used DESC, learned_at DESC LIMIT ?",
                (max(1, min(int(limit), 50)),),
            )
            out = []
            for name, description, recipe_json, times_used in cursor.fetchall():
                try:
                    recipe = json.loads(recipe_json or "{}")
                except Exception:
                    recipe = {}
                if not isinstance(recipe, dict):
                    recipe = {}
                out.append({
                    "name": name,
                    "label": str(recipe.get("label") or name)[:64],
                    "description": str(description or "")[:200],
                    "occurrences": recipe.get("occurrences"),
                    "times_used": times_used,
                })
            return out
    except Exception:
        return []


def run_skill_consolidation_safe(agent_id: str) -> Dict[str, Any]:
    """Cooldown-gated wrapper for the autonomy loop. Never raises."""
    try:
        from database import autonomy_kv_get, autonomy_kv_set

        last = float(autonomy_kv_get(_SKILL_KEY) or 0.0)
        cooldown = float(getattr(config, "EVO_SKILLS_COOLDOWN_SECONDS", 21600.0))
        if cooldown > 0 and (time.time() - last) < cooldown:
            return {"ok": False, "reason": "cooldown",
                    "retry_in_s": round(cooldown - (time.time() - last), 1)}
        res = consolidate_skills(agent_id)
        if res.get("ok"):
            autonomy_kv_set(_SKILL_KEY, repr(time.time()))
        return res
    except Exception as exc:  # pylint: disable=broad-except
        log_audit("SKILL_EVOLUTION", "WARN", f"[EVO] run_safe failed (non-fatal): {exc}")
        return {"ok": False, "reason": f"error: {str(exc)[:120]}"}


__all__ = [
    "consolidate_skills",
    "recall_skills",
    "run_skill_consolidation_safe",
]
