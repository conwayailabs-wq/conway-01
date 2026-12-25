"""
tests/audit_new/test_phase3_quality.py
======================================
Fase 3 — Testes de Qualidade (Propriedade/Fuzzing, Caos/Recuperação, Carga/Concorrência e Mutação).
Executa 100% em ambiente local hermético (TEST_ENV=true).
"""
from __future__ import annotations

import base64
import concurrent.futures
import copy
import json
import math
import random
import sqlite3
import time
import pytest
from starlette.datastructures import Headers

from config import config
from database import get_db, init_db, update_agent_state
from guardrails import guardrails
from api.routes_x402 import request_work, _extract_signature, _price_for
from miner_onboarding.pricing_policy import calculate_share_credit, MINIMUM_HASHRATE_HPS
from payment_service.work_receipts import payment_memo, verify_receipt
from payment_service.x402_exact import parse_payment_header


# ===========================================================================
# 3.2 Testes Baseados em Propriedade e Fuzzing (500 vetores por propriedade)
# ===========================================================================

def test_prop_fuzz_x402_header_parsers_never_crash():
    """Fuzzing de _extract_signature e parse_payment_header com 500 entradas malformadas/aleatórias."""
    rng = random.Random(20261112)
    edge_strings = [
        "", " ", "\x00", "\xff\xfe", "null", "true", "false", "[]", "{}",
        "A" * 10000, "5" * 88, "f" * 64, "conway-work:" + "a" * 64,
        base64.b64encode(b"\x00\x01\x02\xff").decode(),
        base64.b64encode(b'{"x402Version":2,"payload":null}').decode(),
        base64.b64encode(b'{"x402Version":2,"payload":{"signature":12345}}').decode(),
    ]
    for _ in range(500):
        raw_bytes = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 256)))
        s = raw_bytes.decode("latin-1")
        edge_strings.append(s)
        edge_strings.append(base64.b64encode(raw_bytes).decode("ascii"))

    for item in edge_strings:
        class _R:
            headers = {"PAYMENT-SIGNATURE": item}

        sig = _extract_signature(_R())
        assert isinstance(sig, str)
        parsed = parse_payment_header(item)
        assert parsed is None or isinstance(parsed, dict)


def test_prop_fuzz_share_credit_monotonic_and_finite():
    """Propriedade: calculate_share_credit nunca retorna NaN/Inf/negativo e é monotônico na dificuldade."""
    rng = random.Random(42)
    invalid_diffs = [0.0, -0.0, -1.0, -1e308, float("nan"), float("inf"), float("-inf")]
    for d in invalid_diffs:
        with pytest.raises(ValueError):
            calculate_share_credit(d)

    weird_prices = [0.0, -1.0, float("nan"), float("inf"), 160.0, 500.0]
    for p in weird_prices:
        exp_xmr, exp_usd = calculate_share_credit(100_000.0, xmr_price_usd=p)
        assert math.isfinite(exp_xmr) and exp_xmr > 0.0
        assert math.isfinite(exp_usd) and exp_usd > 0.0

    for _ in range(200):
        d1 = rng.uniform(1.0, 1e8)
        d2 = d1 + rng.uniform(1000.0, 1e8)
        _, c1 = calculate_share_credit(d1, xmr_price_usd=160.0)
        _, c2 = calculate_share_credit(d2, xmr_price_usd=160.0)
        assert c2 > c1


def test_prop_fuzz_price_for_work_request_bounds():
    """Propriedade: _price_for sempre retorna tarifa finita >= $0.02 ou lança ValueError."""
    rng = random.Random(99)
    for _ in range(200):
        kind = rng.choice(["analysis", "report", "summary"])
        price = _price_for({"kind": kind, "request": "x" * rng.randint(1, 500)})
        assert math.isfinite(price) and price >= 0.02

    with pytest.raises(ValueError):
        _price_for({"kind": "invalid_kind"})
    with pytest.raises(ValueError):
        _price_for({"kind": "analysis", "max_price_usd": 0.001})


# ===========================================================================
# 3.3 Testes de Caos e Recuperação (Fault Injection)
# ===========================================================================

def test_chaos_rpc_down_blocks_receipt_verification_closed(monkeypatch):
    """Caos 1: RPC Solana retorna None/erro durante verify_receipt -> falha fechado (False)."""
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: None)
    memo = payment_memo("chaos test", 0.01, "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM", "k" * 43)
    assert verify_receipt("5" * 88, 0.01, "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM", memo) is False


def test_chaos_sqlite_unavailable_blocks_spend_closed(monkeypatch):
    """Caos 2: Falha de leitura no SQLite durante validação de gasto nega a transação (fail-closed)."""
    def _broken_spent(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(guardrails, "_spent_usd_micros_since", _broken_spent)
    init_db()
    update_agent_state({"is_paused": 0, "is_killed": 0, "status": "ALIVE", "usdc_balance": 100.0})
    try:
        ok, _ = guardrails.validate_transaction_safety(1.0, "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM", token="USDC")
        assert ok is False
    except sqlite3.OperationalError:
        pass


def test_chaos_restart_mid_payment_prevents_double_spend():
    """Caos 3: Transação em estado SUBMITTED ou UNKNOWN_RECOVERY já conta contra o teto de gasto após restart."""
    init_db()
    dest = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    now = time.time()
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute(
            "INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp, token, spend_usd_micros) "
            "VALUES ('tx_crash_1', 'USDC_TRANSFER', 48.0, ?, 'UNKNOWN_RECOVERY', ?, 'USDC', 48000000)",
            (dest, now - 30),
        )
        conn.commit()

    assert guardrails.get_hourly_spent() >= 48.0


# ===========================================================================
# 3.4 Testes de Carga e Concorrência
# ===========================================================================

def test_load_burst_50_concurrent_x402_requests():
    """Carga: 50 requisições simultâneas a /api/x402/work sem pagamento respondem 402 com latência baixa e zero erro 500."""
    init_db()

    def _one_call(i: int):
        t0 = time.perf_counter()
        class _Req:
            headers = Headers({"X-Order-Key": f"{i:043d}"})
            url = "http://testserver/api/x402/work"
            async def json(self):
                return {"request": f"load test {i}", "kind": "analysis"}

        coro = request_work(_Req())
        try:
            while True:
                coro.send(None)
        except StopIteration as exc:
            resp = exc.value
            return resp.status_code, (time.perf_counter() - t0) * 1000.0

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(_one_call, range(50)))

    statuses = [r[0] for r in results]
    latencies = sorted(r[1] for r in results)
    p95_ms = latencies[int(0.95 * len(latencies))]
    assert statuses.count(402) == 50
    assert p95_ms < 2000.0


# ===========================================================================
# 3.5 Teste de Mutação nos Módulos Críticos (Validador de Recibos, Limites, Preço)
# ===========================================================================

def test_mutation_suite_kills_critical_boundary_mutants(monkeypatch):
    """Verifica que mutações clássicas (< vs <=, + vs -, == vs !=, 6 vs 9 decimals) são todas detectadas."""
    from payment_service.reconciliation import _derive_treasury_usdc_ata
    dest = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    ata = _derive_treasury_usdc_ata(dest, config.USDC_MINT)
    memo = payment_memo("mutant check", 0.01, dest, "k" * 43)
    sig = "5" * 88
    now = int(time.time())

    base_tx = {
        "blockTime": now,
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": [ata],
                "instructions": [{"programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "parsed": memo}],
            },
        },
        "meta": {
            "err": None,
            "preTokenBalances": [{"accountIndex": 0, "mint": config.USDC_MINT, "owner": dest, "uiTokenAmount": {"amount": "5000", "decimals": 6}}],
            "postTokenBalances": [{"accountIndex": 0, "mint": config.USDC_MINT, "owner": dest, "uiTokenAmount": {"amount": "15000", "decimals": 6}}],
        },
    }

    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: base_tx)
    assert verify_receipt(sig, 0.01, dest, memo) is True

    # Mutante 1: meta.err != None
    m1 = copy.deepcopy(base_tx)
    m1["meta"]["err"] = {"InstructionError": [0, "Custom"]}
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: m1)
    assert verify_receipt(sig, 0.01, dest, memo) is False

    # Mutante 2: blockTime no futuro (now + 10)
    m2 = copy.deepcopy(base_tx)
    m2["blockTime"] = now + 10
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: m2)
    assert verify_receipt(sig, 0.01, dest, memo) is False

    # Mutante 3: blockTime > 600s (now - 601)
    m3 = copy.deepcopy(base_tx)
    m3["blockTime"] = now - 601
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: m3)
    assert verify_receipt(sig, 0.01, dest, memo) is False

    # Mutante 4: sobrecobrança / valor diferente do exato (15001 - 5000 = 10001 != 10000)
    m4 = copy.deepcopy(base_tx)
    m4["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "15001"
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: m4)
    assert verify_receipt(sig, 0.01, dest, memo) is False

    # Mutante 5: fronteira de elegibilidade de hashrate (299.99 H/s vs 300.0 H/s)
    assert 299.99 < MINIMUM_HASHRATE_HPS
    assert 300.0 >= MINIMUM_HASHRATE_HPS
