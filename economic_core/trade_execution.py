"""
economic_core/trade_execution.py — Phase M2.5-B2: REAL on-chain execution.

Separation of concerns (never touch the stage-only engine):
  - economic_core/trading_engine.py  = PROPOSAL ONLY (PENDING_APPROVAL).
  - economic_core/trade_execution.py = EXECUTION ONLY (this file, Jupiter V6).

SAFETY CONTRACT (fail-closed):
  - TRADING_AUTO_EXECUTE must be explicitly true;
  - FINANCE_BACKEND must be the real-money adapter (solana_adapter);
  - only proposals in READY status (human-approved) are executed;
  - amount_usdc capped at TRADING_MAX_PROPOSE_USDC (re-checked);
  - every execution (ok or failed) is hash-chained via log_audit;
  - the safe wrapper never raises (the autonomy loop must survive).
"""
from __future__ import annotations


from config import config
from database import get_db, log_audit
from typing import Any, Dict

#: After this many consecutive execution failures a READY proposal is
#: moved to QUARANTINED so the loop stops hammering a dead quote every
#: cycle. Terminal failures (invalid mint) fail immediately instead.
MAX_EXEC_FAILURES = 3


def _record_exec_failure(proposal_id: str, error: str) -> int:
    """Bump the exec-fail counter in proposal metadata.

    Returns the new count. At MAX_EXEC_FAILURES the proposal is moved
    to QUARANTINED (never selected again) with an audit trail.
    """
    import json

    from economic_core.trading_engine import _ensure_table

    _ensure_table()
    with get_db() as conn:
        row = conn.execute(
            "SELECT metadata FROM trade_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
        try:
            meta = json.loads(row[0]) if row and row[0] else {}
        except Exception:  # noqa: BLE001 - corrupt metadata starts fresh
            meta = {}
        count = int(meta.get("exec_fail_count", 0) or 0) + 1
        meta["exec_fail_count"] = count
        meta["last_exec_error"] = error[:200]
        conn.execute(
            "UPDATE trade_proposals SET metadata = ? WHERE id = ?",
            (json.dumps(meta), proposal_id),
        )
        conn.commit()
    if count >= MAX_EXEC_FAILURES:
        try:
            from economic_core.trading_engine import _transition_proposal

            _transition_proposal(proposal_id, "QUARANTINED")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        log_audit(
            "TRADE_EXEC_QUARANTINED",
            "ERROR",
            f"[M2.5-B2] Trade {proposal_id} QUARANTINED after "
            f"{count} exec failures (last: {error[:120]}).",
            details={"proposal_id": proposal_id, "fail_count": count},
        )
    return count


# ── Money-integrity state helpers (Block 1, 2026-10-02) ──────────────────────
# READY --claim--> SUBMITTED --ok--> EXECUTED (broadcast accepted; NOT proof of
# on-chain confirmation: only the on-chain reconciliation can say CONFIRMED).
# SUBMITTED --pre-broadcast failure--> READY (retry/quarantine logic unchanged).
# SUBMITTED --ambiguous failure--> stays SUBMITTED, reconciliation=UNKNOWN_ONCHAIN
# (the signed tx may have landed: never retried automatically).

#: Error texts raised AFTER the transaction was signed / handed to the network.
_AMBIGUOUS_MARKERS = ("broadcast", "jito")


def _is_ambiguous(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in _AMBIGUOUS_MARKERS)


def _load_meta(conn, proposal_id: str) -> Dict[str, Any]:
    import json

    row = conn.execute("SELECT metadata FROM trade_proposals WHERE id = ?", (proposal_id,)).fetchone()
    try:
        return json.loads(row[0]) if row and row[0] else {}
    except Exception:  # noqa: BLE001 - corrupt metadata starts fresh
        return {}


class TradeWindowBlocked(Exception):
    """MED-2: the BUY does not fit the hourly/daily USD spend windows."""


def _claim_for_execution(proposal_id: str, spend_value=None, agent_id: str = "") -> bool:
    """Atomic READY -> SUBMITTED compare-and-swap, persisted BEFORE any Jupiter
    call. Exactly one caller can win. Any DB error => NOT claimed (fail-closed).
    With a BUY's spend_value, the USD windows are re-read under the write lock
    and the valued spend is recorded; TradeWindowBlocked when it does not fit."""
    import json
    import time as _time

    try:
        from economic_core.trading_engine import _ensure_table

        _ensure_table()
        with get_db() as conn:
            if spend_value is not None:
                conn.isolation_level = None
                conn.execute("BEGIN IMMEDIATE")
            meta = _load_meta(conn, proposal_id)
            if meta.get("status_onchain") in ("PREPARED", "SUBMITTED"):
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                return False
            if spend_value is not None:
                from guardrails import guardrails

                reason = guardrails.spend_cap_violation(
                    spend_value.base_units / 10 ** spend_value.decimals, "SOL_TRANSFER",
                    agent_id, value=spend_value, conn=conn, token="SOL")
                if reason:
                    conn.execute("ROLLBACK")
                    raise TradeWindowBlocked(reason)
                meta["spend_usd_micros"] = spend_value.usd_micros
            meta["status_onchain"] = "PREPARED"
            meta["claimed_at"] = _time.time()
            cur = conn.execute(
                "UPDATE trade_proposals SET status = 'SUBMITTED', metadata = ? "
                "WHERE id = ? AND status = 'READY'",
                (json.dumps(meta), proposal_id),
            )
            conn.commit()
            return cur.rowcount == 1
    except TradeWindowBlocked:
        raise
    except Exception as exc:  # noqa: BLE001 - storage failure blocks execution
        log_audit(
            "TRADE_EXEC_CLAIM_ERROR",
            "ERROR",
            f"[B1] Trade {proposal_id} NOT executed: idempotency claim failed ({exc}).",
            details={"proposal_id": proposal_id},
        )
        return False


def _settle_claim(proposal_id: str, new_status: str, **meta_updates: Any) -> bool:
    """SUBMITTED -> new_status, merging metadata. Returns False if the row was
    not in SUBMITTED (the caller then logs; nothing is re-executed)."""
    import json

    try:
        with get_db() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except Exception as _exc:
                import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
            meta = _load_meta(conn, proposal_id)
            meta.update(meta_updates)
            cur = conn.execute(
                "UPDATE trade_proposals SET status = ?, metadata = ? WHERE id = ? AND status = 'SUBMITTED'",
                (new_status, json.dumps(meta), proposal_id),
            )
            conn.commit()
            return cur.rowcount == 1
    except Exception as exc:  # noqa: BLE001
        log_audit(
            "TRADE_EXEC_SETTLE_ERROR",
            "ERROR",
            f"[B1] Trade {proposal_id}: could not record {new_status} ({exc}); reconcile on-chain.",
            details={"proposal_id": proposal_id, "target_status": new_status},
        )
        return False


def _release_claim(proposal_id: str, error: str) -> None:
    """Pre-broadcast failure: nothing reached the network, return to READY so
    the existing retry / quarantine / terminal logic applies unchanged."""
    _settle_claim(proposal_id, "READY", status_onchain="NOT_SENT", last_exec_error=error[:200])


def _mark_unknown(proposal_id: str, error: str) -> None:
    """Ambiguous failure: the signed tx may be on-chain. Keep SUBMITTED (blocks
    any replay) and flag for on-chain reconciliation; never auto-retry."""
    import json

    try:
        with get_db() as conn:
            meta = _load_meta(conn, proposal_id)
            meta["reconciliation"] = "UNKNOWN_ONCHAIN"
            meta["last_exec_error"] = error[:200]
            conn.execute("UPDATE trade_proposals SET metadata = ? WHERE id = ? AND status = 'SUBMITTED'",
                         (json.dumps(meta), proposal_id))
            conn.commit()
    except Exception as _e:  # noqa: BLE001 - status stays SUBMITTED either way
        import logging
        logging.getLogger("conway_debt").warning("Failed updating UNKNOWN_ONCHAIN metadata for %s: %s", proposal_id, _e)
    log_audit(
        "TRADE_EXEC_UNKNOWN_ONCHAIN",
        "ERROR",
        f"[B1] Trade {proposal_id} outcome UNKNOWN after signing ({error[:120]}). "
        "Not retried; requires on-chain reconciliation.",
        details={"proposal_id": proposal_id},
    )


def execute_trade_swap(proposal: Dict[str, Any], signer) -> Dict[str, Any]:
    """Execute one READY BUY_MEMECOIN proposal via Jupiter V6 (USDC -> mint).

    Returns {"ok": True, "txid": ...} or {"ok": False, "reason": ...,
    "terminal": bool}. Raises RuntimeError only on programmer errors
    (missing proposal data).
    """
    from finance.jupiter_swap import JupiterSwapError, JupiterNoRouteError, execute_jupiter_swap_generic

    if not isinstance(proposal, dict):
        raise RuntimeError("invalid proposal data: id/mint/amount_usdc required")
    proposal_id = proposal.get("id")
    mint = proposal.get("mint")
    try:
        import math as _math
        raw_amt = proposal.get("amount_usdc", 0)
        if isinstance(raw_amt, bool):
            amount_usdc = 0.0
        else:
            amount_usdc = float(raw_amt or 0)
            if not _math.isfinite(amount_usdc):
                amount_usdc = 0.0
    except (TypeError, ValueError):
        amount_usdc = 0.0

    if not proposal_id or not mint or amount_usdc <= 0:
        raise RuntimeError("invalid proposal data: id/mint/amount_usdc required")

    # TERMINAL: corrupt mint stored before the format gate existed — fail
    # it immediately instead of burning an RPC call every cycle forever.
    from economic_core.trading_engine import _is_valid_mint

    if not _is_valid_mint(str(mint)):
        try:
            from economic_core.trading_engine import _transition_proposal
            _transition_proposal(str(proposal_id), "FAILED")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        log_audit(
            "TRADE_EXEC_INVALID_MINT",
            "ERROR",
            f"[M2.5-B2] Trade {proposal_id} FAILED: invalid mint format "
            f"{str(mint)[:20]}... (quarantined, never retries).",
            details={"proposal_id": proposal_id, "mint": mint},
        )
        return {"ok": False, "reason": "invalid mint format (quarantined)",
                "terminal": True}

    # Buy cap vs. sell exits (forensic 2026-09-19). TRADING_MAX_PROPOSE_USDC is a
    # SPEND cap: it bounds how much USDC a BUY may consume. It used to be applied
    # to a FULL-POSITION SELL as well, which rejected every exit whose position
    # had grown past the cap (live DB: 14 REJECTED sells on a ~$0.68/$0.89
    # position against cap 0.50) while the position monitor re-staged the same
    # sale every cycle — the agent could never exit that position at all.
    # A sell RETURNS USDC, so the spend cap does not apply to it; the sale size
    # is bounded by the real token balance read at execution time.
    try:
        _action_pre = str((proposal or {}).get("action", "BUY_MEMECOIN") or "BUY_MEMECOIN")
    except Exception:
        _action_pre = "BUY_MEMECOIN"

    # Micro-Capital Mode hard reject checks
    if getattr(config, "MICRO_CAPITAL_MODE", False):
        try:
            from finance import get_finance_adapter
            adapter = get_finance_adapter()
            if getattr(adapter, "is_real_money", False) and hasattr(adapter, "get_usdc_balance"):
                live_usdc = float(adapter.get_usdc_balance() or 0.0)
                live_sol = float(adapter.get_sol_balance() or 0.0)
                op_reserve = float(getattr(config, "MIN_OPERATING_RESERVE_USDC", 0.05))
                gas_reserve = float(getattr(config, "GAS_RESERVE_SOL", 0.005))
                available_usdc = max(0.0, live_usdc - op_reserve)
                
                if _action_pre != "SELL_TOKEN" and amount_usdc > available_usdc:
                    try:
                        from economic_core.trading_engine import _transition_proposal
                        _transition_proposal(str(proposal_id), "REJECTED")
                    except Exception as _e:
                        import logging
                        logging.getLogger("conway_debt").warning("Failed rejecting insufficient USDC trade %s: %s", proposal_id, _e)
                    log_audit(
                        "TRADE_EXEC_MICRO_CAPITAL_REJECT",
                        "WARN",
                        f"[M2.5-B2] Trade {proposal_id} HARD REJECT: {amount_usdc} USDC > {available_usdc} available (live={live_usdc}, reserve={op_reserve}).",
                        details={"proposal_id": proposal_id, "amount": amount_usdc, "available_usdc": available_usdc},
                    )
                    return {"ok": False, "reason": "micro-capital hard reject (insufficient USDC)"}
                
                if live_sol < gas_reserve:
                    try:
                        from economic_core.trading_engine import _transition_proposal
                        _transition_proposal(str(proposal_id), "REJECTED")
                    except Exception as _e:
                        import logging
                        logging.getLogger("conway_debt").warning("Failed rejecting low-SOL trade %s: %s", proposal_id, _e)
                    log_audit(
                        "TRADE_EXEC_MICRO_CAPITAL_REJECT",
                        "WARN",
                        f"[M2.5-B2] Trade {proposal_id} HARD REJECT: {live_sol} SOL < {gas_reserve} gas reserve.",
                        details={"proposal_id": proposal_id, "live_sol": live_sol, "gas_reserve": gas_reserve},
                    )
                    return {"ok": False, "reason": "micro-capital hard reject (insufficient SOL gas reserve)"}
        except Exception as e:
            import logging; logging.getLogger("conway_debt").error(f"Micro-capital check error: {e}")

    cap = float(getattr(config, "TRADING_MAX_PROPOSE_USDC", 0.25))  # 0 = block, not default
    if _action_pre != "SELL_TOKEN" and amount_usdc > cap:
        try:
            from economic_core.trading_engine import _transition_proposal
            _transition_proposal(str(proposal_id), "REJECTED")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        log_audit(
            "TRADE_EXEC_BLOCKED_OVER_CAP",
            "WARN",
            f"[M2.5-B2] Trade {proposal_id} blocked and rejected: {amount_usdc} > cap {cap}.",
            details={"proposal_id": proposal_id, "amount_usdc": amount_usdc, "cap": cap},
        )
        return {"ok": False, "reason": f"amount {amount_usdc} exceeds cap {cap}"}

    # SELL_TOKEN dust floor in USDC (Phase 4 fix — first consumer of TRADING_MIN_SELL_USDC).
    # A SELL whose estimated amount_usdc is below the floor cannot recover its own
    # execution costs (Jupiter quote + broadcast fee) and must not be staged.
    # This guard runs at the execution boundary so it catches proposals that passed
    # position_monitor's SOL floor but whose USDC conversion has fallen below threshold.
    # Only applies to SELL_TOKEN; BUY proposals are bounded by TRADING_MAX_PROPOSE_USDC above.
    if _action_pre == "SELL_TOKEN" and amount_usdc > 0:
        min_sell_usdc = float(getattr(config, "TRADING_MIN_SELL_USDC", 0.50) or 0.50)
        if amount_usdc < min_sell_usdc:
            try:
                from economic_core.trading_engine import _transition_proposal
                _transition_proposal(str(proposal_id), "REJECTED")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            log_audit(
                "TRADE_EXEC_SELL_BELOW_USDC_FLOOR",
                "WARN",
                f"[M2.5-B2] Sell {proposal_id} rejected: {amount_usdc:.4f} USDC "
                f"< dust floor {min_sell_usdc:.4f} USDC (exit cost would exceed value).",
                details={"proposal_id": proposal_id, "amount_usdc": amount_usdc,
                         "min_sell_usdc": min_sell_usdc},
            )
            return {"ok": False, "reason": f"sell amount {amount_usdc} below USDC dust floor {min_sell_usdc}"}

    # Fail-closed: never execute a real trade while the mainnet gate is closed.

    # Audit-driven hardening — trade_execution is a REAL money path on mainnet.
    # Units: amount_usdc is a USD notional. A BUY spends SOL: size it ONCE, in
    # lamports rounded UP, from ONE strict quote, and value exactly that spend
    # (SpendValue) for the multisig threshold; the swap below uses the same
    # lamports. A SELL spends the token, which has no trusted USD valuation:
    # it passes the multisig gate only while multisig is off (value=None).
    # Replay first: a proposal that is not READY in the DB (SUBMITTED = claimed /
    # ambiguous outcome, EXECUTED, ...) is never valued or re-executed, and must
    # be reported as replay_prevented (the scheduler maps that to "do not retry").
    try:
        from economic_core.trading_engine import _ensure_table

        _ensure_table()
        with get_db() as conn:
            _row = conn.execute("SELECT status, agent_id FROM trade_proposals WHERE id = ?",
                                (str(proposal_id),)).fetchone()
        _db_status = _row[0] if _row else None
        _db_agent = str(_row[1] or "") if _row else ""
    except Exception:  # noqa: BLE001 - unreadable state never executes
        _db_status = None
        _db_agent = ""
    if _db_status != "READY":
        return {"ok": False, "reason": "replay_prevented"}

    buy_lamports = 0
    spend_value = None
    if _action_pre != "SELL_TOKEN":
        from economic_core.sol_price import get_sol_spend_quote
        from finance.spend_valuation import ValuationError, ceil_base_units, value_lamports
        try:
            quote = get_sol_spend_quote()
            if not quote:
                raise ValuationError("no fresh SOL quote")
            buy_lamports = ceil_base_units(float(amount_usdc) / float(quote["price"]), 9)
            spend_value = value_lamports(buy_lamports, quote=quote)
        except (ValuationError, KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            log_audit(
                "TRADE_EXEC_GATE_BLOCKED", "WARN",
                f"[M2.5-B2] Trade {proposal_id} blocked: SOL spend cannot be valued ({exc}).",
                details={"proposal_id": proposal_id, "mint": mint},
            )
            return {"ok": False, "reason": f"buy_aborted: SOL price unknown ({exc})"}

    try:
        from security.mainnet_gate import assert_mainnet_ready
        from security.multisig import require_multisig

        assert_mainnet_ready()
        require_multisig(str(proposal_id), spend_value)
    except Exception as exc:  # noqa: BLE001 - gate failures must block, not crash
        log_audit(
            "TRADE_EXEC_GATE_BLOCKED",
            "WARN",
            f"[M2.5-B2] Trade {proposal_id} blocked by gate: {exc}",
            details={"proposal_id": proposal_id, "mint": mint},
        )
        return {"ok": False, "reason": f"gate blocked: {exc}"}

    try:
        wallet_pubkey = str(signer.get_public_key())
    except Exception:
        wallet_pubkey = ""

    # --- IDEMPOTENCY GATE (Block 1): atomic READY -> SUBMITTED claim persisted
    # BEFORE any Jupiter RPC. It used to be SELECT + unconditional UPDATE with
    # the error swallowed: two workers could both pass, and a DB failure let the
    # swap run with no PREPARED record at all (fail-open).
    try:
        _claimed = _claim_for_execution(str(proposal_id), spend_value, _db_agent)
    except TradeWindowBlocked as exc:
        # MED-2: stays READY; it may run once the window has room again.
        log_audit(
            "TRADE_EXEC_GATE_BLOCKED", "WARN",
            f"[M2.5-B2] Trade {proposal_id} blocked by spend window: {exc}",
            details={"proposal_id": proposal_id, "mint": mint, "agent_id": _db_agent},
        )
        return {"ok": False, "reason": f"spend window: {exc}"}
    if not _claimed:
        return {"ok": False, "reason": "replay_prevented"}

    try:
        _sell_action = str((proposal or {}).get("action", "BUY_MEMECOIN"))
    except Exception:
        _sell_action = "BUY_MEMECOIN"
    try:
        _swap_txid = None
        if _sell_action == "SELL_TOKEN":
            from finance.jupiter_swap import execute_jupiter_sell
            from skills.memecoins.real_risk import fetch_mint_facts

            facts = fetch_mint_facts(str(mint))
            if not facts.get("ok"):
                # A mint whose facts are unreadable will not become readable on
                # the next cycle: this abort used to return WITHOUT recording
                # anything, so it re-ran forever (live DB: 12 FAILED sells on the
                # same dust mint in 24h). Cool the mint down and mark the
                # proposal FAILED so it is never re-selected.
                try:
                    from economic_core.trading_engine import record_mint_failure
                    record_mint_failure(str(mint), "sell_aborted: mint facts unreadable")
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
                _release_claim(str(proposal_id), "sell_aborted: mint facts unreadable")  # nothing sent
                try:
                    from economic_core.trading_engine import _transition_proposal
                    _transition_proposal(str(proposal_id), "FAILED")
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
                log_audit(
                    "TRADE_EXEC_FAILED",
                    "ERROR",
                    f"[M2.5-B2] Trade {proposal_id} sell aborted: mint facts "
                    f"unreadable ({str(mint)[:20]}...) — mint cooled down, proposal FAILED.",
                    details={"proposal_id": proposal_id, "mint": mint,
                             "reason": "mint facts unreadable"},
                )
                return {"ok": False, "reason": "sell_aborted: mint facts unreadable"}
            _px = float((proposal or {}).get("price_usd", 0) or 0)
            if _px <= 0:
                # UNKNOWN price never becomes a size: amount/1e-9 would sell
                # an arbitrary token quantity.
                _release_claim(str(proposal_id), "sell_aborted: token price unknown")  # nothing sent
                return {"ok": False, "reason": "sell_aborted: token price unknown"}
            _tokens = float(amount_usdc) / _px
            _swap_txid = execute_jupiter_sell(
                str(mint), _tokens,
                int(facts.get("decimals", 6)), wallet_pubkey, signer,
            )
        else:
            # Sized before the gate from one strict quote (see above); the
            # multisig decision covered exactly these lamports.
            amount_sol = buy_lamports / 10**9
            _swap_txid = execute_jupiter_swap_generic(
                amount_sol, str(mint), wallet_pubkey, signer
            )
        txid = _swap_txid
    except JupiterNoRouteError as exc:
        # Quote phase: nothing was signed or sent -> release the claim first.
        _release_claim(str(proposal_id), str(exc))
        # Block 1: was `action` (undefined -> NameError escaped this handler and
        # left the proposal stuck in SUBMITTED with no FAILED/writeoff record).
        if _sell_action == "SELL_TOKEN":
            log_audit(
                "TRADE_DEAD_WRITEOFF",
                "WARNING",
                f"[SURVIVAL-3] Trade {proposal_id} aborted: NO ROUTES FOUND for mint {str(mint)[:12]}... "
                f"Token has lost all liquidity. Writing off position as DEAD.",
                details={"proposal_id": proposal_id, "mint": mint, "error": str(exc)[:300]},
            )
            try:
                from economic_core.trading_engine import _transition_proposal, record_mint_failure
                _transition_proposal(str(proposal_id), "DEAD_TOKEN_WRITEOFF")
                record_mint_failure(str(mint), "dead_token_writeoff: no routes found")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").warning(
                    "[DEAD_WRITEOFF] Failed to persist writeoff state for proposal %s: %s",
                    proposal_id, _e
                )
            return {"ok": False, "reason": "dead_token_writeoff", "terminal": True}
        else:
            log_audit(
                "TRADE_EXEC_FAILED",
                "ERROR",
                f"[M2.5-B2] Trade {proposal_id} Jupiter swap failed (No Route): {exc}",
                details={"proposal_id": proposal_id, "mint": mint, "error": str(exc)[:300]},
            )
            fail_count = _record_exec_failure(str(proposal_id), str(exc)[:200])
            try:
                from economic_core.trading_engine import record_mint_failure
                record_mint_failure(str(mint), f"jupiter swap failed: {str(exc)[:200]}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").warning(
                    "[NO_ROUTE] Failed to record mint failure for mint %s: %s",
                    str(mint)[:12], _e
                )
            return {"ok": False, "reason": str(exc)[:300], "fail_count": fail_count}
    except JupiterSwapError as exc:
        if _is_ambiguous(exc):
            # Failed at/after broadcast: the swap may have landed. Never retry.
            _mark_unknown(str(proposal_id), str(exc))
            return {"ok": False, "reason": str(exc)[:300], "outcome": "UNKNOWN_ONCHAIN"}
        _release_claim(str(proposal_id), str(exc))
        log_audit(
            "TRADE_EXEC_FAILED",
            "ERROR",
            f"[M2.5-B2] Trade {proposal_id} Jupiter swap failed: {exc}",
            details={"proposal_id": proposal_id, "mint": mint, "error":
                     str(exc)[:300]},
        )
        fail_count = _record_exec_failure(str(proposal_id), str(exc)[:200])
        # Phase 38 — blacklist THIS mint from future proposals until cooldown
        # expires. Without this, run_propose_trade_safe re-scans the same
        # trending dead token every cycle and re-queues it for execute,
        # burning gas on repeat Jupiter 400s.
        try:
            from economic_core.trading_engine import record_mint_failure

            record_mint_failure(str(mint), f"jupiter swap failed: {str(exc)[:200]}")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return {"ok": False, "reason": str(exc)[:300],
                "fail_count": fail_count}
    except Exception as exc:  # noqa: BLE001 - execution must degrade gracefully
        # Unclassified error after the claim: we cannot prove nothing was sent,
        # so the outcome is UNKNOWN (never retried, reconciled on-chain).
        _mark_unknown(str(proposal_id), str(exc))
        try:
            from economic_core.trading_engine import record_mint_failure

            record_mint_failure(str(mint), f"exec error: {str(exc)[:200]}")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return {"ok": False, "reason": str(exc)[:300], "outcome": "UNKNOWN_ONCHAIN"}

    # Block 1: SUBMITTED -> EXECUTED with the txid persisted ON the proposal.
    # (_transition_proposal only accepts PENDING_APPROVAL/READY, so this flip
    # silently failed for every trade and the txid lived only in audit_logs.)
    # EXECUTED = broadcast accepted; on-chain confirmation is the reconciler's job.
    if not _settle_claim(str(proposal_id), "EXECUTED", status_onchain="SUBMITTED", txid=str(txid or "")):
        log_audit(
            "TRADE_EXEC_STATUS_FLIP_FAILED",
            "WARN",
            f"[B1] Trade {proposal_id} broadcast ok but EXECUTED could not be recorded; "
            "row stays SUBMITTED (replay blocked) - reconcile on-chain.",
            details={"proposal_id": proposal_id, "txid": txid},
        )

    log_audit(
        "TRADE_EXECUTED",
        "INFO",
        f"[M2.5-B2] Trade {proposal_id} EXECUTED: {amount_usdc} USDC TXID: {str(txid)[:16]}...",
        details={"proposal_id": proposal_id, "mint": mint,
                  "amount_usdc": amount_usdc, "txid": txid},
    )
    return {"ok": True, "txid": txid, "proposal_id": proposal_id,
            "mint": mint, "amount_usdc": amount_usdc}



def run_auto_execute_trades_safe(agent_id: str) -> Dict[str, Any]:
    """Execute all READY proposals (TRADING_AUTO_EXECUTE=true). Never raises."""
    from finance import get_finance_adapter

    results: Dict[str, Any] = {"executed": [], "failed": [], "skipped": []}
    try:
        if not bool(getattr(config, "TRADING_AUTO_EXECUTE", False)):
            results["skipped"].append({"reason": "TRADING_AUTO_EXECUTE=false"})
            return results

        adapter = get_finance_adapter()
        if not getattr(adapter, "is_real_money", False):
            results["skipped"].append({"reason": "not real money backend"})
            return results

        from economic_core.trading_engine import list_proposals
        ready = [p for p in list_proposals(agent_id, status="READY")
                 if p.get("status") == "READY"]
        signer = getattr(adapter, "key_manager", None)
        if signer is None:
            results["skipped"].append({"reason": "no signer on adapter"})
            return results

        for proposal in ready:
            try:
                out = execute_trade_swap(proposal, signer)
                if out.get("ok"):
                    results["executed"].append(out)
                else:
                    results["failed"].append(
                        {"proposal_id": proposal.get("id"),
                         "reason": out.get("reason")})
            except Exception as exc:  # noqa: BLE001 - one bad proposal never stops batch
                results["failed"].append(
                    {"proposal_id": proposal.get("id"), "reason": str(exc)[:200]})

        log_audit(
            "TRADE_AUTO_EXECUTE_BATCH",
            "INFO",
            f"[M2.5-B2] Auto-executed {len(results['executed'])} trades, "
            f"{len(results['failed'])} failed.",
            details={"agent_id": agent_id, "executed": len(results["executed"]),
                      "failed": len(results["failed"])},
        )
    except Exception as exc:  # noqa: BLE001 - the loop must survive
        results["skipped"].append({"reason": str(exc)[:200]})
    return results
__all__ = [
    "execute_trade_swap",
    "run_auto_execute_trades_safe",
]
