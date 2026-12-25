"""One-off diagnostic: agent learning + real devnet spending state."""
import json
import sqlite3
import urllib.request

DB = "conway_agent.db"
ADDR = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"

print("=== REAL (non-mock) TRANSACTIONS ===")
c = sqlite3.connect(DB)
try:
    rows = c.execute(
        "SELECT tx_type, status, COUNT(*) FROM transactions "
        "WHERE tx_hash NOT LIKE 'mock%' GROUP BY 1, 2"
    ).fetchall()
    print("non-mock txs:", rows)
    total = c.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    print("total txs:", total)
    spent = c.execute(
        "SELECT COUNT(*) FROM transactions WHERE status='EXECUTED' "
        "AND tx_hash LIKE 'mock%'"
    ).fetchone()[0]
    print("mock executed:", spent)
except Exception as exc:
    print("tx ERR:", exc)

print("=== MEMORIES (learning) ===")
try:
    mem = c.execute("SELECT tier, COUNT(*) FROM memories GROUP BY 1").fetchall()
    print("by tier:", mem)
    recent = c.execute(
        "SELECT tier, kind, substr(content, 1, 70) FROM memories "
        "ORDER BY created_at DESC LIMIT 3"
    ).fetchall()
    for r in recent:
        print("recent:", r)
    last_write = c.execute("SELECT MAX(created_at) FROM memories").fetchone()[0]
    print("last write:", last_write)
except Exception as exc:
    print("mem ERR:", exc)
c.close()

print("=== ALL TABLES ===")
c2 = sqlite3.connect(DB)
tables = [r[0] for r in c2.execute(
    "SELECT name FROM sqlite_master WHERE type='table'"
).fetchall()]
print("tables:", tables)

print("=== agent_memory_v3 (learning) ===")
try:
    mem = c2.execute(
        "SELECT tier, COUNT(*) FROM agent_memory_v3 GROUP BY 1"
    ).fetchall()
    print("by tier:", mem)
    recent = c2.execute(
        "SELECT tier, kind, substr(content, 1, 75), created_at "
        "FROM agent_memory_v3 ORDER BY created_at DESC LIMIT 4"
    ).fetchall()
    for r in recent:
        print("recent:", r)
except Exception as exc:
    print("memv3 ERR:", exc)

print("=== REAL TX DETAILS ===")
try:
    detail = c2.execute(
        "SELECT tx_id, tx_type, status, tx_hash, created_at FROM transactions "
        "WHERE tx_hash NOT LIKE 'mock%' ORDER BY created_at DESC LIMIT 6"
    ).fetchall()
    for r in detail:
        print("real tx:", r)
except Exception as exc:
    print("detail ERR:", exc)
c2.close()

print("=== SERVER STATUS ===")
try:
    resp = json.loads(urllib.request.urlopen(
        "http://127.0.0.1:8000/api/autonomy/status", timeout=10,
    ).read())
    print(json.dumps(resp, indent=1)[:600])
except Exception as exc:
    print("SERVER-DOWN:", exc)
