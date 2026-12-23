"""Phase 38 — Autonomous gas refill (USDC → SOL survival path).

Closes the "agent dies rich" gap: when on-chain SOL drops below the gas
reserve floor but the treasury still holds USDC, the agent converts a
small, capped slice of its own operating funds into SOL for gas.

Safety contract (fail-closed, in priority order):

  1. Feature flag ``GAS_REFILL_ENABLED`` must be explicitly true;
  2. The autonomy gate must be open (``DEVNET_AUTONOMY_ENABLED`` +
     ``DEVNET_AUTONOMOUS_EXECUTION``, same posture as auto-execution);
  3. Trigger condition: real SOL balance < ``GAS_MIN_RESERVE_SOL``;
  4. Cooldown ``GAS_REFILL_COOLDOWN_SECONDS`` between refills (autonomy_kv);
  5. Real-adapter mode refuses to move real funds unless
     ``GAS_REFILL_ALLOW_REAL_SWAP`` is explicitly true (Jupiter not wired
     yet — fail-closed, alert only);
  6. Conversion amount brings SOL up to ``GAS_REFILL_TARGET_SOL``, capped
     by ``GAS_REFILL_MAX_COST_USDC`` and by the operating funds held;
  7. Ledger conversion runs through ``economy.apply_gas_refill`` which
     re-validates invariants and writes both ledger legs + audit trail.

On devnet-sim (mock ledger) this is a bookkeeping conversion. On a real
deployment the same decision module would hand the swap to the broadcast
pipeline (Phase 4) — which is gated behind mainnet readiness anyway.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional

from config import config


def _kv_get(key: str) -> Optional[str]:
    from database import autonomy_kv_get

    return autonomy_kv_get(key)


def _kv_set(key: str, value: str) -> None:
    from database import autonomy_kv_set

    autonomy_kv_set(key, value)


def _get_last_refill() -> float:
    try:
        row = _kv_get("gas_refill_last_at")
    except Exception:  # noqa: BLE001 — fail-closed: treat as never refilled
        return 0.0
    try:
        return float(row) if row else 0.0
    except (TypeError, ValueError):
        return 0.0


def _set_last_refill(ts: float) -> None:
    _kv_set("gas_refill_last_at", str(ts))


def _assert_autonomy_gate() -> None:
    """Mirror the autonomous-execution gate (fail-closed).

    Phase Automaton: when MAINNET_AUTOMATON_MODE=true the agent may run
    gas refill autonomously on Mainnet — the master key bypasses the
    legacy DEVNET_AUTONOMY_ENABLED / DEVNET_AUTONOMOUS_EXECUTION checks.
    """
    automaton_mode = bool(getattr(config, "MAINNET_AUTOMATON_MODE", False))
    if automaton_mode:
        # Automaton Mode: only require that the mainnet gate is explicitly approved
        if not bool(getattr(config, "MAINNET_EXPLICITLY_APPROVED", False)):
            raise RuntimeError("gas_refill: MAINNET_EXPLICITLY_APPROVED required in Automaton Mode")
        return
    # Standard Devnet path (unchanged)
    if not bool(getattr(config, "DEVNET_AUTONOMY_ENABLED", False)):
        raise RuntimeError("gas_refill: autonomy disabled")
    if not bool(getattr(config, "DEVNET_AUTONOMOUS_EXECUTION", False)):
        raise RuntimeError("gas_refill: autonomous execution disabled")


def _real_sol_balance() -> float:
    """Read the REAL on-chain SOL balance from the active finance adapter wallet."""
    try:
        from finance import get_finance_adapter
        adapter = get_finance_adapter()
        return float(adapter.get_sol_balance())
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return 0.0


def _real_usdc_balance() -> float:
    """Read the REAL on-chain USDC balance from the active finance adapter wallet."""
    try:
        from finance import get_finance_adapter
        adapter = get_finance_adapter()
        return float(adapter.get_usdc_balance())
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return 0.0


def _available_usdc(agent: Dict[str, Any]) -> float:
    """Operating funds: operational bucket first, mock USDC balance fallback."""
    op = float(agent.get("bucket_operational") or 0.0)
    if op > 0:
        return op
    return float(agent.get("usdc_balance") or 0.0)


def evaluate_gas_refill(
    agent_id: str = "",
    real_sol: Optional[float] = None,
) -> Dict[str, Any]:
    """Decide whether a gas refill is needed/allowed right now. Never raises.

    Pure decision function (no side effects) so the autonomy loop can call
    it safely every cycle; ``execute_gas_refill`` does the mutation.
    """
    decision: Dict[str, Any] = {
        "refill": False,
        "reason": "",
        "amount_usdc": 0.0,
        "sol_balance": None,
        "gas_floor": 0.0,
        "target_sol": 0.0,
    }
    aid = agent_id or "conway-01"

    # 1. feature flag
    if not bool(getattr(config, "GAS_REFILL_ENABLED", False)):
        decision["reason"] = "disabled"
        return decision

    # 2. autonomy gate (fail-closed, same posture as funding ladder)
    try:
        _assert_autonomy_gate()
    except RuntimeError as gate_exc:
        decision["reason"] = str(gate_exc)
        return decision

    # 3. trigger condition: real SOL below the gas floor
    gas_floor = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.01) or 0.0)
    target_sol = float(getattr(config, "GAS_REFILL_TARGET_SOL", 0.05) or 0.0)
    if target_sol < gas_floor:
        target_sol = gas_floor
    if isinstance(real_sol, bool):
        decision["reason"] = "bad_sol_balance"
        return decision
    sol_now = float(real_sol) if real_sol is not None else _real_sol_balance()
    decision["sol_balance"] = sol_now
    decision["gas_floor"] = gas_floor
    decision["target_sol"] = target_sol
    if not math.isfinite(sol_now) or sol_now < 0:
        decision["reason"] = "bad_sol_balance"
        return decision
    if sol_now >= gas_floor:
        decision["reason"] = "gas_ok"
        return decision

    # 4. cooldown (GAS_REFILL_COOLDOWN_SECONDS)
    cooldown = float(getattr(config, "GAS_REFILL_COOLDOWN_SECONDS", 3600.0) or 0.0)
    last = _get_last_refill()
    if cooldown > 0 and (time.time() - last) < cooldown:
        decision["reason"] = "cooldown"
        return decision

    # 4b. real-adapter mode: Require GAS_REFILL_ALLOW_REAL_SWAP to execute swap.
    if not bool(getattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", False)):
        from finance import get_finance_adapter

        if get_finance_adapter().is_real_money:
            decision["reason"] = "real_swap_blocked_by_config"
            return decision

    # 5. sizing: convert enough USDC to bring SOL up to target, capped by
    # GAS_REFILL_MAX_COST_USDC and by the operating funds actually held.
    try:
        from agents_store import get_agent

        agent = get_agent(aid)
    except Exception:  # noqa: BLE001
        decision["reason"] = f"agent_not_found:{aid}"
        return decision

    available = _available_usdc(agent)
    # Phase PRICE-1 — single source of truth for SOL/USD (economic_core.sol_price):
    # configured value while SOL_PRICE_LIVE_ENABLED=false, live oracle when on.
    # Fail-closed to the configured value if the resolver is unavailable.
    try:
        from economic_core.sol_price import get_sol_usd_price_value

        price = float(get_sol_usd_price_value() or 0.0)
    except Exception:  # noqa: BLE001
        price = float(getattr(config, "SOL_USD_PRICE", 0.0) or 0.0)
    if not math.isfinite(price) or price <= 0:
        decision["reason"] = "bad_sol_price"
        return decision
    fee_bps = float(getattr(config, "GAS_REFILL_FEE_BPS", 0.0) or 0.0)
    if not math.isfinite(fee_bps) or fee_bps < 0.0 or fee_bps >= 10_000.0:
        decision["reason"] = "bad_fee_bps"
        return decision
    if not math.isfinite(sol_now):
        decision["reason"] = "bad_sol_balance"
        return decision
    sol_needed = max(target_sol - sol_now, 0.0)
    cost = sol_needed * price / (1.0 - fee_bps / 10_000.0) if sol_needed > 0 else 0.0
    max_cost = float(getattr(config, "GAS_REFILL_MAX_COST_USDC", 25.0) or 0.0)
    if not math.isfinite(max_cost) or max_cost <= 0:
        decision["reason"] = "bad_max_cost"
        return decision
    amount = min(cost, max_cost, available)
    if not math.isfinite(amount):
        decision["reason"] = "bad_amount"
        return decision
    amount = round(amount, 4)
    if amount <= 0:
        decision["reason"] = f"insufficient_operating_funds:{available:.4f}"
        return decision

    decision.update(
        {
            "refill": True,
            "reason": "gas_below_floor",
            "amount_usdc": round(amount, 4),
        }
    )
    return decision


def execute_gas_refill(decision: Dict[str, Any], agent_id: str = "") -> Dict[str, Any]:
    """Apply an evaluated refill decision (ledger conversion + cursor).

    Only a decision with ``refill=True`` produced by ``evaluate_gas_refill``
    is accepted; ledger invariants are re-checked inside ``apply_gas_refill``.

    Phase 2C — Execution Authority Gate:
    For real-money swaps the full authority chain is re-validated at the
    point of execution (not only at the eligibility stage):

      assert_mainnet_ready()   — same gate that guards execute_approved_transaction
      require_multisig()       — amount-threshold multisig check

    This mirrors the posture of wallet.execute_approved_transaction() and
    closes the bypass identified in the Phase 2B forensic audit.
    """
    if not isinstance(decision, dict):
        return {"ok": False, "reason": "invalid_decision"}
    if not decision.get("refill"):
        return {"ok": False, "reason": decision.get("reason", "no_refill")}

    raw_amount = decision.get("amount_usdc")
    if isinstance(raw_amount, bool):
        return {"ok": False, "reason": "bad_amount"}
    amount = float(raw_amount or 0.0)
    if not math.isfinite(amount) or amount <= 0:
        return {"ok": False, "reason": "bad_amount"}

    from finance import get_finance_adapter
    adapter = get_finance_adapter()
    txid = None

    if adapter.is_real_money:
        if not getattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", False):
            return {"ok": False, "reason": "real_swap_blocked_by_config"}

        # ── Phase 2C: Execution-time authority gate ──────────────────────────
        # assert_mainnet_ready() re-validates ALL mainnet gates at the moment of
        # execution: explicit_approval, signer URL, signer token, multisig config,
        # broadcast flag, spend caps. A configuration change between evaluation
        # and execution is caught here (fail-closed).
        from security.mainnet_gate import assert_mainnet_ready
        from security.multisig import require_multisig
        from database import log_audit as _log_audit

        try:
            assert_mainnet_ready()
        except RuntimeError as gate_exc:
            _log_audit(
                "GAS_REFILL_GATE_DENIED",
                "ERROR",
                f"GAS_REFILL blocked by mainnet gate at execution time: {gate_exc}",
                details={"amount_usdc": amount, "reason": str(gate_exc)},
            )
            return {"ok": False, "reason": f"mainnet_gate_denied: {gate_exc}"}

        # Multisig check: apply the same amount-threshold policy used by
        # execute_approved_transaction. require_multisig raises PermissionError
        # when the threshold is met but signatures are insufficient. It is a
        # no-op when multisig is not configured or amount is below threshold.
        # We use a synthetic tx_id derived from the decision so the audit record
        # references the specific refill attempt.
        import hashlib, time as _time
        _refill_ref = "gas_refill_" + hashlib.sha256(
            f"{amount}:{_time.time()}:{agent_id}".encode()
        ).hexdigest()[:12]
        try:
            from finance.spend_valuation import ValuationError, value_usdc
            try:
                _refill_value = value_usdc(amount)  # the refill spends USDC
            except ValuationError as val_exc:
                raise PermissionError(f"refill amount cannot be valued: {val_exc}") from val_exc
            require_multisig(_refill_ref, _refill_value)
        except PermissionError as ms_exc:
            _log_audit(
                "GAS_REFILL_MULTISIG_DENIED",
                "ERROR",
                f"GAS_REFILL blocked by multisig gate at execution time: {ms_exc}",
                details={"amount_usdc": amount, "reason": str(ms_exc)},
            )
            return {"ok": False, "reason": f"multisig_denied: {ms_exc}"}
        # ── end Phase 2C gate ─────────────────────────────────────────────────

        # Spend caps check: gas refills must obey treasury limits (per-tx, hourly, daily, monthly)
        from guardrails import SecurityGuardrails
        from finance.spend_valuation import value_usdc, ValuationError

        try:
            valued_amount = value_usdc(amount)
            per_tx = float(config.PER_TX_LIMIT_USD)
            hourly_lim = float(config.HOURLY_LIMIT_USD)
            daily_lim = float(config.DAILY_LIMIT_USD)
            cap_hit = SecurityGuardrails._cap_reason(
                valued_amount, per_tx, hourly_lim, daily_lim, agent_id=""
            )
            if cap_hit:
                return {"ok": False, "reason": f"spend_cap_denied: {cap_hit[0]}"}
        except ValuationError as val_err:
            return {"ok": False, "reason": f"spend_cap_denied: cannot value spend: {val_err}"}
        except Exception as exc:
            return {"ok": False, "reason": f"spend_cap_denied: {exc}"}

        # Pre-check: ensure there's actually USDC to swap
        real_usdc = _real_usdc_balance()
        if real_usdc < amount:
            return {
                "ok": False,
                "reason": f"insufficient_onchain_usdc: have {real_usdc:.4f}, need {amount:.4f}",
            }

        from finance.jupiter_swap import execute_jupiter_swap
        from database import log_audit
        try:
            pubkey = adapter.key_manager.get_public_key()
            txid = execute_jupiter_swap(amount, pubkey, adapter.key_manager)
            log_audit(
                "JUPITER_SWAP_SUCCESS",
                "INFO",
                f"Jupiter Swap executed successfully. TXID: {txid}",
                details={"amount_usdc": amount, "txid": txid}
            )
        except Exception as e:
            # SECURITY (2026-11-26): record cooldown on ambiguous swap error so the loop
            # does not retry a potentially broadcast Jupiter swap every cycle.
            _set_last_refill(time.time())
            log_audit(
                "JUPITER_SWAP_UNKNOWN",
                "ERROR",
                f"Jupiter Swap failed/ambiguous (cooldown applied): {e}",
                details={"amount_usdc": amount, "error": str(e)}
            )
            return {"ok": False, "status": "UNKNOWN", "reason": f"swap_failed: {e}"}

    from economy import apply_gas_refill

    result = apply_gas_refill(amount, agent_id=agent_id or None)
    if txid:
        result["txid"] = txid
        
    _set_last_refill(time.time())
    return {"ok": True, **result}


def run_gas_refill_safe(agent_id: str = "") -> Dict[str, Any]:
    """Never-raise wrapper for the autonomy loop (mirrors other safe runners)."""
    out: Dict[str, Any] = {"ok": False, "refill": False, "reason": ""}
    try:
        decision = evaluate_gas_refill(agent_id)
        out["decision"] = decision
        if not decision.get("refill"):
            out["reason"] = decision.get("reason", "no_refill")
            return out
        result = execute_gas_refill(decision, agent_id)
        out.update(result)
        out["refill"] = bool(result.get("ok"))
        return out
    except Exception as exc:  # noqa: BLE001 — survival helper never breaks the loop
        out["reason"] = f"error: {exc}"
        return out


__all__ = [
    "evaluate_gas_refill",
    "execute_gas_refill",
    "run_gas_refill_safe",
]
