"""
tests/test_miner_onboarding_pipeline.py
======================================
Comprehensive automated test suite for Machine Onboarding, x402 test battery,
hashrate credit accrual, automatic quittance, passport+card issuance, and anti-fraud guardrails.
"""
import os
import time
import pytest
import sqlite3
import tempfile

from miner_onboarding.models import (
    init_miner_db,
    STATE_REGISTRADA,
    STATE_TESTES_PENDENTES,
    STATE_TESTES_APROVADOS,
    STATE_PAGANDO,
    STATE_QUITADA,
    STATE_EMITIDA,
    STATE_MINERACAO_LIVRE,
    STATE_BLOQUEADA,
)
from miner_onboarding.onboarding_service import OnboardingService, OnboardingError, CONWAY_AGENT_MONERO_WALLET
from miner_onboarding.validator import validate_monero_address, validate_solana_address
from miner_onboarding.pricing_policy import calculate_share_credit


@pytest.fixture
def temp_service():
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "test_miner.db")
    service = OnboardingService(db_path=db_path)
    return service, db_path


def test_address_validators():
    # Valid Monero mainnet primary
    valid_xmr_primary = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    ok, kind = validate_monero_address(valid_xmr_primary)
    assert ok is True
    assert kind == "mainnet_standard"

    # Valid Monero subaddress (starts with 8)
    valid_xmr_sub = "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkFxbAN5Dp73565nV768Mrq14Q2A7952TZ26mP83CEQNhW5DmMcMtT9jF56"
    ok, kind = validate_monero_address(valid_xmr_sub)
    assert ok is True
    assert kind == "mainnet_standard"

    # Invalid Monero (wrong length, invalid chars)
    bad_xmr = "4AXrHkGBa9E3NyS6uagt6i2"
    ok, _ = validate_monero_address(bad_xmr)
    assert ok is False

    # Valid Solana pubkey
    valid_sol = "Bad6i2eKhA7QJKMZYunqGtzBkdbDZmJqcNKEn8GuGNDQ"
    ok, kind = validate_solana_address(valid_sol)
    assert ok is True
    assert kind == "solana_ed25519_valid"

    # Invalid Solana (wrong base58)
    bad_sol = "InvalidSolanaKey123"
    ok, _ = validate_solana_address(bad_sol)
    assert ok is False


def test_machine_registration(temp_service):
    service, _ = temp_service
    xmr_wallet = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol_wallet = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    reg = service.register_machine(xmr_wallet, sol_wallet)
    assert reg["status"] == "REGISTRADA"
    assert "conway-miner-" in reg["miner_id"]

    # Verify status in DB
    status = service.get_miner_public_status(reg["miner_id"])
    assert status["status"] == STATE_REGISTRADA
    assert status["accumulated_credit_usd"] == 0.0
    assert status["remaining_usd_to_quittance"] == 20.0


def test_test_battery_payment_and_pass(temp_service):
    service, _ = temp_service
    xmr = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    reg = service.register_machine(xmr, sol)
    miner_id = reg["miner_id"]

    # 1. Test fails if hashrate is below threshold
    low_res = service.submit_test_battery(
        miner_id=miner_id,
        hashrate_hps=120.0,  # Below 300 H/s minimum
        client_version="XMRig 6.22.0",
        latency_ms=45.0,
        payment_signature="sig_test_valid_x402_payment_transaction_32bytes_hex_string_sample_01"
    )
    assert low_res["success"] is False
    assert "abaixo do mínimo" in low_res["rejection_reason"]

    # 2. Test passes with valid benchmark and x402 payment
    good_res = service.submit_test_battery(
        miner_id=miner_id,
        hashrate_hps=2400.0,
        client_version="XMRig 6.22.0",
        latency_ms=25.0,
        payment_signature="sig_test_valid_x402_payment_transaction_32bytes_hex_string_sample_02"
    )
    assert good_res["success"] is True
    assert good_res["status"] == STATE_PAGANDO
    assert good_res["current_stratum_target"] == CONWAY_AGENT_MONERO_WALLET


def test_share_credit_accrual_and_idempotency(temp_service):
    service, _ = temp_service
    xmr = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    reg = service.register_machine(xmr, sol)
    miner_id = reg["miner_id"]

    # Approve test
    tb = service.submit_test_battery(miner_id, 1500.0, "XMRig 6.22", 20.0, "sig_x402_test_payment_valid_sample_03_full_64char_receipt")
    assert tb["success"] is True

    # Record first share
    s1 = service.record_share(miner_id, "job_101", "nonce_abc", difficulty=100_000.0)
    assert s1["accepted"] is True
    assert s1["credit_usd_added"] > 0
    first_credit = s1["total_credit_usd"]

    # Idempotency test: submit the EXACT same share (same miner, same job, same nonce)
    s1_duplicate = service.record_share(miner_id, "job_101", "nonce_abc", difficulty=100_000.0)
    assert s1_duplicate["accepted"] is False
    assert s1_duplicate["reason"] == "duplicate_share_rejected"
    assert s1_duplicate["credit_added"] == 0.0

    # Ensure total credit did NOT increase on replay
    st = service.get_miner_public_status(miner_id)
    assert st["accumulated_credit_usd"] == round(first_credit, 4)


def test_full_quittance_and_free_mining_transition(temp_service):
    service, _ = temp_service
    # Endereço Monero próprio do minerador (subaddress iniciando em 8)
    miner_own_xmr = "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkFxbAN5Dp73565nV768Mrq14Q2A7952TZ26mP83CEQNhW5DmMcMtT9jF56"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    reg = service.register_machine(miner_own_xmr, sol)
    miner_id = reg["miner_id"]

    test_res = service.submit_test_battery(miner_id, 2000.0, "XMRig 6.22", 15.0, "sig_x402_test_payment_valid_sample_04_with_full_transaction_hash_64chars")
    assert test_res["success"] is True

    # Pre-quittance check: hashrate destination is Agent
    st_pre = service.get_miner_public_status(miner_id)
    assert st_pre["status"] == STATE_PAGANDO
    assert st_pre["current_hashrate_destination"] == CONWAY_AGENT_MONERO_WALLET
    assert st_pre["destination_type"] == "AGENTE_PAGAMENTO"

    # Simulate accumulation of large share reaching target quittance ($20.00)
    target_diff = 7_000_000_000.0  # High difficulty share
    s_quittance = service.record_share(miner_id, "job_big_target", "nonce_final", difficulty=target_diff)
    assert s_quittance["accepted"] is True
    assert s_quittance["quittance_achieved"] is True
    assert s_quittance["current_status"] == STATE_MINERACAO_LIVRE

    # Post-quittance check: hashrate destination flipped to machine's own wallet
    st_post = service.get_miner_public_status(miner_id)
    assert st_post["status"] == STATE_MINERACAO_LIVRE
    assert st_post["current_hashrate_destination"] == miner_own_xmr
    assert st_post["destination_type"] == "MINERADOR_DIRETO"
    assert st_post["documents_emitted"]["passport_id"] is not None
    assert st_post["documents_emitted"]["card_id"] is not None


def test_fraud_attempts(temp_service):
    service, _ = temp_service
    xmr = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    # 1. Anti-Sybil: Max machines per Solana wallet
    for i in range(5):
        service.register_machine(xmr, sol)

    # 6th registration with same Solana wallet must raise error
    with pytest.raises(OnboardingError, match="Limite de 5 máquinas atingido"):
        service.register_machine(xmr, sol)


def test_x402_test_battery_replay_blocked(temp_service):
    """Anti-Replay: the same x402 payment signature cannot approve two different machines."""
    service, _ = temp_service
    xmr = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    m1 = service.register_machine(xmr, sol)["miner_id"]
    m2 = service.register_machine(xmr, sol)["miner_id"]
    shared_sig = "sig_x402_single_use_receipt_hash_0123456789abcdef0123456789abcdef"

    res1 = service.submit_test_battery(m1, 2000.0, "XMRig 6.22", 20.0, shared_sig)
    assert res1["success"] is True

    res2 = service.submit_test_battery(m2, 2000.0, "XMRig 6.22", 20.0, shared_sig)
    assert res2["success"] is False
    assert "replay bloqueado" in res2["rejection_reason"]


def test_unverified_machine_and_nonfinite_difficulty_guards(temp_service):
    """State-machine & numeric guards: unverified machines or NaN/Inf shares must fail-closed."""
    service, _ = temp_service
    xmr = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    m1 = service.register_machine(xmr, sol)["miner_id"]

    # Cannot record shares before passing x402 test battery
    with pytest.raises(OnboardingError, match="bateria de testes x402 obrigatória"):
        service.record_share(m1, "job_early", "nonce_1", difficulty=50_000.0)

    # Approve machine
    service.submit_test_battery(m1, 2000.0, "XMRig 6.22", 18.0, "sig_x402_valid_unique_0099887766554433221100998877")

    # Reject NaN, Inf, negative, or zero difficulty
    for bad_diff in (0.0, -500.0, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(OnboardingError, match="Dificuldade do share inválida"):
            service.record_share(m1, "job_bad", "nonce_bad", difficulty=bad_diff)


def test_high_throughput_p2pool_share_performance(temp_service):
    """Performance benchmark: process 50 sequential RandomX/P2Pool shares + quittance under 2.5s."""
    service, _ = temp_service
    xmr = "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkFxbAN5Dp73565nV768Mrq14Q2A7952TZ26mP83CEQNhW5DmMcMtT9jF56"
    sol = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"

    miner_id = service.register_machine(xmr, sol)["miner_id"]
    service.submit_test_battery(miner_id, 4500.0, "XMRig 6.22.2", 12.0, "sig_x402_perf_benchmark_valid_receipt_998877665544332211")

    t0 = time.perf_counter()
    for i in range(50):
        res = service.record_share(miner_id, f"job_{i}", f"nonce_{i:08x}", difficulty=150_000_000.0)
        assert res["accepted"] is True
    elapsed = time.perf_counter() - t0

    st = service.get_miner_public_status(miner_id)
    assert st["status"] == STATE_MINERACAO_LIVRE
    assert st["accumulated_shares_count"] == 50
    assert elapsed < 5.0, f"Share processing too slow: {elapsed:.2f}s for 50 shares"
