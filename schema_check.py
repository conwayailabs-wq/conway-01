import sqlite3
conn = sqlite3.connect('data/conway_agent.db')
conn.row_factory = sqlite3.Row
row = conn.execute("SELECT * FROM trade_proposals WHERE action='SELL_MEMECOIN' AND status='FAILED' ORDER BY created_at DESC LIMIT 1").fetchone()
if row:
    print(dict(row))
else:
    print("No failed sells")
