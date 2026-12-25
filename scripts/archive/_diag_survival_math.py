"""Verify survival math: does the agent earn enough SOL+USDC to cover its costs?"""
import sqlite3

c = sqlite3.connect("conway_agent.db")
c.row_factory = sqlite3.Row

print("=== REVENUE (earned) ===")
try:
    r = c.execute("SELECT COALESCE(SUM(amount_usdc),0) FROM realized_revenues").fetchone()
    print("realized_revenues:", r[0])
except Exception as e:
    print("realized_revenues ERR:", e)
try:
    r = c.execute("SELECT COALESCE(SUM(value),0) FROM revenues").fetchone()
    print("revenues table:", r[0])
except Exception as e:
    print("revenues ERR:", e)
try:
    r = c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM invoices WHERE status='PAID'").fetchone()
    print("paid invoices:", r[0])
except Exception as e:
    print("invoices ERR:", e)

print("=== EXPENSES (cost to survive) ===")
for tbl, col in [("economy_ledger", "amount"), ("expenses", "amount"), ("cognitive_cost_ledger", "cost_usd")]:
    try:
        r = c.execute(f"SELECT COALESCE(SUM({col}),0) FROM {tbl}").fetchone()
        print(f"{tbl}.{col}:", r[0])
    except Exception as e:
        print(f"{tbl} ERR:", e)

print("=== AGENT STATE ===")
for k in ("usdc_balance", "sol_balance", "total_revenue", "total_spent",
          "transfer_spent", "gas_spent", "bucket_agent_profit", "bucket_reserve"):
    r = c.execute(f"SELECT {k} FROM agents WHERE agent_id='conway-01'").fetchone()
    print(f"  {k}: {r[0]}")

print("=== BURN (silos) ===")
try:
    r = c.execute("SELECT COALESCE(SUM(amount),0) FROM economy_ledger").fetchone()
    print("economy_ledger total:", r[0])
except Exception as e:
    print("econ ledger ERR:", e)

print("=== ON-CHAIN REAL ===")
import urllib.request, json
try:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getBalance",
                       "params": ["34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"]}).encode()
    req = urllib.request.Request("https://api.devnet.solana.com", data=body,
                                 headers={"Content-Type": "application/json"})
    resp = json.loads(urllib.request.urlopen(req, timeout=15).read())
    lam = resp["result"]["value"]
    print(f"SOL on-chain dict: {lam/1e9:.6f} SOL")
except Exception as e:
    print("on-chain ERR:", e)
c.close()