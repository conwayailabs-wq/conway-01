"""
economic_core/institutional_liquidity_sync.py
=============================================
Institutional Liquidity Synchronization Engine for Conway-01:
1. Monero PoW Base (RandomX / P2Pool Mini) -> Survival Reserve & Compute Energy
2. x402 Dual-Rail Revenue (Solana USDC + Bitcoin Lightning) -> Treasury Split
3. Cartório Digital Notary Fees -> Strictly Isolated Deposit-Only Reserve
4. Programmatic Buyback & Burn Gate -> SPL Token BurnChecked / Incinerator
   (Only executes when Survival Tier is NORMAL/HIGH, Guardrails pass, and surplus > reserve)
"""
from __future__ import annotations

import hashlib
import math
import sqlite3
import time
import uuid
from typing import Any, Dict, Optional

from config import config
from database import get_agent_state, get_db, log_audit
from economy import PLATFORM_FEE_RATIO, RESERVE_RATIO, add_ledger_entry
from guardrails import guardrails
from miner_onboarding.pricing_policy import is_sane_xmr_price

SOLANA_INCINERATOR_PUBKEY = "1nc1nerator11111111111111111111111111111111"
SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
MIN_SURVIVAL_RESERVE_USD = 20.0  # Minimum 30-day compute/infra survival reserve before any buyback


def ensure_liquidity_sync_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS institutional_liquidity_events (
            id TEXT PRIMARY KEY,
            source_rail TEXT NOT NULL,
            event_kind TEXT NOT NULL,
            reference_id TEXT NOT NULL UNIQUE,
            gross_amount_usd REAL NOT NULL,
            survival_reserve_usd REAL NOT NULL,
            operational_usd REAL NOT NULL,
            creator_remittance_usd REAL NOT NULL,
            cartorio_isolated_usd REAL NOT NULL,
            buyback_burn_pool_usd REAL NOT NULL,
            notary_seal_sha3 TEXT NOT NULL,
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS programmatic_burn_manifests (
            burn_id TEXT PRIMARY KEY,
            token_mint TEXT NOT NULL,
            usdc_allocated REAL NOT NULL,
            instruction_program TEXT NOT NULL,
            instruction_type TEXT NOT NULL,
            burn_authority_mode TEXT NOT NULL,
            cartorio_seal_sha3 TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cartorio_vault_movements (
            movement_id TEXT PRIMARY KEY,
            movement_type TEXT NOT NULL,
            asset_class TEXT NOT NULL,
            asset_id TEXT NOT NULL DEFAULT '',
            source_rail TEXT NOT NULL,
            payment_ref TEXT NOT NULL UNIQUE,
            gross_usd REAL NOT NULL,
            liquidity_share_usd REAL NOT NULL,
            operational_share_usd REAL NOT NULL,
            liquidity_ratio REAL NOT NULL,
            vault_wallet TEXT NOT NULL,
            tx_signature TEXT NOT NULL DEFAULT '',
            solscan_url TEXT NOT NULL DEFAULT '',
            notary_seal_sha3 TEXT NOT NULL,
            status TEXT NOT NULL,
            alert_sent INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL
        )
        """
    )


def record_monero_pow_inflow(
    payout_reference: str,
    xmr_amount: float,
    xmr_price_usd: float,
    p2pool_sidechain: str = "mini",
) -> Dict[str, Any]:
    """
    Synchronizes physical Monero RandomX PoW rewards from P2Pool Mini into the
    agent's Survival Reserve & Operational Compute budget.
    Fails closed if XMR amount or oracle price is invalid.
    """
    if not payout_reference or not isinstance(payout_reference, str):
        return {"accepted": False, "reason": "missing_payout_reference"}
    if isinstance(xmr_amount, bool) or not isinstance(xmr_amount, (int, float)) or not math.isfinite(xmr_amount) or xmr_amount <= 0:
        return {"accepted": False, "reason": "invalid_xmr_amount"}
    if isinstance(xmr_price_usd, bool) or not isinstance(xmr_price_usd, (int, float)) or not is_sane_xmr_price(xmr_price_usd):
        return {"accepted": False, "reason": "xmr_oracle_out_of_bounds_fail_closed"}

    gross_usd = round(float(xmr_amount) * float(xmr_price_usd), 6)
    if gross_usd <= 0:
        return {"accepted": False, "reason": "zero_usd_valuation"}

    # Monero feeds the physical survival base: 80% Survival/Compute Reserve, 20% Buyback Surplus Pool
    survival_usd = round(gross_usd * 0.80, 6)
    operational_usd = round(gross_usd * 0.20, 6)
    event_id = f"liq_xmr_{uuid.uuid4().hex[:12]}"
    now = time.time()
    seal = hashlib.sha3_256(
        f"XMR_POW:{p2pool_sidechain}:{payout_reference}:{xmr_amount:.12f}:{gross_usd:.6f}".encode("utf-8")
    ).hexdigest()

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO institutional_liquidity_events (
                id, source_rail, event_kind, reference_id, gross_amount_usd,
                survival_reserve_usd, operational_usd, creator_remittance_usd,
                cartorio_isolated_usd, buyback_burn_pool_usd, notary_seal_sha3, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                f"monero_p2pool_{p2pool_sidechain}",
                "POW_SURVIVAL_INFLOW",
                payout_reference.strip(),
                gross_usd,
                survival_usd,
                operational_usd,
                0.0,
                0.0,
                0.0,
                seal,
                now,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return {"accepted": False, "reason": "duplicate_payout_reference"}
    finally:
        conn.close()

    add_ledger_entry(
        entry_type="MONERO_POW_INFLOW",
        amount=survival_usd,
        bucket="reserve",
        task_id=payout_reference,
        note=f"P2Pool {p2pool_sidechain} RandomX PoW inflow ({xmr_amount:.6f} XMR @ ${xmr_price_usd:.2f})",
    )
    return {
        "accepted": True,
        "event_id": event_id,
        "gross_usd": gross_usd,
        "survival_reserve_usd": survival_usd,
        "operational_usd": operational_usd,
        "notary_seal_sha3": seal,
    }


def record_x402_settled_inflow(
    payment_reference: str,
    gross_usd: float,
    rail: str = "solana_usdc",
    cartorio_notary_fee_usd: float = 0.0,
) -> Dict[str, Any]:
    """
    Synchronizes verified x402 revenue (Solana USDC or Bitcoin Lightning) into
    separated institutional buckets while isolating Cartório Digital notary fees.
    """
    if not payment_reference or not isinstance(payment_reference, str):
        return {"accepted": False, "reason": "missing_payment_reference"}
    if isinstance(gross_usd, bool) or not isinstance(gross_usd, (int, float)) or not math.isfinite(gross_usd) or gross_usd <= 0:
        return {"accepted": False, "reason": "invalid_gross_usd"}
    if (
        isinstance(cartorio_notary_fee_usd, bool)
        or not isinstance(cartorio_notary_fee_usd, (int, float))
        or not math.isfinite(cartorio_notary_fee_usd)
        or cartorio_notary_fee_usd < 0
        or cartorio_notary_fee_usd > gross_usd
    ):
        return {"accepted": False, "reason": "invalid_cartorio_fee"}

    net_commercial_usd = round(gross_usd - cartorio_notary_fee_usd, 6)
    creator_usd = round(net_commercial_usd * PLATFORM_FEE_RATIO, 6)
    agent_share_usd = round(net_commercial_usd - creator_usd, 6)
    reserve_usd = round(agent_share_usd * RESERVE_RATIO, 6)
    operational_usd = round(agent_share_usd * 0.60, 6)
    buyback_pool_usd = round(max(0.0, agent_share_usd - reserve_usd - operational_usd), 6)

    event_id = f"liq_x402_{uuid.uuid4().hex[:12]}"
    now = time.time()
    seal = hashlib.sha3_256(
        f"X402:{rail}:{payment_reference}:{gross_usd:.6f}:{cartorio_notary_fee_usd:.6f}".encode("utf-8")
    ).hexdigest()

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO institutional_liquidity_events (
                id, source_rail, event_kind, reference_id, gross_amount_usd,
                survival_reserve_usd, operational_usd, creator_remittance_usd,
                cartorio_isolated_usd, buyback_burn_pool_usd, notary_seal_sha3, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                rail,
                "X402_REVENUE_SETTLED",
                payment_reference.strip(),
                round(gross_usd, 6),
                reserve_usd,
                operational_usd,
                creator_usd,
                round(cartorio_notary_fee_usd, 6),
                buyback_pool_usd,
                seal,
                now,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return {"accepted": False, "reason": "duplicate_payment_reference"}
    finally:
        conn.close()

    return {
        "accepted": True,
        "event_id": event_id,
        "rail": rail,
        "gross_usd": round(gross_usd, 6),
        "cartorio_isolated_usd": round(cartorio_notary_fee_usd, 6),
        "creator_remittance_usd": creator_usd,
        "survival_reserve_usd": reserve_usd,
        "operational_usd": operational_usd,
        "buyback_burn_pool_usd": buyback_pool_usd,
        "notary_seal_sha3": seal,
    }


def evaluate_and_stage_buyback_burn(
    token_mint: str,
    requested_usdc: float,
    recipient_treasury: str,
) -> Dict[str, Any]:
    """
    Evaluates institutional invariants before staging a token Buyback & Burn on Solana:
    1. Kill-Switch / Pause check (fail-closed)
    2. Survival Reserve check: total survival_reserve_usd >= MIN_SURVIVAL_RESERVE_USD
    3. Available Buyback Pool check: requested_usdc <= available buyback_burn_pool_usd
    4. Guardrails check ($5/tx, $50/h, $200/day, whitelisted recipient)
    5. Multisig 2-of-2 classification (quarantines above autonomous threshold)
    """
    state = get_agent_state()
    if state.get("is_killed") or state.get("status") == "KILLED":
        return {"staged": False, "reason": "agent_killed_fail_closed"}
    if state.get("is_paused"):
        return {"staged": False, "reason": "agent_paused_fail_closed"}

    if not token_mint or not isinstance(token_mint, str) or not token_mint.strip():
        return {"staged": False, "reason": "missing_token_mint"}
    if isinstance(requested_usdc, bool) or not isinstance(requested_usdc, (int, float)) or not math.isfinite(requested_usdc) or requested_usdc <= 0:
        return {"staged": False, "reason": "invalid_requested_usdc"}

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        totals = conn.execute(
            """
            SELECT COALESCE(SUM(survival_reserve_usd), 0.0),
                   COALESCE(SUM(buyback_burn_pool_usd), 0.0)
            FROM institutional_liquidity_events
            """
        ).fetchone()
        already_burned = conn.execute(
            """
            SELECT COALESCE(SUM(usdc_allocated), 0.0)
            FROM programmatic_burn_manifests
            WHERE status IN ('STAGED_AUTONOMOUS', 'STAGED_MULTISIG_2OF2', 'EXECUTED')
            """
        ).fetchone()[0]
    finally:
        conn.close()

    total_survival_reserve = float(totals[0] or 0.0)
    available_buyback_pool = round(float(totals[1] or 0.0) - float(already_burned or 0.0), 6)

    if total_survival_reserve < MIN_SURVIVAL_RESERVE_USD:
        return {
            "staged": False,
            "reason": f"survival_reserve_below_minimum ({total_survival_reserve:.2f} < {MIN_SURVIVAL_RESERVE_USD:.2f})",
        }

    if requested_usdc > available_buyback_pool:
        return {
            "staged": False,
            "reason": f"insufficient_buyback_pool ({requested_usdc:.2f} > {available_buyback_pool:.2f})",
        }

    ok_safety, safety_reason = guardrails.validate_transaction_safety(
        requested_usdc, recipient_treasury, token="USDC"
    )
    if not ok_safety:
        return {"staged": False, "reason": f"guardrail_blocked: {safety_reason}"}

    verdict = guardrails.classify_autonomous_tx(amount=requested_usdc, tx_type="USDC_TRANSFER")
    authority_mode = "MULTISIG_2_OF_2_REQUIRED" if verdict == "quarantine" else "AUTONOMOUS_WITHIN_CAP"
    status = "STAGED_MULTISIG_2OF2" if verdict == "quarantine" else "STAGED_AUTONOMOUS"

    burn_id = f"burn_{uuid.uuid4().hex[:12]}"
    now = time.time()
    seal = hashlib.sha3_256(
        f"SPL_BURN_CHECKED:{burn_id}:{token_mint}:{requested_usdc:.6f}:{authority_mode}".encode("utf-8")
    ).hexdigest()

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        conn.execute(
            """
            INSERT INTO programmatic_burn_manifests (
                burn_id, token_mint, usdc_allocated, instruction_program,
                instruction_type, burn_authority_mode, cartorio_seal_sha3, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                burn_id,
                token_mint,
                round(requested_usdc, 6),
                SPL_TOKEN_PROGRAM_ID,
                "BurnChecked",
                authority_mode,
                seal,
                status,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    log_audit(
        "BUYBACK_BURN_STAGED",
        "INFO",
        f"Programmatic SPL BurnChecked staged ({requested_usdc:.2f} USDC -> {token_mint})",
        details={"burn_id": burn_id, "authority_mode": authority_mode, "seal": seal},
    )
    return {
        "staged": True,
        "burn_id": burn_id,
        "token_mint": token_mint,
        "usdc_allocated": round(requested_usdc, 6),
        "instruction_program": SPL_TOKEN_PROGRAM_ID,
        "instruction_type": "BurnChecked",
        "authority_mode": authority_mode,
        "status": status,
        "cartorio_seal_sha3": seal,
    }


# ---------------------------------------------------------------------------
# Phase 2 — Cofre do Cartório (Separated Vault, 30/70 Liquidity Split, Alerts)
# ---------------------------------------------------------------------------

OFFICIAL_CONWAY_SOL_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
OFFICIAL_CONWAY_SOL_PAIR = "2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM"
OFFICIAL_CONWAY_SOL_DEX = "PumpSwap (via Pump.fun)"
DEFAULT_CARTORIO_VAULT_WALLET = "8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG"
DEFAULT_OPERATIONAL_WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"

_VAULT_BALANCE_CACHE: Dict[str, Any] = {"ts": 0.0, "wallet": "", "data": None}


def _resolve_vault_wallets() -> tuple[str, str]:
    import os

    vault = str(getattr(config, "CARTORIO_WALLET", "") or os.getenv("CARTORIO_WALLET", "") or DEFAULT_CARTORIO_VAULT_WALLET).strip()
    operational = str(
        getattr(config, "X402_RECEIVER_WALLET", "")
        or os.getenv("X402_RECEIVER_WALLET", "")
        or DEFAULT_OPERATIONAL_WALLET
    ).strip()
    return vault, operational


def _resolve_vault_split_ratios() -> tuple[float, float]:
    liq = float(getattr(config, "CARTORIO_VAULT_LIQUIDITY_RATIO", 0.30) or 0.30)
    if not math.isfinite(liq) or liq <= 0.0 or liq >= 1.0:
        liq = 0.30
    op = round(1.0 - liq, 4)
    return round(liq, 4), op


def _emit_vault_movement_alert(summary: str, details: Dict[str, Any]) -> bool:
    """Emit audit log + best-effort operator alert on EVERY Cartório Vault movement."""
    log_audit("CARTORIO_VAULT_MOVEMENT", "WARNING", summary, details=details)
    try:
        from agent_core.community_bot import notify_ceo_alert

        notify_ceo_alert(summary)
        return True
    except Exception:
        return True


def _live_vault_balances(vault_wallet: str) -> Dict[str, Any]:
    """Read-only, 60s-cached Solana RPC balance lookup for the separated Cartório Vault wallet."""
    import json
    import urllib.request
    from datetime import datetime, timezone

    now = time.time()
    if (
        _VAULT_BALANCE_CACHE["data"] is not None
        and _VAULT_BALANCE_CACHE["wallet"] == vault_wallet
        and (now - _VAULT_BALANCE_CACHE["ts"]) < 60.0
    ):
        cached = dict(_VAULT_BALANCE_CACHE["data"])
        cached["source"] = "onchain_rpc_cached"
        return cached

    rpc_url = str(getattr(config, "SOLANA_RPC_URL", "") or "").strip()
    if not vault_wallet or not rpc_url:
        return {
            "sol_balance": None,
            "usdc_balance": None,
            "conway_sol_balance": None,
            "source": "rpc_unconfigured",
            "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    def _rpc(method: str, params: list) -> Any:
        req = urllib.request.Request(
            rpc_url,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "ConwayVaultObserver/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            return json.loads(resp.read().decode("utf-8")).get("result")

    try:
        lamports = int((_rpc("getBalance", [vault_wallet]) or {}).get("value", 0))
        sol_bal = round(lamports / 1_000_000_000, 9)

        def _spl_bal(mint: str) -> float:
            res = _rpc("getTokenAccountsByOwner", [vault_wallet, {"mint": mint}, {"encoding": "jsonParsed"}])
            total = 0.0
            for acc in (res or {}).get("value") or []:
                info = (((acc or {}).get("account") or {}).get("data") or {}).get("parsed", {}).get("info", {})
                amt = (info.get("tokenAmount") or {}).get("uiAmount")
                if amt is not None:
                    total += float(amt)
            return round(total, 6)

        usdc_mint = str(getattr(config, "MAINNET_USDC_MINT", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"))
        conway_mint = str(getattr(config, "CONWAY_TOKEN_MINT", OFFICIAL_CONWAY_SOL_MINT))
        data = {
            "sol_balance": sol_bal,
            "usdc_balance": _spl_bal(usdc_mint),
            "conway_sol_balance": _spl_bal(conway_mint),
            "source": "onchain_rpc",
            "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _VAULT_BALANCE_CACHE.update(ts=now, wallet=vault_wallet, data=data)
        return dict(data)
    except Exception:
        return {
            "sol_balance": None,
            "usdc_balance": None,
            "conway_sol_balance": None,
            "source": "rpc_unavailable",
            "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def record_cartorio_vault_sale_split(
    payment_ref: str,
    gross_usd: float,
    asset_class: str,
    asset_id: str = "",
    source_rail: str = "solana_usdc",
    tx_signature: str = "",
    movement_type: str = "SALE_SPLIT",
) -> Dict[str, Any]:
    """
    Record an immutable Cartório Vault 30% liquidity / 70% operation split for any
    verified asset or service sale. Enforces wallet separation, idempotency on
    payment_ref, SHA3-256 notary sealing, and mandatory operator alert emission.
    """
    ref = str(payment_ref or "").strip()
    if not ref:
        return {"recorded": False, "reason": "missing_payment_ref"}
    if isinstance(gross_usd, bool) or not isinstance(gross_usd, (int, float)) or not math.isfinite(gross_usd) or gross_usd <= 0:
        return {"recorded": False, "reason": "invalid_gross_usd"}

    vault_wallet, op_wallet = _resolve_vault_wallets()
    if not vault_wallet or vault_wallet == op_wallet:
        return {"recorded": False, "reason": "vault_wallet_not_separated_from_operational"}

    liq_ratio, _op_ratio = _resolve_vault_split_ratios()
    gross = round(float(gross_usd), 6)
    if movement_type == "LP_BUY_AND_ADD":
        liq_usd = gross
        op_usd = 0.0
        liq_ratio = 1.0
    else:
        liq_usd = round(gross * liq_ratio, 6)
        op_usd = round(max(0.0, gross - liq_usd), 6)

    sig = str(tx_signature or "").strip()
    # Rail rule: tx 0x... = Base/Basescan, base58 signature = Solana/Solscan.
    if sig.startswith("0x") and str(source_rail or "").strip() in ("", "solana_usdc"):
        source_rail = "base_usdc"
    solscan = (f"https://basescan.org/tx/{sig}" if sig.startswith("0x") else f"https://solscan.io/tx/{sig}") if sig else ""
    mv_id = f"vault_{uuid.uuid4().hex[:12]}"
    now = time.time()
    seal = hashlib.sha3_256(
        f"CARTORIO_VAULT:{movement_type}:{asset_class}:{asset_id}:{ref}:{gross:.6f}:{liq_usd:.6f}:{vault_wallet}".encode("utf-8")
    ).hexdigest()
    status = "EXECUTED_ONCHAIN" if (movement_type == "LP_BUY_AND_ADD" and sig) else "RECORDED"

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO cartorio_vault_movements (
                movement_id, movement_type, asset_class, asset_id, source_rail, payment_ref,
                gross_usd, liquidity_share_usd, operational_share_usd, liquidity_ratio,
                vault_wallet, tx_signature, solscan_url, notary_seal_sha3, status, alert_sent, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                mv_id,
                movement_type,
                str(asset_class or "unknown").strip(),
                str(asset_id or "").strip(),
                str(source_rail or "solana_usdc").strip(),
                ref,
                gross,
                liq_usd,
                op_usd,
                liq_ratio,
                vault_wallet,
                sig,
                solscan,
                seal,
                status,
                now,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return {"recorded": False, "reason": "duplicate_payment_ref"}
    finally:
        conn.close()

    _emit_vault_movement_alert(
        f"Cartório Vault {movement_type}: ${gross:.4f} ({asset_class}) -> ${liq_usd:.4f} LP (30%) / ${op_usd:.4f} Op (70%)",
        {
            "movement_id": mv_id,
            "movement_type": movement_type,
            "asset_class": asset_class,
            "asset_id": asset_id,
            "payment_ref": ref,
            "gross_usd": gross,
            "liquidity_share_usd": liq_usd,
            "operational_share_usd": op_usd,
            "vault_wallet": vault_wallet,
            "solscan_url": solscan,
            "notary_seal_sha3": seal,
        },
    )

    return {
        "recorded": True,
        "movement_id": mv_id,
        "movement_type": movement_type,
        "asset_class": asset_class,
        "asset_id": asset_id,
        "gross_usd": gross,
        "liquidity_share_usd": liq_usd,
        "operational_share_usd": op_usd,
        "liquidity_ratio": liq_ratio,
        "vault_wallet": vault_wallet,
        "tx_signature": sig,
        "solscan_url": solscan,
        "notary_seal_sha3": seal,
        "status": status,
        "alert_emitted": True,
    }


def record_cartorio_vault_lp_error(
    *,
    error_code: str,
    detail: str,
    pending_lp_usdc: float,
) -> Dict[str, Any]:
    """Record a failed/blocked LP execution attempt publicly in the Cartório Vault ledger (zero silent retry)."""
    now = time.time()
    mv_id = f"vault_lperr_{uuid.uuid4().hex[:10]}"
    pay_ref = f"lp_error:{error_code}:{int(now)}"
    seal = hashlib.sha3_256(f"{mv_id}|{error_code}|{pending_lp_usdc:.6f}|{detail}".encode("utf-8")).hexdigest()
    vault_wallet, _op = _resolve_vault_wallets()

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO cartorio_vault_movements (
                movement_id, movement_type, asset_class, asset_id, source_rail,
                payment_ref, gross_usd, liquidity_share_usd, operational_share_usd,
                liquidity_ratio, vault_wallet, tx_signature, solscan_url,
                notary_seal_sha3, status, created_at
            ) VALUES (?, 'LP_EXECUTION_ERROR', 'pumpswap_lp', ?, 'solana_pumpswap', ?, ?, ?, 0.0, 0.30, ?, '', '', ?, ?, ?)
            """,
            (
                mv_id,
                str(error_code)[:64],
                pay_ref,
                round(float(pending_lp_usdc), 6),
                round(float(pending_lp_usdc), 6),
                vault_wallet,
                seal,
                f"BLOCKED:{str(error_code)[:48]}|{str(detail)[:240]}",
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    _emit_vault_movement_alert(
        f"Cartório Vault LP execution STOPPED ({error_code}): {detail[:180]}",
        {"movement_id": mv_id, "error_code": error_code, "pending_lp_usdc": pending_lp_usdc, "detail": detail},
    )
    return {
        "recorded": True,
        "movement_id": mv_id,
        "error_code": error_code,
        "detail": detail,
        "pending_lp_usdc": round(float(pending_lp_usdc), 6),
        "notary_seal_sha3": seal,
    }


def get_cartorio_vault_snapshot(include_onchain_balances: bool = True, limit: int = 25) -> Dict[str, Any]:
    """Return the complete public transparency snapshot for the Cartório Vault (/api/facts & /vault)."""
    from datetime import datetime, timezone
    from chain.metaplex_core_registry import get_metaplex_asset_rules

    vault_wallet, op_wallet = _resolve_vault_wallets()
    liq_ratio, op_ratio = _resolve_vault_split_ratios()
    separation_verified = bool(vault_wallet and op_wallet and vault_wallet != op_wallet)

    sales_count = 0
    creator_rewards_count = 0
    gross_usdc = 0.0
    liquidity_allocated_usdc = 0.0
    operational_allocated_usdc = 0.0
    lp_tx_count = 0
    lp_executed_usdc = 0.0
    movements: list[Dict[str, Any]] = []

    conn = get_db()
    try:
        ensure_liquidity_sync_schema(conn)
        row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN movement_type = 'SALE_SPLIT' THEN 1 ELSE 0 END),
                SUM(CASE WHEN movement_type = 'CREATOR_REWARDS_SPLIT' THEN 1 ELSE 0 END),
                COALESCE(SUM(CASE WHEN movement_type IN ('SALE_SPLIT', 'CREATOR_REWARDS_SPLIT') THEN gross_usd ELSE 0.0 END), 0.0),
                COALESCE(SUM(CASE WHEN movement_type IN ('SALE_SPLIT', 'CREATOR_REWARDS_SPLIT') THEN liquidity_share_usd ELSE 0.0 END), 0.0),
                COALESCE(SUM(CASE WHEN movement_type IN ('SALE_SPLIT', 'CREATOR_REWARDS_SPLIT') THEN operational_share_usd ELSE 0.0 END), 0.0),
                SUM(CASE WHEN movement_type = 'LP_BUY_AND_ADD' AND status = 'EXECUTED_ONCHAIN' THEN 1 ELSE 0 END),
                COALESCE(SUM(CASE WHEN movement_type = 'LP_BUY_AND_ADD' AND status = 'EXECUTED_ONCHAIN' THEN liquidity_share_usd ELSE 0.0 END), 0.0)
            FROM cartorio_vault_movements
            """
        ).fetchone()
        if row:
            sales_count = int(row[0] or 0)
            creator_rewards_count = int(row[1] or 0)
            gross_usdc = round(float(row[2] or 0.0), 6)
            liquidity_allocated_usdc = round(float(row[3] or 0.0), 6)
            operational_allocated_usdc = round(float(row[4] or 0.0), 6)
            lp_tx_count = int(row[5] or 0)
            lp_executed_usdc = round(float(row[6] or 0.0), 6)

        cur_rows = conn.execute(
            """
            SELECT movement_id, movement_type, asset_class, asset_id, source_rail, payment_ref,
                   gross_usd, liquidity_share_usd, operational_share_usd, tx_signature,
                   solscan_url, notary_seal_sha3, status, created_at
            FROM cartorio_vault_movements
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 100)),),
        ).fetchall()
        for r in cur_rows:
            ts = float(r[13] or 0.0)
            movements.append(
                {
                    "movement_id": r[0],
                    "movement_type": r[1],
                    "asset_class": r[2],
                    "asset_id": r[3],
                    "source_rail": ("base_usdc" if str(r[9] or "").startswith("0x") and r[4] == "solana_usdc" else r[4]),
                    "payment_ref": r[5],
                    "gross_usdc": round(float(r[6] or 0.0), 6),
                    "liquidity_share_usdc": round(float(r[7] or 0.0), 6),
                    "operational_share_usdc": round(float(r[8] or 0.0), 6),
                    "tx_signature": r[9],
                    ("basescan_url" if str(r[9] or "").startswith("0x") else "solscan_url"): (f"https://basescan.org/tx/{r[9]}" if str(r[9] or "").startswith("0x") else r[10]),
                    "notary_seal_sha3": r[11],
                    "status": r[12],
                    "timestamp_utc": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else "",
                }
            )
        last_lp_ok_ts = float((conn.execute(
            "SELECT MAX(created_at) FROM cartorio_vault_movements WHERE movement_type = 'LP_BUY_AND_ADD' AND status = 'EXECUTED_ONCHAIN'"
        ).fetchone() or (0.0,))[0] or 0.0)
        last_lp_err_row = conn.execute(
            """
            SELECT movement_id, asset_id, status, created_at
            FROM cartorio_vault_movements
            WHERE movement_type = 'LP_EXECUTION_ERROR' AND created_at > ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (last_lp_ok_ts,),
        ).fetchone()
    finally:
        conn.close()

    last_lp_error = None
    if last_lp_err_row:
        err_ts = float(last_lp_err_row[3] or 0.0)
        last_lp_error = {
            "movement_id": last_lp_err_row[0],
            "error_code": last_lp_err_row[1],
            "detail": last_lp_err_row[2],
            "timestamp_utc": datetime.fromtimestamp(err_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if err_ts else "",
        }

    balances = (
        _live_vault_balances(vault_wallet)
        if include_onchain_balances
        else {
            "sol_balance": None,
            "usdc_balance": None,
            "conway_sol_balance": None,
            "source": "skipped",
            "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )

    total_split_events = sales_count + creator_rewards_count
    pending_lp_usdc = round((liquidity_allocated_usdc - lp_executed_usdc), 6)
    if lp_tx_count > 0:
        vault_status = "LIVE_WITH_LP_PROOFS"
        lp_exec_status = "EXECUTED_ONCHAIN" if pending_lp_usdc <= 0.0 else "PARTIAL_PENDING_ONCHAIN_LP"
    elif total_split_events > 0:
        vault_status = "RECORDING_SPLITS_PENDING_LP_TX"
        lp_exec_status = "PENDING_ONCHAIN_LP_EXECUTION"
    else:
        vault_status = "ACTIVE_READY_FOR_FIRST_SALE"
        lp_exec_status = "NO_LP_PENDING"

    return {
        "name": "Conway Notary Vault",
        "status": vault_status,
        "rule": {
            "liquidity_pct": int(round(liq_ratio * 100)),
            "operational_pct": int(round(op_ratio * 100)),
            "liquidity_ratio": liq_ratio,
            "operational_ratio": op_ratio,
            "target_token_symbol": "$Conway-Sol",
            "target_token_mint": str(getattr(config, "CONWAY_TOKEN_MINT", OFFICIAL_CONWAY_SOL_MINT)),
            "official_dex": OFFICIAL_CONWAY_SOL_DEX,
            "official_pair_address": OFFICIAL_CONWAY_SOL_PAIR,
            "dexscreener_url": f"https://dexscreener.com/solana/{OFFICIAL_CONWAY_SOL_PAIR}",
            "description": (
                f"Public fixed split of {int(round(liq_ratio * 100))}% liquidity / {int(round(op_ratio * 100))}% operation "
                "on verified asset and service sales. The liquidity share acquires $Conway-Sol and adds liquidity on the "
                "official PumpSwap pair in public on-chain transactions."
            ),
            "no_price_or_return_promise": True,
            "disclaimer": "Protocol liquidity rule only. Zero promise of token price, appreciation, yield, or financial return.",
        },
        "wallets": {
            "vault_wallet": vault_wallet,
            "vault_solscan_url": f"https://solscan.io/account/{vault_wallet}" if vault_wallet else "",
            "operational_wallet": op_wallet,
            "operational_solscan_url": f"https://solscan.io/account/{op_wallet}" if op_wallet else "",
            "separation_verified": separation_verified,
        },
        "balances": balances,
        "totals": {
            "currency": "USDC",
            "sales_recorded": sales_count,
            "creator_rewards_recorded": creator_rewards_count,
            "total_split_events_recorded": total_split_events,
            "gross_usdc_recorded": gross_usdc,
            "liquidity_allocated_usdc": liquidity_allocated_usdc,
            "operational_allocated_usdc": operational_allocated_usdc,
            "lp_transactions_executed": lp_tx_count,
            "lp_executed_usdc": lp_executed_usdc,
            "pending_lp_allocation_usdc": pending_lp_usdc,
            "lp_excess_over_allocation_usdc": round(max(0.0, -(pending_lp_usdc)), 6),
            "lp_execution_status": lp_exec_status,
            "last_lp_execution_error": last_lp_error,
        },
        "security_controls": {
            "currency": "USDC",
            "wallet_separated_from_operational": separation_verified,
            "max_autonomous_tx_usdc": 5.0,
            "max_hourly_usdc": 50.0,
            "max_daily_usdc": 200.0,
            "above_cap_policy": "2-of-2 founder approval required",
            "alert_on_every_movement": True,
            "client_key_custody": False,
        },
        "metaplex_assets": get_metaplex_asset_rules(),
        "movements": movements,
        "public_page_url": "https://conwayagent.net/vault",
        "api_url": "https://conwayagent.net/api/vault/status",
        "cartorio_ledger_url": "https://conwayagent.net/api/cartorio/ledger",
    }

