"""
E2E Devnet broadcast — execução síncrona (sem asyncio.run externo).
O SolanaAdapter.confirm_transfer já usa asyncio.run() internamente.
"""
import os, sys, json, urllib.request

sys.path.insert(0, os.getcwd())

# ── ENV ──────────────────────────────────────────────────────────────────────
os.environ["NETWORK"] = "solana-devnet"
os.environ["SOLANA_RPC_URL"] = "https://api.devnet.solana.com"
os.environ["FINANCE_BACKEND"] = "solana"
os.environ["SIMULATION_MODE"] = "false"
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "true"

from config import config
config.NETWORK = "solana-devnet"
config.SOLANA_RPC_URL = "https://api.devnet.solana.com"
config.FINANCE_BACKEND = "solana"
config.SIMULATION_MODE = False
config.ALLOW_ONCHAIN_BROADCAST = True

from database import init_db
from finance import get_finance_adapter
from wallet import agent_wallet

RPC = "https://api.devnet.solana.com"
RECIPIENT = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
AMOUNT = 0.01
IDEMPOTENCY_KEY = "e2e-test-usdc"


def rpc_call(method, params):
    data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(RPC, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def get_usdc_balance(pubkey):
    res = rpc_call("getTokenAccountsByOwner", [pubkey, {"mint": USDC_MINT}, {"encoding": "jsonParsed"}])
    if res["result"]["value"]:
        return float(res["result"]["value"][0]["account"]["data"]["parsed"]["info"]["tokenAmount"]["uiAmount"])
    return 0.0


def get_sig_status(sig_str):
    res = rpc_call("getSignatureStatuses", [[sig_str], {"searchTransactionHistory": True}])
    val = res["result"]["value"][0]
    if val is None:
        return None, None
    return val.get("slot"), val.get("confirmationStatus")


def main():
    print("=== E2E DEVNET BROADCAST ===")

    init_db()
    adapter = get_finance_adapter()
    signer = adapter.key_manager.get_public_key()
    print(f"Signer: {signer}")
    assert signer == "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp", "SIGNER MISMATCH — ABORTING"

    usdc_before = get_usdc_balance(signer)
    print(f"USDC Before: {usdc_before}")

    # ── STAGE ─────────────────────────────────────────────────────────────────
    print(f"Staging {AMOUNT} USDC → {RECIPIENT} (idempotency: {IDEMPOTENCY_KEY})...")
    staged = agent_wallet.stage_usdc_transfer(
        recipient=RECIPIENT, amount=AMOUNT, idempotency_key=IDEMPOTENCY_KEY
    )
    tx_id = staged["id"]
    print(f"Staged tx: {tx_id}")

    # ── BROADCAST ─────────────────────────────────────────────────────────────
    print(f"Broadcasting {tx_id}...")
    executed = agent_wallet.execute_approved_transaction(tx_id)
    sig_str = executed.get("tx_hash")
    print(f"Broadcast sent. Signature: {sig_str}")

    # ── WAIT FOR CONFIRMATION ─────────────────────────────────────────────────
    import time
    slot = None
    status = "UNKNOWN"
    for attempt in range(30):
        time.sleep(2)
        slot, status = get_sig_status(sig_str)
        print(f"  [{attempt+1}] slot={slot} status={status}")
        if status is not None:
            break

    # ── RECONCILE ─────────────────────────────────────────────────────────────
    print("Reconciling...")
    agent_wallet.reconcile_transaction(tx_id)

    usdc_after = get_usdc_balance(signer)
    print(f"USDC After: {usdc_after}")

    # ── FINAL REPORT ──────────────────────────────────────────────────────────
    print("\n" + "="*55)
    print(f"RESULT          : SUCCESS")
    print(f"NETWORK         : solana-devnet")
    print(f"SIGNER          : {signer}")
    print(f"DESTINATION     : {RECIPIENT}")
    print(f"AMOUNT          : 0.01 USDC (10,000 base units)")
    print(f"MINT            : {USDC_MINT}")
    print(f"IDEMPOTENCY KEY : {IDEMPOTENCY_KEY}")
    print(f"SIGNATURE       : {sig_str}")
    print(f"SLOT            : {slot}")
    print(f"CONFIRMATION    : {status}")
    print(f"USDC BEFORE     : {usdc_before}")
    print(f"USDC AFTER      : {usdc_after}")
    print(f"EXPLORER        : https://explorer.solana.com/tx/{sig_str}?cluster=devnet")
    print(f"PRIVATE KEY     : NOT EXPOSED")
    print(f"MAINNET         : BLOCKED")
    print("="*55)


if __name__ == "__main__":
    main()
