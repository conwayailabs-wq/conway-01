import sqlite3
con = sqlite3.connect('data/conway_agent.db')
print("sqlite_sequence:", con.execute("SELECT * FROM sqlite_sequence WHERE name='audit_logs'").fetchall())

