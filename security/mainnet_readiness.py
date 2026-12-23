"""Block 6 — deterministic CONTROLLED MAINNET checklist (fail-closed).

Every check must pass before any mainnet broadcast (security.mainnet_gate
consults this when the deployment targets mainnet). No check can be skipped
by configuration; any error inside a check is a FAIL. Nothing here signs,
broadcasts, or reads secret values (the signer is asked for its gate state).
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable, Dict, List

# Mainnet readiness is a safety decision, not dashboard data: do not cache
# a previous PASS across changes in reconciliation, signer, or in-flight state.


def _check(checks: List[Dict[str, Any]], cid: str, fn: Callable[[], Any]) -> None:
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001 - an error is a failed check
        ok, detail = False, f"check error: {type(exc).__name__}: {str(exc)[:160]}"
    checks.append({"id": cid, "ok": bool(ok), "detail": str(detail)})


def _validate_scheduler_authority(state: Dict[str, Any]) -> tuple[bool, str]:
    """Require persisted scheduler ownership and its live lease/generation fence."""
    if not state:
        return False, "scheduling authority not initialised"
    cycle_status = state.get("active_cycle_status")
    if cycle_status == "UNKNOWN_RECOVERY":
        return False, "an interrupted cycle awaits operator recovery (UNKNOWN_RECOVERY)"
    if cycle_status == "DRAINING":
        return False, "scheduler cycle is draining after authority revocation"
    if cycle_status not in {"NO_ACTIVE_CYCLE", "HANDOFF_READY", "ACTIVE_CYCLE"}:
        return False, f"unknown scheduler cycle status: {cycle_status!r}"

    owner_id = state.get("owner_id")
    generation = state.get("generation")
    if not owner_id or generation is None:
        return False, "scheduling authority has no active owner/generation"

    if cycle_status == "ACTIVE_CYCLE":
        if state.get("cycle_owner") != owner_id or state.get("cycle_generation") != generation:
            return False, "active scheduler cycle owner/generation does not match current authority"
        cycle_lease_until = state.get("cycle_lease_until")
        if isinstance(cycle_lease_until, bool):
            return False, "active scheduler cycle has no valid lease"
        try:
            cycle_lease_until = float(cycle_lease_until)
        except (TypeError, ValueError):
            return False, "active scheduler cycle has no valid lease"
        if not math.isfinite(cycle_lease_until) or cycle_lease_until <= time.time():
            return False, "active scheduler cycle lease expired"

    try:
        from agent_core.scheduling_authority import assert_scheduling_authority

        assert_scheduling_authority(owner_id, generation)
    except Exception as exc:  # noqa: BLE001 - inability to prove authority blocks readiness
        return False, f"scheduling authority fence failed: {type(exc).__name__}"

    return True, (
        f"mode={state.get('mode')} generation={generation} "
        f"cycle={state.get('active_cycle_status')}; owner lease valid"
    )


def _latest_summary() -> Dict[str, Any]:
    import json

    from database import get_db
    from finance.reconciliation_state import primary_wallet

    primary = primary_wallet()
    with get_db() as conn:
        if primary:
            row = conn.execute(
                "SELECT summary_json FROM onchain_reconciliation_runs WHERE wallet = ? ORDER BY created_at DESC LIMIT 1",
                (primary,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT summary_json FROM onchain_reconciliation_runs ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
    return json.loads(row[0]) if row else {}


def evaluate_controlled_mainnet(signer_health: Callable[[], Dict[str, Any]] = None) -> Dict[str, Any]:
    from config import config

    checks: List[Dict[str, Any]] = []

    def reconciliation():
        from finance.reconciliation_state import RECONCILED, current_state

        st = current_state()
        return st["status"] == RECONCILED, f"{st['status']} ({st.get('reason', '')})"

    def signer():
        if signer_health is not None:
            h = signer_health()
        else:
            from security.remote_signer import RemoteSignerClient

            h = RemoteSignerClient().health()
        if h.get("gate") != "OPEN":
            return False, f"signer gate CLOSED: {h.get('reasons')}"
        if h.get("network") != getattr(config, "NETWORK", ""):
            return False, f"signer network {h.get('network')!r} != agent network {config.NETWORK!r}"
        return True, "signer healthy: policy valid, replay storage, ACL, auth, multisig, signing_enabled"

    def multisig():
        from security.multisig import is_multisig_enabled

        return is_multisig_enabled(), "MT_OPERATOR_PUBKEYS + MT_MULTISIG_REQUIRED>=2 (agent side)"

    def spend_caps():
        vals = (
            config.PER_TX_LIMIT_USD,
            config.HOURLY_LIMIT_USD,
            config.DAILY_LIMIT_USD,
            getattr(config, "MAINNET_CONTROLLED_MAX_DAILY_USD", 0.0) or 0.0,
        )
        if any(isinstance(v, bool) for v in vals):
            return False, "spend caps must be numeric, not bool"
        per_tx, hourly, daily, ceiling = (float(v) for v in vals)
        if not all(math.isfinite(v) for v in (per_tx, hourly, daily, ceiling)):
            return False, "spend caps must be finite"
        if ceiling <= 0:
            return False, "MAINNET_CONTROLLED_MAX_DAILY_USD not set by the operator"
        ok = 0 < per_tx <= hourly <= daily <= ceiling
        return ok, f"per_tx={per_tx} hourly={hourly} daily={daily} ceiling={ceiling} (need 0<per_tx<=hourly<=daily<=ceiling)"

    def reserve():
        raw_res = getattr(config, "GAS_MIN_RESERVE_SOL", 0.0) or 0.0
        if isinstance(raw_res, bool):
            return False, "GAS_MIN_RESERVE_SOL must be numeric, not bool"
        reserve_sol = float(raw_res)
        if not math.isfinite(reserve_sol) or reserve_sol <= 0:
            return False, "GAS_MIN_RESERVE_SOL must be finite and > 0"
        lam = (_latest_summary().get("balance") or {}).get("onchain_now_lamports")
        if lam is None:
            return False, "on-chain SOL balance unknown"
        return lam >= int(reserve_sol * 1e9), f"on-chain {lam / 1e9:.9f} SOL vs reserve {reserve_sol} SOL"

    def accounting():
        from database import get_db

        problems = []
        with get_db() as conn:
            def count(sql):
                # A failed query is UNKNOWN accounting state, not zero in-flight
                # operations. Let the outer readiness check fail closed.
                try:
                    row = conn.execute(sql).fetchone()
                except Exception as exc:  # noqa: BLE001 - fail closed on schema/DB errors
                    raise RuntimeError(
                        f"financial accounting query failed ({type(exc).__name__})"
                    ) from exc
                if row is None or row[0] is None:
                    raise RuntimeError("financial accounting query returned no count")
                return int(row[0])
            n = count("SELECT COUNT(*) FROM signer_operations WHERE state IN ('UNKNOWN', 'PREPARED')")
            if n:
                problems.append(f"{n} signer operation(s) UNKNOWN/in-flight")
            n = count("SELECT COUNT(*) FROM trade_proposals WHERE status = 'SUBMITTED'")
            if n:
                problems.append(f"{n} trade(s) SUBMITTED without settled outcome")
            n = count("SELECT COUNT(*) FROM transactions WHERE status = 'SUBMITTED' OR status_onchain IN ('SUBMITTED', 'INDETERMINATE_RECONCILIATION_REQUIRED')")
            if n:
                problems.append(f"{n} transfer(s) in flight / indeterminate")
            n = count("SELECT COUNT(*) FROM invoice_payments WHERE reconciliation_status = 'UNALLOCATED'")
            if n:
                problems.append(f"{n} payment(s) UNALLOCATED and awaiting invoice reconciliation")
            n = count(
                """SELECT COUNT(*) FROM invoice_payments
                   WHERE reconciliation_status = 'ERROR'
                     AND slot IS NOT NULL
                     AND COALESCE(amount_base_units, 0) > 0
                     AND error_code IN ('UNDERPAID', 'OVERPAID', 'LATE_PAYMENT')"""
            )
            if n:
                problems.append(f"{n} finalized treasury payment(s) have unresolved amount/expiry errors")
            n = count("SELECT COUNT(*) FROM treasury_allocations WHERE id = 'default_treasury' AND unallocated_onchain_funds_bu > 0")
            if n:
                problems.append("unallocated treasury funds remain outside reconciled revenue")
        return not problems, "; ".join(problems) or "no financial UNKNOWN or in-flight operation"

    def scheduler():
        from agent_core.scheduling_authority import get_authority_state

        return _validate_scheduler_authority(get_authority_state())

    def self_coding():
        return not bool(getattr(config, "SELF_CODING_ENABLED", False)), "SELF_CODING_ENABLED must be false"

    def llm():
        provider = str(getattr(config, "LLM_PROVIDER", "mock") or "mock").lower()
        return provider in ("ollama", "mock"), f"LLM_PROVIDER={provider} (local only)"

    def network():
        from security.network import is_allowed_mainnet_rpc, is_mainnet, redact_rpc_url

        rpc_url = str(getattr(config, "SOLANA_RPC_URL", "") or "")
        if not is_mainnet(config.NETWORK, rpc_url):
            return False, f"NETWORK={config.NETWORK} is not Mainnet"
        allowed = is_allowed_mainnet_rpc(rpc_url)
        return (
            allowed,
            f"NETWORK={config.NETWORK}; RPC={redact_rpc_url(rpc_url)}; allowlisted={allowed}",
        )

    for cid, fn in (("network_is_mainnet", network), ("reconciliation_fresh_reconciled", reconciliation),
                    ("signer_healthy", signer), ("multisig_configured", multisig), ("spend_caps_valid", spend_caps),
                    ("reserve_min_valid", reserve), ("accounting_no_unknown", accounting),
                    ("scheduler_singleton_valid", scheduler), ("self_coding_off", self_coding), ("llm_local", llm)):
        _check(checks, cid, fn)
    return {"ready": all(c["ok"] for c in checks), "checks": checks, "evaluated_at": time.time()}


def cached_controlled_mainnet() -> Dict[str, Any]:
    """Compatibility wrapper; re-evaluate every time before Mainnet use.

    A cached PASS can become unsafe as soon as a signer operation becomes
    UNKNOWN or reconciliation becomes stale. Freshness takes precedence over
    the small cost of repeating these checks.
    """
    return evaluate_controlled_mainnet()


__all__ = ["evaluate_controlled_mainnet", "cached_controlled_mainnet"]
