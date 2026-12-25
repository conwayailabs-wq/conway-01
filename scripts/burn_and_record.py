# burn_and_record.py — Executa a queima real na Solana Mainnet e registra no banco
import sys
import os
import time
import json

sys.path.insert(0, ".")
from scripts.execute_onchain_burn import execute_burn
from database import log_audit, autonomy_kv_set

tokens_to_burn = float(sys.argv[1]) if len(sys.argv) > 1 else 493827.0
print(f"\n========================================================")
print(f"🔥 INICIANDO QUEIMA ON-CHAIN DE {tokens_to_burn:,.2f} $Conway-Sol")
print(f"========================================================\n")

result = execute_burn(tokens_to_burn=tokens_to_burn)
print("\nResultado da execução:")
print(json.dumps(result, indent=2))

if result.get("confirmed"):
    tx_sig = result["signature"]
    print(f"\n✅ Queima confirmada na Solana Mainnet! Tx: {tx_sig}")
    
    # Registrar explicitamente no banco de produção e sandbox
    db_paths = ["data/conway_agent.db", "data/conway_agent_sandbox.db"]
    for db_path in db_paths:
        if os.path.exists(db_path):
            os.environ["CONWAY_DB_PATH"] = db_path
            try:
                log_audit(
                    "ONCHAIN_TOKEN_BURN",
                    "INFO",
                    f"Burned {tokens_to_burn:,.2f} $Conway-Sol tokens on Solana Mainnet (Equivalent to $10.00 USD). Tx: {tx_sig}",
                    details={
                        "signature": tx_sig,
                        "amount": tokens_to_burn,
                        "usd_value": 10.00,
                        "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
                        "status": "CONFIRMED"
                    }
                )
                autonomy_kv_set("last_onchain_burn_tx", tx_sig)
                autonomy_kv_set("last_onchain_burn_time", str(time.time()))
                print(f"  -> Registrado com sucesso em: {db_path}")
            except Exception as e:
                print(f"  -> Erro ao registrar em {db_path}: {e}")
else:
    print("\n⚠️ Transação enviada mas confirmação pendente.")

