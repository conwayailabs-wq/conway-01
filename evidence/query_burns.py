import sqlite3

con = sqlite3.connect('data/conway_agent.db')
rows = con.execute("SELECT id, timestamp, message FROM audit_logs WHERE lower(message) LIKE '%burn%' OR lower(message) LIKE '%queima%' ORDER BY id;").fetchall()
print(f"Total de registros de queima em audit_logs: {len(rows)}")
for r in rows:
    print(r)

