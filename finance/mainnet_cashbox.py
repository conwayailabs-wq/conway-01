"""Read-only Mainnet Cashbox ("fazer caixa") aggregator for Conway Agent.

Consolidates all known mainnet assets and mined earnings into one auditable view:
  1. SOL (total, gas reserve, spendable, USD value if price available else UNKNOWN)
  2. USDC (liquid dollars on Solana Mainnet)
  3. SPL / Token-2022 tokens (separated into LIQUID vs LOCKED / frozen / vesting)
  4. Mined earnings ("já minerado": P2Pool XMR estimated/actual + USD)
  5. Totals: liquid_cash_usd, locked_value_usd, mined_value_usd, total_mainnet_usd

Strict honesty rule:
  - Read-only: never signs, never broadcasts, never accesses private keys.
  - Never fabricates prices: if a token/asset lacks a verified USD price, its USD
    value is reported as "UNKNOWN" and listed under `missing_prices`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import json
import logging
import os
import sqlite3
import time
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional

_log = logging.getLogger(__name__)

UNKNOWN = "UNKNOWN"
SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
_CASHBOX_CACHE_TTL_SEC = 15.0
_DEFAULT_CASHBOX_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}


def _rpc_post(rpc_url: str, method: str, params: list[Any], timeout: float = 8.0) -> Any:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    req = urllib.request.Request(
        rpc_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "error" in data and data["error"]:
        raise RuntimeError(f"RPC error ({method}): {data['error']}")
    return data.get("result")


def fetch_mainnet_onchain_snapshot(
    wallet_address: str,
    rpc_url: str,
    *,
    usdc_mint: str,
    locked_mints: Iterable[str] = (),
    locked_accounts: Iterable[str] = (),
    rpc_caller: Optional[Callable[[str, str, list[Any]], Any]] = None,
) -> Dict[str, Any]:
    """Read SOL, USDC, liquid SPL tokens, and locked/frozen SPL tokens from Solana RPC."""
    if not wallet_address:
        return {
            "status": "NO_WALLET",
            "sol_balance": 0.0,
            "usdc_balance": 0.0,
            "liquid_tokens": [],
            "locked_tokens": [],
            "error": "No public wallet address configured",
        }

    locked_mint_set = {str(m).strip() for m in locked_mints if str(m).strip()}
    locked_acct_set = {str(a).strip() for a in locked_accounts if str(a).strip()}

    if rpc_caller is None:
        with ThreadPoolExecutor(max_workers=3) as executor:
            bal_fut = executor.submit(_rpc_post, rpc_url, "getBalance", [wallet_address], 5.0)
            spl_fut = executor.submit(
                _rpc_post,
                rpc_url,
                "getTokenAccountsByOwner",
                [wallet_address, {"programId": SPL_TOKEN_PROGRAM}, {"encoding": "jsonParsed"}],
                5.0,
            )
            t22_fut = executor.submit(
                _rpc_post,
                rpc_url,
                "getTokenAccountsByOwner",
                [wallet_address, {"programId": TOKEN_2022_PROGRAM}, {"encoding": "jsonParsed"}],
                5.0,
            )
            bal_res = bal_fut.result()
            token_results = [
                (SPL_TOKEN_PROGRAM, spl_fut.result()),
                (TOKEN_2022_PROGRAM, t22_fut.result()),
            ]
    else:
        bal_res = rpc_caller(rpc_url, "getBalance", [wallet_address])
        token_results = [
            (
                program_id,
                rpc_caller(
                    rpc_url,
                    "getTokenAccountsByOwner",
                    [wallet_address, {"programId": program_id}, {"encoding": "jsonParsed"}],
                ),
            )
            for program_id in (SPL_TOKEN_PROGRAM, TOKEN_2022_PROGRAM)
        ]

    lamports = int((bal_res or {}).get("value", 0) or 0)
    sol_balance = round(lamports / 1_000_000_000.0, 9)

    usdc_balance = 0.0
    liquid_tokens: List[Dict[str, Any]] = []
    locked_tokens: List[Dict[str, Any]] = []

    for program_id, res in token_results:
        for item in (res or {}).get("value", []) or []:
            acct_pubkey = str(item.get("pubkey") or "")
            parsed = (
                ((item.get("account") or {}).get("data") or {}).get("parsed") or {}
            )
            info = parsed.get("info") or {}
            mint = str(info.get("mint") or "")
            state = str(info.get("state") or "initialized").lower()
            tok_amt = info.get("tokenAmount") or {}
            ui_amount = float(tok_amt.get("uiAmount") or 0.0)
            decimals = int(tok_amt.get("decimals") or 0)
            delegated = info.get("delegatedAmount") or {}
            delegated_ui = float(delegated.get("uiAmount") or 0.0)

            is_locked = (
                state == "frozen"
                or mint in locked_mint_set
                or acct_pubkey in locked_acct_set
            )

            entry = {
                "account": acct_pubkey,
                "mint": mint,
                "program": "token-2022" if program_id == TOKEN_2022_PROGRAM else "spl-token",
                "amount": ui_amount,
                "decimals": decimals,
                "state": state,
                "delegated_amount": delegated_ui,
                "lock_reason": (
                    "frozen"
                    if state == "frozen"
                    else ("configured_lock" if is_locked else None)
                ),
            }

            if mint == usdc_mint and not is_locked:
                usdc_balance += ui_amount
            elif is_locked:
                locked_tokens.append(entry)
            elif ui_amount > 0:
                liquid_tokens.append(entry)

    return {
        "status": "OK",
        "wallet_address": wallet_address,
        "sol_balance": sol_balance,
        "usdc_balance": round(usdc_balance, 6),
        "liquid_tokens": liquid_tokens,
        "locked_tokens": locked_tokens,
        "observed_at": time.time(),
    }


def read_mining_earnings(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Read already-mined XMR/USD earnings from miner_shares_log & p2pool_variance_log."""
    if db_path is None:
        from database import get_db_file

        db_path = get_db_file()

    if not db_path or not os.path.exists(db_path):
        return {
            "status": "NO_DATA",
            "mined_xmr_estimated": 0.0,
            "mined_usd_estimated": 0.0,
            "p2pool_actual_xmr": 0.0,
            "shares_count": 0,
        }

    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        est_xmr, est_usd, shares = 0.0, 0.0, 0
        if "miner_shares_log" in tables:
            row = conn.execute(
                "SELECT COALESCE(SUM(estimated_xmr), 0.0), "
                "COALESCE(SUM(estimated_usd), 0.0), COUNT(*) FROM miner_shares_log"
            ).fetchone()
            if row:
                est_xmr = float(row[0] or 0.0)
                est_usd = float(row[1] or 0.0)
                shares = int(row[2] or 0)

        actual_xmr = 0.0
        if "p2pool_variance_log" in tables:
            row2 = conn.execute(
                "SELECT COALESCE(SUM(actual_p2pool_reward_xmr), 0.0) FROM p2pool_variance_log"
            ).fetchone()
            if row2:
                actual_xmr = float(row2[0] or 0.0)

        return {
            "status": "OK" if (shares > 0 or actual_xmr > 0) else "NO_SHARES_YET",
            "mined_xmr_estimated": round(est_xmr, 8),
            "mined_usd_estimated": round(est_usd, 4),
            "p2pool_actual_xmr": round(actual_xmr, 8),
            "shares_count": shares,
        }
    finally:
        conn.close()


def compute_mainnet_cashbox(
    *,
    wallet_address: Optional[str] = None,
    rpc_url: Optional[str] = None,
    prices_usd: Optional[Dict[str, float]] = None,
    locked_mints: Optional[Iterable[str]] = None,
    locked_accounts: Optional[Iterable[str]] = None,
    db_path: Optional[str] = None,
    rpc_caller: Optional[Callable[[str, str, list[Any]], Any]] = None,
) -> Dict[str, Any]:
    """Compute full mainnet cashbox: SOL + USDC + SPL liquid/locked + mined XMR/USD."""
    from config import config

    use_cache = (
        wallet_address is None
        and rpc_url is None
        and prices_usd is None
        and locked_mints is None
        and locked_accounts is None
        and db_path is None
        and rpc_caller is None
    )
    if (
        use_cache
        and _DEFAULT_CASHBOX_CACHE["data"] is not None
        and (time.time() - float(_DEFAULT_CASHBOX_CACHE["ts"])) < _CASHBOX_CACHE_TTL_SEC
    ):
        return copy.deepcopy(_DEFAULT_CASHBOX_CACHE["data"])

    eff_wallet = (
        wallet_address
        or getattr(config, "TREASURY_OWNER_WALLET", "")
        or ""
    ).strip()
    if not eff_wallet:
        try:
            from wallet import agent_wallet

            eff_wallet = (agent_wallet.get_public_address() or "").strip()
        except Exception:
            eff_wallet = ""

    eff_rpc = rpc_url or getattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com")
    usdc_mint = getattr(
        config,
        "MAINNET_USDC_MINT",
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    )
    eff_locked_mints = list(locked_mints or [])
    env_locked_mints = os.getenv("LOCKED_TOKEN_MINTS", "")
    if env_locked_mints:
        eff_locked_mints.extend([x.strip() for x in env_locked_mints.split(",") if x.strip()])

    eff_locked_accts = list(locked_accounts or [])
    env_locked_accts = os.getenv("LOCKED_TOKEN_ACCOUNTS", "")
    if env_locked_accts:
        eff_locked_accts.extend([x.strip() for x in env_locked_accts.split(",") if x.strip()])

    try:
        onchain = fetch_mainnet_onchain_snapshot(
            eff_wallet,
            eff_rpc,
            usdc_mint=usdc_mint,
            locked_mints=eff_locked_mints,
            locked_accounts=eff_locked_accts,
            rpc_caller=rpc_caller,
        )
    except Exception as exc:
        onchain = {
            "status": f"RPC_ERROR:{type(exc).__name__}",
            "wallet_address": eff_wallet,
            "sol_balance": 0.0,
            "usdc_balance": 0.0,
            "liquid_tokens": [],
            "locked_tokens": [],
            "error": str(exc),
        }

    mining = read_mining_earnings(db_path=db_path)

    price_map = {str(k): float(v) for k, v in (prices_usd or {}).items() if v is not None}
    if prices_usd is None:
        try:
            from economic_core.sol_price import get_sol_usd_price

            sol_raw = get_sol_usd_price()
            sol_p = sol_raw.get("price") if isinstance(sol_raw, dict) else sol_raw
            if sol_p is not None and float(sol_p) > 0:
                price_map["SOL"] = float(sol_p)
        except Exception as exc:  # noqa: BLE001
            _log.warning("cashbox: SOL price lookup failed: %s", exc)
    missing_prices: List[str] = []

    sol_total = float(onchain.get("sol_balance") or 0.0)
    gas_reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.01) or 0.01)
    sol_spendable = round(max(0.0, sol_total - gas_reserve), 9)

    sol_price = price_map.get("SOL")
    sol_usd_val: Any = round(sol_total * sol_price, 4) if sol_price is not None else UNKNOWN
    sol_spendable_usd: Any = (
        round(sol_spendable * sol_price, 4) if sol_price is not None else UNKNOWN
    )
    if sol_total > 0 and sol_price is None:
        missing_prices.append("SOL")

    usdc_bal = float(onchain.get("usdc_balance") or 0.0)
    liquid_cash_usd = usdc_bal + (float(sol_usd_val) if isinstance(sol_usd_val, float) else 0.0)

    for tok in onchain.get("liquid_tokens", []):
        p = price_map.get(tok["mint"])
        if p is not None:
            tok["usd_price"] = p
            tok["usd_value"] = round(tok["amount"] * p, 4)
            liquid_cash_usd += tok["usd_value"]
        else:
            tok["usd_price"] = UNKNOWN
            tok["usd_value"] = UNKNOWN
            if tok["amount"] > 0:
                missing_prices.append(tok["mint"])

    locked_value_usd = 0.0
    for tok in onchain.get("locked_tokens", []):
        p = price_map.get(tok["mint"])
        if p is not None:
            tok["usd_price"] = p
            tok["usd_value"] = round(tok["amount"] * p, 4)
            locked_value_usd += tok["usd_value"]
        else:
            tok["usd_price"] = UNKNOWN
            tok["usd_value"] = UNKNOWN
            if tok["amount"] > 0:
                missing_prices.append(f"{tok['mint']}(locked)")

    mined_usd = float(mining.get("mined_usd_estimated") or 0.0)
    xmr_price = price_map.get("XMR")
    if mined_usd == 0.0 and mining.get("p2pool_actual_xmr", 0.0) > 0 and xmr_price is not None:
        mined_usd = round(float(mining["p2pool_actual_xmr"]) * xmr_price, 4)

    total_mainnet_usd = round(liquid_cash_usd + locked_value_usd + mined_usd, 4)

    ready_to_start = (sol_spendable > 0 or usdc_bal > 0) and onchain.get("status") == "OK"
    if onchain.get("status") != "OK":
        readiness_reason = f"On-chain RPC unavailable ({onchain.get('status')})"
    elif sol_spendable <= 0 and usdc_bal <= 0:
        readiness_reason = "Insufficient spendable SOL above gas reserve and zero liquid USDC"
    else:
        readiness_reason = "Liquid capital available to start autonomous work"

    result = {
        "network": "solana-mainnet" if "mainnet" in str(eff_rpc).lower() else str(eff_rpc),
        "onchain_status": onchain.get("status"),
        "wallet_address": eff_wallet,
        "sol": {
            "total": sol_total,
            "gas_reserve": gas_reserve,
            "spendable": sol_spendable,
            "usd_price": sol_price if sol_price is not None else UNKNOWN,
            "usd_value": sol_usd_val,
            "spendable_usd": sol_spendable_usd,
        },
        "usdc": {
            "balance": usdc_bal,
            "usd_value": round(usdc_bal, 6),
        },
        "spl_tokens": {
            "liquid": onchain.get("liquid_tokens", []),
            "locked": onchain.get("locked_tokens", []),
        },
        "mining": mining,
        "totals": {
            "liquid_cash_usd": round(liquid_cash_usd, 4),
            "locked_value_usd": round(locked_value_usd, 4),
            "mined_value_usd": round(mined_usd, 4),
            "total_mainnet_usd": total_mainnet_usd,
            "pricing_status": "PARTIAL_UNKNOWN" if missing_prices else "COMPLETE",
            "missing_prices": missing_prices,
        },
        "work_readiness": {
            "ready_to_start_work": ready_to_start,
            "reason": readiness_reason,
            "spendable_sol": sol_spendable,
            "spendable_usdc": usdc_bal,
        },
    }
    if use_cache:
        _DEFAULT_CASHBOX_CACHE["data"] = copy.deepcopy(result)
        _DEFAULT_CASHBOX_CACHE["ts"] = time.time()
    return result

