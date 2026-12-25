import sqlite3

con = sqlite3.connect('data/conway_agent.db')
cur = con.cursor()

print("=== D: BURNS EM AUDIT_LOGS ===")
burns = cur.execute("SELECT id, timestamp, message FROM audit_logs WHERE lower(message) LIKE '%burn%' ORDER BY id;").fetchall()
print(f"Total encontrados: {len(burns)}")
for b in burns:
    print(b)

print("\n=== F: STATS AUDIT_LOGS ===")
min_id, max_id, count = cur.execute("SELECT MIN(id), MAX(id), COUNT(*) FROM audit_logs;").fetchone()
print(f"MIN(id): {min_id}, MAX(id): {max_id}, COUNT(*): {count}")

print("\n=== F: FIRST 3 LOGS ===")
first3 = cur.execute("SELECT id, log_hash, previous_hash FROM audit_logs ORDER BY id LIMIT 3;").fetchall()
for f in first3:
    print(f)

print("\n=== F: LAST LOG (CABEÇA DA CADEIA) ===")
last = cur.execute("SELECT id, log_hash, previous_hash, timestamp FROM audit_logs ORDER BY id DESC LIMIT 1;").fetchone()
print(last)

print("\n=== E: SALDOS E ESTADO VITAL NO BANCO ===")
tables = [t[0] for t in cur.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
print(f"Tabelas existentes: {tables}")
for t in ["agent_state", "economy_state", "agent_vital_state", "wallets", "financial_metrics"]:
    if t in tables:
        print(f"\nConteúdo da tabela {t}:")
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t});").fetchall()]
        print(f"Colunas: {cols}")
        rows = cur.execute(f"SELECT * FROM {t};").fetchall()
        for r in rows:
            print(r)

