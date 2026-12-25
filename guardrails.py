import math
import time
from typing import Tuple, Dict, Any, Optional
from config import config
from database import get_agent_state, update_agent_state, log_audit, get_whitelisted_addresses, get_db

#: Transaction statuses that count against the spend windows. Money that is
#: in flight (SUBMITTED) or whose outcome is ambiguous (UNKNOWN_RECOVERY) may
#: already have left the wallet: counting only COMPLETED let two concurrent
#: or back-to-back executions exceed the hourly/daily caps together.
#: SENDING (L-5): reserved by chain.devnet_tx and possibly already on-chain.
SPEND_COUNTED_STATUSES = ("COMPLETED", "SUBMITTED", "UNKNOWN_RECOVERY", "SENDING")
_COUNTED_SQL = "status IN ('COMPLETED', 'SUBMITTED', 'UNKNOWN_RECOVERY', 'SENDING')"


def _usd_float_to_micros(usd: float) -> int:
    """Spent USD (float) back to micro-dollars, rounded UP (never understated)."""
    from decimal import ROUND_CEILING, Decimal

    f = float(usd)
    if not math.isfinite(f):
        raise ValueError(f"USD amount must be finite, got {usd!r}")
    return int((Decimal(str(f)) * 1_000_000).to_integral_value(rounding=ROUND_CEILING))


class SecurityGuardrails:
    # CAPS MULTI-AGENTE (cirurgia 2026-09-17): as janelas de gasto agora são
    # filtradas por agent_id. Antes, SUM(amount) agregava TODOS os agentes —
    # o gasto do agente A bloqueava o agente B (e vice-versa). agent_id=None
    # mantém o comportamento legado (soma global) para compatibilidade.
    #
    # H-1 (2026-10): the windows used to be SUM(amount) over every row, adding
    # lamport-denominated SOL amounts to USDC amounts as if both were USD. Each
    # counted row is now valued in USD micro-dollars (finance.spend_valuation):
    # the value fixed at reservation when the wallet recorded it, otherwise
    # USDC at face / SOL with a fresh quote. A row that cannot be valued makes
    # the window UNKNOWN (ValuationError) and the spend is refused.
    @staticmethod
    def _spent_usd_micros_since(since: float, agent_id: Optional[str] = None, conn=None) -> int:
        from finance.spend_valuation import recorded_usd_micros

        sql = ("SELECT tx_type, token, mint, amount, locked_amount, spend_usd_micros FROM transactions "
               f"WHERE {_COUNTED_SQL} AND COALESCE(spend_reserved_at, timestamp) >= ?")
        params: tuple = (since,)
        if agent_id:
            sql += " AND agent_id = ?"
            params = (since, agent_id)
        if conn is not None:
            rows = conn.execute(sql, params).fetchall()
        else:
            with get_db() as own:
                rows = own.execute(sql, params).fetchall()
        cols = ("tx_type", "token", "mint", "amount", "locked_amount", "spend_usd_micros")
        spent = sum(recorded_usd_micros(dict(zip(cols, tuple(r)))) for r in rows)
        if conn is not None:
            return spent + SecurityGuardrails._trade_buy_micros_since(conn, since, agent_id)
        with get_db() as own:
            return spent + SecurityGuardrails._trade_buy_micros_since(own, since, agent_id)

    @staticmethod
    def _trade_buy_micros_since(conn, since: float, agent_id: Optional[str] = None) -> int:
        """MED-2: BUY swaps spend wallet SOL outside `transactions`. A claimed
        (SUBMITTED, possibly on-chain) or EXECUTED BUY counts from its claim
        time, at the USD value fixed at claim (else its USD notional)."""
        import json

        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'"
                            " AND name = 'trade_proposals'").fetchone():
            return 0
        sql = ("SELECT amount_usdc, metadata FROM trade_proposals"
               " WHERE status IN ('SUBMITTED', 'EXECUTED') AND action != 'SELL_TOKEN'"
               " AND COALESCE(CASE WHEN json_valid(metadata)"
               " THEN json_extract(metadata, '$.claimed_at') END, created_at) >= ?")
        params: tuple = (since,)
        if agent_id:
            sql += " AND agent_id = ?"
            params = (since, agent_id)
        total = 0
        for amount_usdc, metadata in conn.execute(sql, params).fetchall():
            try:
                micros = int(json.loads(metadata or "{}").get("spend_usd_micros") or 0)
            except (ValueError, TypeError, AttributeError):
                micros = 0
            total += micros if micros > 0 else _usd_float_to_micros(abs(float(amount_usdc or 0)))
        return total

    @staticmethod
    def _spent_since(since: float, agent_id: Optional[str] = None) -> float:
        return SecurityGuardrails._spent_usd_micros_since(since, agent_id) / 1_000_000

    @staticmethod
    def get_hourly_spent(agent_id: Optional[str] = None) -> float:
        """USD spent in the last hour (raises ValuationError when unknown)."""
        return SecurityGuardrails._spent_since(time.time() - 3600, agent_id)

    @staticmethod
    def get_daily_spent(agent_id: Optional[str] = None) -> float:
        """USD spent in the last 24h (raises ValuationError when unknown)."""
        return SecurityGuardrails._spent_since(time.time() - 86400, agent_id)

    @staticmethod
    def get_monthly_spent(agent_id: Optional[str] = None) -> float:
        """USD spent in the last 30 days (raises ValuationError when unknown)."""
        return SecurityGuardrails._spent_since(time.time() - 30 * 86400, agent_id)

    @staticmethod
    def _limits_for(agent_id: str = "") -> Tuple[Dict[str, Any], float, float, float]:
        if agent_id:
            from agents_store import get_agent
            state = get_agent(agent_id)
            return (state,
                    float(config.PER_TX_LIMIT_USD if state.get("budget_per_tx_usd") is None
                          else state["budget_per_tx_usd"]),
                    float(config.HOURLY_LIMIT_USD if state.get("budget_hourly_usd") is None
                          else state["budget_hourly_usd"]),
                    float(config.DAILY_LIMIT_USD if state.get("budget_daily_usd") is None
                          else state["budget_daily_usd"]))
        return (get_agent_state(), float(config.PER_TX_LIMIT_USD), float(config.HOURLY_LIMIT_USD),
                float(config.DAILY_LIMIT_USD))

    @classmethod
    def _cap_reason(cls, value, per_tx: float, hourly_lim: float, daily_lim: float,
                    agent_id: str = "", conn=None) -> Optional[Tuple[str, str]]:
        """(short reason, pause detail) when the valued spend breaks a cap.
        All comparisons are integer USD micro-dollars; equal to a cap passes."""
        from finance.spend_valuation import usd_to_micros

        if value.usd_micros > usd_to_micros(per_tx):
            return (f"Per-transaction limit of ${per_tx:.2f} exceeded!",
                    f"Per-transaction limit exceeded (${value.usd:.6f} > ${per_tx:.2f})")
        now = time.time()
        if conn is not None:
            hourly = cls._spent_usd_micros_since(now - 3600, agent_id or None, conn=conn)
            daily = cls._spent_usd_micros_since(now - 86400, agent_id or None, conn=conn)
        else:
            hourly = _usd_float_to_micros(cls.get_hourly_spent(agent_id=agent_id or None))
            daily = _usd_float_to_micros(cls.get_daily_spent(agent_id=agent_id or None))
        if hourly + value.usd_micros > usd_to_micros(hourly_lim):
            return (f"Hourly spending limit (${hourly_lim:.2f}) reached!",
                    f"Hourly spending limit exceeded (${(hourly + value.usd_micros) / 1e6:.6f} > ${hourly_lim:.2f})")
        if daily + value.usd_micros > usd_to_micros(daily_lim):
            return (f"Daily spending limit (${daily_lim:.2f}) reached!",
                    f"Daily spending limit exceeded (${(daily + value.usd_micros) / 1e6:.6f} > ${daily_lim:.2f})")
        monthly_lim = float(getattr(config, "MONTHLY_LIMIT_USD", 0.0) or 0.0)
        if monthly_lim > 0:
            if conn is not None:
                monthly = cls._spent_usd_micros_since(now - 30 * 86400, None, conn=conn)
            else:
                monthly = _usd_float_to_micros(cls.get_monthly_spent(agent_id=None))
            if monthly + value.usd_micros > usd_to_micros(monthly_lim):
                return (f"Monthly spending limit (${monthly_lim:.2f}) reached!",
                        f"Monthly spending limit exceeded (${(monthly + value.usd_micros) / 1e6:.6f} > ${monthly_lim:.2f})")
        if agent_id:
            # MED-3: every agent signs with the same wallet key, so the global
            # caps also bind the wallet-wide sum (K agents != K x the cap).
            g_hourly_lim, g_daily_lim = float(config.HOURLY_LIMIT_USD), float(config.DAILY_LIMIT_USD)
            if conn is not None:
                g_hourly = cls._spent_usd_micros_since(now - 3600, None, conn=conn)
                g_daily = cls._spent_usd_micros_since(now - 86400, None, conn=conn)
            else:
                g_hourly = _usd_float_to_micros(cls.get_hourly_spent(agent_id=None))
                g_daily = _usd_float_to_micros(cls.get_daily_spent(agent_id=None))
            if g_hourly + value.usd_micros > usd_to_micros(g_hourly_lim):
                return (f"Hourly spending limit (${g_hourly_lim:.2f}) reached!",
                        f"Wallet-wide hourly limit exceeded (${(g_hourly + value.usd_micros) / 1e6:.6f} > ${g_hourly_lim:.2f})")
            if g_daily + value.usd_micros > usd_to_micros(g_daily_lim):
                return (f"Daily spending limit (${g_daily_lim:.2f}) reached!",
                        f"Wallet-wide daily limit exceeded (${(g_daily + value.usd_micros) / 1e6:.6f} > ${g_daily_lim:.2f})")
        return None

# ------------------------------------------------------------------
    # Category spend aggregation (ADDITIVE — ported pattern from automaton
    # agent/spend-tracker.ts; does NOT replace get_hourly/daily_spent).
    # LEGACY (row 4): no production writer. Operating costs go to
    # economic_core.spend (unified_spend_ledger); treasury caps use the
    # transactions windows above. Kept only for old callers/dashboards.
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_spend_tracking_table(cursor) -> None:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS spend_tracking (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                category    TEXT NOT NULL,
                amount_cents INTEGER NOT NULL DEFAULT 0,
                tool_name   TEXT NOT NULL DEFAULT '',
                window_hour TEXT NOT NULL DEFAULT '',
                window_day  TEXT NOT NULL DEFAULT '',
                created_at  REAL NOT NULL
            );
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_spend_tracking_window "
            "ON spend_tracking(window_hour, window_day)"
        )

    @staticmethod
    def record_spend(
        category: str,
        amount_cents: int,
        *,
        tool_name: str = "",
    ) -> bool:
        """Record a spend entry with hourly/daily window labels.

        Additive helper for observability/rate-limit rules. Fail-soft.
        """
        import time as _time

        now = _time.time()
        hour_key = _time.strftime("%Y-%m-%dT%H", _time.localtime(now))
        day_key = _time.strftime("%Y-%m-%d", _time.localtime(now))
        try:
            with get_db() as conn:
                cursor = conn.cursor()
                SecurityGuardrails._ensure_spend_tracking_table(cursor)
                cursor.execute(
                    """
                    INSERT INTO spend_tracking (category, amount_cents, tool_name,
                                                window_hour, window_day, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (str(category), int(amount_cents), tool_name[:64],
                     hour_key, day_key, now),
                )
                conn.commit()
            return True
        except Exception:  # pylint: disable=broad-except  # observability never breaks flow
            return False

    @staticmethod
    def get_spent_by_category(
        category: str,
        *,
        window_seconds: float = 3600.0,
    ) -> float:
        """Return total spend in a category over a trailing window (in USD)."""
        try:
            cutoff = time.time() - float(window_seconds)
            with get_db() as conn:
                cursor = conn.cursor()
                SecurityGuardrails._ensure_spend_tracking_table(cursor)
                row = cursor.execute(
                    """
                    SELECT COALESCE(SUM(amount_cents), 0) AS total
                    FROM spend_tracking
                    WHERE category = ? AND created_at >= ?
                    """,
                    (str(category), cutoff),
                ).fetchone()
            return float(row["total"]) / 100.0 if row and row["total"] else 0.0
        except Exception:  # pylint: disable=broad-except  # read never breaks flow
            return 0.0

    @staticmethod
    def get_spend_summary_by_window(
        *,
        window_seconds: float = 86400.0,
        limit: int = 50,
    ) -> list:
        """Return per-category totals over a window (for dashboard/observability)."""
        try:
            cutoff = time.time() - float(window_seconds)
            with get_db() as conn:
                cursor = conn.cursor()
                SecurityGuardrails._ensure_spend_tracking_table(cursor)
                rows = cursor.execute(
                    """
                    SELECT category, SUM(amount_cents) AS total_cents, COUNT(*) AS n
                    FROM spend_tracking
                    WHERE created_at >= ?
                    GROUP BY category
                    ORDER BY total_cents DESC
                    LIMIT ?
                    """,
                    (cutoff, int(limit)),
                ).fetchall()
            return [dict(r) for r in rows]
        except Exception:  # pylint: disable=broad-except  # read never breaks flow
            return []
    @staticmethod
    def _checked_value(tx_type: str, amount: Any, token: Optional[str], mint: Optional[str], value=None):
        """The USD valuation of THIS transaction. A value handed in by the caller
        is accepted only when it is bound to the same asset and exact base units."""
        from finance.spend_valuation import (SOL_DECIMALS, USDC_DECIMALS, ValuationError, asset_of,
                                             to_base_units, value_spend)

        asset = asset_of(tx_type, token, mint)
        if value is None:
            return value_spend(tx_type, amount, token=token, mint=mint)
        decimals = SOL_DECIMALS if asset == "SOL" else USDC_DECIMALS
        if value.asset != asset or value.base_units != to_base_units(amount, decimals):
            raise ValuationError("valuation is not bound to this transaction")
        return value

    @staticmethod
    def _balance_reason(asset: str, amount: float, state: Dict[str, Any]) -> Optional[str]:
        """Balance check in the transaction's OWN asset. On a real-money backend
        the on-chain balance is mandatory: an unreadable one blocks (L-6) instead
        of letting the persisted DB value authorize the spend."""
        import math

        key = "sol_balance" if asset == "SOL" else "usdc_balance"
        bal = float(state.get(key, 0.0) or 0.0)
        try:
            from finance import get_finance_adapter
            adapter = get_finance_adapter()
        except Exception as exc:  # noqa: BLE001 - unknown backend == unknown balance
            return f"{asset} balance unknown (finance backend unavailable: {type(exc).__name__})."
        getter = "get_sol_balance" if asset == "SOL" else "get_usdc_balance"
        if getattr(adapter, "is_real_money", False) and hasattr(adapter, getter):
            try:
                onchain = getattr(adapter, getter)()
            except Exception as exc:  # noqa: BLE001
                onchain = None
                import logging; logging.getLogger("conway_debt").warning(f"{getter} failed: {exc}")
            if isinstance(onchain, bool) or not isinstance(onchain, (int, float)) \
                    or not math.isfinite(onchain) or onchain < 0:
                return f"{asset} balance unknown (on-chain read failed): spend blocked."
            bal = min(bal, float(onchain))
        if amount > bal:
            return f"Insufficient {asset} balance ({bal} {asset}) to transfer {amount} {asset}."
        return None

    @classmethod
    def validate_transaction_safety(
        cls,
        amount: float,
        recipient: str,
        tx_type: str = "",
        agent_id: str = "",
        *,
        token: Optional[str] = None,
        mint: Optional[str] = None,
        value=None,
    ) -> Tuple[bool, str]:
        """
        Enforces strict safety checks:
        1. Agent status must be ALIVE
        2. Balance of the transaction's own asset (SOL or USDC)
        3. Per-tx / hourly / daily USD limits on the VALUED spend (skipped for
           OWNER_PROFIT_WITHDRAWAL); a spend that cannot be valued is refused
        4. Address Whitelist check
        Uses per-agent budgets when agent_id is provided.
        """
        from finance.spend_valuation import ValuationError, asset_of

        try:
            amt_f = float(amount)
        except (TypeError, ValueError):
            return False, "Invalid transaction amount (must be finite and positive)."
        if not math.isfinite(amt_f) or amt_f <= 0:
            return False, "Invalid transaction amount (must be finite and positive)."

        state, per_tx, hourly_lim, daily_lim = cls._limits_for(agent_id)

        if state.get("is_killed") or state.get("status") == "KILLED":
            return False, "SECURITY BLOCK: Agent has been DEACTIVATED (Kill Switch triggered)."

        if state.get("is_paused") or state.get("status") == "PAUSED":
            return False, "AGENT PAUSED: No financial operation allowed while paused."

        # W-3: devnet/demo seed recipients are never a Mainnet destination, even
        # when an old DB still lists them in its whitelist table.
        from database import DEVNET_SEED_RECIPIENTS
        from security.network import is_mainnet as _is_mainnet_deployment
        if recipient in DEVNET_SEED_RECIPIENTS and _is_mainnet_deployment(
                config.NETWORK, config.SOLANA_RPC_URL):
            log_audit(
                log_type="SECURITY_BLOCKED",
                level="ERROR",
                message=f"SECURITY BLOCK: devnet seed recipient {recipient[:14]}... refused on Mainnet.",
                details={"recipient": recipient},
            )
            return False, "Recipient is a devnet/demo seed address; refused on Mainnet."

        try:
            asset = asset_of(tx_type, token, mint)
        except ValuationError as exc:
            return False, f"Transaction asset cannot be determined (fail-closed): {exc}"
        low = cls._balance_reason(asset, amount, state)
        if low:
            return False, low

        # Owner profit withdrawals: whitelist + human approval, but not agent spend caps.
        # ONLY the transaction TYPE grants this exception. It used to be granted
        # by a recipient string prefix too ("OwnerTreasuryWithdrawal..."), which
        # exempted ANY transfer type to such an address from every spend cap.
        is_owner_withdraw = tx_type == "OWNER_PROFIT_WITHDRAWAL"
        if not is_owner_withdraw:
            if config.SIMULATION_MODE:
                return True, "Simulation mode: limits bypassed"

            try:
                valued = cls._checked_value(tx_type, amount, token, mint, value)
                hit = cls._cap_reason(valued, per_tx, hourly_lim, daily_lim, agent_id)
            except ValuationError as exc:
                log_audit(log_type="SPEND_VALUATION_BLOCKED", level="ERROR",
                          message=f"Spend refused: it cannot be valued in USD ({exc}).",
                          details={"tx_type": tx_type, "amount": amount, "agent_id": agent_id})
                return False, f"Spend cannot be valued in USD (fail-closed): {exc}"
            if hit:
                cls.trigger_auto_pause(hit[1], agent_id=agent_id)
                return False, hit[0]

        # Whitelist is fail-closed: empty list or unknown recipient both block.
        # Explicit policy exception: owner profit withdrawals to the CREATOR/OWNER
        # wallet are the legitimate sink of agent profits — no manual whitelist
        # entry required (still capacity-capped and human-approved).
        if is_owner_withdraw:
            owner_sinks = {
                (config.CREATOR_PAYOUT_WALLET or "").strip(),
                (config.TREASURY_OWNER_WALLET or "").strip(),
            }
            owner_sinks.discard("")
            if recipient in owner_sinks:
                return True, "Owner payout authorized (creator wallet)."

        whitelisted = get_whitelisted_addresses()
        if not whitelisted:
            log_audit(
                log_type="SECURITY_BLOCKED",
                level="ERROR",
                message="SECURITY BLOCK: empty whitelist. No transfer authorized.",
                details={"recipient": recipient}
            )
            return False, "Empty whitelist: no transfer authorized."
        if recipient not in whitelisted:
            log_audit(
                log_type="SECURITY_BLOCKED",
                level="ERROR",
                message=f"SECURITY BLOCK: Recipient address {recipient[:14]}... is not on the official whitelist.",
                details={"recipient": recipient}
            )
            return False, "Recipient not authorized by the VIP whitelist."

        return True, "Transaction within the safety limits."

    @classmethod
    def classify_autonomous_tx(
        cls,
        amount: float,
        tx_type: str = "",
        agent_id: str = "",
    ) -> str:
        """Phase R-Autonomo: classify a staged tx for the auto-executor.

        Returns one of:
          - "auto"        → safe to execute autonomously (below quarantine cap).
          - "quarantine"  → above the soft cap (or never-autonomous type): leave
                            in PENDING_APPROVAL for the human. NOT a hard deny —
                            the op is already in the safe approval queue.
          - "deny"        → outside autonomy entirely (type allowlist). The
                            auto-executor must skip it; humans may still handle it
                            via the normal approval flow.

        Mirrors the TS automaton's policy-rules pattern where ``quarantine`` is a
        soft limit (requires confirmation) and ``deny`` is a hard block.
        """
        t = (tx_type or "").upper()

        try:
            raw_amt = float(amount or 0.0)
        except (TypeError, ValueError):
            return "quarantine"
        if not math.isfinite(raw_amt) or raw_amt <= 0:
            return "quarantine"
        amt = round(raw_amt, 4)

        # Lineage funding is NEVER autonomous — always human.
        if t == "FUND_CHILD":
            return "quarantine"

        # Creator money stays human-gated by default. Phase 39 opt-in: when
        # PROFIT_REMIT_AUTONOMOUS is explicitly enabled, a withdrawal AT OR
        # BELOW the per-remittance cap may flow to the auto-executor (which
        # still re-validates gate/multisig/whitelist at execution time).
        # Above the cap → quarantine for the human, never a silent skip.
        if t == "OWNER_PROFIT_WITHDRAWAL":
            if getattr(config, "PROFIT_REMIT_AUTONOMOUS", False):
                cap_remit = float(getattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 0.0) or 0.0)
                if math.isfinite(cap_remit) and amt <= cap_remit:
                    return "auto"
            return "quarantine"

        cap = float(config.AUTONOMOUS_QUARANTINE_USDC or 0.0)
        if not math.isfinite(cap) or cap < 0:
            return "quarantine"
        if t == "SOL_TRANSFER":
            # The quarantine cap is a USD(C) figure: compare the VALUE of the
            # SOL, never its raw amount. Unvaluable => human decides.
            from finance.spend_valuation import ValuationError, usd_to_micros, value_spend
            try:
                if value_spend(t, amount).usd_micros > usd_to_micros(cap):
                    return "quarantine"
            except ValuationError:
                return "quarantine"
        elif amt > cap:
            return "quarantine"

        # Below the soft cap and not creator/funding → eligible for autonomy.
        # The hard per-tx caps (DEVNET_AUTONOMY_LIMITS_*) are still enforced by
        # the auto-executor / execute_approved_transaction before signing.
        return "auto"

    @classmethod
    def spend_cap_violation(cls, amount: float, tx_type: str = "", agent_id: str = "", *,
                            value=None, conn=None, token: Optional[str] = None,
                            mint: Optional[str] = None) -> Optional[str]:
        """READ-ONLY re-check of the per-tx / hourly / daily caps (no auto-pause,
        no writes), for use INSIDE the execution's write lock so that two
        executions cannot both pass the windows. None == within caps.

        Pass the `value` computed BEFORE taking the lock (a SOL quote is a
        network call) and the lock's `conn` so the windows are read inside the
        same transaction that reserves the spend."""
        from finance.spend_valuation import ValuationError

        if tx_type == "OWNER_PROFIT_WITHDRAWAL" or config.SIMULATION_MODE:
            return None
        _, per_tx, hourly_lim, daily_lim = cls._limits_for(agent_id)
        try:
            valued = cls._checked_value(tx_type, amount, token, mint, value)
            hit = cls._cap_reason(valued, per_tx, hourly_lim, daily_lim, agent_id, conn=conn)
        except ValuationError as exc:
            return f"Spend cannot be valued in USD (fail-closed): {exc}"
        return hit[0] if hit else None

    @classmethod
    def trigger_auto_pause(cls, reason: str, agent_id: str = ""):
        if agent_id:
            from agents_store import update_agent
            update_agent(agent_id, {"is_paused": 1, "status": "PAUSED"})
        else:
            update_agent_state({"is_paused": 1, "status": "PAUSED"})
        log_audit(
            log_type="SECURITY_KILL_SWITCH",
            level="ERROR",
            message=f"AUTOMATIC SAFETY STOP TRIGGERED: {reason}",
            details={"action": "AUTO_PAUSE", "agent_id": agent_id or "default"}
        )

guardrails = SecurityGuardrails()
