"""
economic_core/autonomous_burn_engine.py
=======================================
Autonomous Burn Engine for Conway-01 ($Conway-Sol on Solana Mainnet-Beta).

Maintains persistent SQLite cooldown and operation-level idempotency, validates
RemoteSigner readiness without ever accessing disk keypairs, and remains disabled
by default until explicitly activated via both BurnPolicy(enabled=True) and
CONWAY_AUTONOMOUS_BURN_ENABLED=true.
"""
from __future__ import annotations

import inspect
import json
import logging
import math
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, Optional

logger = logging.getLogger("conway.burn_engine")

MINT_CA = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
HOT_SIGNER = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
HOT_SIGNER_ATA = "GSBL3Ro1FFdqDjvBjNsLuDNDZBggGZBwdKwY9kxLMB6K"


@dataclass
class BurnPolicy:
    min_burn_tokens: float = 100.0
    max_burn_tokens_per_tx: float = 10_000.0
    cooldown_seconds: int = 3600
    dry_run: bool = False
    enabled: bool = False  # C-03: automated on-chain burn disabled by default


class AutonomousBurnEngine:
    def __init__(self, policy: Optional[BurnPolicy] = None, *, db_path: Optional[str] = None):
        self.policy = policy or BurnPolicy()
        self.db_path = db_path
        self.last_burn_timestamp = 0.0
        with self._conn() as conn:
            self._ensure_schema(conn)
            conn.commit()
            self.last_burn_timestamp = self._query_last_burn_ts(conn)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if self.db_path:
            conn = sqlite3.connect(self.db_path)
            try:
                yield conn
            finally:
                conn.close()
        else:
            from database import get_db

            with get_db() as conn:
                yield conn

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS autonomous_burn_runs (
                operation_id TEXT PRIMARY KEY,
                amount_tokens REAL NOT NULL,
                status TEXT NOT NULL,
                tx_signature TEXT DEFAULT '',
                error TEXT DEFAULT '',
                created_at REAL NOT NULL,
                completed_at REAL
            )
            """
        )

    @staticmethod
    def _query_last_burn_ts(conn: sqlite3.Connection) -> float:
        row = conn.execute(
            """
            SELECT COALESCE(MAX(COALESCE(completed_at, created_at)), 0.0)
            FROM autonomous_burn_runs
            WHERE status IN ('IN_PROGRESS', 'SUCCESS')
            """
        ).fetchone()
        return float(row[0] or 0.0) if row else 0.0

    def _effective_last_burn_ts(self) -> float:
        with self._conn() as conn:
            self._ensure_schema(conn)
            db_ts = self._query_last_burn_ts(conn)
        return max(float(self.last_burn_timestamp or 0.0), db_ts)

    def _is_live_burn_enabled(self) -> bool:
        return bool(self.policy.enabled) and os.getenv("CONWAY_AUTONOMOUS_BURN_ENABLED", "false").lower() == "true"

    def evaluate_burn_readiness(self, current_balance: float) -> Dict[str, Any]:
        """Check if autonomous conditions are satisfied for an on-chain burn."""
        now = time.time()
        last_ts = self._effective_last_burn_ts()
        elapsed = now - last_ts

        if elapsed < self.policy.cooldown_seconds:
            return {
                "ready": False,
                "reason": f"Cooldown active ({int(self.policy.cooldown_seconds - elapsed)}s remaining)",
                "amount": 0.0,
            }

        if isinstance(current_balance, bool) or current_balance is None:
            return {"ready": False, "reason": "Invalid boolean/null balance", "amount": 0.0}
        try:
            bal = float(current_balance)
        except (TypeError, ValueError):
            return {"ready": False, "reason": "Non-numeric balance", "amount": 0.0}
        if not math.isfinite(bal) or bal <= 0.0:
            return {"ready": False, "reason": "Non-finite or non-positive balance", "amount": 0.0}

        if bal < self.policy.min_burn_tokens:
            return {
                "ready": False,
                "reason": f"Balance ({bal:.2f}) below minimum threshold ({self.policy.min_burn_tokens})",
                "amount": 0.0,
            }

        amount_to_burn = min(bal, self.policy.max_burn_tokens_per_tx)
        return {
            "ready": True,
            "reason": "Threshold and cooldown criteria satisfied",
            "amount": amount_to_burn,
            "remote_signer_configured": bool(os.getenv("MAINNET_SIGNER_URL") and os.getenv("MAINNET_SIGNER_PUBKEY")),
            "auto_burn_enabled": self._is_live_burn_enabled(),
        }

    def execute_autonomous_cycle(
        self,
        available_balance: float,
        force: bool = False,
        *,
        operation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute a burn evaluation and broadcast via RemoteSigner if explicitly enabled."""
        if not self.policy.dry_run and not self._is_live_burn_enabled():
            return {
                "status": "DISABLED",
                "reason": "Autonomous burn is disabled pending RemoteSigner sign-off",
            }

        if not self.policy.dry_run and operation_id:
            clean_op = operation_id.strip()
            with self._conn() as conn:
                self._ensure_schema(conn)
                existing = conn.execute(
                    "SELECT status, tx_signature FROM autonomous_burn_runs WHERE operation_id = ?",
                    (clean_op,),
                ).fetchone()
                if existing is not None:
                    return {
                        "status": "DUPLICATE_OPERATION",
                        "operation_id": clean_op,
                        "prior_status": existing[0],
                        "tx_signature": existing[1] or "",
                    }

        eval_result = self.evaluate_burn_readiness(available_balance)
        if not eval_result["ready"] and not force:
            return {
                "status": "SKIPPED",
                "details": eval_result,
            }

        amount = eval_result["amount"]
        if amount <= 0:
            return {"status": "SKIPPED", "reason": "Zero tokens to burn"}

        if self.policy.dry_run:
            logger.info("[BURN ENGINE DRY-RUN] Would burn %.2f $Conway-Sol", amount)
            return {
                "status": "SIMULATED",
                "tokens_burned": amount,
                "tx_signature": "SIMULATED_DRY_RUN_TX_SIG",
            }

        op_id = (operation_id or f"autoburn_{int(time.time())}_{uuid.uuid4().hex[:8]}").strip()
        now = time.time()
        try:
            with self._conn() as conn:
                self._ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                existing = conn.execute(
                    "SELECT status, tx_signature FROM autonomous_burn_runs WHERE operation_id = ?",
                    (op_id,),
                ).fetchone()
                if existing is not None:
                    conn.rollback()
                    return {
                        "status": "DUPLICATE_OPERATION",
                        "operation_id": op_id,
                        "prior_status": existing[0],
                        "tx_signature": existing[1] or "",
                    }
                conn.execute(
                    "INSERT INTO autonomous_burn_runs (operation_id, amount_tokens, status, created_at) VALUES (?, ?, 'IN_PROGRESS', ?)",
                    (op_id, float(amount), now),
                )
                conn.commit()
        except sqlite3.IntegrityError:
            return {"status": "DUPLICATE_OPERATION", "operation_id": op_id}

        try:
            from scripts.execute_onchain_burn import execute_burn

            sig = inspect.signature(execute_burn)
            if "operation_id" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                result = execute_burn(tokens_to_burn=amount, operation_id=op_id)
            else:
                result = execute_burn(tokens_to_burn=amount)

            done_ts = time.time()
            tx_sig = str((result or {}).get("signature") or "")
            with self._conn() as conn:
                self._ensure_schema(conn)
                conn.execute(
                    "UPDATE autonomous_burn_runs SET status = 'SUCCESS', tx_signature = ?, completed_at = ? WHERE operation_id = ?",
                    (tx_sig, done_ts, op_id),
                )
                conn.commit()
            self.last_burn_timestamp = done_ts
            return {
                "status": "SUCCESS",
                "operation_id": op_id,
                "tokens_burned": amount,
                "tx_signature": tx_sig,
                "timestamp": done_ts,
            }
        except Exception as e:
            logger.error("[BURN ENGINE ERROR] Execution failed (marked UNKNOWN): %s", e)
            # SECURITY (2026-11-26): mark UNKNOWN, never FAILED, so an ambiguous
            # post-broadcast failure cannot trigger a duplicate burn on the next cycle.
            self.last_burn_timestamp = time.time()
            with self._conn() as conn:
                self._ensure_schema(conn)
                conn.execute(
                    "UPDATE autonomous_burn_runs SET status = 'UNKNOWN', error = ?, completed_at = ? WHERE operation_id = ?",
                    (str(e)[:500], self.last_burn_timestamp, op_id),
                )
                conn.commit()
            return {
                "status": "ERROR",
                "db_status": "UNKNOWN",
                "operation_id": op_id,
                "error": str(e),
            }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    engine = AutonomousBurnEngine(BurnPolicy(dry_run=True))
    res = engine.evaluate_burn_readiness(current_balance=443_770.59)
    print("Burn Readiness Assessment:", json.dumps(res, indent=2))
