"""Phase 1 Shared Marketplace & Unified Order Lifecycle (economic_core/marketplace.py).

Supports humans, businesses, AI agents, and autonomous machines in one common
economic ledger with explicit state transitions:
  REQUESTED -> ACCEPTED -> IN_PROGRESS -> DELIVERED -> CONFIRMED -> SETTLED
plus terminal/exception states:
  REJECTED, CANCELLED, EXPIRED, DISPUTED, REFUNDED
"""
from __future__ import annotations

import sqlite3
import time
import uuid
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional

from config import config
from payment_service.replay_guard import is_payment_signature_reused
from security.passport_v2 import authorize_action, ensure_passport_v2_schema

OFFER_TYPES = frozenset({
    "HUMAN_SERVICE",
    "BUSINESS_SERVICE",
    "AI_SERVICE",
    "MACHINE_SERVICE",
    "DIGITAL_PRODUCT",
    "PHYSICAL_PRODUCT",
    "COMPUTE",
    "STORAGE",
    "API_DATA",
    "NOTARIZATION",
})

ALLOWED_TRANSITIONS = {
    "REQUESTED": frozenset({"ACCEPTED", "REJECTED", "CANCELLED", "EXPIRED"}),
    "ACCEPTED": frozenset({"IN_PROGRESS", "CANCELLED", "EXPIRED"}),
    "IN_PROGRESS": frozenset({"DELIVERED", "DISPUTED", "CANCELLED"}),
    "DELIVERED": frozenset({"CONFIRMED", "DISPUTED"}),
    "CONFIRMED": frozenset({"SETTLED", "DISPUTED"}),
    "DISPUTED": frozenset({"REFUNDED", "SETTLED"}),
    "SETTLED": frozenset(),
    "REJECTED": frozenset(),
    "CANCELLED": frozenset(),
    "EXPIRED": frozenset(),
    "REFUNDED": frozenset(),
}


def ensure_marketplace_schema(conn: sqlite3.Connection) -> None:
    ensure_passport_v2_schema(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS marketplace_offers (
            offer_id TEXT PRIMARY KEY,
            provider_participant_id TEXT NOT NULL,
            provider_category TEXT NOT NULL,
            offer_type TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            price_usdc REAL NOT NULL,
            payout_destination TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS marketplace_orders (
            order_id TEXT PRIMARY KEY,
            offer_id TEXT NOT NULL,
            buyer_participant_id TEXT NOT NULL,
            provider_participant_id TEXT NOT NULL,
            acting_delegate_id TEXT DEFAULT '',
            amount_usdc REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'REQUESTED',
            delivery_proof TEXT DEFAULT '',
            payment_signature TEXT DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS marketplace_reputation (
            reputation_id TEXT PRIMARY KEY,
            order_id TEXT UNIQUE NOT NULL,
            subject_participant_id TEXT NOT NULL,
            rater_participant_id TEXT NOT NULL,
            score INTEGER NOT NULL,
            comment TEXT DEFAULT '',
            created_at REAL NOT NULL
        )
        """
    )


def publish_offer(
    conn: sqlite3.Connection,
    *,
    provider_participant_id: str,
    offer_type: str,
    title: str,
    description: str = "",
    price_usdc: float,
    payout_destination: str = "",
) -> Dict[str, Any]:
    ensure_marketplace_schema(conn)
    part = conn.execute(
        "SELECT category, status, solana_pubkey FROM participants WHERE participant_id = ?",
        (provider_participant_id,),
    ).fetchone()
    if not part or part[1] != "ACTIVE":
        raise PermissionError(f"Provider participant is not ACTIVE: {provider_participant_id}")

    otype = (offer_type or "").strip().upper()
    if otype not in OFFER_TYPES:
        raise ValueError(f"Unsupported offer_type: {offer_type}")
    price = round(float(price_usdc), 6)
    if price <= 0.0:
        raise ValueError("price_usdc must be positive")
    clean_title = (title or "").strip()
    if len(clean_title) < 2:
        raise ValueError("title must be at least 2 characters")

    oid = f"ofr_{uuid.uuid4().hex[:10]}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO marketplace_offers
        (offer_id, provider_participant_id, provider_category, offer_type, title, description, price_usdc, payout_destination, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?)
        """,
        (oid, provider_participant_id, part[0], otype, clean_title, (description or "").strip(), price, (payout_destination or part[2] or "").strip(), now),
    )
    conn.commit()
    return {
        "offer_id": oid,
        "provider_participant_id": provider_participant_id,
        "provider_category": part[0],
        "offer_type": otype,
        "title": clean_title,
        "price_usdc": price,
        "status": "ACTIVE",
    }


def list_offers(conn: sqlite3.Connection, *, offer_type: Optional[str] = None) -> List[Dict[str, Any]]:
    ensure_marketplace_schema(conn)
    conn.row_factory = sqlite3.Row
    if offer_type:
        rows = conn.execute(
            "SELECT * FROM marketplace_offers WHERE status = 'ACTIVE' AND offer_type = ? ORDER BY created_at DESC",
            (offer_type.upper(),),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM marketplace_offers WHERE status = 'ACTIVE' ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def create_order(
    conn: sqlite3.Connection,
    *,
    offer_id: str,
    buyer_participant_id: str,
    acting_delegate_id: Optional[str] = None,
) -> Dict[str, Any]:
    ensure_marketplace_schema(conn)
    offer = conn.execute(
        "SELECT offer_id, provider_participant_id, price_usdc, status FROM marketplace_offers WHERE offer_id = ?",
        (offer_id,),
    ).fetchone()
    if not offer or offer[3] != "ACTIVE":
        raise KeyError(f"Active offer not found: {offer_id}")

    price = float(offer[2])
    actor = acting_delegate_id or buyer_participant_id
    authorize_action(
        conn,
        actor_participant_id=actor,
        scope="marketplace:buy",
        spend_usdc=price,
        on_behalf_of_participant_id=buyer_participant_id,
    )

    order_id = f"mord_{uuid.uuid4().hex[:10]}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO marketplace_orders
        (order_id, offer_id, buyer_participant_id, provider_participant_id, acting_delegate_id, amount_usdc, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'REQUESTED', ?, ?)
        """,
        (order_id, offer_id, buyer_participant_id, offer[1], acting_delegate_id or "", price, now, now),
    )
    conn.commit()
    return {
        "order_id": order_id,
        "offer_id": offer_id,
        "buyer_participant_id": buyer_participant_id,
        "provider_participant_id": offer[1],
        "acting_delegate_id": acting_delegate_id or "",
        "amount_usdc": price,
        "status": "REQUESTED",
    }


def verify_marketplace_usdc_settlement(
    tx_signature: str,
    *,
    expected_destination: str,
    expected_amount_usdc: float,
    usdc_mint: Optional[str] = None,
) -> Dict[str, Any]:
    """Fail-closed on-chain verification of a finalized Solana USDC settlement to the merchant destination."""
    from payment_service.reconciliation import _derive_treasury_usdc_ata, _rpc_get_transaction
    from payment_service.work_receipts import _read_ata_balance

    sig = str(tx_signature or "").strip()
    if len(sig) < 32 or len(sig) > 128:
        raise ValueError("invalid_payment_signature_format")
    dest = str(expected_destination or "").strip()
    if not dest:
        raise ValueError("merchant_payout_destination_missing")
    mint = str(usdc_mint or getattr(config, "USDC_MINT", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"))
    expected_micro = int((Decimal(str(expected_amount_usdc)) * Decimal("1000000")).to_integral_value())
    if expected_micro <= 0:
        raise ValueError("invalid_expected_amount_usdc")

    tx = _rpc_get_transaction(sig)
    if not isinstance(tx, dict):
        raise ValueError("tx_not_found_or_not_finalized")
    meta = tx.get("meta")
    if not isinstance(meta, dict) or meta.get("err") is not None:
        raise ValueError("tx_failed_onchain")

    msg = ((tx.get("transaction") or {}).get("message") or {})
    raw_keys = msg.get("accountKeys") or []
    keys: List[str] = [k["pubkey"] if isinstance(k, dict) else str(k) for k in raw_keys]
    loaded = meta.get("loadedAddresses") or {}
    for bucket in ("writable", "readonly"):
        for addr in loaded.get(bucket) or ():
            keys.append(str(addr))

    expected_ata = _derive_treasury_usdc_ata(dest, mint)
    if expected_ata not in keys:
        raise ValueError("destination_ata_not_credited")
    ata_idx = keys.index(expected_ata)
    pre_units = _read_ata_balance(meta, "preTokenBalances", ata_idx, mint, dest, allow_missing=True)
    post_units = _read_ata_balance(meta, "postTokenBalances", ata_idx, mint, dest, allow_missing=False)
    credited = post_units - pre_units
    if credited < expected_micro:
        raise ValueError(f"insufficient_usdc_amount:{credited}<{expected_micro}")
    return {
        "verified": True,
        "tx_signature": sig,
        "destination": dest,
        "destination_ata": expected_ata,
        "mint": mint,
        "credited_micro_usdc": credited,
        "expected_micro_usdc": expected_micro,
    }


def transition_order(
    conn: sqlite3.Connection,
    *,
    order_id: str,
    actor_participant_id: str,
    new_status: str,
    delivery_proof: str = "",
    payment_signature: str = "",
    verifier_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    ensure_marketplace_schema(conn)
    row = conn.execute(
        """
        SELECT o.buyer_participant_id, o.provider_participant_id, o.status,
               o.acting_delegate_id, o.amount_usdc, f.payout_destination
        FROM marketplace_orders o
        LEFT JOIN marketplace_offers f ON f.offer_id = o.offer_id
        WHERE o.order_id = ?
        """,
        (order_id,),
    ).fetchone()
    if not row:
        raise KeyError(f"Order not found: {order_id}")

    buyer_id, provider_id, current_status, delegate_id, amount_usdc, payout_dest = (
        row[0], row[1], row[2], row[3], float(row[4]), str(row[5] or "").strip()
    )
    target = (new_status or "").strip().upper()
    if target not in ALLOWED_TRANSITIONS.get(current_status, frozenset()):
        raise ValueError(f"Invalid transition {current_status} -> {target}")

    clean_sig = (payment_signature or "").strip()
    if target in ("ACCEPTED", "IN_PROGRESS", "DELIVERED", "REJECTED"):
        if actor_participant_id != provider_id:
            raise PermissionError("Only provider can perform this transition")
        if target == "DELIVERED" and not (delivery_proof or "").strip():
            raise ValueError("delivery_proof is required when marking DELIVERED")
    elif target in ("CONFIRMED", "CANCELLED"):
        if actor_participant_id not in (buyer_id, delegate_id):
            raise PermissionError("Only buyer or authorized delegate can perform this transition")
    elif target == "DISPUTED":
        if actor_participant_id not in (buyer_id, delegate_id, provider_id):
            raise PermissionError("Only buyer, authorized delegate, or provider can open a dispute")
    elif target == "REFUNDED":
        if actor_participant_id != provider_id:
            raise PermissionError("Only provider can record a non-custodial refund")
        if not clean_sig:
            raise ValueError("refund payment_signature is required for REFUNDED")
        if is_payment_signature_reused(conn, clean_sig):
            raise ValueError("payment_signature_already_used")
    elif target == "SETTLED":
        if actor_participant_id not in (buyer_id, delegate_id, provider_id):
            raise PermissionError("Only buyer, authorized delegate, or provider can settle this order")
        if not clean_sig:
            raise ValueError("payment_signature is required for SETTLED")
        if is_payment_signature_reused(conn, clean_sig):
            raise ValueError("payment_signature_already_used")
        verify = verifier_fn or verify_marketplace_usdc_settlement
        verify(
            clean_sig,
            expected_destination=payout_dest,
            expected_amount_usdc=amount_usdc,
        )

    now = time.time()
    conn.execute(
        """
        UPDATE marketplace_orders
        SET status = ?,
            delivery_proof = CASE WHEN ? != '' THEN ? ELSE delivery_proof END,
            payment_signature = CASE WHEN ? != '' THEN ? ELSE payment_signature END,
            updated_at = ?
        WHERE order_id = ?
        """,
        (target, delivery_proof, delivery_proof, clean_sig, clean_sig, now, order_id),
    )
    conn.commit()
    return {"order_id": order_id, "status": target, "updated_at": now}


def submit_reputation(
    conn: sqlite3.Connection,
    *,
    order_id: str,
    rater_participant_id: str,
    score: int,
    comment: str = "",
) -> Dict[str, Any]:
    ensure_marketplace_schema(conn)
    row = conn.execute(
        "SELECT buyer_participant_id, provider_participant_id, status FROM marketplace_orders WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    if not row:
        raise KeyError(f"Order not found: {order_id}")
    if row[2] not in ("CONFIRMED", "SETTLED"):
        raise ValueError("Reputation can only be submitted after order is CONFIRMED or SETTLED")
    if rater_participant_id != row[0]:
        raise PermissionError("Only the buyer can rate this order")
    if not 1 <= int(score) <= 5:
        raise ValueError("score must be between 1 and 5")

    rid = f"rep_{uuid.uuid4().hex[:10]}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO marketplace_reputation (reputation_id, order_id, subject_participant_id, rater_participant_id, score, comment, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (rid, order_id, row[1], rater_participant_id, int(score), (comment or "").strip()[:300], now),
    )
    conn.commit()
    return {"reputation_id": rid, "order_id": order_id, "subject_participant_id": row[1], "score": int(score)}

