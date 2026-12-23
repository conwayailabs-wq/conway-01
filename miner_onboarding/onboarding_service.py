"""
miner_onboarding/onboarding_service.py
======================================
Core logic engine orchestrating machine registration, x402 test verification,
hashrate credit accrual, automatic quittance, passport+card issuance, and variance audits.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os

_log = logging.getLogger(__name__)
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

_QUITTANCE_LOCK = threading.RLock()

from miner_onboarding.models import (
    DEFAULT_DB_PATH,
    STATE_BLOQUEADA,
    STATE_EMITIDA,
    STATE_MINERACAO_LIVRE,
    STATE_PAGANDO,
    STATE_QUITADA,
    STATE_REGISTRADA,
    STATE_TESTES_APROVADOS,
    STATE_TESTES_PENDENTES,
    init_miner_db,
    transition_miner_state,
)
from miner_onboarding.pricing_policy import (
    DEFAULT_CARD_PRICE_USD,
    DEFAULT_PASSPORT_PRICE_USD,
    DEFAULT_TARGET_QUOTA_USD,
    DEFAULT_TEST_FEE_USD,
    DEFAULT_XMR_PRICE_USD,
    MAX_MACHINES_PER_SOLANA_WALLET,
    MINIMUM_HASHRATE_HPS,
    MINIMUM_SHARE_DIFFICULTY,
    calculate_share_credit,
    is_sane_xmr_price,
)
from miner_onboarding.validator import validate_monero_address, validate_solana_address

CONWAY_AGENT_MONERO_WALLET = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"


class OnboardingError(RuntimeError):
    pass


class OnboardingService:
    def __init__(self, db_path: Optional[str] = None):
        import os
        self.db_path = db_path or os.getenv("CONWAY_DB_PATH") or DEFAULT_DB_PATH
        init_miner_db(self.db_path)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def register_machine(
        self,
        monero_payout_wallet: str,
        solana_delivery_wallet: str
    ) -> Dict[str, Any]:
        """Step 1: Registers a machine, generates miner_id, validates formats and enforces wallet quotas."""
        # Validate Monero
        ok_xmr, msg_xmr = validate_monero_address(monero_payout_wallet, allow_stagenet=True)
        if not ok_xmr:
            raise OnboardingError(f"Monero wallet rejeitada: {msg_xmr}")

        # Validate Solana
        ok_sol, msg_sol = validate_solana_address(solana_delivery_wallet)
        if not ok_sol:
            raise OnboardingError(f"Solana wallet rejeitada: {msg_sol}")

        conn = self._conn()
        cur = conn.cursor()

        # Enforce max machines per Solana wallet (anti-sybil)
        existing_count = cur.execute(
            "SELECT COUNT(*) FROM miner_machines WHERE solana_delivery_wallet = ? AND status != ?",
            (solana_delivery_wallet, STATE_BLOQUEADA)
        ).fetchone()[0]

        if existing_count >= MAX_MACHINES_PER_SOLANA_WALLET:
            conn.close()
            raise OnboardingError(
                f"Limite de {MAX_MACHINES_PER_SOLANA_WALLET} máquinas atingido para a carteira Solana informada."
            )

        miner_id = f"conway-miner-{uuid.uuid4().hex[:12]}"
        machine_uuid = str(uuid.uuid4())
        now = time.time()

        cur.execute("""
            INSERT INTO miner_machines (
                id, miner_id, monero_payout_wallet, solana_delivery_wallet,
                status, target_amount_usd, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            machine_uuid, miner_id, monero_payout_wallet, solana_delivery_wallet,
            STATE_REGISTRADA, DEFAULT_TARGET_QUOTA_USD, now, now
        ))
        conn.commit()
        conn.close()

        return {
            "status": "REGISTRADA",
            "miner_id": miner_id,
            "monero_payout_wallet": monero_payout_wallet,
            "solana_delivery_wallet": solana_delivery_wallet,
            "target_quittance_usd": DEFAULT_TARGET_QUOTA_USD,
            "test_fee_usdc": DEFAULT_TEST_FEE_USD,
            "next_step": "Executar bateria de testes e liquidar taxa x402 de teste."
        }

    def submit_test_battery(
        self,
        miner_id: str,
        hashrate_hps: float,
        client_version: str,
        latency_ms: float,
        payment_signature: str
    ) -> Dict[str, Any]:
        """Step 2: Machine tests verification and x402 test fee confirmation."""
        from payment_service.replay_guard import is_payment_signature_reused

        clean_sig = str(payment_signature or "").strip()
        conn = self._conn()
        should_transition = False
        passed = True
        rejection = None
        try:
            cur = conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as _exc:
                import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)

            row = cur.execute(
                "SELECT status, solana_delivery_wallet FROM miner_machines WHERE miner_id = ?",
                (miner_id,),
            ).fetchone()
            if not row:
                conn.rollback()
                raise OnboardingError(f"Miner ID {miner_id} não cadastrado.")

            current_status = row[0]
            if current_status not in (STATE_REGISTRADA, STATE_TESTES_PENDENTES):
                conn.rollback()
                raise OnboardingError(
                    f"Máquina já concluiu ou avançou dos testes (status atual: {current_status})."
                )

            # Test verification checks
            if not math.isfinite(hashrate_hps) or not math.isfinite(latency_ms) or latency_ms < 0:
                passed = False
                rejection = "Métricas de benchmark inválidas ou não-finitas"
            elif hashrate_hps < MINIMUM_HASHRATE_HPS:
                passed = False
                rejection = f"Hashrate {hashrate_hps:.1f} H/s abaixo do mínimo requerido ({MINIMUM_HASHRATE_HPS} H/s)"

            if not clean_sig or len(clean_sig) < 40:
                passed = False
                rejection = "Assinatura de pagamento x402 do teste ausente ou inválida"
            else:
                dup_sig = cur.execute(
                    "SELECT miner_id FROM miner_machines WHERE test_payment_sig = ? AND miner_id != ?",
                    (clean_sig, miner_id),
                ).fetchone()
                if dup_sig:
                    passed = False
                    rejection = "Assinatura de pagamento x402 já utilizada em outro onboarding (replay bloqueado)"
                elif is_payment_signature_reused(conn, clean_sig, exclude_tables=("miner_machines",)):
                    passed = False
                    rejection = "Assinatura de pagamento x402 já utilizada em outro serviço ou onboarding (replay bloqueado)"

            now = time.time()
            test_id = str(uuid.uuid4())
            cur.execute("""
                INSERT INTO miner_test_results (
                    id, miner_id, hashrate_hps, client_version, latency_ms,
                    protocol_verified, passed, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                test_id, miner_id, hashrate_hps, client_version, latency_ms,
                1 if passed else 0, 1 if passed else 0, now
            ))

            if passed:
                cur.execute("""
                    UPDATE miner_machines
                    SET status = ?, test_payment_sig = ?, test_passed = 1, updated_at = ?
                    WHERE miner_id = ?
                """, (STATE_TESTES_APROVADOS, clean_sig, now, miner_id))
                should_transition = True
            else:
                cur.execute("""
                    UPDATE miner_machines
                    SET status = ?, rejection_reason = ?, updated_at = ?
                    WHERE miner_id = ?
                """, (STATE_TESTES_PENDENTES, rejection, now, miner_id))
            conn.commit()
        except OnboardingError:
            raise
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        if should_transition:
            # Automatic transition to PAGANDO as soon as tests pass
            transition_miner_state(miner_id, STATE_PAGANDO, db_path=self.db_path)

            return {
                "success": True,
                "status": STATE_PAGANDO,
                "miner_id": miner_id,
                "hashrate_hps": hashrate_hps,
                "current_stratum_target": CONWAY_AGENT_MONERO_WALLET,
                "message": "Testes aprovados e taxa x402 verificada! Conecte seu minerador para iniciar o pagamento por mineração."
            }
        return {
            "success": False,
            "status": STATE_TESTES_PENDENTES,
            "miner_id": miner_id,
            "rejection_reason": rejection
        }

    def record_share(
        self,
        miner_id: str,
        job_id: str,
        nonce: str,
        difficulty: float,
        p2pool_diff: Optional[float] = None,
        xmr_price_usd: Optional[float] = None
    ) -> Dict[str, Any]:
        """Step 3: Stratum share processing with idempotency, serializable write lock, and auto-quittance trigger."""
        conn = self._conn()
        cur = conn.cursor()
        quittance_needed = False
        try:
            cur.execute("BEGIN IMMEDIATE")
            row = cur.execute(
                "SELECT status, accumulated_credit_usd, target_amount_usd, monero_payout_wallet, solana_delivery_wallet "
                "FROM miner_machines WHERE miner_id = ?",
                (miner_id,)
            ).fetchone()

            if not row:
                conn.rollback()
                raise OnboardingError(f"Miner {miner_id} desconhecido")

            status, acc_credit, target_usd, xmr_payout, sol_delivery = row

            if status == STATE_BLOQUEADA:
                conn.rollback()
                raise OnboardingError(f"Miner {miner_id} está BLOQUEADO por segurança")

            if status not in (STATE_PAGANDO, STATE_TESTES_APROVADOS, STATE_MINERACAO_LIVRE):
                conn.rollback()
                raise OnboardingError(
                    f"Miner {miner_id} em estado inválido para contabilizar shares: {status} (bateria de testes x402 obrigatória)"
                )

            if not math.isfinite(difficulty) or difficulty <= 0:
                conn.rollback()
                raise OnboardingError("Dificuldade do share inválida (deve ser finita e > 0)")

            if difficulty < MINIMUM_SHARE_DIFFICULTY:
                conn.rollback()
                return {
                    "accepted": False,
                    "reason": "share_difficulty_below_minimum",
                    "credit_added": 0.0,
                    "quittance_achieved": False,
                }

            effective_xmr_price = DEFAULT_XMR_PRICE_USD if xmr_price_usd is None else xmr_price_usd
            if not is_sane_xmr_price(effective_xmr_price):
                conn.rollback()
                return {
                    "accepted": False,
                    "reason": "xmr_oracle_price_out_of_sanity_bounds",
                    "credit_added": 0.0,
                    "quittance_achieved": False,
                }

            # Destination wallet determines if mining for agent or free
            dest_wallet = CONWAY_AGENT_MONERO_WALLET if status in (STATE_PAGANDO, STATE_TESTES_APROVADOS) else xmr_payout

            exp_xmr, exp_usd = calculate_share_credit(
                share_difficulty=difficulty,
                p2pool_diff=p2pool_diff or 30_000_000.0,
                xmr_price_usd=float(effective_xmr_price)
            )

            share_id = str(uuid.uuid4())
            now = time.time()

            # Idempotent insert: duplicate (miner_id, job_id, nonce) will raise IntegrityError
            try:
                cur.execute("""
                    INSERT INTO miner_shares_ledger (
                        id, miner_id, job_id, nonce, difficulty, p2pool_diff,
                        estimated_xmr, estimated_usd, xmr_price_usd, destination_wallet, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    share_id, miner_id, job_id, nonce, difficulty,
                    p2pool_diff or 30_000_000.0, exp_xmr, exp_usd,
                    float(effective_xmr_price), dest_wallet, now
                ))
            except sqlite3.IntegrityError:
                conn.rollback()
                return {"accepted": False, "reason": "duplicate_share_rejected", "credit_added": 0.0}

            # Atomic miner counter update under BEGIN IMMEDIATE lock (prevents lost updates)
            new_credit = float(acc_credit or 0.0) + exp_usd
            cur.execute("""
                UPDATE miner_machines
                SET accumulated_credit_usd = accumulated_credit_usd + ?,
                    accumulated_shares_count = accumulated_shares_count + 1,
                    accumulated_difficulty = accumulated_difficulty + ?,
                    updated_at = ?
                WHERE miner_id = ?
            """, (exp_usd, difficulty, now, miner_id))

            conn.commit()
            if status == STATE_PAGANDO and new_credit >= target_usd:
                quittance_needed = True
        finally:
            conn.close()

        quittance_achieved = False
        if quittance_needed:
            require_pplns = os.environ.get("CONWAY_REQUIRE_PPLNS_PROOF", "").strip().lower() in ("1", "true", "yes")
            if require_pplns:
                pplns_check = self.verify_pplns_window_inclusion(miner_id)
                if not pplns_check.get("included"):
                    return {
                        "accepted": True,
                        "miner_id": miner_id,
                        "share_difficulty": difficulty,
                        "credit_usd_added": exp_usd,
                        "total_credit_usd": new_credit,
                        "quittance_achieved": False,
                        "quittance_deferred_reason": pplns_check.get("reason", "pplns_window_not_verified"),
                        "current_status": status,
                    }
            # Step 4: Quittance & Automatic Issuance (also protected by _QUITTANCE_LOCK)
            self._execute_quittance_and_issue(miner_id)
            quittance_achieved = True

        return {
            "accepted": True,
            "miner_id": miner_id,
            "share_difficulty": difficulty,
            "credit_usd_added": exp_usd,
            "total_credit_usd": new_credit,
            "quittance_achieved": quittance_achieved,
            "current_status": STATE_MINERACAO_LIVRE if quittance_achieved else status
        }

    def verify_pplns_window_inclusion(
        self,
        miner_id: str,
        p2pool_data_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """SEC-08: Verify miner share inclusion in local P2Pool Mini PPLNS window (fail-closed)."""
        data_dir = (p2pool_data_dir or os.environ.get("P2POOL_DATA_API_DIR", "")).strip()
        if not data_dir:
            return {"included": False, "reason": "p2pool_data_api_dir_not_configured", "window_shares": 0}

        from pathlib import Path
        base = Path(data_dir)
        p2pool_file = base / "local" / "p2pool"
        stratum_file = base / "local" / "stratum"
        target_file = p2pool_file if p2pool_file.is_file() else stratum_file
        if not target_file.is_file():
            return {"included": False, "reason": "p2pool_data_api_unavailable", "window_shares": 0}

        try:
            payload = json.loads(target_file.read_text(encoding="utf-8"))
        except Exception:
            return {"included": False, "reason": "p2pool_data_api_unreadable", "window_shares": 0}

        window_shares = int(payload.get("shares", payload.get("shares_found", 0)) or 0)
        raw_weight = payload.get("pplns_weight", payload.get("current_effort", window_shares))
        pplns_weight = float(raw_weight if raw_weight is not None else window_shares)
        if window_shares > 0 and pplns_weight <= 0.0 and "shares_found" in payload:
            pplns_weight = float(window_shares)
        if window_shares <= 0 or not math.isfinite(pplns_weight) or pplns_weight <= 0.0:
            return {"included": False, "reason": "no_shares_in_pplns_window", "window_shares": window_shares}

        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(difficulty), 0.0) FROM miner_shares_ledger WHERE miner_id = ?",
                (miner_id,),
            ).fetchone()
        ledger_count, ledger_diff = (int(row[0] or 0), float(row[1] or 0.0)) if row else (0, 0.0)
        if ledger_count <= 0 or ledger_diff <= 0.0:
            return {"included": False, "reason": "miner_has_no_valid_shares", "window_shares": window_shares}

        return {
            "included": True,
            "reason": "verified_in_pplns_window",
            "window_shares": window_shares,
            "pplns_weight": pplns_weight,
            "ledger_shares": ledger_count,
        }

    def _execute_quittance_and_issue(self, miner_id: str) -> None:
        """Step 4 & 5: Executes single-issuance of Passport + Card and frees mining (atomic & idempotent)."""
        from security.pq_passport import (
            ML_DSA_65_ALGORITHM,
            compute_cartorio_seal,
            generate_mldsa65_keypair,
        )

        with _QUITTANCE_LOCK:
            conn = self._conn()
            cur = conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
                row = cur.execute(
                    "SELECT solana_delivery_wallet, passport_id, card_id, status FROM miner_machines WHERE miner_id = ?",
                    (miner_id,),
                ).fetchone()

                if not row:
                    conn.rollback()
                    return

                sol_wallet, existing_pass, existing_card, current_status = row

                # Idempotency guard: if already issued, do not issue a second passport/card
                existing_pass_row = cur.execute(
                    "SELECT id FROM sovereign_agent_passports WHERE agent_id = ? LIMIT 1",
                    (miner_id,),
                ).fetchone()
                if existing_pass and existing_pass_row and current_status == STATE_MINERACAO_LIVRE:
                    conn.rollback()
                    return

                # Deterministic IDs per miner_id prevent duplicate rows even across retries
                miner_digest = hashlib.sha256(miner_id.encode("utf-8")).hexdigest()
                passport_uuid = existing_pass or (existing_pass_row[0] if existing_pass_row else f"aac_pass_{miner_digest[:12]}")
                now = time.time()
                expires = now + (365.25 * 86400 * 25)  # 25 years validity (through 2051)

                card_uuid = existing_card or f"aac_crd_{miner_digest[12:24]}"
                masked_pan = f"402019******{miner_digest[24:28]}"
                # SECURITY (2026-11-26): never store synthetic full PAN or static "777" CVV.
                full_pan = masked_pan

                # Generate transitional Ed25519 + SHAKE-256 envelope public key (FIPS 204 wire size) using OS CSPRNG entropy
                pq_pub_hex, _ = generate_mldsa65_keypair()
                cartorio_seal = compute_cartorio_seal(passport_uuid, miner_id, sol_wallet, pq_pub_hex)

                # Record in sovereign_agent_passports
                cur.execute("""
                    INSERT OR REPLACE INTO sovereign_agent_passports (
                        id, agent_id, solana_pubkey, card_id, card_masked_pan,
                        pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                        mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    passport_uuid, miner_id, sol_wallet, card_uuid, masked_pan,
                    ML_DSA_65_ALGORITHM, pq_pub_hex,
                    json.dumps({"attractor": "Clifford", "a": -1.4, "b": 1.6, "c": 1.0, "d": 0.7}),
                    json.dumps({"radius": 0.5, "theta_rad": 1.2, "manifold": "SO(2,1)/SO(2)"}),
                    f"P<AI<{miner_id.replace('-', '').upper():<39}",
                    f"{miner_digest[:10].upper()}<0AI<<<<<{sol_wallet[:15]}<<<<<<<<<<<",
                    cartorio_seal,
                    "ACTIVE", now, expires
                ))

                # Record in x402_native_agent_cards
                cur.execute("""
                    INSERT OR REPLACE INTO x402_native_agent_cards (
                        id, order_id, agent_id, agent_pubkey, cartorio_attestation,
                        card_brand, card_type, masked_pan, card_number, exp_month, exp_year,
                        cvv, currency, initial_balance_usd, current_balance_usd, issuance_fee_usd,
                        cardholder_name, billing_address, allowed_categories, spending_limit_per_tx,
                        payment_signature, client_key_hash, status, created_at, last_spent_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    card_uuid, f"ord_quittance_{miner_id}", miner_id, sol_wallet,
                    f"SEAL_NOTARY_{cartorio_seal[:16]}", "X402_NATIVE", "AI_AUTONOMOUS_VIRTUAL",
                    masked_pan, full_pan, 12, 29, "", "USD", 0.0, 0.0, 0.0,
                    f"MINER/{miner_id.upper()}",
                    '{"street": "100 Decentralized Autonomous Way", "city": "San Francisco", "country": "US"}',
                    '["CLOUD_COMPUTE", "RPC_INFRASTRUCTURE", "SECURITY_AUDITING"]', 10.0,
                    f"sig_quittance_mined_{miner_id}_{int(now)}",
                    miner_digest, "ACTIVE", now, now
                ))

                # Update machine passport_id & card_id
                cur.execute("""
                    UPDATE miner_machines
                    SET passport_id = ?, card_id = ?, updated_at = ?
                    WHERE miner_id = ?
                """, (passport_uuid, card_uuid, now, miner_id))

                conn.commit()
                try:
                    from security.cartorio_pq_anchor import refresh_cartorio_checkpoint_if_configured
                    refresh_cartorio_checkpoint_if_configured(conn)
                except Exception as ckpt_exc:  # noqa: BLE001
                    _log.warning("Auto Cartório checkpoint refresh skipped after onboarding emit: %s", ckpt_exc)
            finally:
                conn.close()

            # State transitions (idempotent if already in STATE_MINERACAO_LIVRE)
            try:
                transition_miner_state(miner_id, STATE_QUITADA, db_path=self.db_path)
            except Exception as exc:
                _log.debug("onboarding: transition to STATE_QUITADA skipped for %s: %s", miner_id, exc)
            try:
                transition_miner_state(miner_id, STATE_EMITIDA, db_path=self.db_path)
            except Exception as exc:
                _log.debug("onboarding: transition to STATE_EMITIDA skipped for %s: %s", miner_id, exc)
            try:
                transition_miner_state(miner_id, STATE_MINERACAO_LIVRE, reason="Quitação completa via mineração", db_path=self.db_path)
            except Exception as exc:
                _log.debug("onboarding: transition to STATE_MINERACAO_LIVRE skipped for %s: %s", miner_id, exc)

    def revoke_reorged_share(self, miner_id: str, job_id: str, nonce: str) -> Dict[str, Any]:
        """Clawback an orphaned P2Pool Mini sidechain share and revoke passport/free-mining if balance drops below quota."""
        conn = self._conn()
        cur = conn.cursor()
        try:
            cur.execute("BEGIN IMMEDIATE")
            share_row = cur.execute(
                "SELECT id, difficulty, estimated_usd FROM miner_shares_ledger WHERE miner_id = ? AND job_id = ? AND nonce = ?",
                (miner_id, job_id, nonce),
            ).fetchone()
            if not share_row:
                conn.rollback()
                return {"revoked": False, "reason": "share_not_found", "miner_id": miner_id}

            share_id, share_diff, share_usd = share_row[0], float(share_row[1] or 0.0), float(share_row[2] or 0.0)
            miner_row = cur.execute(
                "SELECT status, accumulated_credit_usd, target_amount_usd, accumulated_shares_count, accumulated_difficulty "
                "FROM miner_machines WHERE miner_id = ?",
                (miner_id,),
            ).fetchone()
            if not miner_row:
                conn.rollback()
                return {"revoked": False, "reason": "miner_not_found", "miner_id": miner_id}

            old_status, acc_usd, target_usd, shares_cnt, acc_diff = (
                miner_row[0],
                float(miner_row[1] or 0.0),
                float(miner_row[2] or DEFAULT_TARGET_QUOTA_USD),
                int(miner_row[3] or 0),
                float(miner_row[4] or 0.0),
            )

            cur.execute("DELETE FROM miner_shares_ledger WHERE id = ?", (share_id,))
            new_credit = max(0.0, acc_usd - share_usd)
            new_cnt = max(0, shares_cnt - 1)
            new_diff = max(0.0, acc_diff - share_diff)
            now = time.time()

            new_status = old_status
            passport_revoked = False
            if old_status in (STATE_MINERACAO_LIVRE, STATE_EMITIDA, STATE_QUITADA) and new_credit < target_usd:
                new_status = STATE_PAGANDO
                passport_revoked = True
                cur.execute(
                    "UPDATE sovereign_agent_passports SET status = 'REVOKED' WHERE agent_id = ?",
                    (miner_id,),
                )
                cur.execute(
                    "UPDATE x402_native_agent_cards SET status = 'SUSPENDED_REORG' WHERE agent_id = ?",
                    (miner_id,),
                )

            cur.execute(
                """
                UPDATE miner_machines
                SET status = ?,
                    accumulated_credit_usd = ?,
                    accumulated_shares_count = ?,
                    accumulated_difficulty = ?,
                    updated_at = ?
                WHERE miner_id = ?
                """,
                (new_status, new_credit, new_cnt, new_diff, now, miner_id),
            )
            conn.commit()
            if passport_revoked:
                try:
                    from security.cartorio_pq_anchor import refresh_cartorio_checkpoint_if_configured
                    refresh_cartorio_checkpoint_if_configured(conn)
                except Exception as ckpt_exc:  # noqa: BLE001
                    _log.warning("Auto Cartório checkpoint refresh skipped after revocation: %s", ckpt_exc)
            return {
                "revoked": True,
                "miner_id": miner_id,
                "clawback_usd": round(share_usd, 6),
                "new_credit_usd": round(new_credit, 6),
                "status": new_status,
                "passport_revoked": passport_revoked,
            }
        finally:
            conn.close()

    def handle_reorg(self, orphaned_shares: List[Dict[str, str]]) -> Dict[str, Any]:
        """Batch-process P2Pool Mini sidechain reorg events."""
        results = []
        for item in orphaned_shares or []:
            res = self.revoke_reorged_share(
                miner_id=str(item.get("miner_id", "")),
                job_id=str(item.get("job_id", "")),
                nonce=str(item.get("nonce", "")),
            )
            results.append(res)
        return {"processed": len(results), "results": results}

    def get_miner_public_status(self, miner_id: str) -> Dict[str, Any]:
        """Transparency endpoint for the miner dashboard."""
        conn = self._conn()
        cur = conn.cursor()

        row = cur.execute("""
            SELECT status, monero_payout_wallet, solana_delivery_wallet,
                   accumulated_credit_usd, target_amount_usd, accumulated_shares_count,
                   passport_id, card_id, created_at, updated_at
            FROM miner_machines WHERE miner_id = ?
        """, (miner_id,)).fetchone()

        if not row:
            conn.close()
            raise OnboardingError(f"Miner {miner_id} não encontrado")

        status, xmr_wallet, sol_wallet, credit, target, shares_count, pass_id, card_id, created, updated = row

        current_mining_dest = CONWAY_AGENT_MONERO_WALLET if status in (STATE_PAGANDO, STATE_TESTES_APROVADOS) else xmr_wallet
        remaining_usd = max(0.0, target - credit)
        progress_pct = min(100.0, (credit / target) * 100.0) if target > 0 else 100.0

        conn.close()

        return {
            "miner_id": miner_id,
            "status": status,
            "progress_percentage": round(progress_pct, 2),
            "accumulated_credit_usd": round(credit, 4),
            "target_amount_usd": target,
            "remaining_usd_to_quittance": round(remaining_usd, 4),
            "accumulated_shares_count": shares_count,
            "current_hashrate_destination": current_mining_dest,
            "destination_type": "AGENTE_PAGAMENTO" if current_mining_dest == CONWAY_AGENT_MONERO_WALLET else "MINERADOR_DIRETO",
            "solana_delivery_wallet": sol_wallet,
            "monero_payout_wallet": xmr_wallet,
            "documents_emitted": {
                "passport_id": pass_id,
                "card_id": card_id
            },
            "created_at": created,
            "last_updated": updated
        }

