import sys; sys.path.insert(0,'.')
from database import get_db
conn = get_db()
c = conn.execute("SELECT id, tx_type, amount, status, status_onchain, solana_signature FROM transactions WHERE id LIKE 'tx_demo_%' ORDER BY timestamp DESC LIMIT 3").fetchall()
print(f"{'TX ID':<22} {'Type':<15} {'Amount':<8} {'Status':<15} {'OnChain':<12} {'Sig'}")
print("-"*90)
for r in c:
    sig = str(r[5])[:35] if r[5] else "-"
    print(f"{r[0][:22]:22} {r[1]:15} {r[2]:<8} {r[3]:15} {str(r[4]):<12} {sig}")

conn = get_db()
demo = conn.execute("SELECT id, status, status_onchain, solana_signature FROM transactions WHERE id = 'tx_demo_1788547870'").fetchone()
if demo:
    sig = str(demo[3])[:40] if demo[3] else "-"
    print(f"id={demo[0]} status={demo[1]} onchain={demo[2]} sig={sig}")
else:
    print("TX not found!")
print()
