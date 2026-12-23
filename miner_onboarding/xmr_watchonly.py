"""M1.2 Watch-only Monero wallet-RPC reader and idempotent operator XMR accounting.

Security invariants:
- Strictly watch-only / read-only over JSON-RPC (`get_height`, `get_transfers`).
- Never creates or restores wallets, never accesses spend/view keys, never starts RPC.
- Disabled by default (`CONWAY_XMR_WATCHONLY_ENABLED=false`).
- Enforces 60-confirmation coinbase maturity before treating XMR as unlocked/verified.
- Idempotent per `(txid, subaddr_index)` with 20-block reorg lookback.
- Monitors ONLY the ConwayAI operator wallet (never community P2Pool miner payouts).
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import urllib.request
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

PICONERO_PER_XMR = 1_000_000_000_000
COINBASE_MATURITY_CONFS = 60
REORG_LOOKBACK_BLOCKS = 20


def is_watchonly_enabled() -> bool:
    return (
        os.getenv("CONWAY_XMR_WATCHONLY_ENABLED", "false").lower() == "true"
        and bool((os.getenv("CONWAY_MONERO_WALLET_RPC_URL") or "").strip())
    )


def ensure_xmr_watchonly_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS xmr_operator_payouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            txid TEXT NOT NULL,
            subaddr_index INTEGER NOT NULL DEFAULT 0,
            amount_piconero INTEGER NOT NULL,
            amount_xmr REAL NOT NULL,
            block_height INTEGER NOT NULL DEFAULT 0,
            confirmations INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            recorded_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            UNIQUE (txid, subaddr_index)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS xmr_watchonly_state (
            id TEXT PRIMARY KEY,
            last_reconciled_height INTEGER NOT NULL DEFAULT 0,
            last_sync_ts REAL NOT NULL DEFAULT 0.0
        )
        """
    )


def _call_wallet_rpc(
    method: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    rpc_url: Optional[str] = None,
    timeout: float = 3.0,
) -> Dict[str, Any]:
    url = (rpc_url or os.getenv("CONWAY_MONERO_WALLET_RPC_URL") or "").strip()
    if not url:
        raise RuntimeError("CONWAY_MONERO_WALLET_RPC_URL is not configured")

    payload = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode("utf-8")
    user = (os.getenv("CONWAY_MONERO_WALLET_RPC_USER") or "").strip()
    password = (os.getenv("CONWAY_MONERO_WALLET_RPC_PASS") or "").strip()
    if user:
        import requests
        from requests.auth import HTTPDigestAuth

        resp = requests.post(
            url,
            json={"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}},
            auth=HTTPDigestAuth(user, password),
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
    else:
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))

    if "error" in data and data["error"]:
        raise RuntimeError(f"monero-wallet-rpc error: {data['error']}")
    return data.get("result") or {}


def reconcile_operator_xmr_payouts(
    conn: sqlite3.Connection,
    *,
    chain_height: Optional[int] = None,
    rpc_caller: Any = None,
    record_realized_revenue: bool = True,
    xmr_usd_rate: Optional[float] = None,
) -> Dict[str, Any]:
    """Poll watch-only monero-wallet-rpc and idempotently reconcile incoming operator XMR payouts."""
    ensure_xmr_watchonly_schema(conn)
    caller = rpc_caller or _call_wallet_rpc

    height_res = caller("get_height", {})
    wallet_height = int(height_res.get("height") or 0)
    if chain_height is not None and chain_height > 0 and wallet_height < (chain_height - 2):
        return {
            "ok": False,
            "reason": "wallet_not_synced",
            "wallet_height": wallet_height,
            "chain_height": chain_height,
        }

    state_row = conn.execute(
        "SELECT last_reconciled_height FROM xmr_watchonly_state WHERE id = 'operator_wallet'"
    ).fetchone()
    last_height = int(state_row[0]) if state_row else 0
    min_height = max(0, last_height - REORG_LOOKBACK_BLOCKS)

    transfers_res = caller(
        "get_transfers",
        {"in": True, "pool": False, "filter_by_height": True, "min_height": min_height},
    )
    incoming: List[Dict[str, Any]] = list(transfers_res.get("in") or [])
    now = time.time()
    new_unlocked = 0
    updated_count = 0

    for tx in incoming:
        txid = str(tx.get("txid") or "").strip()
        if not txid:
            continue
        subaddr = int((tx.get("subaddr_index") or {}).get("minor") if isinstance(tx.get("subaddr_index"), dict) else (tx.get("subaddr_index") or 0))
        amount_pico = int(tx.get("amount") or 0)
        if amount_pico <= 0:
            continue
        amount_xmr = round(amount_pico / PICONERO_PER_XMR, 12)
        block_h = int(tx.get("height") or 0)
        confs = int(tx.get("confirmations") or 0)
        status = "UNLOCKED" if confs >= COINBASE_MATURITY_CONFS else "PENDING_MATURITY"

        existing = conn.execute(
            "SELECT status FROM xmr_operator_payouts WHERE txid = ? AND subaddr_index = ?",
            (txid, subaddr),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO xmr_operator_payouts
                (txid, subaddr_index, amount_piconero, amount_xmr, block_height, confirmations, status, recorded_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (txid, subaddr, amount_pico, amount_xmr, block_h, confs, status, now, now),
            )
            if status == "UNLOCKED":
                new_unlocked += 1
        else:
            prev_status = str(existing[0])
            conn.execute(
                """
                UPDATE xmr_operator_payouts
                SET confirmations = ?, block_height = ?, status = ?, updated_at = ?
                WHERE txid = ? AND subaddr_index = ?
                """,
                (confs, block_h, status, now, txid, subaddr),
            )
            updated_count += 1
            if prev_status != "UNLOCKED" and status == "UNLOCKED":
                new_unlocked += 1

        if record_realized_revenue and status == "UNLOCKED":
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "realized_revenues" in tbls:
                rev_id = f"xmr_{txid[:24]}_{subaddr}"
                rate = float(xmr_usd_rate if xmr_usd_rate is not None else os.getenv("CONWAY_XMR_PRICE_USD", "0.0") or 0.0)
                usd_val = round(amount_xmr * rate, 6) if rate > 0 else 0.0
                bu = int(round(usd_val * 1_000_000))
                conn.execute(
                    """
                    INSERT OR IGNORE INTO realized_revenues
                    (id, invoice_id, signature, amount_base_units, amount_usdc, is_simulated, verification_status)
                    VALUES (?, ?, ?, ?, ?, 0, 'VERIFIED_ONCHAIN')
                    """,
                    (rev_id, f"xmr_payout_{block_h}", txid, bu, usd_val),
                )

    conn.execute(
        """
        INSERT INTO xmr_watchonly_state (id, last_reconciled_height, last_sync_ts)
        VALUES ('operator_wallet', ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            last_reconciled_height = MAX(xmr_watchonly_state.last_reconciled_height, excluded.last_reconciled_height),
            last_sync_ts = excluded.last_sync_ts
        """,
        (wallet_height, now),
    )
    conn.commit()

    totals = summarize_operator_payouts(conn)
    return {
        "ok": True,
        "wallet_height": wallet_height,
        "min_height_queried": min_height,
        "new_unlocked": new_unlocked,
        "updated": updated_count,
        **totals,
    }


def summarize_operator_payouts(conn: sqlite3.Connection) -> Dict[str, Any]:
    ensure_xmr_watchonly_schema(conn)
    row_u = conn.execute(
        "SELECT COALESCE(SUM(amount_xmr), 0.0) FROM xmr_operator_payouts WHERE status = 'UNLOCKED'"
    ).fetchone()
    row_p = conn.execute(
        "SELECT COALESCE(SUM(amount_xmr), 0.0) FROM xmr_operator_payouts WHERE status = 'PENDING_MATURITY'"
    ).fetchone()
    return {
        "verified_xmr": round(float(row_u[0] or 0.0), 12) if row_u else 0.0,
        "pending_maturity_xmr": round(float(row_p[0] or 0.0), 12) if row_p else 0.0,
        "community_payouts_excluded": True,
    }

