"""
agent_core/learner.py
=====================
Knowledge bridge for the Conway agent: LOCAL lessons -> canonical stores.

Responsibilities:
1. Record a local lesson (situation -> decision -> outcome) via add_lesson()
2. Build the knowledge EXPORT from the CANONICAL stores (SQLite):
   `lessons`, `learned_skills` and the `agent_memory_v3` memory tier, plus
   the live SOUL at ROOT/SOUL.md
3. Sync that export with QuantuSafe when configured, else write a clearly
   labelled LOCAL-ONLY snapshot under .quantusafe/ (never a fake "synced" ack)
4. Load prior local lessons at startup for continuity across restarts

Used by:
- main.py (at startup: init_learner())
- scripts/sync_knowledge.py / scripts/verify_persistence.py (operator tools)

Forensic note (2026-09-17): this module used to export
`memory/learned_lessons.json` — a file NO production code writes — and read
`memory/soul.md`, a path nothing creates. The off-machine backup therefore
carried 4 test lessons and an EMPTY soul while the agent's real knowledge
(38k+ memories) never left the machine. The export now reads the canonical
stores; the local JSON is only what add_lesson() appends to.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from datetime import datetime, timezone

# Bootstrap root path for standalone import
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Optional .env loading (best-effort, never fatal)
try:
    from dotenv import load_dotenv
    env_path = ROOT / ".secrets" / ".env"
    if env_path.is_file():
        load_dotenv(env_path)
except Exception:
    pass

# Constants
# ---------------------------------------------------------------------------
# The live SOUL is owned by agent_core/soul.py and lives at the REPO ROOT
# (ROOT/SOUL.md), deliberately git-ignored as a runtime-evolved identity
# document (same policy as data/ and state). This module used to point at
# memory/soul.md — a path NOTHING ever creates — so every export shipped
# soul:"" and the off-machine backup silently missed the agent's identity.
# ---------------------------------------------------------------------------
SOUL_FILE = ROOT / "SOUL.md"
LESSONS_FILE = ROOT / "memory" / "learned_lessons.json"
SYNC_CACHE = ROOT / ".quantusafe" / "last_ck.txt"

# In-memory cache (reloaded on each write)
_lessons_cache: list[dict] | None = None


def _load_lessons() -> list[dict]:
    """Load all lessons from disk. Returns [] on any error."""
    global _lessons_cache
    if _lessons_cache is not None:
        return _lessons_cache
    try:
        if LESSONS_FILE.exists():
            content = LESSONS_FILE.read_text(encoding="utf-8")
            data = json.loads(content) if content.strip() else []
            if isinstance(data, list):
                _lessons_cache = data
            else:
                _lessons_cache = []
        else:
            _lessons_cache = []
    except Exception:
        _lessons_cache = []
    return _lessons_cache


def _save_lessons(lessons: list) -> None:
    """Write lessons to disk and invalidate cache."""
    global _lessons_cache
    LESSONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    LESSONS_FILE.write_text(json.dumps(lessons, indent=2), encoding="utf-8")
    _lessons_cache = lessons


def add_lesson(
    situation: str,
    decision: str,
    outcome: str = "unknown",
    metadata: dict | None = None,
    source: str | None = None,
) -> dict:
    """
    Record a new lesson and return it.

    Triggers a knowledge sync afterward (best-effort, async-safe).
    """
    lesson = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "situation": situation,
        "decision": decision,
        "outcome": outcome,
    }
    if source:
        lesson["source"] = source
    elif metadata and "source" in metadata:
        lesson["source"] = metadata["source"]

    if metadata:
        lesson["metadata"] = metadata

    lessons = _load_lessons()
    lessons.append(lesson)
    _save_lessons(lessons)

    # Fire-and-forget sync — best-effort, must NEVER break the agent's learning.
    try:
        sync_knowledge()
    except Exception as exc:
        import logging
        logging.getLogger("conway_debt").warning(
            "Lesson recorded but sync failed: %s", exc
        )
    # Returned on EVERY path. Before 2026-09-17 this `return lesson` sat INSIDE
    # the except block: the success path fell off the end of the function and
    # returned None, so any caller doing lesson["timestamp"] raised TypeError.
    # The contract of add_lesson is "returns the lesson you just recorded".
    return lesson


def sync_knowledge() -> bool:
    """
    Push the CANONICAL knowledge export to QuantuSafe (or keep it local).

    - Export = canonical SQLite stores (lessons/learned_skills/agent_memory_v3)
      + the live SOUL (ROOT/SOUL.md) — see _build_export_payload()
    - Skips unchanged (SHA-256 checksum)
    - QuantuSafe endpoint/token from env if configured -> real remote sync
    - Not configured -> writes .quantusafe/last_snapshot.json + local_ck.txt
      and says so LOUDLY: a local checksum is NOT proof of remote sync
    - Logs to logs/sync.log (best-effort)
    """
    import hashlib

    payload = _build_export_payload()
    payload_str = json.dumps(payload, sort_keys=True)
    # The checksum must cover KNOWLEDGE + IDENTITY only. `timestamp` is volatile
    # (ISO-now), so hashing the shipped payload made every checksum unique and
    # the "skip unchanged" test below could never fire: a 38k-row export was
    # re-serialised on every boot. Dedup key excludes volatile fields.
    _ck_view = {k: v for k, v in payload.items() if k != "timestamp"}
    ck = hashlib.sha256(json.dumps(_ck_view, sort_keys=True).encode("utf-8")).hexdigest()

    last_ck = _read_last_ck()

    if last_ck == ck:
        _log_sync("Sem mudancas: conhecimento identico ao ultimo snapshot.")
        return True  # No change

    # Try remote sync if configured
    qs_endpoint = os.getenv("QUANTUSAFE_ENDPOINT", "").rstrip("/")
    qs_token = os.getenv("QUANTUSAFE_TOKEN", "")

    if qs_endpoint and qs_token:
        try:
            import urllib.parse
            import urllib.request
            import urllib.error

            req = urllib.request.Request(
                f"{qs_endpoint}/api/v1/knowledge/import",
                data=urllib.parse.urlencode({"payload": payload_str}).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {qs_token}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                status = resp.status
                resp.read()  # drain
            if status == 200:
                SYNC_CACHE.parent.mkdir(parents=True, exist_ok=True)
                SYNC_CACHE.write_text(ck, encoding="utf-8")
                _log_sync(f"Remote sync OK (status={status}).")
                return True
            _log_sync(f"Remote sync failed (status={status}).")
            return False
        except Exception as exc:
            _log_sync(f"Remote sync failed: {exc}")
            return False
    else:
        # Local-only fallback: the checksum belongs to a LOCAL copy, written
        # under a name that can never be mistaken for a remote ack.
        _log_sync("QuantuSafe nao configurado — checksum LOCAL apenas (nao sincronizado).")
        return _write_local_snapshot(payload, ck)


def _read_last_ck() -> str:
    """Last recorded knowledge checksum, or ''.

    Forensic 2026-09-17: sync_knowledge() compared against SYNC_CACHE
    (`.quantusafe/last_ck.txt`) but _write_local_snapshot() WRITES
    `.quantusafe/local_ck.txt` and deletes the legacy file on sight. The value
    compared was therefore always missing, so the dedup path was dead code.
    Read the live file first, fall back to the legacy name for upgrades.
    """
    for candidate in (SYNC_CACHE.parent / "local_ck.txt", SYNC_CACHE):
        try:
            if candidate.exists():
                value = candidate.read_text(encoding="utf-8").strip()
                if value:
                    return value
        except OSError:
            continue
    return ""


def _write_local_snapshot(export: dict, ck: str) -> bool:
    """Persist the export as a LOCAL snapshot + checksum.

    Writes `.quantusafe/last_snapshot.json` and `.quantusafe/local_ck.txt`.
    The legacy `last_ck.txt` (ambiguous name: it looked like a remote ack) is
    REMOVED when spotted so nothing reads it as proof of sync.
    """
    try:
        SYNC_CACHE.parent.mkdir(parents=True, exist_ok=True)
        (SYNC_CACHE.parent / "last_snapshot.json").write_text(
            json.dumps(export, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (SYNC_CACHE.parent / "local_ck.txt").write_text(ck, encoding="utf-8")
        try:
            if SYNC_CACHE.exists():
                SYNC_CACHE.unlink()
        except OSError:
            pass
        return True
    except OSError as exc:
        _log_sync(f"Local snapshot failed: {exc}")
        return False


def _flag(item: dict, *extra: object) -> dict:
    """Row 7: mark (never drop) legacy rows carrying injection markers, so the
    backup stays complete but no consumer reads them as clean knowledge."""
    from agent_core.injection_defense import contains_override_markers
    item["flagged_injection"] = bool(contains_override_markers([item, *extra]))
    return item


def _read_canonical_knowledge() -> dict:
    """Read the CANONICAL knowledge stores — SQLite, not the orphan JSON.

    Forensic 2026-09-17: this module exported memory/learned_lessons.json, a file
    NO production code writes (the real writers are
    agent_core/skills/lesson_skills.py -> `lessons` and the memory tier ->
    `agent_memory_v3`). The off-machine backup therefore shipped 4 test lessons
    while the agent's actual knowledge (38k+ rows) never left the machine, and
    SOUL pointed at a path nothing creates. Result: an "identity backup" that
    contained neither identity nor knowledge.

    Every read here is best-effort and fail-open: a broken read returns what it
    has and logs, because a partial backup beats a crashed agent.
    """
    out: dict = {
        "lessons": [],
        "skills": [],
        "memories": {"total": 0, "exported": 0, "flagged_injection": 0, "recent": []},
    }
    try:
        import database
    except Exception as exc:  # noqa: BLE001 - backup must never break the agent
        _log_sync(f"Knowledge export: banco canonico indisponivel ({exc})")
        return out

    try:
        with database.get_db() as conn:
            try:
                rows = conn.execute(
                    "SELECT name, summary, provenance, times_reviewed, created_at "
                    "FROM lessons ORDER BY created_at DESC"
                ).fetchall()
                out["lessons"] = [_flag(dict(r)) for r in rows]
            except Exception as exc:  # noqa: BLE001
                _log_sync(f"Knowledge export: lessons indisponivel ({exc})")

            try:
                # Schema REAL de learned_skills (verificado 2026-09-17):
                #   name, version, description, recipe_json, learned_at, times_used
                # NÃO existem `summary` nem `created_at` — a query antiga pedia
                # colunas inexistentes, o OperationalError caía no except abaixo
                # e o export anunciava skills=0 com 7 skills reais no banco.
                # O `occurrences` mora dentro do recipe_json: é o peso da skill,
                # então é lido best-effort em vez de descartado.
                rows = conn.execute(
                    "SELECT name, description, learned_at, times_used, recipe_json "
                    "FROM learned_skills ORDER BY learned_at DESC"
                ).fetchall()
                skills = []
                for r in rows:
                    item = {k: r[k] for k in r.keys() if k != "recipe_json"}
                    try:
                        recipe = json.loads(r["recipe_json"] or "{}")
                        if isinstance(recipe, dict):
                            item["occurrences"] = recipe.get("occurrences")
                            item["avg_confidence"] = recipe.get("avg_confidence")
                            item["label"] = recipe.get("label")
                        elif isinstance(recipe, list):
                            item["occurrences"] = None
                            item["avg_confidence"] = None
                            item["label"] = None
                            item["steps_count"] = len(recipe)
                    except (TypeError, ValueError):
                        pass  # recipe ilegível não invalida a skill
                    skills.append(_flag(item, r["recipe_json"]))
                out["skills"] = skills
            except Exception as exc:  # noqa: BLE001
                _log_sync(f"Knowledge export: learned_skills indisponivel ({exc})")

            try:
                out["memories"]["total"] = int(
                    conn.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()[0]
                )
                limit = int(os.getenv("QUANTUSAFE_MEMORY_LIMIT", "1000") or 1000)
                rows = conn.execute(
                    "SELECT tier, content, confidence, created_at "
                    "FROM agent_memory_v3 ORDER BY created_at DESC LIMIT ?",
                    (max(0, limit),),
                ).fetchall()
                out["memories"]["recent"] = [_flag(dict(r)) for r in rows]
                out["memories"]["exported"] = len(out["memories"]["recent"])
                out["memories"]["flagged_injection"] = sum(
                    1 for m in out["memories"]["recent"] if m["flagged_injection"]
                )
            except Exception as exc:  # noqa: BLE001
                _log_sync(f"Knowledge export: agent_memory_v3 indisponivel ({exc})")
    except Exception as exc:  # noqa: BLE001
        _log_sync(f"Knowledge export: falha de leitura ({exc})")
    return out


def _build_export_payload() -> dict:
    """Build the payload sent to QuantuSafe: identity + REAL knowledge.

    `total` vs `exported` is deliberate: the remote must be able to see that the
    digest is a WINDOW over a larger store (38k rows), never mistake it for the
    complete archive. Widen with QUANTUSAFE_MEMORY_LIMIT when the backup target
    can take the volume.
    """
    soul = ""
    try:
        if SOUL_FILE.exists():
            soul = SOUL_FILE.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        soul = ""
    knowledge = _read_canonical_knowledge()
    return {
        "version": "2.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "soul": soul,
        "lessons": knowledge["lessons"],
        "skills": knowledge["skills"],
        "memories": knowledge["memories"],
        "sources": {
            "soul": str(SOUL_FILE),
            "db": getattr(__import__("database"), "get_db_file", lambda: "?")()
            if "database" in sys.modules
            else "?",
            "note": "knowledge read from canonical SQLite tables (lessons, "
                    "learned_skills, agent_memory_v3)",
        },
    }


def _log_sync(msg: str) -> None:
    """Best-effort sync log to logs/sync.log"""
    try:
        log_file = ROOT / "logs" / "sync.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {msg}\n")
    except Exception:
        pass


# ---- Startup integration ----

def init_learner() -> None:
    """
    Called by main.py at startup.
    Loads prior lessons into memory and performs a first sync.
    """
    global _lessons_cache
    _lessons_cache = None  # force reload
    lessons = _load_lessons()
    print(f"🧠 Learner initialized: {len(lessons)} lessons loaded from {LESSONS_FILE}")
    try:
        sync_knowledge()
    except Exception as exc:
        import logging
        logging.getLogger("conway_debt").warning("Initial sync failed: %s", exc)


if __name__ == "__main__":
    import sys as _sys

    if "--verify" in _sys.argv:
        # READ-ONLY. The previous smoke-test CLI called add_lesson() on EVERY
        # run, which is exactly where the bogus "Smoke test" lessons in the
        # store came from (forensic 2026-09-17). A verifier must never mutate
        # the knowledge it is verifying. This path writes NOTHING.
        print("LEARNER PERSISTENCE — READ-ONLY (nothing is written)")
        soul_bytes = SOUL_FILE.stat().st_size if SOUL_FILE.exists() else 0
        print(f"  SOUL          : {SOUL_FILE}")
        print(f"                  exists={SOUL_FILE.exists()} bytes={soul_bytes}")
        print(f"  LESSONS_FILE  : {LESSONS_FILE} (legacy json)")
        print(f"                  exists={LESSONS_FILE.exists()}")
        try:
            payload = _build_export_payload()
        except Exception as exc:  # noqa: BLE001 - report, never crash
            print(f"  EXPORT FAILED : {type(exc).__name__}: {exc}")
            _sys.exit(1)
        for key in ("lessons", "skills", "memories"):
            print(f"  {key:<13} : {payload.get(key)}")
        soul_val = payload.get("soul")
        shown = len(soul_val) if isinstance(soul_val, str) else type(soul_val).__name__
        print(f"  soul payload  : {shown}")
        local_ck = SYNC_CACHE.parent / "local_ck.txt"
        ck = local_ck.read_text(encoding="utf-8") if local_ck.exists() else ""
        print(f"  local_ck.txt  : exists={local_ck.exists()} ck={(ck[:16] or '(none)')}")
        snap = SYNC_CACHE.parent / "last_snapshot.json"
        snap_bytes = snap.stat().st_size if snap.exists() else 0
        print(f"  snapshot      : exists={snap.exists()} bytes={snap_bytes}")
        _sys.exit(0)

    print("Uso: python -m agent_core.learner --verify   (READ-ONLY)")
    print("     O smoke-test antigo gravava uma licao falsa a cada execucao.")

