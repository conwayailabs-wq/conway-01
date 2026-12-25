import sqlite3
conn = sqlite3.connect('data/conway_agent.db')
rows = conn.execute('SELECT id,action,mint,verdict,amount_usdc,status,created_at FROM trade_proposals ORDER BY created_at DESC LIMIT 5').fetchall()
print('=== TRADE PROPOSALS RECENTES ===')
for r in rows:
    mint = r[2][:12] if r[2] else '?'
    print(f'  {r[0]} | {mint} | {r[3]} | {r[4]} USDC | {r[5]}')
