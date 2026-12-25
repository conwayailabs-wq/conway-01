import sqlite3
import time

db_path = 'data/conway_agent.db'
conn = sqlite3.connect(db_path)
c = conn.cursor()

try:
    name = 'AVOID_HONEYPOT_6VZvVr5reQXXHLyU'
    summary = 'FATAL ERROR: Purchased memecoin 6VZvVr5reQXXHLyU multiple times without checking sell liquidity. The sell transaction failed (Rug Pull / Honeypot). NEW RULE: NEVER buy 6VZvVr5reQXXHLyU. ALWAYS verify liquidity and successful sell transactions on-chain before aggressively buying any token. Avoid buying the same token repeatedly if the position cannot be closed.'
    provenance = 'HARDCODED_LESSON_FROM_DEV'
    
    c.execute('''INSERT OR IGNORE INTO lessons (name, summary, provenance, times_reviewed, created_at)
                 VALUES (?, ?, ?, ?, ?)''', (name, summary, provenance, 0, time.time()))
    conn.commit()
    print('Lesson inserted successfully!')
except Exception as e:
    print('Error:', e)
