"""Incinerator helpers — detect near-zero-liquidity tokens and stage burn txs.

This module is intentionally conservative: it only *stages* burn transactions
as `BURN_TOKEN` entries (PENDING_APPROVAL) so humans can review before any
on-chain action. It uses DexScreener for liquidity checks (free, read-only).
"""
from __future__ import annotations

import time
import urllib.request
import json
from typing import Any, Dict, List, Optional

from database import get_db, log_audit, autonomy_kv_get, autonomy_kv_set
from agents_store import DEFAULT_AGENT_ID
from config import config

DEXSCREENER_API = "https://api.dexscreener.com/latest/dex/tokens/{mint}"


def _query_dexscreener(mint: str) -> Dict[str, Any]:
    url = DEXSCREENER_API.format(mint=mint)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Conway-Agent/Incinerator/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}


def find_low_liquidity_mints(mints: List[str], threshold_usd: float = 1.0) -> List[Dict[str, Any]]:
    """Return list of mints whose most-liquid pair reports liquidity <= threshold_usd."""
    out: List[Dict[str, Any]] = []
    for m in mints:
        data = _query_dexscreener(m)
        if not data or data.get("error"):
            log_audit("INCINERATOR_QUERY_FAILED", "WARN", f"DexScreener query failed for {m}: {data.get('error')}")
            continue
        pairs = data.get("pairs") or []
        if not pairs:
            out.append({"mint": m, "reason": "no_pairs_found", "liquidity_usd": 0.0})
            continue
        pair = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))
        liquidity = float((pair.get("liquidity") or {}).get("usd") or 0)
        if liquidity <= float(threshold_usd or 1.0):
            out.append({"mint": m, "liquidity_usd": liquidity, "pair": pair.get("pairAddress")})
    return out


def stage_burn_for_mint(mint: str, token_amount: float, agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Stage a BURN_TOKEN transaction for human review. Does not broadcast.

    Writes a `transactions` row with tx_type='BURN_TOKEN' and the mint in the
    `mint` column. Status is PENDING_APPROVAL by default (human gate).
    """
    tx_id = f"tx_burn_{int(time.time())}_{mint[:8]}"
    tx = {
        "id": tx_id,
        "tx_hash": "",
        "tx_type": "BURN_TOKEN",
        "amount": float(token_amount),
        "recipient": "BURN_ADDRESS",
        "token": mint,
        "mint": mint,
        "status": "PENDING_APPROVAL",
        "timestamp": time.time(),
        "approved_by_human": 0,
        "task_step_id": "",
        "locked_amount": float(token_amount),
        "agent_id": agent_id,
        "is_simulated": 1 if config.SIMULATION_MODE else 0,
    }
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT OR REPLACE INTO transactions (id, tx_hash, tx_type, amount, recipient, token, status, timestamp, approved_by_human, locked_amount, agent_id, mint, is_simulated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    tx["id"],
                    tx["tx_hash"],
                    tx["tx_type"],
                    tx["amount"],
                    tx["recipient"],
                    tx["token"],
                    tx["status"],
                    tx["timestamp"],
                    tx["approved_by_human"],
                    tx["locked_amount"],
                    tx["agent_id"],
                    tx["mint"],
                    tx["is_simulated"],
                ),
            )
            conn.commit()
        log_audit("INCINERATOR_STAGED", "WARN", f"Staged burn tx {tx_id} for mint {mint}", details={"tx_id": tx_id, "mint": mint, "amount": token_amount})
        return {"staged": True, "tx_id": tx_id}
    except Exception as e:
        log_audit("INCINERATOR_ERROR", "ERROR", f"Failed to stage burn for {mint}: {e}")
        return {"staged": False, "error": str(e)}


__all__ = ["find_low_liquidity_mints", "stage_burn_for_mint"]
