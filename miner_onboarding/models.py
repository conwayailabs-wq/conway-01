"""
miner_onboarding/models.py
==========================
Database schemas and persistence layer for machine onboarding, shares ledger,
variance reconciliation, and fraud prevention.
"""
from __future__ import annotations

import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

def get_default_db_path() -> str:
    return os.getenv("CONWAY_DB_PATH") or "data/conway_agent.db"

DEFAULT_DB_PATH = get_default_db_path()

# State Machine for Registered Machines
STATE_REGISTRADA = "REGISTRADA"
STATE_TESTES_PENDENTES = "TESTES_PENDENTES"
STATE_TESTES_APROVADOS = "TESTES_APROVADOS"
STATE_PAGANDO = "PAGANDO"
STATE_QUITADA = "QUITADA"
STATE_EMITIDA = "EMITIDA"
STATE_MINERACAO_LIVRE = "MINERACAO_LIVRE"
STATE_BLOQUEADA = "BLOQUEADA"

VALID_TRANSITIONS = {
    STATE_REGISTRADA: [STATE_TESTES_PENDENTES, STATE_BLOQUEADA],
    STATE_TESTES_PENDENTES: [STATE_TESTES_APROVADOS, STATE_BLOQUEADA],
    STATE_TESTES_APROVADOS: [STATE_PAGANDO, STATE_BLOQUEADA],
    STATE_PAGANDO: [STATE_QUITADA, STATE_BLOQUEADA],
    STATE_QUITADA: [STATE_EMITIDA, STATE_BLOQUEADA],
    STATE_EMITIDA: [STATE_MINERACAO_LIVRE, STATE_BLOQUEADA],
    STATE_MINERACAO_LIVRE: [STATE_BLOQUEADA],
    STATE_BLOQUEADA: [STATE_REGISTRADA],  # Desbloqueio manual pelo operador
}


def sanitize_legacy_plaintext_cards(conn: sqlite3.Connection) -> int:
    """Idempotently replace legacy synthetic plaintext card_number/cvv with masked values.

    Never deletes rows or alters balances/status/signatures.
    """
    cur = conn.execute(
        """
        UPDATE x402_native_agent_cards
        SET card_number = masked_pan, cvv = ''
        WHERE card_number != masked_pan OR cvv != ''
        """
    )
    return int(cur.rowcount or 0)


def init_miner_db(db_path: Optional[str] = None) -> None:
    """Initializes tables for miner onboarding pipeline with idempotency."""
    if db_path is None:
        db_path = get_default_db_path()
    conn = sqlite3.connect(db_path, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("PRAGMA synchronous=NORMAL;")

    # 1. Registered Machines
    cur.execute("""
        CREATE TABLE IF NOT EXISTS miner_machines (
            id TEXT PRIMARY KEY,
            miner_id TEXT UNIQUE NOT NULL,
            monero_payout_wallet TEXT NOT NULL,
            solana_delivery_wallet TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'REGISTRADA',
            test_payment_sig TEXT,
            test_passed INTEGER NOT NULL DEFAULT 0,
            accumulated_credit_usd REAL NOT NULL DEFAULT 0.0,
            accumulated_shares_count INTEGER NOT NULL DEFAULT 0,
            accumulated_difficulty REAL NOT NULL DEFAULT 0.0,
            target_amount_usd REAL NOT NULL DEFAULT 20.0,
            passport_id TEXT,
            card_id TEXT,
            rejection_reason TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
    """)

    # 2. Machine Hardware & Network Tests
    cur.execute("""
        CREATE TABLE IF NOT EXISTS miner_test_results (
            id TEXT PRIMARY KEY,
            miner_id TEXT NOT NULL,
            hashrate_hps REAL NOT NULL,
            client_version TEXT NOT NULL,
            latency_ms REAL NOT NULL,
            protocol_verified INTEGER NOT NULL,
            passed INTEGER NOT NULL,
            checked_at REAL NOT NULL,
            FOREIGN KEY (miner_id) REFERENCES miner_machines(miner_id)
        )
    """)

    # 3. Stratum Shares Ledger (Idempotent per share submission)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS miner_shares_ledger (
            id TEXT PRIMARY KEY,
            miner_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            nonce TEXT NOT NULL,
            difficulty REAL NOT NULL,
            p2pool_diff REAL NOT NULL,
            estimated_xmr REAL NOT NULL,
            estimated_usd REAL NOT NULL,
            xmr_price_usd REAL NOT NULL,
            destination_wallet TEXT NOT NULL,
            timestamp REAL NOT NULL,
            UNIQUE(miner_id, job_id, nonce)
        )
    """)

    # 4. Variance Reconciliation Ledger (Expected vs Actual P2Pool Won Blocks)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS miner_variance_reconciliation (
            id TEXT PRIMARY KEY,
            period_start REAL NOT NULL,
            period_end REAL NOT NULL,
            total_credits_granted_xmr REAL NOT NULL,
            total_credits_granted_usd REAL NOT NULL,
            actual_p2pool_reward_xmr REAL NOT NULL,
            variance_delta_xmr REAL NOT NULL,
            variance_absorbed_by TEXT NOT NULL DEFAULT 'AGENT_TREASURY_BUFFER',
            reconciliation_status TEXT NOT NULL DEFAULT 'BALANCED',
            timestamp REAL NOT NULL
        )
    """)

    # 5. Core Native Agent Cards (AAC-402)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS x402_native_agent_cards (
            id TEXT PRIMARY KEY,
            order_id TEXT UNIQUE NOT NULL,
            agent_id TEXT NOT NULL,
            agent_pubkey TEXT NOT NULL,
            cartorio_attestation TEXT NOT NULL,
            card_brand TEXT NOT NULL DEFAULT 'X402_NATIVE',
            card_type TEXT NOT NULL DEFAULT 'AI_AUTONOMOUS_VIRTUAL',
            masked_pan TEXT NOT NULL,
            card_number TEXT NOT NULL,
            exp_month INTEGER NOT NULL,
            exp_year INTEGER NOT NULL,
            cvv TEXT NOT NULL,
            currency TEXT NOT NULL DEFAULT 'USD',
            initial_balance_usd REAL NOT NULL,
            current_balance_usd REAL NOT NULL,
            issuance_fee_usd REAL NOT NULL DEFAULT 0.0,
            cardholder_name TEXT NOT NULL,
            billing_address TEXT NOT NULL,
            allowed_categories TEXT NOT NULL,
            spending_limit_per_tx REAL NOT NULL,
            payment_signature TEXT UNIQUE NOT NULL,
            client_key_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at REAL NOT NULL,
            last_spent_at REAL NOT NULL
        )
    """)

    # 6. Sovereign Agent Passports
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            solana_pubkey TEXT NOT NULL,
            card_id TEXT NOT NULL,
            card_masked_pan TEXT NOT NULL,
            pq_algorithm TEXT NOT NULL DEFAULT 'ED25519-SHAKE256-FIPS204-ENVELOPE',
            pq_public_key_hex TEXT NOT NULL,
            attractor_params TEXT NOT NULL,
            poincare_coords TEXT NOT NULL,
            mrz_line1 TEXT NOT NULL,
            mrz_line2 TEXT NOT NULL,
            cartorio_seal TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )
    """)

    # Indexes
    cur.execute("CREATE INDEX IF NOT EXISTS idx_miner_solana ON miner_machines(solana_delivery_wallet)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_miner_status ON miner_machines(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_shares_miner ON miner_shares_ledger(miner_id)")

    sanitize_legacy_plaintext_cards(conn)

    conn.commit()
    conn.close()


def transition_miner_state(
    miner_id: str,
    new_state: str,
    reason: Optional[str] = None,
    db_path: Optional[str] = None
) -> tuple[bool, str]:
    """Safely transitions machine state enforcing the authorized state machine graph."""
    if db_path is None:
        db_path = get_default_db_path()
    conn = sqlite3.connect(db_path, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA synchronous=NORMAL;")

    row = cur.execute("SELECT status FROM miner_machines WHERE miner_id = ?", (miner_id,)).fetchone()
    if not row:
        conn.close()
        return False, f"Máquina {miner_id} não encontrada"

    current_state = row[0]
    allowed_next = VALID_TRANSITIONS.get(current_state, [])
    if new_state not in allowed_next:
        conn.close()
        return False, f"Transição de estado ilegal: {current_state} -> {new_state}. Permitidas: {allowed_next}"

    now = time.time()
    cur.execute(
        "UPDATE miner_machines SET status = ?, rejection_reason = ?, updated_at = ? WHERE miner_id = ?",
        (new_state, reason, now, miner_id)
    )
    conn.commit()
    conn.close()
    return True, f"Estado atualizado com sucesso para {new_state}"
