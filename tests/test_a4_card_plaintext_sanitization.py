"""Tests for A4: sanitize legacy plaintext card_number and cvv in x402_native_agent_cards."""
from __future__ import annotations

import sqlite3
import time

from miner_onboarding.models import init_miner_db


def test_init_miner_db_masks_legacy_plaintext_card_and_cvv(tmp_path):
    db_file = tmp_path / "a4_cards.db"
    init_miner_db(str(db_file))

    # Insert a legacy pre-2026-11-26 row with synthetic plaintext PAN and CVV.
    now = time.time()
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute(
            """
            INSERT INTO x402_native_agent_cards (
                id, order_id, agent_id, agent_pubkey, cartorio_attestation,
                card_brand, card_type, masked_pan, card_number, exp_month, exp_year,
                cvv, currency, initial_balance_usd, current_balance_usd, issuance_fee_usd,
                cardholder_name, billing_address, allowed_categories, spending_limit_per_tx,
                payment_signature, client_key_hash, status, created_at, last_spent_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "aac_crd_legacy001", "aac_ord_legacy001", "conway-01", "2FhK111111111111111111111111111111111118Vr7",
                "seal_01", "VISA", "AI_AUTONOMOUS_VIRTUAL", "402019******4524", "4020191234564524",
                10, 29, "777", "USD", 5.0, 5.0, 0.5, "AGENT/CONWAY-01", "{}", "[]", 5.0,
                "genesis_legacy_sig", "hash_legacy", "ACTIVE", now, now,
            ),
        )
        conn.commit()

    # Re-running schema init must mask card_number and clear cvv without deleting the row.
    init_miner_db(str(db_file))

    with sqlite3.connect(str(db_file)) as conn:
        row = conn.execute(
            "SELECT id, masked_pan, card_number, cvv, status, current_balance_usd "
            "FROM x402_native_agent_cards WHERE id = 'aac_crd_legacy001'"
        ).fetchone()

    assert row is not None
    assert row[1] == "402019******4524"
    assert row[2] == "402019******4524"
    assert row[3] == ""
    assert row[4] == "ACTIVE"
    assert row[5] == 5.0
