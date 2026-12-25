import sqlite3
import os

db_path = 'data/conway_agent.db'
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row
c = conn.cursor()

print('--- TREASURY/OWNER WALLETS ---')
try:
    with open('.env', 'r') as f:
        lines = f.readlines()
        for line in lines:
            if 'WALLET' in line.upper() or 'TREASURY' in line.upper() or 'OWNER' in line.upper() or 'PUBKEY' in line.upper():
                if not line.startswith('#'):
                    print(line.strip())
except Exception as e:
    print('Error reading .env:', e)

print('\n--- ECONOMY LEDGER (PROFIT SWEEPS) ---')
try:
    c.execute("SELECT * FROM economy_ledger WHERE event_type LIKE '%sweep%' OR event_type LIKE '%withdraw%' ORDER BY timestamp DESC LIMIT 5")
    for r in c.fetchall():
        print(dict(r))
except Exception as e:
    print('Error reading economy_ledger:', e)

print('\n--- RECENT OUTGOING TRANSACTIONS ---')
try:
    c.execute("SELECT * FROM transactions WHERE amount > 0 ORDER BY timestamp DESC LIMIT 10")
    for r in c.fetchall():
        d = dict(r)
        print(f"TX: {d.get('tx_sig', 'N/A')} | Type: {d.get('tx_type')} | Amt: {d.get('amount')} | To: {d.get('destination_address')}")
except Exception as e:
    print('No transactions table or query error:', e)
