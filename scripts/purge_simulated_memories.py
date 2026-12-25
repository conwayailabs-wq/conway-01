"""Report (and optionally purge) simulated/fabricated records from the agent's memory.

Context (audit 2026-11-26): the "100-agent city simulation" wrote fabricated episodes
(ids "sim100_*", metadata is_simulated=true) into agent_memory_v3, fabricated debates
into city_suggestions (status LEARNED_BY_BRAIN) and "[Gen#N Verified]" lessons into
city_suggestion_outcomes. Those were consolidated into rules fed back to the LLM.

Default is a DRY RUN that only counts rows. Deleting requires --purge AND a backup
of the DB is written first (sqlite backup API) next to the DB file.

Usage:
    python scripts/purge_simulated_memories.py                # dry run (counts only)
    python scripts/purge_simulated_memories.py --purge        # backup + delete
"""
import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

QUERIES = {
    "agent_memory_v3 (simulated episodes/procedures)": (
        "agent_memory_v3",
        "id LIKE 'sim100_%' OR task_id LIKE 'sim100_%' OR metadata_json LIKE '%\"is_simulated\": true%' "
        "OR metadata_json LIKE '%city_100_agents_full_service_simulation%'",
    ),
    "city_suggestions (brain-generated debates)": ("city_suggestions", "status = 'LEARNED_BY_BRAIN'"),
    "city_suggestion_outcomes (fabricated 'Verified' lessons)": (
        "city_suggestion_outcomes",
        "lesson LIKE '[Gen#%'",
    ),
}


def _db_path() -> Path:
    try:
        from database import get_db_file  # type: ignore

        return Path(get_db_file())
    except Exception:  # noqa: BLE001
        return Path(os.getenv("CONWAY_DB_PATH") or REPO / "data" / "conway_agent.db")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--purge", action="store_true", help="delete the rows (after a backup)")
    ap.add_argument("--db", type=Path, default=None, help="explicit SQLite path (default: database.get_db_file())")
    args = ap.parse_args()

    db = args.db or _db_path()
    if not db.is_file():
        print(f"[ERRO] DB nao encontrado: {db}")
        return 2
    conn = sqlite3.connect(str(db))
    print(f"DB: {db}")
    counts = {}
    for label, (table, where) in QUERIES.items():
        try:
            n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]
        except sqlite3.OperationalError as exc:
            n = f"n/a ({exc})"
        counts[label] = n
        print(f"  {label}: {n}")

    if not args.purge:
        print("Dry run: nada foi apagado. Use --purge para apagar (com backup).")
        return 0

    backup = db.with_name(f"{db.stem}.pre_purge_{time.strftime('%Y%m%d_%H%M%S')}{db.suffix}")
    dst = sqlite3.connect(str(backup))
    conn.backup(dst)
    dst.close()
    print(f"[OK] Backup: {backup}")
    with conn:
        for label, (table, where) in QUERIES.items():
            if isinstance(counts[label], int) and counts[label] > 0:
                conn.execute(f"DELETE FROM {table} WHERE {where}")
                print(f"  apagado: {label}")
    conn.close()
    print("[OK] Purge concluido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
