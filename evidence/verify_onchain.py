"""Evidence collection script for on-chain Solana verification.
Queries public Solana Mainnet RPC for tokens, burns, locks, and wallets.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import json
import struct
import sys
import time
import urllib.request
from typing import Any, Dict, List, Optional

CONWAY_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

BURNS = [
    {"label": "Burn #1 (genesis)", "amount_expected": 1000.0, "tx": "468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg"},
    {"label": "Burn #2 (Monero buyback)", "amount_expected": 1000.0, "tx": "2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W"},
    {"label": "Burn #3 (treasury burn)", "amount_expected": 10000.0, "tx": "4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa"},
    {"label": "Burn #4 (BurnChecked)", "amount_expected": 3000.0, "tx": "zgm7yf2QRBHVef5F72TnY7xbzFTgdwnf7x4LGJynpskYkveqPTDwZZSE5SM6bqRCXii6KsCPNWN3dau8WsoAE9M"},
    {"label": "Burn #5 (BurnChecked)", "amount_expected": 5000.0, "tx": "3NXW5443Av7Xee3E11SGBrPwbP66Ms2XP2x88tX3f683KL2K2nuk7Rxokv9Usumi5EpQivfQff4vMx1zhastA7PM"},
]

LOCKS = [
    {
        "label": "Lock #1",
        "program": "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn",
        "escrow": "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR",
        "vault_ata": "EJeTu2sCKebJBS2sjwf35EGwW2Dwu4Mux52FMn3oP2qC",
        "creation_tx": "3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exqSiUVsjycwpcKAMHi2LTzZwKFsosyXY7koNCrV7HjQEB",
        "expected_tokens": 4546584.390888,
    },
    {
        "label": "Lock #2",
        "program": "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn",
        "escrow": "F26NGeFmsgUecKw381JY2cz9cJptJSMnZiPoApFL2XQG",
        "vault_ata": "9v5n5f5JQGZE2hRSbyPJmTrXq7DsyjZBcbfcErJFE6zo",
        "creation_tx": "5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSVXCxjUSCn3WLCYSR82hBgQ3o1cztrntN7Hf6PGFbfYQ",
        "expected_tokens": 1592563.723379,
    },
]

WALLETS = {
    "agent_hot_signer": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
    "cold_vault": "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
}

TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM_ID = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    chars = []
    while n > 0:
        n, rem = divmod(n, 58)
        chars.append(B58_ALPHABET[rem])
    pad = 0
    for byte in raw:
        if byte == 0:
            pad += 1
        else:
            break
    return "1" * pad + "".join(reversed(chars))


def rpc_call(rpc_url: str, method: str, params: Any, retries: int = 4, delay: float = 1.0) -> Any:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                rpc_url,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "ConwayEvidenceVerifier/1.0",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "error" in data:
                    raise RuntimeError(f"RPC error: {data['error']}")
                return data.get("result")
        except Exception as e:
            last_err = e
            time.sleep(delay * (attempt + 1))
    raise RuntimeError(f"Failed RPC {method} on {rpc_url}: {last_err}")


def main():
    parser = argparse.ArgumentParser(description="Solana On-Chain Verification")
    parser.add_argument("--rpc", default="https://api.mainnet-beta.solana.com", help="Solana RPC endpoint URL")
    args = parser.parse_args()

    rpc_url = args.rpc
    print("=" * 80)
    print(f" SOLANA ON-CHAIN FORENSIC VERIFICATION")
    print(f" RPC Endpoint: {rpc_url}")
    print(f" Time (UTC): {datetime.datetime.now(datetime.timezone.utc).isoformat()}")
    print("=" * 80)

    # 1. TOKEN SUPPLY
    print("\n--- 1. TOKEN SUPPLY ($Conway-Sol) ---")
    print(f"Mint Address: {CONWAY_MINT}")
    try:
        supply_info = rpc_call(rpc_url, "getTokenSupply", [CONWAY_MINT])
        val = supply_info.get("value", {})
        amount = val.get("amount")
        decimals = val.get("decimals")
        ui_amount = val.get("uiAmount")
        ui_str = val.get("uiAmountString")
        print(f"Raw Supply Amount : {amount}")
        print(f"Decimals          : {decimals}")
        print(f"UI Amount         : {ui_amount}")
        print(f"UI Amount String  : {ui_str}")
    except Exception as e:
        print(f"ERROR fetching token supply: {e}")

    # 2. BURNS VERIFICATION (5 TXs)
    print("\n--- 2. TOKEN BURNS VERIFICATION (5 Transactions) ---")
    burn_total_verified = 0.0
    for idx, b in enumerate(BURNS, 1):
        tx_sig = b["tx"]
        print(f"\n[Burn #{idx}] {b['label']}")
        print(f"  TXID            : {tx_sig}")
        print(f"  Expected Tokens : {b['amount_expected']}")
        try:
            tx = rpc_call(rpc_url, "getTransaction", [tx_sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}])
            if not tx:
                print("  STATUS: TRANSACTION NOT FOUND ON RPC (tx is null)")
                continue
            slot = tx.get("slot")
            block_time = tx.get("blockTime")
            dt_str = datetime.datetime.fromtimestamp(block_time, datetime.timezone.utc).isoformat() if block_time else "N/A"
            meta = tx.get("meta", {})
            err = meta.get("err")
            print(f"  Slot            : {slot}")
            print(f"  BlockTime (UTC) : {dt_str} ({block_time})")
            print(f"  Execution Status: {'SUCCESS (err=None)' if err is None else f'FAILED: {err}'}")

            instructions = tx.get("transaction", {}).get("message", {}).get("instructions", [])
            burn_found = False
            for ix in instructions:
                parsed = ix.get("parsed")
                if isinstance(parsed, dict):
                    ix_type = parsed.get("type")
                    info = parsed.get("info", {})
                    if ix_type in ("burn", "burnChecked"):
                        burn_found = True
                        token_amt = info.get("tokenAmount")
                        if token_amt and "uiAmount" in token_amt:
                            ui_amt = float(token_amt["uiAmount"])
                        else:
                            # Standard raw burn is in token-base units (6 decimals)
                            raw_amt = float(info.get("amount", 0))
                            ui_amt = raw_amt / 1e6 if raw_amt > 100000 else raw_amt
                        mint = info.get("mint")
                        authority = info.get("authority")
                        print(f"  Parsed Op       : {ix_type}")
                        print(f"  Burned Amount   : {ui_amt:.6f} tokens (Mint: {mint})")
                        print(f"  Burn Authority  : {authority}")
                        burn_total_verified += ui_amt
            if not burn_found:
                inner = meta.get("innerInstructions", [])
                for inn in inner:
                    for iix in inn.get("instructions", []):
                        parsed = iix.get("parsed")
                        if isinstance(parsed, dict) and parsed.get("type") in ("burn", "burnChecked"):
                            burn_found = True
                            info = parsed.get("info", {})
                            token_amt = info.get("tokenAmount")
                            if token_amt and "uiAmount" in token_amt:
                                ui_amt = float(token_amt["uiAmount"])
                            else:
                                raw_amt = float(info.get("amount", 0))
                                ui_amt = raw_amt / 1e6 if raw_amt > 100000 else raw_amt
                            print(f"  Inner Parsed Op : {parsed.get('type')}")
                            print(f"  Burned Amount   : {ui_amt:.6f} tokens (Mint: {info.get('mint')})")
                            burn_total_verified += ui_amt
            if not burn_found:
                print("  WARNING: No explicit parsed burn instruction found.")
        except Exception as e:
            print(f"  ERROR verifying burn tx: {e}")
    print(f"\nTotal Verified Burned Across 5 TXs: {burn_total_verified:.6f} tokens (Target: 20000.0 tokens)")

    # 3. JUPITER LOCKS VERIFICATION
    print("\n--- 3. JUPITER LOCKS VERIFICATION (2 Locks) ---")
    total_locked_verified = 0.0
    for idx, lk in enumerate(LOCKS, 1):
        print(f"\n[Lock #{idx}] {lk['label']}")
        print(f"  Program ID      : {lk['program']}")
        print(f"  Escrow Account  : {lk['escrow']}")
        print(f"  Vault ATA       : {lk['vault_ata']}")
        print(f"  Expected Tokens : {lk['expected_tokens']}")
        print(f"  Creation TX     : {lk['creation_tx']}")

        # 3.1 Vault Token Balance
        try:
            vault_bal = rpc_call(rpc_url, "getTokenAccountBalance", [lk["vault_ata"]])
            v_val = vault_bal.get("value", {})
            ui_amt = v_val.get("uiAmount")
            print(f"  Vault Balance   : {ui_amt} tokens (uiAmountString: {v_val.get('uiAmountString')}, decimals: {v_val.get('decimals')})")
            if ui_amt is not None:
                total_locked_verified += float(ui_amt)
        except Exception as e:
            print(f"  ERROR fetching vault balance: {e}")

        # 3.2 Escrow Account Info & Structure
        try:
            escrow_acc = rpc_call(rpc_url, "getAccountInfo", [lk["escrow"], {"encoding": "base64"}])
            if escrow_acc and "value" in escrow_acc and escrow_acc["value"]:
                e_val = escrow_acc["value"]
                raw_bytes = base64.b64decode(e_val["data"][0])
                print(f"  Escrow Owner    : {e_val.get('owner')}")
                print(f"  Escrow Lamports : {e_val.get('lamports')} ({e_val.get('lamports')/1e9:.6f} SOL)")
                print(f"  Data Length     : {len(raw_bytes)} bytes")
                # Parse struct
                disc = raw_bytes[:8].hex()
                recipient = b58encode(raw_bytes[8:40])
                mint = b58encode(raw_bytes[40:72])
                cancel_auth = b58encode(raw_bytes[72:104])
                base_acc = b58encode(raw_bytes[104:136])
                print(f"  Discriminator   : {disc}")
                print(f"  Recipient       : {recipient}")
                print(f"  Token Mint      : {mint}")
                print(f"  Cancel Authority: {cancel_auth}")
                print(f"  Base Account    : {base_acc}")
            else:
                print(f"  Escrow Account Info: Account not found or empty.")
        except Exception as e:
            print(f"  ERROR fetching escrow account info: {e}")

        # 3.3 Creation TX inspection
        try:
            ctx = rpc_call(rpc_url, "getTransaction", [lk["creation_tx"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}])
            if ctx:
                slot = ctx.get("slot")
                bt = ctx.get("blockTime")
                dt = datetime.datetime.fromtimestamp(bt, datetime.timezone.utc).isoformat() if bt else "N/A"
                print(f"  Creation TX Slot: {slot} | BlockTime: {dt}")
                instructions = ctx.get("transaction", {}).get("message", {}).get("instructions", [])
                for ix_idx, ix in enumerate(instructions):
                    if ix.get("programId") == lk["program"]:
                        print(f"  Lock Program Ix #{ix_idx}: accounts={ix.get('accounts')}")
        except Exception as e:
            print(f"  ERROR inspecting creation tx: {e}")

    print(f"\nTotal Verified Locked Across 2 Locks: {total_locked_verified:.6f} tokens (Target: 6139148.114267 tokens)")

    # 4. WALLETS (SOL & USDC BALANCES)
    print("\n--- 4. WALLETS VERIFICATION (Agent Hot Signer & Cold Vault) ---")
    for w_name, w_addr in WALLETS.items():
        print(f"\nWallet: {w_name} ({w_addr})")
        # 4.1 Native SOL
        try:
            bal_res = rpc_call(rpc_url, "getBalance", [w_addr])
            lamports = bal_res.get("value", 0) if isinstance(bal_res, dict) else bal_res
            sol_bal = lamports / 1_000_000_000.0
            print(f"  Native SOL Balance: {sol_bal:.9f} SOL ({lamports} lamports)")
        except Exception as e:
            print(f"  ERROR fetching SOL balance: {e}")

        # 4.2 SPL Standard Tokens
        print("  SPL Standard Token Accounts:")
        try:
            spl_accs = rpc_call(rpc_url, "getTokenAccountsByOwner", [w_addr, {"programId": TOKEN_PROGRAM_ID}, {"encoding": "jsonParsed"}])
            items = spl_accs.get("value", []) if spl_accs else []
            if not items:
                print("    (No standard SPL token accounts found)")
            for item in items:
                info = item["account"]["data"]["parsed"]["info"]
                mint = info["mint"]
                ui_str = info["tokenAmount"]["uiAmountString"]
                tag = " [USDC]" if mint == USDC_MINT else ""
                print(f"    ATA: {item['pubkey']} | Mint: {mint}{tag} | Balance: {ui_str}")
        except Exception as e:
            print(f"    ERROR fetching SPL tokens: {e}")

        # 4.3 Token-2022 Tokens
        print("  Token-2022 Accounts:")
        try:
            t22_accs = rpc_call(rpc_url, "getTokenAccountsByOwner", [w_addr, {"programId": TOKEN_2022_PROGRAM_ID}, {"encoding": "jsonParsed"}])
            items = t22_accs.get("value", []) if t22_accs else []
            if not items:
                print("    (No Token-2022 accounts found)")
            for item in items:
                info = item["account"]["data"]["parsed"]["info"]
                mint = info["mint"]
                ui_str = info["tokenAmount"]["uiAmountString"]
                tag = " [$Conway-Sol]" if mint == CONWAY_MINT else ""
                print(f"    ATA: {item['pubkey']} | Mint: {mint}{tag} | Balance: {ui_str}")
        except Exception as e:
            print(f"    ERROR fetching Token-2022 tokens: {e}")

    print("\n" + "=" * 80)
    print(" VERIFICATION COMPLETED")
    print("=" * 80)

if __name__ == "__main__":
    main()
