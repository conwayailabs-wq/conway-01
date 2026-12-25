"""Health sweep: audit activity (24h) + work_orders pipeline state."""
import os
import sqlite3
import time

os.chdir(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
conn = sqlite3.connect("data/conway_agent.db")
conn.row_factory = sqlite3.Row

cols = [r[1] for r in conn.execute("PRAGMA table_info(audit_logs)")]
print("audit_logs columns:", cols)

ts_col = "timestamp"  # confirmed: unix float
ev_col = "log_type"
cutoff = time.time() - 24 * 3600
rows = conn.execute(
    f"SELECT {ev_col} e, COUNT(*) n FROM audit_logs WHERE {ts_col} > ? "
    f"GROUP BY 1 ORDER BY n DESC LIMIT 15",
    (cutoff,),
).fetchall()
print(f"\n=== audit (24h): {sum(r['n'] for r in rows)} events ===")
for r in rows:
    print(f"  {r['e']}: {r['n']}")

print("\n=== work_orders por status ===")
try:
    for r in conn.execute("SELECT status, COUNT(*) n FROM work_orders GROUP BY 1"):
        print(f"  {r['status']}: {r['n']}")
except sqlite3.OperationalError as e:
    print("  work_orders:", e)

print("\n=== memoria SEMANTIC total ===")
print(" ", conn.execute(
    "SELECT COUNT(*) FROM agent_memory_v3 WHERE tier='SEMANTIC'"
).fetchone()[0])
conn.close()
