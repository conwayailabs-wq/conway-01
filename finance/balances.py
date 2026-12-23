"""finance/balances.py — neutral balance helpers.

These helpers never touch key material and never import `wallet`, so
agent_core modules (which enforce a strict zero-wallet-access invariant)
can use them to enrich local DB rows with the real on-chain USDC figure
when a real-money adapter (SolanaAdapter) is active.

Design:
  - MockLedger (default): returns the local DB row unchanged.
  - SolanaAdapter: merges the read-only on-chain USDC balance into a copy of
    the DB row. An RPC error keeps the persisted value (false-death guard: an
    API failure must never make the agent believe it is broke) but LABELS it
    as persisted: `usdc_balance_source` is "onchain" only for a reading taken
    now (L-6, 2026-10). A confirmed $0 is a real observation, not a failure.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional, Tuple

from finance.factory import get_finance_adapter


def merge_onchain_usdc(
    db_row: Optional[Dict[str, Any]] = None,
    agent_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a copy of `db_row` with `usdc_balance` refreshed from the
    read-only on-chain RPC when the active finance adapter is real-money.

    Args:
        db_row:   Local agent row (``agents_store`` / ``agent_state``).
        agent_id: Optional agent id; if ``db_row`` is omitted the row is
                  loaded from ``agents_store.get_agent(agent_id)``.

    Returns:
        A new mapping (never mutates the caller's dict). With the mock
        ledger backend the input row is returned unchanged.
    """
    if db_row is None:
        if agent_id:
            from agents_store import get_agent

            db_row = get_agent(agent_id)
        else:
            db_row = {}

    out = dict(db_row or {})
    adapter = get_finance_adapter()
    if not getattr(adapter, "is_real_money", False):
        return out
    value, source = read_onchain_balance(adapter, "USDC")
    out["usdc_balance_onchain"] = value
    if value is not None:
        out["usdc_balance"] = value
        out["usdc_balance_source"] = "onchain"
        out["usdc_balance_observed_at"] = time.time()
    else:
        # keep the persisted figure as HISTORY, never as a current observation
        out["usdc_balance_source"] = "persisted" if source == "unknown" else source
    return out


def read_onchain_balance(adapter: Any, asset: str) -> Tuple[Optional[float], str]:
    """(value, source) of ONE read-only on-chain balance read.

    source: "onchain" (read now, value is a finite number >= 0),
            "unknown" (RPC failed or answered something that is not a balance),
            "unavailable" (backend is not real-money / has no reader).
    A failure is never turned into 0 and never into a cached figure."""
    getter = {"SOL": "get_sol_balance", "USDC": "get_usdc_balance"}.get(asset)
    if getter is None or not getattr(adapter, "is_real_money", False) or not hasattr(adapter, getter):
        return None, "unavailable"
    try:
        value = getattr(adapter, getter)()
    except Exception as _e:  # noqa: BLE001 - unreadable == unknown
        import logging; logging.getLogger("conway_debt").warning(f"{getter} failed: {_e}")
        return None, "unknown"
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None, "unknown"
    return float(value), "onchain"


__all__ = ["merge_onchain_usdc", "read_onchain_balance"]