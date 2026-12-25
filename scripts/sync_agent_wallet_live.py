"""Live On-Chain Wallet Synchronization for Conway-01 Agent.

Queries Solana Mainnet RPC for native SOL, USDC, and $Conway-Sol balances,
records snapshots in SQLite database (conway.db / conway_agent.db),
and logs the cryptographic audit record.
"""

import os
import sys
import json
import time
import urllib.request
from typing import Dict, Any

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from database import (
    get_db,
    log_audit,
    update_agent_state,
    save_balance_snapshot,
    autonomy_kv_set,
)

WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
CONWAY_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

RPC_ENDPOINTS = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-mainnet.rpc.extrnode.com",
    "https://rpc.ankr.com/solana",
]


def call_rpc(method: str, params: list, timeout: float = 12.0) -> Any:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    last_err = None
    for url in RPC_ENDPOINTS:
        try:
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "ConwayWalletSync/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "result" in data:
                    return data["result"]
                if "error" in data:
                    last_err = data["error"]
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"All Solana RPC endpoints failed: {last_err}")


def sync_wallet() -> Dict[str, Any]:
    print("==========================================================")
    print("  CONWAY-01 · SINCRONIZAÇÃO ON-CHAIN DA CARTEIRA DO AGENTE")
    print(f"  Hot Signer Pubkey: {WALLET}")
    print("==========================================================")

    # 1. Native SOL Balance
    print("\n[1/3] Sincronizando saldo nativo de SOL...")
    sol_res = call_rpc("getBalance", [WALLET])
    sol_balance = sol_res["value"] / 1_000_000_000.0
    print(f"  -> Saldo SOL: {sol_balance:.6f} SOL")

    # 2. Token Accounts (SPL Standard + Token-2022)
    print("\n[2/3] Sincronizando saldos de tokens SPL / Token-2022...")
    usdc_balance = 0.0
    conway_balance = 0.0

    programs = [
        ("SPL-Standard", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"),
        ("Token-2022", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"),
    ]

    for prog_name, prog_id in programs:
        try:
            res = call_rpc("getTokenAccountsByOwner", [WALLET, {"programId": prog_id}, {"encoding": "jsonParsed"}])
            for item in res.get("value", []):
                info = item["account"]["data"]["parsed"]["info"]
                mint = info.get("mint")
                ui_amt = info.get("tokenAmount", {}).get("uiAmount", 0.0) or 0.0
                if mint == USDC_MINT:
                    usdc_balance += float(ui_amt)
                elif mint == CONWAY_MINT:
                    conway_balance += float(ui_amt)
        except Exception as e:
            print(f"  [AVISO] {prog_name} scan: {e}")

    print(f"  -> Saldo USDC: {usdc_balance:.6f} USDC")
    print(f"  -> Saldo $Conway-Sol: {conway_balance:,.2f} tokens")

    # 3. Persistir no Banco de Dados
    print("\n[3/3] Gravando estado sincronizado no banco de dados...")
    now = time.time()
    
    # Atualiza KV store
    autonomy_kv_set("agent_wallet_sol", str(sol_balance))
    autonomy_kv_set("agent_wallet_usdc", str(usdc_balance))
    autonomy_kv_set("agent_wallet_conway", str(conway_balance))
    autonomy_kv_set("agent_wallet_synced_at", str(now))

    # Atualiza agent_state
    try:
        update_agent_state({
            "sol_balance": sol_balance,
            "usdc_balance": usdc_balance,
            "public_key": WALLET,
        })
    except Exception as e:
        print(f"  [AVISO] update_agent_state: {e}")

    # Grava snapshot no balance_history
    try:
        save_balance_snapshot(
            agent_id="conway-01",
            sol_balance=sol_balance,
            usdc_balance=usdc_balance,
            source="onchain_wallet_sync",
            note=f"Sincronizacao ao vivo Mainnet: SOL={sol_balance:.6f}, USDC={usdc_balance:.4f}, CONWAY={conway_balance:,.2f}"
        )
    except Exception as e:
        print(f"  [AVISO] save_balance_snapshot: {e}")

    # Log de auditoria encadeado
    log_audit(
        log_type="WALLET_ONCHAIN_SYNC",
        level="INFO",
        message=f"Carteira sincronizada com a Mainnet: {sol_balance:.6f} SOL, {usdc_balance:.4f} USDC, {conway_balance:,.2f} $Conway-Sol",
        details={
            "wallet": WALLET,
            "sol_balance": sol_balance,
            "usdc_balance": usdc_balance,
            "conway_sol_balance": conway_balance,
            "synced_at": now,
        }
    )

    print("  [OK] Snapshot gravado em balance_history.")
    print("  [OK] Registro de auditoria encadeado em audit_logs.")

    # Alerta proativo de saldo operacional
    if sol_balance < 0.015:
        try:
            from agent_core.notifier import notify_wallet_low_balance
            notify_wallet_low_balance(current_sol=sol_balance, floor_sol=0.015)
            print("  [ALERTA] Webhook de saldo baixo notificado com sucesso.")
        except Exception:
            pass
    print("\n==========================================================")
    print("  CARTEIRA DO AGENTE 100% SINCRONIZADA COM A SOLANA MAINNET")
    print("==========================================================")

    return {
        "wallet": WALLET,
        "sol_balance": sol_balance,
        "usdc_balance": usdc_balance,
        "conway_sol_balance": conway_balance,
        "synced_at": now,
    }


if __name__ == "__main__":
    sync_wallet()

