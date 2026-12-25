"""Execute a real on-chain burn of official $Conway-Sol tokens on Solana Mainnet.

This creates an unsigned VersionedTransaction with an SPL Token-2022 BurnChecked
instruction, validates spend limits via SecurityGuardrails + UnifiedSpendLedger,
and delegates signing exclusively to RemoteSignerClient (no raw private key is
ever read or held on disk by this process).
"""
from __future__ import annotations

import base64
import json
import math
import os
import struct
import sys
import time
import uuid
from typing import Any, Dict, Optional

import requests
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

RPC = os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
FALLBACK_RPC = os.getenv("SOLANA_FALLBACK_RPC_URL", "https://api.mainnet-beta.solana.com")
AGENT_PUBKEY = Pubkey.from_string(os.getenv("MAINNET_SIGNER_PUBKEY", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"))
MINT_PUBKEY = Pubkey.from_string("5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump")
TOKEN_ACC_PUBKEY = Pubkey.from_string("GSBL3Ro1FFdqDjvBjNsLuDNDZBggGZBwdKwY9kxLMB6K")
TOKEN_2022_PUBKEY = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")


def build_burn_checked_instruction(
    token_account: Pubkey,
    mint: Pubkey,
    owner: Pubkey,
    burn_base_units: int,
    decimals: int = 6,
) -> Instruction:
    """Build an SPL Token-2022 BurnChecked (tag 15) instruction."""
    if burn_base_units <= 0:
        raise ValueError("Burn amount must be greater than 0")
    if not 0 <= decimals <= 255:
        raise ValueError("Decimals must fit in u8")
    burn_data = bytes([15]) + struct.pack("<QB", burn_base_units, decimals)
    return Instruction(
        program_id=TOKEN_2022_PUBKEY,
        data=burn_data,
        accounts=[
            AccountMeta(pubkey=token_account, is_signer=False, is_writable=True),
            AccountMeta(pubkey=mint, is_signer=False, is_writable=True),
            AccountMeta(pubkey=owner, is_signer=True, is_writable=False),
        ],
    )


def _enforce_burn_guardrails(tokens_to_burn: float, estimated_usd: Optional[float]) -> float:
    """Enforce SecurityGuardrails (pause/kill/per-tx) and unified_spend_ledger caps."""
    from guardrails import SecurityGuardrails
    import economic_core.spend as spend_mod

    state, per_tx, _hourly_lim, _daily_lim = SecurityGuardrails._limits_for()
    if state.get("is_killed") or state.get("status") == "KILLED":
        raise RuntimeError("SECURITY BLOCK: Agent is KILLED; burn refused (fail-closed).")
    if state.get("is_paused") or state.get("status") == "PAUSED":
        raise RuntimeError("AGENT PAUSED: Burn operation refused while agent is paused.")

    if estimated_usd is not None:
        usd_val = float(estimated_usd)
    else:
        token_px = float(os.getenv("CONWAY_TOKEN_USD_EST", "0.000025") or "0.000025")
        usd_val = max(0.01, round(tokens_to_burn * token_px, 6))

    if not math.isfinite(usd_val) or usd_val <= 0:
        raise RuntimeError("Invalid burn USD valuation (fail-closed).")
    if usd_val > per_tx:
        raise RuntimeError(f"Per-transaction spend guardrail exceeded (${usd_val:.4f} > ${per_tx:.2f})")

    gate = spend_mod.check_limit(usd_val, spend_mod.CATEGORY_ONCHAIN_FEE)
    if not gate.get("allowed"):
        raise RuntimeError(f"Unified spend ledger denied burn: {gate.get('reason')}")
    return usd_val


def execute_burn(
    tokens_to_burn: float = 1.0,
    *,
    signer: Any = None,
    operation_id: Optional[str] = None,
    estimated_usd: Optional[float] = None,
    check_guardrails: bool = True,
) -> Dict[str, Any]:
    if not isinstance(tokens_to_burn, (int, float)) or isinstance(tokens_to_burn, bool):
        raise ValueError("tokens_to_burn must be a finite positive number")
    tokens_val = float(tokens_to_burn)
    if not math.isfinite(tokens_val) or tokens_val <= 0:
        raise ValueError("tokens_to_burn must be > 0")

    usd_val = 0.0
    if check_guardrails:
        usd_val = _enforce_burn_guardrails(tokens_val, estimated_usd)

    from config import config
    from security.remote_signer import SignOperation, get_mainnet_signer

    active_signer = signer or get_mainnet_signer()
    signer_pk = active_signer.get_public_key()
    if str(signer_pk) != str(AGENT_PUBKEY):
        raise ValueError(f"Remote signer key mismatch: expected {AGENT_PUBKEY}, got {signer_pk}")

    burn_base_units = int(round(tokens_val * 1_000_000))
    burn_ix = build_burn_checked_instruction(
        token_account=TOKEN_ACC_PUBKEY,
        mint=MINT_PUBKEY,
        owner=AGENT_PUBKEY,
        burn_base_units=burn_base_units,
        decimals=6,
    )

    cu_limit_ix = set_compute_unit_limit(20_000)

    optimal_fee = 1_000
    try:
        p_res = requests.post(
            RPC,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getRecentPrioritizationFees",
                "params": [[str(MINT_PUBKEY), str(AGENT_PUBKEY)]],
            },
            timeout=5,
        ).json()
        p_fees = [f.get("prioritizationFee", 0) for f in p_res.get("result", []) if f.get("prioritizationFee", 0) > 0]
        if p_fees:
            p_fees.sort()
            optimal_fee = max(1_000, min(p_fees[len(p_fees) // 2], 50_000))
    except Exception:
        pass

    cu_price_ix = set_compute_unit_price(optimal_fee)

    res = requests.post(
        RPC,
        json={"jsonrpc": "2.0", "id": 1, "method": "getLatestBlockhash", "params": [{"commitment": "confirmed"}]},
        timeout=10,
    ).json()
    if "error" in res:
        raise RuntimeError(f"Failed to fetch blockhash: {res['error']}")
    bh_val = res["result"]["value"]
    bh_str = bh_val["blockhash"]
    last_valid_height = bh_val.get("lastValidBlockHeight")
    bh = Hash.from_string(bh_str)

    msg = MessageV0.try_compile(AGENT_PUBKEY, [cu_limit_ix, cu_price_ix, burn_ix], [], bh)
    unsigned_tx = VersionedTransaction.populate(msg, [Signature.from_bytes(bytes(64))])
    unsigned_bytes = bytes(unsigned_tx)

    op_id = (operation_id or f"burn_{uuid.uuid4().hex[:16]}").strip()
    network = str(getattr(config, "NETWORK", "solana/mainnet-beta") or "solana/mainnet-beta")
    op = SignOperation.from_transaction(
        unsigned_bytes,
        operation_id=op_id,
        operation_type="spl_burn_checked",
        network=network,
    )
    signed_bytes = active_signer.sign_transaction(unsigned_bytes, operation=op)
    tx_b64 = base64.b64encode(signed_bytes).decode("ascii")

    sim = requests.post(
        RPC,
        json={"jsonrpc": "2.0", "id": 1, "method": "simulateTransaction", "params": [tx_b64, {"encoding": "base64", "sigVerify": True}]},
        timeout=10,
    ).json()
    if sim.get("result", {}).get("value", {}).get("err") is not None:
        raise RuntimeError(f"Simulation failed: {sim.get('result', {}).get('value', {}).get('err')}")

    send_res = requests.post(
        RPC,
        json={"jsonrpc": "2.0", "id": 1, "method": "sendTransaction", "params": [tx_b64, {"encoding": "base64", "skipPreflight": True, "maxRetries": 0}]},
        timeout=15,
    ).json()
    if "error" in send_res:
        raise RuntimeError(f"Broadcast failed: {send_res['error']}")

    tx_signature = send_res["result"]
    confirmed = False
    expired = False
    for attempt in range(12):
        time.sleep(2.5)
        st = requests.post(
            RPC,
            json={"jsonrpc": "2.0", "id": 1, "method": "getSignatureStatuses", "params": [[tx_signature], {"searchTransactionHistory": True}]},
            timeout=10,
        ).json()
        val = st.get("result", {}).get("value", [None])[0]
        if val and val.get("confirmationStatus") in ("confirmed", "finalized"):
            if val.get("err") is not None:
                raise RuntimeError(f"On-chain burn failed: {val.get('err')}")
            confirmed = True
            break
        if attempt in (3, 6, 9) and last_valid_height is not None:
            try:
                bh_now = requests.post(
                    RPC,
                    json={"jsonrpc": "2.0", "id": 1, "method": "getBlockHeight", "params": [{"commitment": "finalized"}]},
                    timeout=5,
                ).json().get("result")
                if isinstance(bh_now, int) and bh_now > last_valid_height:
                    st_final = requests.post(
                        RPC,
                        json={"jsonrpc": "2.0", "id": 1, "method": "getSignatureStatuses", "params": [[tx_signature], {"searchTransactionHistory": True}]},
                        timeout=10,
                    ).json()
                    val_final = st_final.get("result", {}).get("value", [None])[0]
                    if val_final and val_final.get("confirmationStatus") in ("confirmed", "finalized") and val_final.get("err") is None:
                        confirmed = True
                        break
                    expired = True
                    break
                requests.post(
                    RPC,
                    json={"jsonrpc": "2.0", "id": 1, "method": "sendTransaction", "params": [tx_b64, {"encoding": "base64", "skipPreflight": True}]},
                    timeout=5,
                )
            except Exception:
                pass

    outcome_label = "EXPIRED" if expired else ("BROADCAST" if confirmed else "UNKNOWN_RECOVERY")
    try:
        active_signer.report_outcome(op_id, signed_bytes, outcome_label)
    except Exception:
        pass

    if expired:
        raise RuntimeError("Blockhash expired before confirmation")

    if confirmed and check_guardrails and usd_val > 0:
        try:
            import economic_core.spend as spend_mod

            spend_mod.record_spend(
                spend_mod.CATEGORY_ONCHAIN_FEE,
                usd_val,
                task_id=op_id,
                metadata={"tx_signature": tx_signature, "burned_tokens": tokens_val},
            )
        except Exception:
            pass

    try:
        from database import autonomy_kv_set, log_audit

        if confirmed:
            log_audit(
                "ONCHAIN_BURN_EXECUTED",
                "INFO",
                f"Burned {tokens_val} $Conway-Sol tokens on Mainnet via RemoteSigner. Tx: {tx_signature}",
                details={"signature": tx_signature, "amount": tokens_val, "mint": str(MINT_PUBKEY), "operation_id": op_id},
            )
            autonomy_kv_set("last_onchain_burn_tx", tx_signature)
            autonomy_kv_set("last_onchain_burn_time", str(time.time()))
            autonomy_kv_set("pending_onchain_burn_tx", "")
            try:
                from agent_core.notifier import notify_onchain_burn

                notify_onchain_burn(tokens=tokens_val, tx_signature=tx_signature, usd_est=round(tokens_val * 0.00002025, 2))
            except Exception:
                pass
        else:
            log_audit(
                "ONCHAIN_BURN_UNCONFIRMED_TIMEOUT",
                "WARNING",
                f"Burn tx {tx_signature} for {tokens_val} $Conway-Sol unconfirmed within timeout.",
                details={"signature": tx_signature, "amount": tokens_val, "mint": str(MINT_PUBKEY), "operation_id": op_id},
            )
            autonomy_kv_set("pending_onchain_burn_tx", tx_signature)
    except Exception as e:
        print(f"Note: local audit logging deferred: {e}")

    return {
        "success": confirmed,
        "signature": tx_signature,
        "operation_id": op_id,
        "solscan_url": f"https://solscan.io/tx/{tx_signature}",
        "burned_tokens": tokens_val,
        "confirmed": confirmed,
    }


if __name__ == "__main__":
    amt = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
    print(f"Starting on-chain burn of {amt} $Conway-Sol via RemoteSigner...")
    res = execute_burn(amt)
    print(json.dumps(res, indent=2))
