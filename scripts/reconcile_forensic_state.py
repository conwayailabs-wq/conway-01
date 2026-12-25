"""
scripts/reconcile_forensic_state.py
===================================
Reconcilia os registros contábeis e de auditoria com a realidade on-chain:
1. Registra os 5 burns on-chain comprovados no audit_logs via hash chain.
2. Atualiza agent_state com saldos reais de SOL/USDC e chave pública do Hot Signer.
3. Grava snapshot em balance_history com source='onchain_reconciliation'.
"""

import sys
import os
import json
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from database import log_audit, update_agent_state, save_balance_snapshot, get_db

BURNS = [
    {
        "burn_id": "BURN-01",
        "tx_hash": "468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg",
        "tokens": 1000.0,
        "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
        "authority": "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7",
        "slot": 467086644,
        "block_time": "2026-11-08T22:42:22+00:00"
    },
    {
        "burn_id": "BURN-02",
        "tx_hash": "2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W",
        "tokens": 1000.0,
        "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
        "authority": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "slot": 467787204,
        "block_time": "2026-11-10T16:26:15+00:00"
    },
    {
        "burn_id": "BURN-03",
        "tx_hash": "4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa",
        "tokens": 10000.0,
        "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
        "authority": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "slot": 469399643,
        "block_time": "2026-11-14T16:45:34+00:00"
    },
    {
        "burn_id": "BURN-04",
        "tx_hash": "zgm7yf2QRBHVef5F72TnY7xbzFTgdwnf7x4LGJynpskYkveqPTDwZZSE5SM6bqRCXii6KsCPNWN3dau8WsoAE9M",
        "tokens": 3000.0,
        "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
        "authority": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "slot": 469953587,
        "block_time": "2026-11-16T01:51:27+00:00"
    },
    {
        "burn_id": "BURN-05",
        "tx_hash": "3NXW5443Av7Xee3E11SGBrPwbP66Ms2XP2x88tX3f683KL2K2nuk7Rxokv9Usumi5EpQivfQff4vMx1zhastA7PM",
        "tokens": 5000.0,
        "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
        "authority": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "slot": 469956179,
        "block_time": "2026-11-16T02:00:47+00:00"
    }
]

def main():
    target_dbs = ["data/conway_agent.db", "data/conway_agent_sandbox.db"]
    real_sol = 0.045621083
    real_usdc = 5.257472
    hot_pubkey = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"

    for db_path in target_dbs:
        if not os.path.exists(db_path):
            continue
        print(f"\n==========================================")
        print(f"RECONCILIANDO BANCO: {db_path}")
        print(f"==========================================")
        os.environ["CONWAY_DB_PATH"] = db_path

        # 1. Registrar burns caso ainda não existam
        with get_db() as conn:
            cur = conn.cursor()
            existing = {r[0] for r in cur.execute("SELECT json_extract(details_json, '$.burn_id') FROM audit_logs WHERE log_type='ONCHAIN_TOKEN_BURN';").fetchall() if r[0]}
        
        for b in BURNS:
            if b["burn_id"] not in existing:
                log_audit(
                    log_type="ONCHAIN_TOKEN_BURN",
                    level="INFO",
                    message=f"Queima confirmada on-chain de {b['tokens']} $Conway-Sol (TX: {b['tx_hash'][:16]}...)",
                    details=b
                )
                print(f"  [OK] {b['burn_id']}: {b['tokens']} tokens registrados no audit_logs.")
            else:
                print(f"  [JA EXISTE] {b['burn_id']} ja registrado no audit_logs.")

        # 2. Atualizar estado vital
        updates = {
            "sol_balance": real_sol,
            "usdc_balance": real_usdc,
            "public_key": hot_pubkey,
        }
        update_agent_state(updates)
        print(f"  [OK] Saldo atualizado: SOL={real_sol}, USDC={real_usdc}, Pubkey={hot_pubkey}")

        # 3. Snapshot de histórico
        save_balance_snapshot(
            agent_id="conway-01",
            sol_balance=real_sol,
            usdc_balance=real_usdc,
            source="onchain_reconciliation",
            note="Reconciliacao forense oficial pos-auditoria 16/11/2026"
        )
        print("  [OK] Snapshot gravado em balance_history.")

    print("\n=== TODOS OS BANCOS FORAM RECONCILIADOS COM SUCESSO ===")

if __name__ == "__main__":
    main()
