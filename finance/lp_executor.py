"""Safe Meteora DLMM LP deposit executor (unsigned build + signer boundary).

Replaces the disabled mock sidecar (`ts_executor/dlmm_deposit.ts`) with a
fail-closed pipeline:
  1. Verify LP_FARMING_ENABLED=true, SIMULATION_MODE=false, ALLOW_ONCHAIN_BROADCAST=true,
     and assert_network_allowed(...).
  2. Enforce amount > 0, LP_FARMING_MIN_USDC floor, and >= 0.05 SOL gas/rent reserve.
  3. Enforce multisig / spend-valuation boundary (`require_multisig`).
  4. Build an unsigned transaction via `ts_executor/build_deposit_tx.ts` (no keys on CLI).
  5. Sign via the signer boundary (`key_manager.sign_transaction`) and broadcast.
"""
from __future__ import annotations

import asyncio
import base64
import json
import math
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import config
from database import log_audit
from security.network import assert_network_allowed


_TS_EXECUTOR_DIR = Path(__file__).resolve().parents[1] / "ts_executor"


class LPExecutorError(RuntimeError):
    """Raised when an LP deposit fails validation, build, signing, or broadcast."""


def build_unsigned_dlmm_deposit(
    pool_address: str,
    amount_atomic: int,
    owner_pubkey: str,
    *,
    side: Optional[str] = None,
    timeout: int = 45,
) -> Dict[str, Any]:
    """Build an unsigned Meteora DLMM deposit transaction via ts_executor/build_deposit_tx.ts.

    Never accepts or passes private keys. Returns the parsed JSON payload with
    `transaction_base64`, `position_pubkey`, `deposit_side`, and `instruction_count`.
    """
    if isinstance(amount_atomic, bool) or (
        isinstance(amount_atomic, float) and not math.isfinite(amount_atomic)
    ):
        raise LPExecutorError("LP deposit amount_atomic must be a positive integer")
    parsed_amount_atomic = int(amount_atomic)
    if parsed_amount_atomic <= 0:
        raise LPExecutorError("LP deposit amount_atomic must be > 0")
    if not isinstance(pool_address, str) or not pool_address.strip() or any(c.isspace() for c in pool_address):
        raise LPExecutorError("LP deposit pool_address is invalid")
    if not isinstance(owner_pubkey, str) or not owner_pubkey.strip() or any(c.isspace() for c in owner_pubkey):
        raise LPExecutorError("LP deposit owner_pubkey is invalid")

    npx_bin = shutil.which("npx") or "npx"
    cmd = [
        npx_bin,
        "ts-node",
        "--files",
        "build_deposit_tx.ts",
        pool_address.strip(),
        str(parsed_amount_atomic),
        owner_pubkey.strip(),
    ]
    if side in ("X", "Y"):
        cmd.append(side)

    proc = subprocess.run(
        cmd,
        cwd=str(_TS_EXECUTOR_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise LPExecutorError(f"build_deposit_tx.ts failed (exit {proc.returncode}): {err[:400]}")

    for line in reversed((proc.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                payload = json.loads(line)
                if payload.get("status") == "unsigned" and payload.get("transaction_base64"):
                    return payload
            except json.JSONDecodeError:
                continue

    raise LPExecutorError("build_deposit_tx.ts returned no valid unsigned transaction JSON")


def execute_dlmm_deposit(
    adapter: Any,
    pool_address: str,
    amount_atomic: int,
    *,
    agent_id: str = "",
    side: Optional[str] = None,
    tx_builder: Optional[Callable[..., Dict[str, Any]]] = None,
    tx_sender: Optional[Callable[[bytes], str]] = None,
    min_sol_reserve: float = 0.05,
) -> Dict[str, Any]:
    """Execute a Meteora DLMM deposit through the unsigned-build + signer boundary."""
    if not getattr(config, "LP_FARMING_ENABLED", False):
        raise RuntimeError(
            "LP deposit disabled (fail-closed): LP_FARMING_ENABLED=false."
        )
    if getattr(config, "SIMULATION_MODE", True) or not getattr(config, "ALLOW_ONCHAIN_BROADCAST", False):
        raise LPExecutorError(
            "LP deposit blocked: SIMULATION_MODE=true or ALLOW_ONCHAIN_BROADCAST=false."
        )

    assert_network_allowed(
        getattr(config, "NETWORK", "devnet"),
        getattr(config, "SIMULATION_MODE", True),
        getattr(config, "ALLOW_ONCHAIN_BROADCAST", False),
        getattr(config, "SOLANA_RPC_URL", ""),
        finance_backend=getattr(getattr(adapter, "kind", None), "value", "solana"),
    )

    if isinstance(amount_atomic, bool) or (
        isinstance(amount_atomic, float) and not math.isfinite(amount_atomic)
    ):
        raise LPExecutorError("LP deposit amount_atomic must be a positive integer")
    parsed_amount_atomic = int(amount_atomic)
    if parsed_amount_atomic <= 0:
        raise LPExecutorError("LP deposit amount_atomic must be > 0")

    amount_usdc = float(parsed_amount_atomic) / 1_000_000.0
    raw_min_usdc = getattr(config, "LP_FARMING_MIN_USDC", 0.50)
    if isinstance(raw_min_usdc, bool):
        raise LPExecutorError("LP_FARMING_MIN_USDC configuration is invalid")
    min_usdc = float(raw_min_usdc)
    if not math.isfinite(min_usdc) or min_usdc < 0.0:
        raise LPExecutorError("LP_FARMING_MIN_USDC configuration is non-finite")
    if amount_usdc < min_usdc:
        raise LPExecutorError(
            f"LP deposit {amount_usdc:.4f} USDC is below LP_FARMING_MIN_USDC ({min_usdc:.2f})"
        )

    if isinstance(min_sol_reserve, bool) or not math.isfinite(float(min_sol_reserve)) or float(min_sol_reserve) < 0.0:
        raise LPExecutorError("min_sol_reserve must be a finite non-negative number")
    safe_min_sol_reserve = float(min_sol_reserve)
    sol_balance = float(adapter.get_sol_balance())
    if not math.isfinite(sol_balance) or sol_balance < safe_min_sol_reserve:
        raise LPExecutorError(
            f"Insufficient SOL reserve for DLMM position rent/fees: "
            f"{sol_balance:.4f} SOL < {safe_min_sol_reserve:.4f} SOL"
        )

    from finance.spend_valuation import value_usdc
    from security.multisig import require_multisig

    require_multisig("adapter_lp_deposit", value_usdc(amount_usdc))

    owner_pubkey = str(adapter.key_manager.get_public_key())
    builder = tx_builder or build_unsigned_dlmm_deposit
    built = builder(pool_address, int(amount_atomic), owner_pubkey, side=side)
    tx_b64 = built.get("transaction_base64") or ""
    if not tx_b64:
        raise LPExecutorError("Unsigned builder returned empty transaction_base64")

    from finance.signing import mark_broadcast, mark_send_failure, sign_for_operation

    tx_bytes = base64.b64decode(tx_b64)
    op_id = f"lp_dep_{pool_address[:8]}_{int(time.time())}"
    signed_bytes = sign_for_operation(
        adapter.key_manager,
        tx_bytes,
        operation_type="LP_DEPOSIT",
        operation_id=op_id,
    )

    try:
        if tx_sender is not None:
            sig = str(tx_sender(signed_bytes))
        else:
            async def _broadcast() -> str:
                client = adapter._get_client()
                resp = await client.send_raw_transaction(signed_bytes)
                val = getattr(resp, "value", None)
                if val is None and isinstance(resp, dict):
                    val = resp.get("result")
                return str(val or "")

            sig = asyncio.run(_broadcast())
    except Exception as exc:
        mark_send_failure(signed_bytes, exc, adapter.key_manager)
        raise LPExecutorError(f"LP broadcast failed (marked UNKNOWN): {exc}") from exc

    if not sig:
        mark_send_failure(signed_bytes, "empty signature", adapter.key_manager)
        raise LPExecutorError("RPC broadcast returned empty transaction signature")
    mark_broadcast(signed_bytes, sig, adapter.key_manager)

    log_audit(
        "LP_DEPOSIT_EXECUTED",
        "INFO",
        f"Meteora DLMM deposit: {amount_usdc:.4f} USDC into {pool_address}. TX: {sig[:16]}...",
        details={
            "pool": pool_address,
            "position_pubkey": built.get("position_pubkey"),
            "deposit_side": built.get("deposit_side"),
            "amount_atomic": int(amount_atomic),
            "signature": sig,
            "agent_id": agent_id,
        },
    )
    return {
        "ok": True,
        "signature": sig,
        "pool": pool_address,
        "position_pubkey": built.get("position_pubkey"),
        "deposit_side": built.get("deposit_side"),
        "amount_atomic": int(amount_atomic),
    }

