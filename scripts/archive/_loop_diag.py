# -*- coding: utf-8 -*-
"""Diagnose autonomy loop state from production DB."""
import sqlite3
import time

now = time.time()
c = sqlite3.connect("conway_agent.db")

print("=== audit_logs columns ===")
print([r[1] for r in c.execute("PRAGMA table_info(audit_logs)")])

print("\n=== LAST 12 AUDIT ENTRIES ===")
rows = c.execute(
    "SELECT * FROM audit_logs ORDER BY rowid DESC LIMIT 12"
).fetchall()
cols = [d[0] for d in c.execute("SELECT * FROM audit_logs LIMIT 1").description]
for row in rows:
    d = dict(zip(cols, row))
    ts = d.get("created_at") or d.get("timestamp") or 0
    label = d.get("event_type") or d.get("category") or d.get("action") or "?"
    detail = d.get("detail") or d.get("message") or ""
    print(f"{(now - float(ts))/60:7.1f} min | {label} | {str(detail)[:80]}")

c.close()