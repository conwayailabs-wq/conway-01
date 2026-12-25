"""One-off: creator payout state (agent profit buckets + pending withdrawals)."""
import sqlite3

c = sqlite3.connect("conway_agent.db")
c.row_factory = sqlite3.Row

print("=== AGENT PROFIT COLUMNS ===")
cols = [r[1] for r in c.execute("PRAGMA table_info(agents)").fetchall()]
want = [
    col for col in cols
    if col in (
        "agent_id", "total_revenue", "total_spent", "usdc_balance",
        "total_withdrawn", "transfer_spent", "gas_spent",
    ) or "bucket" in col
]
row = c.execute(
    f"SELECT {', '.join(want)} FROM agents WHERE agent_id='conway-01'"
).fetchone()
for idx, col in enumerate(want):
    print(f"  {col}: {row[idx]}")

print("=== PLATFORM_FEE_RATIO ===")
import re
src = open("config.py", encoding="utf-8").read()
m = re.search(r'PLATFORM_FEE_RATIO[^=]*=\s*float\(os\.getenv\("PLATFORM_FEE_RATIO",\s*"([\d.]+)"\)', src)
print("  ratio:", m.group(1) if m else "?")

print("=== WITHDRAWAL TXS ===")
for r in c.execute(
    "SELECT id, tx_type, amount, status, approved_by_human, recipient, timestamp"
    " FROM transactions WHERE tx_type='OWNER_PROFIT_WITHDRAWAL'"
    " ORDER BY timestamp DESC LIMIT 6"
):
    print(f"  {r['id']} amt={r['amount']} status={r['status']}"
          f" human={r['approved_by_human']} dest={str(r['recipient'])[:16]}")

print("=== REVENUE / LEDGER ===")
rev = c.execute("SELECT COALESCE(SUM(amount),0) FROM realized_revenues").fetchone()[0]
print(f"  realized_revenues total: {rev}")
withdrawn = c.execute(
    "SELECT COALESCE(SUM(amount),0) FROM transactions"
    " WHERE tx_type='OWNER_PROFIT_WITHDRAWAL' AND status='COMPLETED'"
).fetchone()[0]
print(f"  creator withdrawn (completed): {withdrawn}")
c.close()
