"""Unified cross-surface SQLite anti-replay helper for x402 / Solana / Lightning receipts.

Ensures a single confirmed payment signature or preimage cannot be spent across
distinct product surfaces (work orders, machine passport cards, agent services,
or Conway Sovereign City plots/rent/merchants/billboards/auctions/dev-guild).
"""
from __future__ import annotations

import sqlite3
from typing import Optional

ALL_PAYMENT_SIGNATURE_TABLES: tuple[tuple[str, str], ...] = (
    ("work_orders", "payment_signature"),
    ("native_card_settlements", "payment_signature"),
    ("agent_service_orders", "payment_signature"),
    ("city_plots", "tx_signature"),
    ("city_plot_rent_topups", "payment_signature"),
    ("city_merchant_checkouts", "payment_signature"),
    ("city_billboards", "payment_signature"),
    ("city_plot_auctions", "payment_signature"),
    ("city_gps_auctions", "escrow_deposit_tx"),
    ("city_dev_orders", "payment_signature"),
    ("startup_checkouts", "payment_signature"),
    ("city_live_sales", "payment_signature"),
    ("miner_machines", "test_payment_sig"),
    ("marketplace_orders", "payment_signature"),
    ("mint_verdict_reports", "payment_signature"),
)

_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


def find_reused_payment_signature_table(
    conn: sqlite3.Connection,
    sig: str,
    *,
    exclude_tables: tuple[str, ...] = (),
) -> Optional[str]:
    """Return the table name if ``sig`` was already consumed on any payment surface."""
    clean = str(sig or "").strip()
    if not clean:
        return None
    if len(clean) == 64 and all(ch in _HEX_CHARS for ch in clean):
        candidates: tuple[str, ...] = tuple(dict.fromkeys((clean, clean.lower(), clean.upper())))
    else:
        candidates = (clean,)

    for tbl, col in ALL_PAYMENT_SIGNATURE_TABLES:
        if tbl in exclude_tables:
            continue
        for candidate in candidates:
            try:
                if conn.execute(
                    f"SELECT 1 FROM {tbl} WHERE {col} = ? AND {col} != '' LIMIT 1",
                    (candidate,),
                ).fetchone():
                    return tbl
            except sqlite3.OperationalError:
                break
    return None


def is_payment_signature_reused(
    conn: sqlite3.Connection,
    sig: str,
    *,
    exclude_tables: tuple[str, ...] = (),
) -> bool:
    """Return True if ``sig`` has already been consumed across tracked payment tables."""
    return find_reused_payment_signature_table(conn, sig, exclude_tables=exclude_tables) is not None

