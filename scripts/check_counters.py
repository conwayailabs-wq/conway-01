import sqlite3, json, os

db_path = os.path.join(os.path.dirname(__file__), "..", "data", "conway_agent.db")
conn = sqlite3.connect(db_path)
cur = conn.cursor()

# Tables
cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = [r[0] for r in cur.fetchall()]
print("TABLES:", tables)

# Lessons
try:
    cur.execute("SELECT COUNT(*) FROM lessons")
    print("LESSONS:", cur.fetchone()[0])
except Exception as e:
    print("LESSONS ERROR:", e)

# Memories / knowledge blocks
for t in ["memories", "knowledge_blocks", "semantic_memories", "knowledge"]:
    if t in tables:
        try:
            cur.execute(f"SELECT COUNT(*) FROM {t}")
            print(f"{t.upper()}:", cur.fetchone()[0])
        except Exception as e:
            print(f"{t.upper()} ERROR:", e)

# x402 payments received
for t in ["payments", "x402_payments", "invoices", "transactions"]:
    if t in tables:
        try:
            cur.execute(f"SELECT COUNT(*) FROM {t}")
            print(f"{t.upper()}_COUNT:", cur.fetchone()[0])
            # Check for any confirmed/paid
            try:
                cur.execute(f"SELECT COUNT(*) FROM {t} WHERE status IN ('confirmed','paid','settled')")
                print(f"{t.upper()}_PAID:", cur.fetchone()[0])
            except:
                pass
        except Exception as e:
            print(f"{t.upper()} ERROR:", e)

# Monero sync
for t in ["monero_status", "sync_status", "agent_state", "kv_store", "autonomy_kv"]:
    if t in tables:
        try:
            cur.execute(f"SELECT * FROM {t} LIMIT 5")
            rows = cur.fetchall()
            if rows:
                print(f"{t.upper()}:", rows[:3])
        except Exception as e:
            print(f"{t.upper()} ERROR:", e)

conn.close()

