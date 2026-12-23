"""Autonomous Raydium CPMM Pool Launcher & Flywheel Allocator.

Lança/alimenta pools de liquidez CPMM na Raydium (Pool A USDC/SOL e
Pool B USDC/$Conway-Sol) obedecendo às regras canônicas de segurança:
  - Program IDs canônicos (Mainnet/Devnet);
  - Slippage máximo estrito de 50 bps (0.50%);
  - Construção apenas de transações não assinadas via sidecar TypeScript
    (chaves privadas nunca saem do signer).
"""
import json
import logging
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Any

from config import config
from database import log_audit

log = logging.getLogger(__name__)

RAYDIUM_CPMM_MAINNET_PROGRAM = "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"
RAYDIUM_CPMM_DEVNET_PROGRAM = "DRaycpLY18LhpbydsBWbVJtxpNv9oXPgjRSfpF2bWpYb"
MAX_CPMM_SLIPPAGE_BPS = 50
MIN_FLYWHEEL_BATCH_USD = 10.0

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_TS_EXECUTOR_DIR = _PROJECT_ROOT / "ts_executor"
_BUILD_CPMM_SCRIPT = _TS_EXECUTOR_DIR / "build_cpmm_tx.ts"


class RaydiumLauncherError(RuntimeError):
    pass


def canonical_cpmm_program(cluster: str) -> str:
    """Return the canonical Raydium CPMM program ID for the target cluster."""
    normalized = (cluster or "").strip().lower()
    if normalized == "mainnet":
        return RAYDIUM_CPMM_MAINNET_PROGRAM
    if normalized == "devnet":
        return RAYDIUM_CPMM_DEVNET_PROGRAM
    raise RaydiumLauncherError(f"Unsupported Solana cluster for Raydium CPMM: {cluster!r}")


def validate_cpmm_params(
    program_id: str,
    cluster: str,
    slippage_bps: int,
    token_a_amount: float,
    token_b_amount: float,
) -> None:
    """Fail-closed validation of Raydium CPMM parameters before sidecar invocation."""
    expected_program = canonical_cpmm_program(cluster)
    if (program_id or "").strip() != expected_program:
        raise RaydiumLauncherError(
            f"Untrusted Raydium CPMM program_id {program_id!r} for {cluster}; expected {expected_program}"
        )
    if not isinstance(slippage_bps, int) or slippage_bps <= 0 or slippage_bps > MAX_CPMM_SLIPPAGE_BPS:
        raise RaydiumLauncherError(
            f"Slippage {slippage_bps} bps violates strict Raydium cap (1..{MAX_CPMM_SLIPPAGE_BPS} bps)"
        )
    for label, amt in (("token_a_amount", token_a_amount), ("token_b_amount", token_b_amount)):
        if not math.isfinite(amt) or amt <= 0:
            raise RaydiumLauncherError(f"{label} must be finite and > 0 (got {amt!r})")


def plan_mining_flywheel_allocation(
    total_usd: float,
    burn_pct: float = 0.30,
    pool_a_pct: float = 0.35,
    pool_b_pct: float = 0.35,
    min_batch_usd: float = MIN_FLYWHEEL_BATCH_USD,
) -> Dict[str, Any]:
    """Split accumulated mining/x402 USD into Burn ($Conway-Sol) and 50/50 CPMM Pools.

    Enforces batching threshold (default $10 USD) so rent/swap fees do not erode micro-batches.
    """
    if not math.isfinite(total_usd) or total_usd < 0:
        raise RaydiumLauncherError(f"total_usd must be finite and >= 0 (got {total_usd!r})")
    if not math.isfinite(min_batch_usd) or min_batch_usd <= 0:
        raise RaydiumLauncherError(f"min_batch_usd must be finite and > 0 (got {min_batch_usd!r})")

    pct_sum = burn_pct + pool_a_pct + pool_b_pct
    if any(not math.isfinite(p) or p < 0 for p in (burn_pct, pool_a_pct, pool_b_pct)):
        raise RaydiumLauncherError("Allocation percentages must be finite and >= 0")
    if abs(pct_sum - 1.0) > 1e-9:
        raise RaydiumLauncherError(f"Allocation percentages must sum to 1.0 (got {pct_sum:.6f})")

    burn_usd = round(total_usd * burn_pct, 4)
    pool_a_total = round(total_usd * pool_a_pct, 4)
    pool_b_total = round(total_usd - burn_usd - pool_a_total, 4)

    pool_a_half = round(pool_a_total / 2.0, 4)
    pool_b_half = round(pool_b_total / 2.0, 4)

    return {
        "total_usd": round(total_usd, 4),
        "min_batch_usd": round(min_batch_usd, 4),
        "eligible_for_execution": total_usd >= min_batch_usd,
        "burn_conway_sol_usd": burn_usd,
        "pool_a_usdc_sol": {
            "total_usd": pool_a_total,
            "usdc_usd": pool_a_half,
            "sol_usd": round(pool_a_total - pool_a_half, 4),
        },
        "pool_b_usdc_conway_sol": {
            "total_usd": pool_b_total,
            "usdc_usd": pool_b_half,
            "conway_sol_usd": round(pool_b_total - pool_b_half, 4),
        },
    }


def check_sol_balance(agent_id: str) -> float:
    from finance.solana_adapter import SolanaAdapter
    # SolanaAdapter() takes no arguments: the old SolanaAdapter(agent_id) raised
    # TypeError, so the launcher always failed before its own gates ran.
    adapter = SolanaAdapter()
    return float(adapter.get_sol_balance())


def build_cpmm_deposit_unsigned_tx(
    pool_address: str,
    owner_pubkey: str,
    token_a_amount_atomic: int,
    token_b_amount_atomic: int,
    cluster: str = "devnet",
    slippage_bps: int = MAX_CPMM_SLIPPAGE_BPS,
    program_id: str = "",
    rpc_url: str = "",
) -> Dict[str, Any]:
    """Invoke ts_executor/build_cpmm_tx.ts to build an unsigned Raydium CPMM deposit tx."""
    expected_program = canonical_cpmm_program(cluster)
    effective_program = (program_id or expected_program).strip()
    validate_cpmm_params(
        program_id=effective_program,
        cluster=cluster,
        slippage_bps=slippage_bps,
        token_a_amount=float(token_a_amount_atomic),
        token_b_amount=float(token_b_amount_atomic),
    )

    if not _BUILD_CPMM_SCRIPT.is_file():
        raise RaydiumLauncherError(f"Missing TypeScript CPMM builder: {_BUILD_CPMM_SCRIPT}")

    ts_node_bin = _TS_EXECUTOR_DIR / "node_modules" / ".bin" / ("ts-node.cmd" if os.name == "nt" else "ts-node")
    runner = str(ts_node_bin) if ts_node_bin.is_file() else shutil.which("npx")
    if not runner:
        raise RaydiumLauncherError("Node/ts-node runner not found for ts_executor")

    cmd = (
        [runner, "--files", str(_BUILD_CPMM_SCRIPT)]
        if ts_node_bin.is_file()
        else [runner, "ts-node", "--files", str(_BUILD_CPMM_SCRIPT)]
    )
    cmd.extend([
        pool_address,
        str(int(token_a_amount_atomic)),
        str(int(token_b_amount_atomic)),
        owner_pubkey,
        str(int(slippage_bps)),
        cluster,
        effective_program,
    ])

    env = os.environ.copy()
    if rpc_url:
        env["SOLANA_RPC_URL"] = rpc_url

    proc = subprocess.run(
        cmd,
        cwd=str(_TS_EXECUTOR_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "").strip()
        raise RaydiumLauncherError(f"Raydium CPMM sidecar failed (exit {proc.returncode}): {err_msg}")

    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception as exc:
        raise RaydiumLauncherError(f"Invalid JSON from Raydium CPMM sidecar: {exc}") from exc

    if payload.get("status") != "unsigned" or not payload.get("transaction_base64"):
        raise RaydiumLauncherError(f"Unexpected sidecar payload: {payload}")
    return payload


def execute_raydium_pool_launch(
    mint_address: str,
    token_amount: float,
    sol_amount: float,
    agent_id: str,
    pool_address: str = "",
    owner_pubkey: str = "",
    cluster: str = "devnet",
    slippage_bps: int = MAX_CPMM_SLIPPAGE_BPS,
) -> Dict[str, Any]:
    """Execute the Raydium Pool creation/deposit. Fail-closed if gates or sidecar fail."""
    # 1. Hard Gate: Minimum SOL requirement
    current_sol = check_sol_balance(agent_id)
    min_required_sol = sol_amount + 0.05  # 0.05 for rent + whatever is added to pool

    if current_sol < min_required_sol:
        msg = (
            f"Insufficient SOL for Raydium pool. Have {current_sol:.4f}, "
            f"need {min_required_sol:.4f} (0.05 for rent + {sol_amount} for liquidity)."
        )
        log.warning(f"[raydium_launcher] {msg}")
        return {
            "success": False,
            "reason": "insufficient_sol",
            "message": msg,
            "current_sol": current_sol,
            "required_sol": min_required_sol,
        }

    # 2. Hard Gate: Allowed to broadcast?
    if not getattr(config, "ALLOW_ONCHAIN_BROADCAST", False):
        return {
            "success": False,
            "reason": "broadcast_disabled",
            "message": "ALLOW_ONCHAIN_BROADCAST is false",
        }

    log_audit(
        "RAYDIUM_POOL_LAUNCH_ATTEMPT",
        "INFO",
        f"Agent attempting Raydium CPMM build for {mint_address} with {sol_amount} SOL",
        details={"mint": mint_address, "agent_id": agent_id, "cluster": cluster},
    )

    if not pool_address or not owner_pubkey:
        raise RaydiumLauncherError(
            "pool_address and owner_pubkey are required to build an unsigned Raydium CPMM transaction."
        )

    return build_cpmm_deposit_unsigned_tx(
        pool_address=pool_address,
        owner_pubkey=owner_pubkey,
        token_a_amount_atomic=int(round(token_amount * 1_000_000)),
        token_b_amount_atomic=int(round(sol_amount * 1_000_000_000)),
        cluster=cluster,
        slippage_bps=slippage_bps,
    )
