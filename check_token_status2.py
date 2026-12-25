import sqlite3
conn = sqlite3.connect('data/conway_agent.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute('PRAGMA table_info(audit_logs)')
cols = [r[1] for r in c.fetchall()]
print('audit_logs cols:', cols)

c.execute("SELECT log_type, message FROM audit_logs WHERE log_type LIKE '%MEMECOIN%' OR log_type LIKE '%TOKEN%' ORDER BY id DESC LIMIT 10")
for r in c.fetchall():
    print(r[0], '|', r[1][:120])
