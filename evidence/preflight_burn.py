# preflight_burn.py — Simulação pré-voo sem broadcast
import sys
import os
import requests

sys.path.insert(0, ".")
from scripts.execute_onchain_burn import (
    RPC, AGENT_PUBKEY, MINT_PUBKEY, TOKEN_ACC_PUBKEY,
    build_burn_checked_instruction, KEY_PATH
)
from solders.keypair import Keypair
from solders.hash import Hash
from solders.message import MessageV0
from solders.transaction import VersionedTransaction
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
import base64

tokens_to_burn = float(sys.argv[1]) if len(sys.argv) > 1 else 493827.0
print(f"=== SIMULAÇÃO PRÉ-VOO: QUEIMA DE {tokens_to_burn:,.2f} $Conway-Sol ===")

with open(KEY_PATH, "r") as f:
    kp = Keypair.from_bytes(base64.b64decode(f.read().strip()))

burn_base_units = int(round(tokens_to_burn * 1_000_000))
burn_ix = build_burn_checked_instruction(
    token_account=TOKEN_ACC_PUBKEY,
    mint=MINT_PUBKEY,
    owner=AGENT_PUBKEY,
    burn_base_units=burn_base_units,
    decimals=6,
)

cu_limit_ix = set_compute_unit_limit(25_000)
cu_price_ix = set_compute_unit_price(2_000)

res = requests.post(RPC, json={"jsonrpc": "2.0", "id": 1, "method": "getLatestBlockhash", "params": [{"commitment": "confirmed"}]}, timeout=10).json()
bh_val = res["result"]["value"]
bh = Hash.from_string(bh_val["blockhash"])

msg = MessageV0.try_compile(AGENT_PUBKEY, [cu_limit_ix, cu_price_ix, burn_ix], [], bh)
tx = VersionedTransaction(msg, [kp])
tx_b64 = base64.b64encode(bytes(tx)).decode("ascii")

sim = requests.post(RPC, json={
    "jsonrpc": "2.0", "id": 1,
    "method": "simulateTransaction",
    "params": [tx_b64, {"encoding": "base64", "sigVerify": True}]
}, timeout=10).json()

err = sim.get("result", {}).get("value", {}).get("err")
units = sim.get("result", {}).get("value", {}).get("unitsConsumed")
logs = sim.get("result", {}).get("value", {}).get("logs", [])

print(f"Resultado da Simulação: err={err}")
print(f"Compute Units Consumidos: {units}")
print("Logs da transação:")
for l in logs:
    print(f"  {l}")

if err is None:
    print("\n🟢 SIMULAÇÃO 100% APROVADA: Transação pronta para broadcast!")
else:
    print("\n🔴 SIMULAÇÃO FALHOU!")
    sys.exit(1)

