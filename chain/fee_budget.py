"""Phase 6 — Fee / rent budgeting for real-money broadcasts.

Mainnet is not free: every transaction pays a priority fee in SOL and every
new Associated Token Account (ATA) pays rent. This module estimates the gas
a broadcast needs and fails closed when the wallet cannot afford it while
keeping a standing reserve.

- estimate_tx_fee_lamports(): prefers getFeeForMessage over the live RPC;
  falls back to a conservative DEFAULT_FEE_LAMPORTS (never 0).
- assert_gas_affordable(): devnet-safe pure check used both on devnet and
  mainnet; never raises in tests because it only computes.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional

from config import config

# Conservative flat estimate when getFeeForMessage is unavailable.
DEFAULT_FEE_LAMPORTS = 5_000  # ~0.000005 SOL typical devnet priority fee
# Rent-exempt minimum for one ATA (Solana runtime constant, lamports).
ATA_RENT_LAMPORTS = 890_880  # ~0.00089088 SOL
LAMPORTS_PER_SOL = 1_000_000_000


def _finite_non_neg_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


def estimate_tx_fee_lamports(
    rpc_url: Optional[str] = None, tx_bytes: Optional[bytes] = None
) -> int:
    """Best-effort fee estimate via getFeeForMessage (read-only RPC)."""
    rpc = rpc_url or config.SOLANA_RPC_URL or ""
    if not rpc or not tx_bytes:
        return DEFAULT_FEE_LAMPORTS
    try:
        import base64

        from chain.rpc import rpc_call

        b64_msg = base64.b64encode(tx_bytes).decode("ascii")
        resp = rpc_call(rpc, "getFeeForMessage", [b64_msg], timeout=8.0)
        if resp.get("ok") and resp.get("result") is not None:
            raw_fee = resp["result"]
            if not isinstance(raw_fee, bool):
                fee_val = int(raw_fee)
                if fee_val > 0:
                    return fee_val
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return DEFAULT_FEE_LAMPORTS


def ata_create_cost_lamports(ata_needed: bool) -> int:
    """Rent cost of lazily creating one ATA, 0 when not needed."""
    return ATA_RENT_LAMPORTS if ata_needed else 0


def assert_gas_affordable(
    *,
    sol_balance: float,
    tx_fee_lamports: int = 0,
    ata_needed: bool = False,
    reserve_sol: Optional[float] = None,
) -> Dict[str, Any]:
    """Return {ok, message, fee_lamports, required_lamports}.

    Pure computation — never raises. required = fee + rent + reserve.
    """
    raw_reserve = reserve_sol if reserve_sol is not None else getattr(config, "GAS_MIN_RESERVE_SOL", 0.0)
    safe_reserve_sol = _finite_non_neg_float(raw_reserve, 0.0)
    if safe_reserve_sol is None:
        safe_reserve_sol = 0.0
    reserve = int(round(safe_reserve_sol * LAMPORTS_PER_SOL))

    if isinstance(tx_fee_lamports, bool) or tx_fee_lamports is None:
        fee = DEFAULT_FEE_LAMPORTS
    else:
        try:
            if isinstance(tx_fee_lamports, float) and not math.isfinite(tx_fee_lamports):
                fee = DEFAULT_FEE_LAMPORTS
            else:
                fee = max(0, int(tx_fee_lamports) or DEFAULT_FEE_LAMPORTS)
        except (TypeError, ValueError, OverflowError):
            fee = DEFAULT_FEE_LAMPORTS

    rent = ata_create_cost_lamports(bool(ata_needed))
    required = fee + rent + reserve

    safe_sol = _finite_non_neg_float(sol_balance, None)
    if safe_sol is None:
        return {
            "ok": False,
            "message": f"Gas NOT affordable: invalid or non-finite sol_balance ({sol_balance!r}).",
            "fee_lamports": fee,
            "rent_lamports": rent,
            "reserve_lamports": reserve,
            "required_lamports": required,
        }

    available = int(safe_sol * LAMPORTS_PER_SOL)
    ok = available >= required
    if ok:
        return {
            "ok": True,
            "message": "Gas affordable.",
            "fee_lamports": fee,
            "rent_lamports": rent,
            "reserve_lamports": reserve,
            "required_lamports": required,
        }
    return {
        "ok": False,
        "message": (
            f"Gas NOT affordable: need {required} lamports "
            f"(fee={fee} rent={rent} reserve={reserve}), "
            f"have {available}."
        ),
        "fee_lamports": fee,
        "rent_lamports": rent,
        "reserve_lamports": reserve,
        "required_lamports": required,
    }


__all__ = [
    "ATA_RENT_LAMPORTS",
    "DEFAULT_FEE_LAMPORTS",
    "assert_gas_affordable",
    "estimate_tx_fee_lamports",
]