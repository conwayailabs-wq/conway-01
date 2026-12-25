import hashlib
import time
import uuid
from typing import Dict, Any, Tuple, Optional
from config import config
from database import init_db, get_agent_state, update_agent_state, log_audit, save_transaction, get_db
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from finance import get_finance_adapter

#: Signer-boundary states (finance.signing) after which a failed send is
#: AMBIGUOUS: the transaction may have been signed and may be on-chain.
AMBIGUOUS_SIGNER_STATES = frozenset({"PREPARED", "SIGNED", "BROADCAST", "UNKNOWN", "UNREADABLE"})


class SolanaAgentWallet:
    """
    Operator-facing wallet helper.

    Balances and signatures come from MockLedger in this phase.
    Private seed material never leaves this class / process memory.
    """

    def __init__(self):
        init_db()
        adapter = get_finance_adapter()
        # Legacy display address for default agent. On a real-money backend
        # (SolanaAdapter) this is the actual on-chain wallet public key — never
        # a placeholder, otherwise the dashboard pays a wallet that cannot sign.
        if adapter.is_real_money:
            try:
                self.public_key = str(adapter.key_manager.get_public_key())
            except Exception:
                self.public_key = ""
            self._private_key_bytes = b""
        else:
            self.public_key, self._private_key_bytes = self._initialize_mock_identity()
        state = get_agent_state()
        if not state.get("public_key"):
            update_agent_state({"public_key": self.public_key})

    def _initialize_mock_identity(self) -> Tuple[str, bytes]:
        """Deterministic mock identity. NOT an Ed25519 Solana keypair."""
        if config.SOLANA_PRIVATE_KEY:
            seed = hashlib.sha256(config.SOLANA_PRIVATE_KEY.encode()).digest()
        else:
            seed = hashlib.sha256(b"CONWAY_MOCK_LEDGER_SEED_2026").digest()
        adapter = get_finance_adapter()
        address = adapter.make_mock_wallet_address(DEFAULT_AGENT_ID, seed.hex())
        return address, seed

    def get_public_address(self, agent_id: Optional[str] = None) -> str:
        if agent_id:
            return get_agent(agent_id).get("public_key") or self.public_key
        return get_agent_state().get("public_key") or self.public_key

    def get_balance_snapshot(self, agent_id: Optional[str] = None) -> Dict[str, Any]:
        """Per-asset balances WITH provenance (L-6, 2026-10).

        {"SOL": {"value", "source", "persisted"}, "USDC": {...}, "observed_at"}
        `source` is "onchain" only for a read-only RPC reading taken now; a
        failed or invalid read is "unknown" with value None (the persisted DB
        figure is reported separately as history, never as the value). Mock
        ledger: source "mock_ledger", value = the ledger figure."""
        from finance.balances import read_onchain_balance

        adapter = get_finance_adapter()
        state = get_agent(agent_id) if agent_id else get_agent_state()
        snap: Dict[str, Any] = {"observed_at": time.time()}
        for asset, key, mock_default in (("SOL", "sol_balance", 2.50), ("USDC", "usdc_balance", 50.00)):
            if adapter.is_real_money:
                value, source = read_onchain_balance(adapter, asset)
                persisted = float(state.get(key, 0.0) or 0.0)
            else:
                value = persisted = float(state.get(key, mock_default))
                source = "mock_ledger"
            snap[asset] = {"value": value, "source": source, "persisted": persisted}
        return snap

    def get_balances(self, agent_id: Optional[str] = None) -> Tuple[float, float]:
        """Return (sol_balance, usdc_balance) for DISPLAY.

        Real-money: the on-chain reading when it succeeded, otherwise the
        persisted DB value (never $0 on transport failure, false-death guard).
        The figures may therefore be history: anything that decides (survival,
        spending) must use get_balance_snapshot and its per-asset `source`.
        """
        snap = self.get_balance_snapshot(agent_id)
        pick = [e["value"] if e["value"] is not None else e["persisted"] for e in (snap["SOL"], snap["USDC"])]
        return float(pick[0]), float(pick[1])

    def get_effective_balance(self, agent_id: Optional[str] = None) -> Dict[str, Any]:
        """Return effective economic balances for guardrails and budgeting.

        When the finance adapter is real-money (SolanaAdapter), the USDC
        figure is the read-only on-chain balance (DB fallback). With the mock
        ledger, values come from the local agents_store DB.
        """
        from finance.balances import merge_onchain_usdc
        db = get_agent(agent_id) if agent_id else get_agent_state()
        merged = merge_onchain_usdc(db, agent_id=agent_id)
        return {
            "usdc_balance": float(merged.get("usdc_balance", 50.00)),
            "sol_balance": float(merged.get("sol_balance", 2.50)),
            "total_spent": float(merged.get("total_spent") or 0.0),
            "total_revenue": float(merged.get("total_revenue") or 0.0),
            # L-6: "onchain" only when the USDC figure was read now; a failed
            # read keeps the persisted figure and says so ("persisted").
            "source": merged.get("usdc_balance_source", "onchain") if get_finance_adapter().is_real_money else "mock",
        }

    def stage_usdc_transfer(
        self,
        recipient: str,
        amount: float,
        task_step_id: str = "",
        agent_id: str = DEFAULT_AGENT_ID,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise ValueError("Amount must be numeric.")
        import math
        if math.isnan(amount) or math.isinf(amount):
            raise ValueError("Invalid amount (NaN or Inf).")
        if amount <= 0:
            raise ValueError("Amount must be greater than 0 USDC.")
        if round(amount, 6) != amount:
            raise ValueError("Invalid precision. USDC allows at most 6 decimal places.")

        try:
            from solders.pubkey import Pubkey
            Pubkey.from_string(recipient)
        except Exception:
            raise ValueError("Invalid recipient. Must be a valid Solana Base58 address.")

        adapter = get_finance_adapter()

        if idempotency_key:
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM transactions WHERE idempotency_key = ?", (idempotency_key,))
                row = cursor.fetchone()
                if row:
                    existing = dict(row)
                    if existing["recipient"] != recipient or existing["amount"] != amount:
                        raise ValueError("Idempotency conflict: same key with different parameters.")
                    return existing

        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        tx = {
            "id": tx_id,
            "tx_hash": f"mock_pending_{uuid.uuid4().hex[:20]}",
            "tx_type": "USDC_TRANSFER",
            "amount": amount,
            "recipient": recipient,
            "token": "USDC-MOCK",
            "status": "PENDING_APPROVAL" if (config.REQUIRE_HUMAN_APPROVAL and not getattr(config, "MAINNET_AUTOMATON_MODE", False)) else "READY",
            "timestamp": time.time(),
            "approved_by_human": False,
            "task_step_id": task_step_id,
            "locked_amount": amount,
            "agent_id": agent_id or DEFAULT_AGENT_ID,
            "idempotency_key": idempotency_key,
            "status_onchain": "PENDING",
        }
        save_transaction(tx)
        log_audit(
            log_type="FINANCIAL_STAGED",
            level="WARN" if config.REQUIRE_HUMAN_APPROVAL else "INFO",
            message=f"[MockLedger] Transaction of {amount} USDC-MOCK to {recipient[:12]}... awaiting approval.",
            details={"tx_id": tx_id, "amount": amount, "recipient": recipient, "agent_id": agent_id, "backend": adapter.kind.value},
        )
        return tx

    def stage_sol_transfer(
        self,
        recipient: str,
        amount: float,
        task_step_id: str = "",
        agent_id: str = DEFAULT_AGENT_ID,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Stage a native SOL transfer pending human approval."""
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise ValueError("Amount must be numeric.")
        import math
        if math.isnan(amount) or math.isinf(amount):
            raise ValueError("Invalid amount (NaN or Inf).")
        if amount <= 0:
            raise ValueError("Amount must be greater than 0 SOL.")
            
        try:
            from solders.pubkey import Pubkey
            Pubkey.from_string(recipient)
        except Exception:
            raise ValueError("Invalid recipient. Must be a valid Solana Base58 address.")

        adapter = get_finance_adapter()
        
        if idempotency_key:
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM transactions WHERE idempotency_key = ?", (idempotency_key,))
                row = cursor.fetchone()
                if row:
                    existing = dict(row)
                    if existing["recipient"] != recipient or existing["amount"] != amount:
                        raise ValueError("Idempotency conflict: same key with different parameters.")
                    return existing

        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        tx = {
            "id": tx_id,
            "tx_hash": f"mock_pending_{uuid.uuid4().hex[:20]}",
            "tx_type": "SOL_TRANSFER",
            "amount": amount,
            "recipient": recipient,
            "token": "SOL",
            "status": "PENDING_APPROVAL" if (config.REQUIRE_HUMAN_APPROVAL and not getattr(config, "MAINNET_AUTOMATON_MODE", False)) else "READY",
            "timestamp": time.time(),
            "approved_by_human": False,
            "task_step_id": task_step_id,
            "locked_amount": amount,
            "agent_id": agent_id or DEFAULT_AGENT_ID,
            "idempotency_key": idempotency_key,
            "status_onchain": "PENDING",
        }
        save_transaction(tx)
        log_audit(
            log_type="FINANCIAL_STAGED",
            level="WARN" if config.REQUIRE_HUMAN_APPROVAL else "INFO",
            message=f"[SOL_TRANSFER] Transaction of {amount} SOL to {recipient[:12]}... awaiting approval.",
            details={"tx_id": tx_id, "amount": amount, "recipient": recipient, "agent_id": agent_id, "backend": adapter.kind.value},
        )
        return tx

    def execute_approved_transaction(self, tx_id: str, *, source: str = "human") -> Dict[str, Any]:
        """Approve with compare-and-swap so two clicks cannot debit twice.

        ``source`` preserves audit integrity: "human" sets approved_by_human=1,
        anything else (e.g. "autonomous") leaves it 0. The dashboard surfaces
        this flag, so an autonomous execution must never look human-approved.
        """
        from guardrails import guardrails
        from chain.broadcast import confirm_transfer

        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError(f"Transaction {tx_id} not found.")
            tx = dict(row)

        if tx["status"] == "COMPLETED":
            return tx
        if tx["status"] not in ["PENDING_APPROVAL", "READY"]:
            raise ValueError(f"Transaction {tx_id} is not pending approval (current status: {tx['status']}).")

        locked = tx.get("locked_amount")
        amount = float(locked if locked is not None else tx["amount"])
        agent_id = tx.get("agent_id") or DEFAULT_AGENT_ID

        # H-1: the spend is valued ONCE, here, from the stored row (never from a
        # caller-supplied USD figure): SOL with a fresh quote, USDC at face for
        # the canonical mint. The same value feeds the caps, the in-lock
        # re-check, the multisig threshold and the reservation recorded below.
        from finance.spend_valuation import ValuationError, value_spend
        from security.multisig import is_multisig_enabled
        tx_type = tx.get("tx_type") or ""
        spend_value = None
        if not config.SIMULATION_MODE or is_multisig_enabled():
            try:
                spend_value = value_spend(tx_type, amount, token=tx.get("token"), mint=tx.get("mint"))
            except ValuationError as exc:
                log_audit("SPEND_VALUATION_BLOCKED", "ERROR",
                          f"Transaction {tx_id} blocked: it cannot be valued in USD ({exc}).",
                          details={"tx_id": tx_id, "tx_type": tx_type, "amount": amount})
                raise ValueError(f"Transaction blocked during approval: spend cannot be valued in USD "
                                 f"(fail-closed): {exc}") from exc

        is_safe, safety_msg = guardrails.validate_transaction_safety(
            amount, tx["recipient"], tx_type=tx_type, agent_id=agent_id,
            token=tx.get("token"), mint=tx.get("mint"), value=spend_value,
        )
        if not is_safe:
            raise ValueError(f"Transaction blocked during approval: {safety_msg}")

        # ── Phase 6: Mainnet gate + multisig (fail-closed, no-op on devnet) ──
        from security.mainnet_gate import assert_mainnet_ready
        assert_mainnet_ready()
        from security.multisig import require_multisig
        # Threshold on the USD VALUE; approvals stay bound to this row's exact
        # native amount (what the operators signed for tx_id).
        require_multisig(tx_id, spend_value, bound_amount=amount)

        # Block 1 closure: an OWNER_PROFIT_WITHDRAWAL (even one staged earlier
        # and approved now, or picked up by the auto-executor) is broadcast on
        # real money ONLY when the on-chain reconciliation says profit exists.
        if (tx.get("tx_type") or "") == "OWNER_PROFIT_WITHDRAWAL":
            from finance.reconciliation_state import ProfitWithdrawalBlocked, profit_gate_for_real_money

            _blocked = profit_gate_for_real_money(amount)
            if _blocked:
                log_audit("PROFIT_WITHDRAWAL_BLOCKED_UNRECONCILED", "INFO", _blocked,
                          details={"tx_id": tx_id, "amount": amount})
                raise ProfitWithdrawalBlocked(_blocked)

        gas_fee_sol = 0.000005


        conn = get_db()
        try:
            conn.isolation_level = None
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,))
            row = cursor.fetchone()
            if not row:
                conn.execute("ROLLBACK")
                raise ValueError(f"Transaction {tx_id} not found.")
            current = dict(row)
            if current["status"] == "COMPLETED":
                conn.execute("ROLLBACK")
                return current

            state = get_agent(agent_id)
            if state.get("is_killed") or state.get("status") == "KILLED":
                conn.execute("ROLLBACK")
                raise ValueError("Agent deactivated. Cannot approve transactions.")
            if state.get("is_paused") or state.get("status") == "PAUSED":
                conn.execute("ROLLBACK")
                raise ValueError("AGENT PAUSED: No financial operation allowed while paused.")

            # ── Phase 6: gas affordability for real-money broadcasts ──
            adapter = get_finance_adapter()
            is_sol_transfer = tx.get("tx_type") == "SOL_TRANSFER"
            if adapter.is_real_money:
                from chain.fee_budget import assert_gas_affordable
                # SV-1: a SOL transfer leaves (balance - amount); the fee and
                # GAS_MIN_RESERVE_SOL must still fit after it, or the agent
                # could spend the gas it needs to survive.
                # The SOL figure is read on-chain now; the persisted one may be
                # stale. Unreadable blocks; only a backend with no reader falls
                # back to the persisted value.
                from finance.balances import read_onchain_balance
                sol_now, sol_src = read_onchain_balance(adapter, "SOL")
                if sol_src == "unknown":
                    conn.execute("ROLLBACK")
                    raise ValueError("SOL balance unknown (on-chain read failed); gas reserve cannot be checked.")
                if sol_src != "onchain":
                    sol_now = float(state.get("sol_balance") or 0.0)
                sol_after = sol_now - (amount if is_sol_transfer else 0.0)
                gas = assert_gas_affordable(
                    sol_balance=max(0.0, sol_after),
                    ata_needed=(not is_sol_transfer),
                )
                if not gas["ok"]:
                    conn.execute("ROLLBACK")
                    raise ValueError(gas["message"])

            # Spend windows re-checked UNDER the write lock: the first check
            # above runs before it, so two executions could both pass it.
            # Every earlier execution is already SUBMITTED (committed) here.
            _cap = guardrails.spend_cap_violation(amount, tx_type, agent_id, value=spend_value, conn=conn,
                                                  token=tx.get("token"), mint=tx.get("mint"))
            if _cap:
                conn.execute("ROLLBACK")
                raise ValueError(f"Transaction blocked during approval: {_cap}")

            usdc_bal = float(state.get("usdc_balance") or 0.0)
            sol_bal = float(state.get("sol_balance") or 0.0)
            if is_sol_transfer:
                if sol_bal < amount:
                    conn.execute("ROLLBACK")
                    raise ValueError(f"Insufficient SOL balance ({sol_bal} SOL) to transfer {amount} SOL.")
            else:
                if usdc_bal < amount:
                    conn.execute("ROLLBACK")
                    raise ValueError(f"Insufficient USDC balance ({usdc_bal} USDC) to transfer {amount} USDC.")

            cursor.execute(
                """
                UPDATE transactions
                SET status = 'SUBMITTED', status_onchain = 'SUBMITTED', approved_by_human = ?,
                    spend_reserved_at = ?
                WHERE id = ? AND status IN ('PENDING_APPROVAL', 'READY')
                  AND (status_onchain = 'PENDING' OR status_onchain IS NULL)
                """,
                (1 if source == "human" else 0, time.time(), tx_id),
            )
            if cursor.rowcount != 1:
                conn.execute("ROLLBACK")
                raise ValueError("Transaction already processed (not in PENDING state).")
            if spend_value is not None:
                # The reservation carries its own USD value: later windows sum
                # these integers instead of re-pricing (or mixing) raw amounts.
                cursor.execute(
                    "UPDATE transactions SET spend_asset = ?, spend_base_units = ?, spend_usd_micros = ?,"
                    " spend_price_source = ?, spend_priced_at = ? WHERE id = ?",
                    (spend_value.asset, spend_value.base_units, spend_value.usd_micros,
                     spend_value.price_source, spend_value.priced_at, tx_id),
                )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            raise
        finally:
            conn.close()

        # Perform the broadcast outside the DB transaction
        try:
            tx_hash = confirm_transfer(amount, tx["recipient"], agent_id=agent_id, tx_type=tx.get("tx_type", ""),
                                       operation_id=tx_id)
        except Exception as e:
            # tx_id IS the signer operation_id. Once the operation reached the
            # signer (PREPARED and later) the transfer may be on-chain: never
            # record that as FAILED (a FAILED row frees the spend window and
            # invites a duplicate payment). It stays counted, and the on-chain
            # reconciliation / an operator resolves it.
            from finance.signing import operation_state

            try:
                sign_state = operation_state(tx_id)
            except Exception:  # noqa: BLE001 - unknown signer state is ambiguous
                sign_state = "UNREADABLE"
            if sign_state in AMBIGUOUS_SIGNER_STATES:
                with get_db() as conn:
                    conn.execute("UPDATE transactions SET status = 'UNKNOWN_RECOVERY', "
                                 "status_onchain = 'INDETERMINATE_RECONCILIATION_REQUIRED' WHERE id = ?", (tx_id,))
                log_audit("FINANCIAL_OUTCOME_UNKNOWN", "ERROR",
                          f"Transaction {tx_id}: broadcast outcome ambiguous after signing ({sign_state}); "
                          "not retried, reconciliation required.",
                          details={"tx_id": tx_id, "signer_state": sign_state, "error": str(e)[:200]})
                raise ValueError(f"On-chain outcome UNKNOWN (reconciliation required): {str(e)}")
            if sign_state == "AWAITING_APPROVAL":
                # Remote signer filed an approval request; nothing was signed
                # (finance.signing claims PREPARED before any signing attempt).
                # Return the row to its approvable status so the same
                # tx_id/operation_id resumes once operators approve (audit BC-1).
                with get_db() as conn:
                    conn.execute("UPDATE transactions SET status = ?, status_onchain = 'PENDING', "
                                 "spend_reserved_at = NULL WHERE id = ? AND status = 'SUBMITTED'",
                                 (tx["status"], tx_id))
                log_audit("SIGNER_APPROVAL_PENDING", "INFO",
                          f"Transaction {tx_id}: remote signer awaits operator approvals; nothing signed.",
                          details={"tx_id": tx_id, "restored_status": tx["status"]})
                raise ValueError(f"Transaction {tx_id} awaiting operator approval at the signer "
                                 f"(nothing signed): {str(e)}")
            with get_db() as conn:
                conn.execute("UPDATE transactions SET status_onchain = 'FAILED', status = 'FAILED' WHERE id = ?", (tx_id,))
            raise ValueError(f"On-chain broadcast failed: {str(e)}")

        # After successful broadcast, mark as COMPLETED/CONFIRMED
        conn = get_db()
        try:
            conn.isolation_level = None
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            
            cursor.execute(
                """
                UPDATE transactions
                SET status = 'COMPLETED', status_onchain = 'CONFIRMED', tx_hash = ?, amount = ?
                WHERE id = ?
                """,
                (tx_hash, amount, tx_id),
            )

            # Commit tx row first; agent balance update via update_agent after commit to avoid nested locks
            if current.get("task_step_id"):
                cursor.execute(
                    "UPDATE task_steps SET status = 'COMPLETED', output = ? WHERE id = ?",
                    (
                        f"[MockLedger USDC COMPLETED] Transaction {tx_id} aprovada. Ref: {tx_hash}",
                        current["task_step_id"],
                    ),
                )
                cursor.execute(
                    """
                    UPDATE tasks
                    SET status = 'COMPLETED', completed_at = ?
                    WHERE id = (SELECT task_id FROM task_steps WHERE id = ?)
                      AND NOT EXISTS (
                          SELECT 1 FROM task_steps
                          WHERE task_id = (SELECT task_id FROM task_steps WHERE id = ?)
                            AND status IN ('PENDING', 'AWAITING_APPROVAL', 'FAILED')
                      )
                    """,
                    (time.time(), current["task_step_id"], current["task_step_id"]),
                )
            conn.execute("COMMIT")
            current["status"] = "COMPLETED"
            current["tx_hash"] = tx_hash
            current["approved_by_human"] = 1 if source == "human" else 0
            current["amount"] = amount
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            raise
        finally:
            conn.close()

        is_sol_transfer = tx.get("tx_type") == "SOL_TRANSFER"
        sol_bal = float(state.get("sol_balance") or 0.0)
        usdc_bal = float(state.get("usdc_balance") or 0.0)
        
        new_usdc = usdc_bal
        new_sol = sol_bal - gas_fee_sol
        
        if is_sol_transfer:
            new_sol -= amount
        else:
            new_usdc -= amount
            
        update_agent(agent_id, {
            "usdc_balance": round(new_usdc, 4),
            "sol_balance": round(max(0.0, new_sol), 6),
            "total_spent": round(float(state.get("total_spent") or 0.0) + amount, 4),
            "transfer_spent": round(float(state.get("transfer_spent") or 0.0) + amount, 4),
            "gas_spent": round(float(state.get("gas_spent") or 0.0) + gas_fee_sol, 6),
        })

        log_audit(
            log_type="FINANCIAL_EXECUTED",
            level="INFO",
            message=f"[MockLedger] Transaction {tx_id} EXECUTED. {amount} USDC-MOCK → {tx['recipient'][:14]}...",
            details={"tx_hash": tx_hash, "amount": amount, "recipient": tx["recipient"], "tx_type": tx.get("tx_type"), "agent_id": agent_id},
        )

        if (tx.get("tx_type") or current.get("tx_type")) == "OWNER_PROFIT_WITHDRAWAL":
            from economy import apply_owner_withdrawal
            apply_owner_withdrawal(amount, tx_id, agent_id=agent_id)

        # Settlement hook intentionally dormant (agent_core owns settlement).

        return current

    def execute_trade_swap(self, proposal_id: str, mint: str, amount_usdc: float, *, agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
        """Execute a memecoin trade swap via Jupiter V6.

        This is called by the trading engine when a proposal is approved and
        TRADING_AUTO_EXECUTE is enabled. Uses Jupiter Aggregator for routing.

        FAIL-CLOSED: requires FINANCE_BACKEND=solana_adapter and real signer.
        """
        from finance import get_finance_adapter
        from finance.solana_adapter import SolanaAdapterError
        from database import log_audit

        # Verify we have real money backend
        adapter = get_finance_adapter()
        if not adapter.is_real_money:
            raise SolanaAdapterError("Trade swap requires real money backend (solana_adapter)")

        # Execution lives in economic_core/trade_execution.py (NOT in the
        # stage-only trading_engine.py). Lazy import keeps hermetic suites green.
        try:
            from economic_core.trade_execution import execute_trade_swap as _exec_swap
        except ImportError:
            raise RuntimeError(
                "Trade execution engine not available in this build "
                "(economic_core.trade_execution.execute_trade_swap missing)"
            )
        result = _exec_swap(
            {"id": proposal_id, "mint": mint, "amount_usdc": amount_usdc},
            adapter.key_manager,
        )

        if not result.get("ok"):
            log_audit(
                "TRADE_SWAP_FAILED",
                "ERROR",
                f"Trade swap failed for proposal {proposal_id}: {result.get('reason')}",
                details={"proposal_id": proposal_id, "mint": mint, "amount_usdc": amount_usdc},
            )
            raise RuntimeError(f"Trade swap failed: {result.get('reason')}")

        log_audit(
            "TRADE_SWAP_SUCCESS",
            "INFO",
            f"Trade swap executed: {amount_usdc} USDC → {mint[:12]}... TXID: {result.get('txid')[:16]}...",
            details={
                "proposal_id": proposal_id,
                "mint": mint,
                "amount_usdc": amount_usdc,
                "txid": result.get("txid"),
                "agent_id": agent_id,
            },
        )

        return result


    def reconcile_transaction(self, tx_id: str) -> Dict[str, Any]:
        """
        Reconciles pending/submitted transactions after crash/restart without creating a new broadcast.
        """
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError(f"Transaction {tx_id} not found.")
            tx = dict(row)

        if tx.get("status_onchain") == "CONFIRMED" or tx.get("status") == "COMPLETED":
            return tx
        if tx.get("status_onchain") == "FAILED" or tx.get("status") == "FAILED":
            return tx

        if tx.get("status_onchain") == "SUBMITTED":
            sig = tx.get("solana_signature") or tx.get("tx_hash")
            if not sig or sig.startswith("0x_pending") or sig.startswith("mock_pending"):
                # No known signature after crash in SUBMITTED:
                # NUNCA recriar ou retransmitir automaticamente!
                # Enters indeterminate reconciliation state requiring safe intervention.
                with get_db() as conn:
                    conn.execute("UPDATE transactions SET status_onchain = 'INDETERMINATE_RECONCILIATION_REQUIRED' WHERE id = ?", (tx_id,))
                tx["status_onchain"] = "INDETERMINATE_RECONCILIATION_REQUIRED"
                return tx

            adapter = get_finance_adapter()
            if hasattr(adapter, "get_signature_status"):
                status = adapter.get_signature_status(sig)
            else:
                # Fail-safe: an adapter that cannot report signature status
                # must NOT be treated as confirmed (no fail-open settlement).
                status = "PENDING"

            if status == "CONFIRMED":
                with get_db() as conn:
                    conn.execute("UPDATE transactions SET status = 'COMPLETED', status_onchain = 'CONFIRMED' WHERE id = ?", (tx_id,))
                tx["status"] = "COMPLETED"
                tx["status_onchain"] = "CONFIRMED"
                if tx.get("tx_type") == "OWNER_PROFIT_WITHDRAWAL":
                    try:
                        from economy import apply_owner_withdrawal
                        apply_owner_withdrawal(float(tx["amount"]), tx_id, tx.get("agent_id"))
                    except Exception as e:
                        import logging; logging.getLogger("conway_debt").error(f"Failed to apply confirmed withdrawal: {e}")
            elif status == "FAILED":
                with get_db() as conn:
                    conn.execute("UPDATE transactions SET status = 'FAILED', status_onchain = 'FAILED' WHERE id = ?", (tx_id,))
                tx["status"] = "FAILED"
                tx["status_onchain"] = "FAILED"
            # Se for PENDING, permanece SUBMITTED / PENDING on-chain
        return tx

agent_wallet = SolanaAgentWallet()
