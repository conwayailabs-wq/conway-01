import sqlite3, json

conn = sqlite3.connect("data/conway_agent.db")
cur = conn.cursor()

# Invoice columns
cur.execute("PRAGMA table_info(invoices)")
print("INVOICE COLS:", [r[1] for r in cur.fetchall()])

cur.execute("SELECT * FROM invoices WHERE status='PAID' LIMIT 3")
print("PAID INVOICES:", cur.fetchall())

# Agent state
cur.execute("SELECT agent_name, status, energy, sol_balance, usdc_balance, total_revenue, total_spent FROM agent_state")
print("AGENT_STATE:", cur.fetchall())

# KV store - all keys
cur.execute("SELECT key FROM autonomy_kv")
all_keys = [r[0] for r in cur.fetchall()]
print("ALL KV KEYS:", all_keys)

# monerod / p2pool via kv
for k in all_keys:
    if any(w in k.lower() for w in ["monero","sync","mine","xmr","p2pool","moner"]):
        cur.execute("SELECT value FROM autonomy_kv WHERE key=?", (k,))
        print(f"KV[{k}]:", str(cur.fetchone()[0])[:200])

conn.close()
