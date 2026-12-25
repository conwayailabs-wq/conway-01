import sqlite3
import json

conn = sqlite3.connect('data/conway_agent.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT symbol, metadata, status FROM memecoin_launches WHERE status='LAUNCHED' ORDER BY id DESC LIMIT 1")
r = c.fetchone()
meta = json.loads(r['metadata']) if r and r['metadata'] else {}
print('Token:', r['symbol'])
print('Mint:', meta.get('mint'))

c.execute('SELECT sol_balance, usdc_balance FROM agent_state LIMIT 1')
s = c.fetchone()
sol = float(s[0])
usdc = float(s[1])
SOL_PRICE = 140
total_usd = (sol * SOL_PRICE) + usdc
print(f'SOL: {sol} | USDC: {usdc}')
print(f'Total capital: ~${total_usd:.2f}')

print()
print('--- Raydium CPMM pool creation ---')
print(f'Custo estimado criacao pool: ~0.04 SOL (rent accounts)')
print(f'SOL atual: {sol:.6f}')
print(f'SOL minimo recomendado: 0.05 SOL')
faltam = max(0, 0.05 - sol)
print(f'Faltam: {faltam:.6f} SOL = ~${faltam * SOL_PRICE:.2f}')
conn.close()
