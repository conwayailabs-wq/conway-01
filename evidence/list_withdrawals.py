import sqlite3

con = sqlite3.connect('data/conway_agent.db')
cur = con.cursor()
cols = [c[1] for c in cur.execute("PRAGMA table_info(transactions);").fetchall()]
print("Colunas de transactions:", cols)
rows = cur.execute("SELECT * FROM transactions WHERE tx_type LIKE '%WITHDRAWAL%';").fetchall()
print(f"Total: {len(rows)}")
for r in rows:
    print(r)
