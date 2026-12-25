# -*- coding: utf-8 -*-
"""Learning audit: memory tier counts + recent activity (production DB)."""
import sqlite3
import time

DB = "conway_agent.db"
now = time.time()
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row

print("=== MEMORY TIERS (production DB) ===")
for r in c.execute(
    "SELECT tier, COUNT(*) n, MIN(created_at) oldest, MAX(created_at) newest"
    " FROM agent_memory_v3 GROUP BY tier ORDER BY n DESC"
):
    age_h = (now - r["newest"]) / 3600
    age_d = (now - r["oldest"]) / 86400
    print(f"{r['tier']:<12} {r['n']:>6} entries | newest {age_h:6.1f}h ago"
          f" | oldest {age_d:5.1f}d ago")

print("\n=== LAST 24H NEW MEMORIES ===")
rows = list(c.execute(
    "SELECT tier, COUNT(*) n FROM agent_memory_v3 WHERE created_at > ?"
    " GROUP BY tier ORDER BY n DESC", (now - 86400,)))
if rows:
    for r in rows:
        print(f"{r['tier']:<12} {r['n']:>6} new")
else:
    print("NONE — agent wrote nothing in the last 24h")

print("\n=== LAST MEMORY WRITE (any tier) ===")
r = c.execute(
    "SELECT tier, content, created_at FROM agent_memory_v3"
    " ORDER BY created_at DESC LIMIT 1"
).fetchone()
if r:
    print(f"[{(now - r['created_at'])/3600:.1f}h ago] {r['tier']}:"
          f" {r['content'][:90]}")
else:
    print("no memories at all")

print("\n=== LEARNED SKILLS ===")
try:
    n = c.execute("SELECT COUNT(*) FROM learned_skills").fetchone()[0]
    print(f"{n} skills")
except Exception as exc:  # noqa: BLE001
    print(f"table check: {exc}")

print("\n=== PROCEDURAL SAMPLE (last 3) ===")
rows = list(c.execute(
    "SELECT content, created_at FROM agent_memory_v3"
    " WHERE tier='PROCEDURAL' ORDER BY created_at DESC LIMIT 3"))
for r in rows:
    print(f"[{(now - r['created_at'])/3600:5.1f}h ago] {r['content'][:95]}")

print("\n=== ECONOMY (recent events) ===")
try:
    for r in c.execute(
        "SELECT event_type, amount_usd, created_at FROM economy_events"
        " ORDER BY created_at DESC LIMIT 3"
    ):
        print(f"[{(now - r['created_at'])/3600:5.1f}h ago]"
              f" {r['event_type']}: {r['amount_usd']}")
except Exception as exc:  # noqa: BLE001
    print(f"(economy_events: {exc})")

c.close()