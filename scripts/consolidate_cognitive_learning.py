"""
scripts/consolidate_cognitive_learning.py
=========================================
Non-destructive, idempotent cognitive maintenance utility:
  1. Categorizes uncategorized ('unknown'/missing) lessons in `memory/learned_lessons.json`
     into clean engineering domains without deleting any lesson.
  2. Distills domain-grouped summaries from `agent_memory_v3` (`EPISODIC`) into
     `SEMANTIC` memories using deterministic idempotent `task_id` keys (zero deletions).
"""
from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[1]
LESSONS_FILE = ROOT / "memory" / "learned_lessons.json"
DB_PATH = ROOT / "data" / "conway_agent.db"


def _classify_text(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("guardrail", "security", "signer", "replay", "hmac", "pqc", "ml-dsa", "wots", "aes", "auth", "403", "canary")):
        return "security_guardrails"
    if any(k in low for k in ("scheduling_authority", "scheduler", "watchdog", "supervisor", "backup", "health", "timeout", "restart", "ram_guard")):
        return "scheduling_ops"
    if any(k in low for k in ("x402", "solana", "usdc", "jupiter", "escrow", "burn", "pumpswap", "passport", "cartorio", "metaplex")):
        return "solana_x402"
    if any(k in low for k in ("p2pool", "monero", "xmrig", "randomx", "stratum", "hashrate")):
        return "p2pool_mining"
    if any(k in low for k in ("polymarket", "arbitrage", "maker", "taker", "bootstrap", "walk-forward", "slippage", "trade")):
        return "trading_risk"
    if any(k in low for k in ("memory", "ucbe", "cri", "lesson", "skill", "ollama", "rag", "cognitive")):
        return "memory_cognition"
    return "general_ops"


def categorize_lessons() -> Dict[str, Any]:
    if not LESSONS_FILE.exists():
        return {"ok": False, "reason": "lessons_file_missing"}
    raw = LESSONS_FILE.read_text(encoding="utf-8").strip()
    lessons: List[Dict[str, Any]] = json.loads(raw) if raw else []
    updated = 0
    counts: Counter[str] = Counter()

    for item in lessons:
        if not isinstance(item, dict):
            continue
        cur_cat = str(item.get("category") or "").strip().lower()
        if not cur_cat or cur_cat == "unknown":
            blob = " ".join(
                str(item.get(k) or "")
                for k in ("situation", "lesson", "action", "summary", "title", "detail")
            )
            new_cat = _classify_text(blob)
            item["category"] = new_cat
            updated += 1
        counts[str(item.get("category") or "unknown")] += 1

    tmp = LESSONS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(lessons, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(LESSONS_FILE)
    return {"ok": True, "total": len(lessons), "updated": updated, "categories": dict(counts)}


def distill_episodic_to_semantic(limit_recent: int = 2000) -> Dict[str, Any]:
    if not DB_PATH.exists():
        return {"ok": False, "reason": "db_missing"}
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    try:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT content FROM agent_memory_v3 WHERE tier = 'EPISODIC' ORDER BY created_at DESC LIMIT ?",
            (limit_recent,),
        ).fetchall()

        buckets: Dict[str, List[str]] = {}
        for (content,) in rows:
            txt = str(content or "").strip()
            if not txt:
                continue
            dom = _classify_text(txt)
            buckets.setdefault(dom, []).append(txt)

        now_ts = time.time()
        inserted = 0
        for dom, items in buckets.items():
            if len(items) < 5:
                continue
            task_id = f"semantic_distill_20261209_{dom}"
            exists = cur.execute(
                "SELECT 1 FROM agent_memory_v3 WHERE tier = 'SEMANTIC' AND task_id = ? LIMIT 1",
                (task_id,),
            ).fetchone()
            if exists:
                continue
            sample_snips = " | ".join(x[:140].replace("\n", " ") for x in items[:3])
            summary = (
                f"[Consolidated Semantic Knowledge — {dom}] Distilled from {len(items)} recent EPISODIC events "
                f"(window={limit_recent}). Representative signals: {sample_snips}"
            )
            meta = json.dumps({"source": "consolidate_cognitive_learning", "domain": dom, "episodic_count": len(items)})
            cur.execute(
                """
                INSERT INTO agent_memory_v3 (agent_id, tier, task_id, content, metadata_json, confidence, created_at, last_used_at, expires_at)
                VALUES (?, 'SEMANTIC', ?, ?, ?, ?, ?, ?, NULL)
                """,
                ("conway-01", task_id, summary, meta, 0.85, now_ts, now_ts),
            )
            inserted += 1

        conn.commit()
        sem_total = cur.execute("SELECT COUNT(*) FROM agent_memory_v3 WHERE tier = 'SEMANTIC'").fetchone()[0]
        return {"ok": True, "scanned_episodic": len(rows), "domains_found": {k: len(v) for k, v in buckets.items()}, "semantic_inserted": inserted, "semantic_total": sem_total}
    finally:
        conn.close()


if __name__ == "__main__":
    print(json.dumps({
        "lessons": categorize_lessons(),
        "semantic_distillation": distill_episodic_to_semantic(),
    }, indent=2, ensure_ascii=False))

