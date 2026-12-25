import sqlite3
import json

db = 'data/conway_agent.db'
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row

print('=== TOKEN CONWAY STATUS ===')
c = conn.cursor()
c.execute('SELECT * FROM memecoin_launches ORDER BY created_at DESC LIMIT 3')
rows = c.fetchall()
if not rows:
    print('Nenhum lancamento registrado.')
else:
    for r in rows:
        d = dict(r)
        meta = json.loads(d['metadata']) if d.get('metadata') else {}
        status = d['status']
        symbol = d['symbol']
        supply = d['supply']
        mint = meta.get('mint', 'NAO LANCADO')
        created = d['created_at']
        print(f'Status: {status} | Symbol: {symbol} | Supply: {supply}')
        print(f'  Mint: {mint}')
        print(f'  Meta raw: {json.dumps(meta)[:200]}')

print()
print('=== AGENT WALLETS ===')
try:
    c.execute('SELECT * FROM agent_wallets LIMIT 5')
    rows = c.fetchall()
    if rows:
        for r in rows:
            print('wallet:', dict(r))
    else:
        print('Sem agent_wallets registradas')
except Exception as e:
    print('Erro:', e)

print()
print('=== CREDITS STATE ===')
try:
    c.execute('SELECT * FROM credits_state LIMIT 3')
    for r in c.fetchall():
        print(dict(r))
except Exception as e:
    print('Erro:', e)

print()
print('=== AUDIT: MEMECOIN EVENTS ===')
c.execute("SELECT log_type, message, created_at FROM audit_logs WHERE log_type LIKE '%MEMECOIN%' OR log_type LIKE '%TOKEN%' ORDER BY created_at DESC LIMIT 10")
for r in c.fetchall():
    print(f"[{r[0]}] {r[1][:100]}")
