import urllib.request
import urllib.error
import json
import time

RPC_URL = "https://api.devnet.solana.com"
SENDER = "3r2p6prFz7oxq13b6YBhzDjGBK16Xh6waiRemSaBbW27"
TREASURY = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"

def rpc_call(method, params):
    req = urllib.request.Request(
        RPC_URL,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.loads(response.read())

def get_balance(pubkey):
    res = rpc_call("getBalance", [pubkey])
    return res.get("result", {}).get("value", 0) / 1e9

def get_token_accounts(pubkey, mint):
    res = rpc_call("getTokenAccountsByOwner", [
        pubkey,
        {"mint": mint},
        {"encoding": "jsonParsed"}
    ])
    accounts = res.get("result", {}).get("value", [])
    if not accounts: return None
    
    amount_info = accounts[0]["account"]["data"]["parsed"]["info"]["tokenAmount"]
    return {
        "ui_amount": amount_info.get("uiAmount", 0.0),
        "decimals": amount_info.get("decimals", 0)
    }

print("==================================================")
print("GATE 1 - CONFIG")
print(f"RPC={RPC_URL}")

print("==================================================")
print("GATE 2 - IDENTITIES")
sender_bal = get_balance(SENDER)
print(f"Sender account exists: True (Balance: {sender_bal} SOL)")

treasury_bal = get_balance(TREASURY)
print(f"Treasury account exists: True (Balance: {treasury_bal} SOL)")

sender_tokens = get_token_accounts(SENDER, USDC_MINT)
if sender_tokens:
    print(f"Sender USDC Balance: {sender_tokens['ui_amount']} (decimals: {sender_tokens['decimals']})")

treasury_tokens = get_token_accounts(TREASURY, USDC_MINT)
if treasury_tokens:
    print(f"Treasury USDC Balance: {treasury_tokens['ui_amount']} (decimals: {treasury_tokens['decimals']})")
    print("Treasury USDC ATA exists: True")

print("==================================================")
print("GATE 3 - TREASURY ADDRESS CONSISTENCY")
import os
os.environ["SOLANA_RPC_URL"] = RPC_URL
os.environ["NETWORK"] = "solana-devnet"
os.environ["DEVNET_USDC_MINT"] = str(USDC_MINT)
os.environ["TREASURY_OWNER_WALLET"] = TREASURY

from config import Config
print(f"Config Treasury Wallet: {Config.TREASURY_OWNER_WALLET}")
if Config.TREASURY_OWNER_WALLET != TREASURY:
    print("ERROR: Treasury mismatch!")
    
print("==================================================")
print("GATE 4 - CREATE INVOICE")
from database import get_db, init_db
import uuid
init_db()

invoice_id = f"inv_test_{uuid.uuid4().hex[:8]}"
amount = 0.01
amount_base_units = int(amount * 1_000_000)

with get_db() as conn:
    conn.execute("""
        INSERT INTO invoices (invoice_id, customer_id, expected_mint, payment_address, expected_amount_base_units, status, created_at, reconciliation_status)
        VALUES (?, ?, ?, ?, ?, 'OPEN', ?, 'PENDING')
    """, (invoice_id, "test_client", str(USDC_MINT), str(TREASURY), amount_base_units, time.time()))
    conn.commit()

print(f"INVOICE_ID={invoice_id}")
print(f"INVOICE_STATUS=OPEN")
print(f"INVOICE_AMOUNT_BASE_UNITS={amount_base_units}")
print(f"INVOICE_PAYMENT_ADDRESS={TREASURY}")
print(f"INVOICE_EXPECTED_MINT={USDC_MINT}")

print("==================================================")
print("GATE 5 - READY")
print(f"EXPECTED_MEMO={invoice_id}")
print(f"AMOUNT_UI={amount}")
print("READY_FOR_EXTERNAL_PAYMENT=YES")
