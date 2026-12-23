"""
agent_core/debt_service_converter.py — SOL-native cycle: auto-convert SOL profit to USDC for debt.

The agent now accumulates trading profits in SOL (native meme-coin cycle).
This module closes the loop: when the rental/debt system reports an obligation
due, it converts the MINIMUM necessary amount of SOL => USDC via Jupiter, so
the agent can service its debt without holding a permanent USDC float.

Safety contract (fail-closed):
  1. DEBT_SOL_CONVERTER_ENABLED must be explicitly true in .env;
  2. Only runs when rental debt is overdue / critically low on USDC;
  3. Never converts more than DEBT_CONVERTER_MAX_SOL per cycle;
  4. Maintains a minimum SOL reserve (GAS_MIN_RESERVE_SOL) -- never touches gas money;
  5. Cooldown of DEBT_CONVERTER_COOLDOWN_SECONDS between conversions;
  6. Logs every action via log_audit (audit-trail);
  7. Never raises (safe wrapper pattern -- loop must survive).
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from config import config
from database import autonomy_kv_get, autonomy_kv_set, log_audit

_KV_LAST_CONVERT = "debt_sol_converter_last_at"

_DEFAULT_ENABLED           = False
_DEFAULT_MAX_SOL_PER_CYCLE = 0.05
_DEFAULT_COOLDOWN_S        = 3600
_DEFAULT_MIN_USDC_FLOOR    = 0.50
_DEFAULT_GAS_RESERVE_SOL   = 0.002
_DEFAULT_TARGET_USDC       = 5.0


def _enabled() -> bool:
    return bool(getattr(config, "DEBT_SOL_CONVERTER_ENABLED", _DEFAULT_ENABLED))


def _cooldown_ok() -> bool:
    try:
        raw = autonomy_kv_get(_KV_LAST_CONVERT)
        last = float(raw) if raw else 0.0
    except Exception:
        last = 0.0
    cooldown = float(getattr(config, "DEBT_CONVERTER_COOLDOWN_SECONDS", _DEFAULT_COOLDOWN_S))
    return (time.time() - last) >= cooldown


def _set_last_convert() -> None:
    autonomy_kv_set(_KV_LAST_CONVERT, str(time.time()))


def _real_money_adapter():
    """The real-money finance adapter, or None (mock ledger / unavailable)."""
    try:
        from finance import get_finance_adapter
        adapter = get_finance_adapter()
    except Exception:  # noqa: BLE001
        return None
    return adapter if getattr(adapter, "is_real_money", False) else None


def _get_sol_balance() -> Optional[float]:
    """On-chain SOL of the agent wallet, or None when it cannot be read.

    Read through the finance adapter (network gate + read-only RPC allowlist).
    It used to import a non-existent ``security.network.MAINNET_RPC`` and read
    an undefined config attribute: the ImportError was swallowed and the
    balance was silently 0.0 on every call."""
    adapter = _real_money_adapter()
    if adapter is None or not hasattr(adapter, "get_sol_balance"):
        return None
    try:
        return float(adapter.get_sol_balance())
    except Exception:  # noqa: BLE001 - unknown, never a fake 0
        return None


def _get_usdc_balance() -> Optional[float]:
    """On-chain USDC of the agent wallet, or None when it cannot be read.
    (An RPC failure used to read as 0.0 USDC, which looked like "below the
    floor" and could trigger a conversion.)"""
    adapter = _real_money_adapter()
    if adapter is None or not hasattr(adapter, "get_usdc_balance"):
        return None
    try:
        return float(adapter.get_usdc_balance())
    except Exception:  # noqa: BLE001
        return None


def _wallet_pubkey() -> str:
    adapter = _real_money_adapter()
    try:
        return str(adapter.key_manager.get_public_key()) if adapter is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def _get_debt_due_usdc() -> float:
    try:
        from agent_core.rental import get_rental_status
        status = get_rental_status()
        shortfall = float(status.get("shortfall_usdc", 0.0) or 0.0)
        return max(shortfall, 0.0)
    except Exception:
        return 0.0


def run_debt_service_converter_safe(signer=None) -> Dict[str, Any]:
    try:
        return _run(signer)
    except Exception as exc:
        log_audit(
            "DEBT_CONVERTER_ERROR", "ERROR",
            f"[DebtConverter] Unexpected error: {str(exc)[:200]}",
        )
        return {"converted": False, "reason": f"exception: {str(exc)[:100]}"}


def _run(signer) -> Dict[str, Any]:
    if not _enabled():
        return {"converted": False, "reason": "disabled (DEBT_SOL_CONVERTER_ENABLED=false)"}

    usdc_balance = _get_usdc_balance()
    if usdc_balance is None:
        return {"converted": False, "reason": "USDC balance unknown (fail-closed)"}
    usdc_floor   = float(getattr(config, "DEBT_CONVERTER_MIN_USDC_FLOOR", _DEFAULT_MIN_USDC_FLOOR))

    if usdc_balance >= usdc_floor:
        return {
            "converted": False,
            "reason": f"USDC OK ({usdc_balance:.4f} >= floor {usdc_floor:.2f})",
        }

    if not _cooldown_ok():
        return {"converted": False, "reason": "cooldown active"}

    sol_balance   = _get_sol_balance()
    if sol_balance is None:
        return {"converted": False, "reason": "SOL balance unknown (fail-closed)"}
    gas_reserve   = float(getattr(config, "GAS_MIN_RESERVE_SOL", _DEFAULT_GAS_RESERVE_SOL))
    available_sol = sol_balance - gas_reserve

    if available_sol <= 0:
        log_audit(
            "DEBT_CONVERTER_SKIP", "WARN",
            f"[DebtConverter] Not enough SOL: balance={sol_balance:.6f} reserve={gas_reserve:.6f}",
        )
        return {"converted": False, "reason": "insufficient SOL above gas reserve"}

    target_usdc = float(getattr(config, "DEBT_CONVERTER_TARGET_USDC", _DEFAULT_TARGET_USDC))
    usdc_needed  = max(target_usdc - usdc_balance, 0.0)
    debt_due     = _get_debt_due_usdc()
    usdc_needed  = max(usdc_needed, debt_due)

    if usdc_needed <= 0:
        return {"converted": False, "reason": "no USDC needed"}

    try:
        from economic_core.sol_price import get_sol_spend_price as get_sol_price  # strict: fresh Jupiter quote or 0
        sol_px = float(get_sol_price() or 0.0)
    except Exception:
        sol_px = 0.0
    if sol_px <= 0:
        # UNKNOWN price is fail-closed: never size or authorize a swap on a guess.
        return {"converted": False, "reason": "SOL price unknown (fail-closed)"}

    sol_to_swap = usdc_needed / sol_px
    max_sol     = float(getattr(config, "DEBT_CONVERTER_MAX_SOL_PER_CYCLE", _DEFAULT_MAX_SOL_PER_CYCLE))
    sol_to_swap = min(sol_to_swap, max_sol, available_sol)

    if sol_to_swap <= 0.0001:
        return {"converted": False, "reason": "swap amount too small (dust)"}

    log_audit(
        "DEBT_CONVERTER_TRIGGERED", "INFO",
        f"[DebtConverter] Converting {sol_to_swap:.6f} SOL => USDC. "
        f"SOL={sol_balance:.6f} | USDC={usdc_balance:.4f} | Debt={debt_due:.4f} | SOL px~${sol_px:.2f}",
        details={"sol_to_swap": sol_to_swap, "sol_balance": sol_balance,
                 "usdc_balance": usdc_balance, "debt_due_usdc": debt_due, "sol_price": sol_px},
    )

    if signer is None:
        return {
            "converted": False,
            "reason": "no signer (dry-run logged)",
            "planned_sol": sol_to_swap,
            "estimated_usdc": sol_to_swap * sol_px,
        }

    # --- EXECUTION BOUNDARY ---
    try:
        from security.mainnet_gate import assert_mainnet_ready
        from security.multisig import require_multisig
        assert_mainnet_ready()
        from finance.spend_valuation import ceil_base_units, value_lamports
        # The swap spends SOL: value those lamports (rounded up) with a fresh
        # strict quote; sol_px above is only the planning estimate.
        require_multisig("debt_convert_auto", value_lamports(ceil_base_units(sol_to_swap, 9)))
    except Exception as exc:
        log_audit(
            "DEBT_CONVERTER_BLOCKED", "WARN",
            f"[DebtConverter] Execution boundary blocked swap: {exc}"
        )
        return {"converted": False, "reason": f"execution boundary blocked: {exc}"}

    wallet_pubkey = _wallet_pubkey()
    if not wallet_pubkey:
        return {"converted": False, "reason": "agent wallet public key unknown (fail-closed)"}
    # Cooldown starts BEFORE the attempt: a failed or ambiguous swap (signed,
    # maybe broadcast -> UNKNOWN) must never be followed by an immediate new
    # conversion that could duplicate it.
    _set_last_convert()
    try:
        from finance.jupiter_swap import execute_jupiter_swap_sol_to_usdc
        txid = execute_jupiter_swap_sol_to_usdc(sol_to_swap, wallet_pubkey, signer)
        log_audit(
            "DEBT_CONVERTER_SUCCESS", "INFO",
            f"[DebtConverter] SOL=>USDC done: {sol_to_swap:.6f} SOL txid={txid[:20]}...",
            details={"txid": txid, "sol_swapped": sol_to_swap,
                     "estimated_usdc_received": round(sol_to_swap * sol_px, 4)},
        )
        return {
            "converted": True,
            "txid": txid,
            "sol_swapped": sol_to_swap,
            "estimated_usdc_received": round(sol_to_swap * sol_px, 4),
        }
    except Exception as exc:
        log_audit(
            "DEBT_CONVERTER_FAILED", "ERROR",
            f"[DebtConverter] SOL=>USDC swap failed: {str(exc)[:200]}",
        )
        return {"converted": False, "reason": f"swap_failed: {str(exc)[:100]}"}
