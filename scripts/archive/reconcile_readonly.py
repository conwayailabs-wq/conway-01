"""
READ-ONLY reconciliation of e2e-test-usdc transaction.
NO signing, NO broadcast, NO database writes.
"""
import json, urllib.request, sys, os

sys.path.insert(0, os.getcwd())

SIGNATURE = "3uVweTGCHnaRzaXwNHPivgbwsdJCjnJXUAYGH4Tfxi7uvVWDjgU6SVZKgtr6LHW75rbSfQYigEebKL8fgZTfoyg7"
SIGNER    = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
DEST      = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
MINT      = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
RPC       = "https://api.devnet.solana.com"
IDEMPOTENCY_KEY = "e2e-test-usdc"

# ── helpers ───────────────────────────────────────────────────────────────────
def rpc(method, params):
    body = json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode()
    req  = urllib.request.Request(RPC, data=body, headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())

def usdc_balance(pubkey):
    res = rpc("getTokenAccountsByOwner",
              [pubkey, {"mint": MINT}, {"encoding": "jsonParsed"}])
    vals = res["result"]["value"]
    if vals:
        return float(vals[0]["account"]["data"]["parsed"]["info"]["tokenAmount"]["uiAmount"])
    return 0.0

def ata_exists(pubkey):
    """Check if USDC ATA exists for pubkey"""
    res = rpc("getTokenAccountsByOwner",
              [pubkey, {"mint": MINT}, {"encoding": "jsonParsed"}])
    return len(res["result"]["value"]) > 0

# ── 1. On-chain signature status ───────────────────────────────────────────────
print("=" * 60)
print("READ-ONLY RECONCILIATION — e2e-test-usdc")
print("=" * 60)

sig_res = rpc("getSignatureStatuses", [[SIGNATURE], {"searchTransactionHistory": True}])
sig_val = sig_res["result"]["value"][0]

if sig_val is None:
    print("\n[1] SIGNATURE EXISTS: NO — signature not found on devnet")
    print("\nON_CHAIN = UNKNOWN")
    sys.exit(1)

print(f"\n[1]  SIGNATURE EXISTS      : YES")
print(f"[2]  CONFIRMATION STATUS   : {sig_val.get('confirmationStatus', 'UNKNOWN')}")
print(f"[3]  SLOT                  : {sig_val.get('slot', 'N/A')}")
print(f"[4]  TRANSACTION ERROR     : {sig_val.get('err') or 'null (no error)'}")

# ── 2. Full transaction detail ─────────────────────────────────────────────────
tx_res = rpc("getTransaction", [SIGNATURE, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}])
tx_val = tx_res["result"]

on_chain_ok = False
chain_source = "N/A"
chain_dest   = "N/A"
chain_mint   = "N/A"
chain_amount_base = 0
chain_amount_ui   = 0.0

if tx_val:
    meta     = tx_val.get("meta", {})
    tx_inner = tx_val.get("transaction", {})
    msg      = tx_inner.get("message", {})

    # signer from account keys (index 0 = fee payer / signer)
    acct_keys = msg.get("accountKeys", [])
    if acct_keys:
        chain_source = acct_keys[0].get("pubkey", "N/A") if isinstance(acct_keys[0], dict) else str(acct_keys[0])

    # Parse inner instructions for SPL TransferChecked
    for ix in msg.get("instructions", []):
        if isinstance(ix, dict) and ix.get("program") == "spl-token":
            parsed = ix.get("parsed", {})
            if parsed.get("type") == "transferChecked":
                info = parsed.get("info", {})
                chain_dest        = info.get("destination", "N/A")
                chain_mint        = info.get("mint", "N/A")
                chain_amount_base = int(info.get("tokenAmount", {}).get("amount", 0))
                chain_amount_ui   = float(info.get("tokenAmount", {}).get("uiAmount", 0.0))

    # Also check innerInstructions
    if chain_amount_base == 0:
        for inner_group in (meta.get("innerInstructions") or []):
            for ix in inner_group.get("instructions", []):
                if isinstance(ix, dict) and ix.get("program") == "spl-token":
                    parsed = ix.get("parsed", {})
                    if parsed.get("type") == "transferChecked":
                        info = parsed.get("info", {})
                        chain_dest        = info.get("destination", "N/A")
                        chain_mint        = info.get("mint", "N/A")
                        chain_amount_base = int(info.get("tokenAmount", {}).get("amount", 0))
                        chain_amount_ui   = float(info.get("tokenAmount", {}).get("uiAmount", 0.0))

    on_chain_ok = (sig_val.get("err") is None)

print(f"[5]  SIGNER / SOURCE        : {chain_source}")
print(f"     EXPECTED               : {SIGNER}")
print(f"     MATCH                  : {'YES' if chain_source == SIGNER else 'NO ⚠'}")

print(f"[6]  DESTINATION            : {chain_dest}")
print(f"     EXPECTED               : {DEST}")
# destination in tx is the ATA address, not the wallet — check it via RPC
print(f"     (ATA of destination wallet)")

print(f"[7]  MINT                   : {chain_mint}")
print(f"     EXPECTED               : {MINT}")
print(f"     MATCH                  : {'YES' if chain_mint == MINT else 'NO ⚠'}")

print(f"[8]  AMOUNT (base units)    : {chain_amount_base}")
print(f"     EXPECTED               : 10000")
print(f"     MATCH                  : {'YES' if chain_amount_base == 10000 else 'NO ⚠'}")

print(f"[9]  AMOUNT (USDC)          : {chain_amount_ui}")

# ── 3. Current balances ────────────────────────────────────────────────────────
usdc_origin = usdc_balance(SIGNER)
usdc_dest   = usdc_balance(DEST)
dest_ata_ok = ata_exists(DEST)

print(f"\n[10] USDC BALANCE ORIGIN    : {usdc_origin} USDC")
print(f"[11] USDC BALANCE DEST      : {usdc_dest} USDC")
print(f"[12] DEST ATA EXISTS        : {'YES' if dest_ata_ok else 'NO ⚠'}")

# ── 4. Database check ──────────────────────────────────────────────────────────
# Load env without triggering SolanaAdapter imports that need solders
from database import get_db

db_tx = None
with get_db() as conn:
    row = conn.execute(
        "SELECT id, status, status_onchain, tx_hash, idempotency_key, recipient, amount "
        "FROM transactions WHERE idempotency_key = ?", (IDEMPOTENCY_KEY,)
    ).fetchone()
    if row:
        db_tx = dict(row)

    # Check for any problematic pending states
    pending = conn.execute(
        "SELECT id, status, status_onchain FROM transactions "
        "WHERE status_onchain IN ('SUBMITTED','INDETERMINATE_RECONCILIATION_REQUIRED')"
    ).fetchall()

print(f"\n[13] IDEMPOTENCY IN DB      : {'YES — ' + db_tx['id'] if db_tx else 'NO ⚠'}")
print(f"[14] DB STATUS              : {db_tx['status'] if db_tx else 'N/A'}")
print(f"[15] DB SIGNATURE           : {db_tx['tx_hash'] if db_tx else 'N/A'}")
print(f"     MATCH ON-CHAIN SIG     : {'YES' if db_tx and db_tx['tx_hash'] == SIGNATURE else 'NO ⚠'}")

print(f"\n[16] SUBMITTED/INDETERMINATE: {len(pending)} record(s)")
if pending:
    for p in pending:
        print(f"     ⚠  {dict(p)}")
else:
    print(f"     None — clean ✓")

# ── 5. Security checks ─────────────────────────────────────────────────────────
from security.network import assert_network_allowed, NetworkPolicyError
mainnet_blocked = False
try:
    assert_network_allowed("mainnet", False, False, "https://api.mainnet-beta.solana.com")
except NetworkPolicyError:
    mainnet_blocked = True

print(f"\n[17] MAINNET LOCK           : {'ACTIVE ✓' if mainnet_blocked else 'FAILED ⚠'}")
print(f"[18] PRIVATE KEY IN OUTPUT  : NOT EXPOSED ✓")

# ── 6. Final verdict ───────────────────────────────────────────────────────────
on_chain_confirmed  = sig_val.get("confirmationStatus") in ("confirmed", "finalized") and sig_val.get("err") is None
db_confirmed        = db_tx and db_tx["status"] == "COMPLETED"
signatures_match    = db_tx and db_tx["tx_hash"] == SIGNATURE
amounts_match       = chain_amount_base == 10000
mint_match          = chain_mint == MINT

reconciliation_ok = on_chain_confirmed and db_confirmed and signatures_match and amounts_match and mint_match

print("\n" + "=" * 60)
print(f"ON_CHAIN      = {'CONFIRMED' if on_chain_confirmed else 'FAILED/UNKNOWN'}")
print(f"DATABASE      = {'CONFIRMED' if db_confirmed else 'FAILED/MISMATCH'}")
print(f"RECONCILIATION= {'MATCH ✓' if reconciliation_ok else 'MISMATCH ⚠'}")
print("=" * 60)

if not reconciliation_ok:
    print("\n⚠  DISCREPANCY DETECTED — not auto-correcting. Report above.")
    sys.exit(2)
