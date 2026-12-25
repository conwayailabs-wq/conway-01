import sqlite3
for db in ['data/conway_agent.db', 'data/conway_agent_sandbox.db']:
    try:
        con = sqlite3.connect(db)
        b = con.execute("SELECT COUNT(*) FROM audit_logs WHERE log_type='ONCHAIN_TOKEN_BURN';").fetchone()[0]
        s = con.execute("SELECT sol_balance, usdc_balance, public_key FROM agent_state WHERE id=1;").fetchone()
        t = con.execute("SELECT COUNT(*) FROM audit_logs;").fetchone()[0]
        print(f"{db} -> total logs: {t}, burns count: {b}, state: {s}")
    except Exception as e:
        print(f"{db} -> erro: {e}")

