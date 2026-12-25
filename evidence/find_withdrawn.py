import sqlite3

con = sqlite3.connect('data/conway_agent.db')
cur = con.cursor()

print("--- BUSCA POR 26.78 EM TODAS AS TABELAS ---")
tables = [t[0] for t in cur.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
for t in tables:
    if t == 'audit_logs': continue
    try:
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t});").fetchall()]
        rows = cur.execute(f"SELECT * FROM {t};").fetchall()
        for r in rows:
            for val in r:
                if val is not None and ('26.78' in str(val) or val == 26.78):
                    print(f"Encontrado em {t}: {r}")
    except Exception as e:
        pass

print("\n--- TRANSACOES RECENTES EM ONCHAIN_TX_LEDGER ---")
if 'onchain_tx_ledger' in tables:
    for r in cur.execute("SELECT * FROM onchain_tx_ledger ORDER BY rowid DESC LIMIT 10;").fetchall():
        print(r)

print("\n--- TRANSACOES RECENTES EM TRANSACTIONS ---")
if 'transactions' in tables:
    for r in cur.execute("SELECT * FROM transactions ORDER BY rowid DESC LIMIT 10;").fetchall():
        print(r)

