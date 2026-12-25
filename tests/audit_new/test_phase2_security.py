"""
tests/audit_new/test_phase2_security.py
=======================================
Fase 2 — Bateria Completa de Testes de Segurança (Itens 1 a 29: Blocos A a G).
Executa 100% em ambiente local/devnet hermético (TEST_ENV=true), sem tocar em
Mainnet, sem mover fundos reais, sem chaves reais e sem alterar código de produção.
"""
from __future__ import annotations

import base64
import concurrent.futures
import json
import os
import secrets
import sqlite3
import tempfile
import time
import pytest
from fastapi import HTTPException
from starlette.datastructures import Headers

from config import config
from database import get_db, init_db, get_agent_state, update_agent_state
from guardrails import guardrails
from miner_onboarding.models import STATE_PAGANDO, STATE_QUITADA
from miner_onboarding.onboarding_service import OnboardingService
from miner_onboarding.stratum_proxy import StratumClientSession
from api.routes_x402 import request_work, _extract_signature, _price_for
from api.routes_control import kill_agent, resume_agent
from payment_service.work_receipts import key_digest, payment_memo, verify_receipt
from payment_service.x402_exact import parse_payment_header, check_transaction, exact_requirements
from security.resilient_rpc import rpc_call_with_fallback, ResilientRPCError
from scripts.public_gateway import _allowed as is_allowed_request

# Carteiras sintéticas geradas exclusivamente para teste local (NUNCA reais)
TEST_XMR_WALLET = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
TEST_SOL_WALLET = "Bad6i2eKhA7QJKMZYunqGtzBkdbDZmJqcNKEn8GuGNDQ"
TEST_RECIPIENT = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"


@pytest.fixture
def qa_miner_service():
    temp_dir = tempfile.mkdtemp(prefix="audit_p2_miner_")
    db_path = os.path.join(temp_dir, "qa_miner.db")
    return OnboardingService(db_path=db_path), db_path


class _DummyReq:
    def __init__(self, json_body: dict, headers: dict | None = None):
        h = {"X-Order-Key": "k" * 43}
        if headers:
            h.update(headers)
        self.headers = Headers(h)
        self.url = "http://testserver/api/x402/work"
        self._body = json_body

    async def json(self):
        return self._body

    async def body(self):
        return json.dumps(self._body, sort_keys=True).encode("utf-8")


def _call_x402(json_body: dict, headers: dict | None = None):
    coro = request_work(_DummyReq(json_body, headers))
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        resp = exc.value
        return resp.status_code, json.loads(bytes(resp.body).decode("utf-8")), resp.headers


# ===========================================================================
# A. Protocolo x402 e API (Itens 1 a 7)
# ===========================================================================

def test_01_x402_unpaid_402_challenge_format():
    """Item 1: Requisição sem pagamento retorna 402 com PAYMENT-REQUIRED válido (Base64 JSON V2)."""
    init_db()
    status, body, headers = _call_x402({"request": "audit analysis", "kind": "analysis"})
    assert status == 402
    assert "payment-required" in headers
    decoded = json.loads(base64.b64decode(headers["payment-required"]).decode("utf-8"))
    assert decoded["x402Version"] == 2
    assert isinstance(decoded["accepts"], list) and len(decoded["accepts"]) >= 1
    assert decoded["accepts"][0]["asset"] in ("USDC", config.USDC_MINT)


def test_02_x402_malformed_truncated_corrupted_headers():
    """Item 2: Header de pagamento malformado, truncado, Base64 inválido, JSON gigante ou campos extras."""
    assert parse_payment_header("%%%not_base64%%%") is None
    assert parse_payment_header(base64.b64encode(b"{truncated_json").decode()) is None
    huge_json = base64.b64encode(json.dumps({"payload": {"signature": "A" * 50000}}).encode()).decode()
    assert parse_payment_header(huge_json) is None

    # Se enviado para a rota, retorna 402 sem crashar
    status, _, _ = _call_x402({"request": "malformed header", "kind": "analysis"}, headers={"PAYMENT-SIGNATURE": "%%%not_base64%%%"})
    assert status == 402


def test_03_x402_cross_request_and_cross_endpoint_replay(monkeypatch):
    """Item 3: Replay da mesma assinatura por outro cliente/pedido retorna 409 Conflict."""
    init_db()
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda sig, price, rec, memo: True)
    sig = "5" * 88
    st1, body1, _ = _call_x402({"request": "task alpha", "kind": "analysis"}, headers={"X-Payment": sig, "X-Order-Key": "a" * 43})
    assert st1 == 202

    # Replay da mesma assinatura com outra X-Order-Key -> bloqueado com 409 Conflict
    st2, body2, _ = _call_x402({"request": "task beta", "kind": "analysis"}, headers={"X-Payment": sig, "X-Order-Key": "b" * 43})
    assert st2 == 409


def test_04_x402_underpayment_wrong_mint_wrong_dest_wrong_network(monkeypatch):
    """Item 4: Pagamento com valor menor (1 lamport a menos), mint errado, destinatário errado."""
    from payment_service.reconciliation import _derive_treasury_usdc_ata
    ata = _derive_treasury_usdc_ata(TEST_RECIPIENT, config.USDC_MINT)
    order_key = "k" * 43
    memo = payment_memo("test req", 0.01, TEST_RECIPIENT, order_key)
    sig = "5" * 88

    def _make_tx(post_amount: str, mint: str = config.USDC_MINT, owner: str = TEST_RECIPIENT, decimals: int = 6):
        return {
            "blockTime": int(time.time()),
            "transaction": {
                "signatures": [sig],
                "message": {
                    "accountKeys": [ata],
                    "instructions": [{"programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "parsed": memo}],
                },
            },
            "meta": {
                "err": None,
                "preTokenBalances": [],
                "postTokenBalances": [{
                    "accountIndex": 0,
                    "mint": mint,
                    "owner": owner,
                    "uiTokenAmount": {"amount": post_amount, "decimals": decimals},
                }],
            },
        }

    # Valor exato (10_000 micro-USDC = $0.01) -> True
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: _make_tx("10000"))
    assert verify_receipt(sig, 0.01, TEST_RECIPIENT, memo) is True

    # 1 micro-USDC a menos (9_999) -> False
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: _make_tx("9999"))
    assert verify_receipt(sig, 0.01, TEST_RECIPIENT, memo) is False

    # Mint errado -> False
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: _make_tx("10000", mint="So11111111111111111111111111111111111111112"))
    assert verify_receipt(sig, 0.01, TEST_RECIPIENT, memo) is False

    # Destinatário errado -> False
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: _make_tx("10000", owner=TEST_SOL_WALLET))
    assert verify_receipt(sig, 0.01, TEST_RECIPIENT, memo) is False


def test_05_x402_expired_timestamp_rejected(monkeypatch):
    """Item 5: Pagamento com blockTime expirado (>600s no passado ou no futuro) é recusado."""
    from payment_service.reconciliation import _derive_treasury_usdc_ata
    ata = _derive_treasury_usdc_ata(TEST_RECIPIENT, config.USDC_MINT)
    memo = payment_memo("test req", 0.01, TEST_RECIPIENT, "k" * 43)
    sig = "5" * 88

    expired_tx = {
        "blockTime": int(time.time()) - 605,
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": [ata],
                "instructions": [{"programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "parsed": memo}],
            },
        },
        "meta": {
            "err": None,
            "preTokenBalances": [],
            "postTokenBalances": [{
                "accountIndex": 0,
                "mint": config.USDC_MINT,
                "owner": TEST_RECIPIENT,
                "uiTokenAmount": {"amount": "10000", "decimals": 6},
            }],
        },
    }
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: expired_tx)
    assert verify_receipt(sig, 0.01, TEST_RECIPIENT, memo) is False


def test_06_x402_concurrent_identical_payment_race(monkeypatch):
    """Item 6: Corrida de 10 requisições simultâneas com o mesmo pagamento — apenas 1 pode criar pedido."""
    init_db()
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda sig, price, rec, memo: True)
    sig = "4" * 88

    def _hit(idx: int):
        return _call_x402(
            {"request": f"race req {idx}", "kind": "analysis"},
            headers={"X-Payment": sig, "X-Order-Key": f"{idx:043d}"},
        )[0]

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(_hit, range(10)))

    assert codes.count(202) == 1
    assert codes.count(409) == 9


def test_07_owasp_api_gateway_surface_and_mock_card_settle_check(monkeypatch):
    """Item 7: OWASP API Top 10 — Public Gateway bloqueia rotas internas e /api/x402/cards/native/settle exige verify_receipt e anti-replay."""
    assert is_allowed_request("GET", "/.well-known/agent-card.json") is True
    assert is_allowed_request("POST", "/api/kill") is False
    assert is_allowed_request("POST", "/api/reset") is False
    assert is_allowed_request("GET", "/api/audit-logs") is False

    from api.routes_storefront_api import settle_native_card

    import api.routes_storefront_api as _sf

    async def _inline_to_thread(func, /, *args, **kwargs):
        # Hermetico: sem event loop/socketpair (bloqueado em sandboxes Windows).
        return func(*args, **kwargs)

    monkeypatch.setattr(_sf.asyncio, "to_thread", _inline_to_thread)

    def _run_settle(payload):
        coro = settle_native_card(_DummyReq(payload))
        try:
            while True:
                coro.send(None)
        except StopIteration as exc:
            res = exc.value
        if hasattr(res, "body"):
            return res.status_code, json.loads(res.body.decode("utf-8"))
        return 200, res

    # 1. Endpoint desabilitado deve falhar fechado com 410 DISABLED
    monkeypatch.setattr("api.routes_storefront_api.verify_receipt", lambda sig, price, rec, memo=None: False)
    code1, data1 = _run_settle({"order_id": "ORD-1", "payment_signature": "FAKE_UNVERIFIED_SIG_123"})
    assert code1 == 410
    assert data1.get("status") == "DISABLED"

    # 2. Mesmo com assinatura simulada, emissão de cartão virtual permanece desabilitada (410)
    monkeypatch.setattr("api.routes_storefront_api.verify_receipt", lambda sig, price, rec, memo=None: True)
    valid_sig = "5" * 88
    code2, data2 = _run_settle({"order_id": "ORD-VALID-1", "payment_signature": valid_sig})
    assert code2 == 410
    assert data2.get("status") == "DISABLED"


# ===========================================================================
# B. Solana e Liquidação On-Chain (Itens 8 a 12)
# ===========================================================================

def test_08_solana_transfer_checked_and_decimals_enforced(monkeypatch):
    """Item 8: Transfer simples sem decimals ou decimals != 6 é rejeitado."""
    from payment_service.reconciliation import _derive_treasury_usdc_ata
    ata = _derive_treasury_usdc_ata(TEST_RECIPIENT, config.USDC_MINT)
    memo = payment_memo("test req", 0.01, TEST_RECIPIENT, "k" * 43)
    sig = "5" * 88
    bad_decimals_tx = {
        "blockTime": int(time.time()),
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": [ata],
                "instructions": [{"programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "parsed": memo}],
            },
        },
        "meta": {
            "err": None,
            "preTokenBalances": [],
            "postTokenBalances": [{
                "accountIndex": 0,
                "mint": config.USDC_MINT,
                "owner": TEST_RECIPIENT,
                "uiTokenAmount": {"amount": "10000", "decimals": 9},  # 9 em vez de 6
            }],
        },
    }
    monkeypatch.setattr("payment_service.work_receipts._rpc_get_transaction", lambda s, u: bad_decimals_tx)
    assert verify_receipt(sig, 0.01, TEST_RECIPIENT, memo) is False


def test_09_solana_token2022_or_wrong_program_rejected():
    """Item 9: Transação usando Token-2022 ou programa malicioso em vez do SPL Token do USDC é rejeitada."""
    from solders.keypair import Keypair
    from solders.pubkey import Pubkey
    from solders.instruction import Instruction, AccountMeta
    from solders.message import Message
    from solders.transaction import Transaction
    from solders.hash import Hash

    payer = Keypair()
    fee_payer = Keypair()
    token_2022 = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
    mint_pk = Pubkey.from_string(config.USDC_MINT)
    ix = Instruction(
        program_id=token_2022,
        accounts=[
            AccountMeta(payer.pubkey(), is_signer=True, is_writable=True),
            AccountMeta(mint_pk, is_signer=False, is_writable=False),
            AccountMeta(payer.pubkey(), is_signer=False, is_writable=True),
            AccountMeta(payer.pubkey(), is_signer=True, is_writable=False),
        ],
        data=bytes([12]) + (50000).to_bytes(8, "little") + bytes([6]),
    )
    msg = Message.new_with_blockhash([ix], fee_payer.pubkey(), Hash.default())
    tx = Transaction.new_unsigned(msg)
    raw_b64 = base64.b64encode(bytes(tx)).decode("ascii")
    req = exact_requirements("test", 0.05, str(payer.pubkey()), str(fee_payer.pubkey()))
    assert check_transaction(raw_b64, req) is False


def test_10_solana_finalized_commitment_required():
    """Item 10: O serviço exige confirmação 'finalized' no RPC (rejeita 'processed')."""
    import inspect
    from payment_service import reconciliation
    src_rec = inspect.getsource(reconciliation._rpc_get_transaction)
    assert '"commitment": "finalized"' in src_rec


def test_11_solana_rpc_failover_429_500_timeout(monkeypatch):
    """Item 11: Queda do RPC primário (500/429/timeout) aciona failover; se todos caírem, falha fechado."""
    calls = []

    class _FakeResp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
        def read(self):
            return b'{"jsonrpc": "2.0", "id": 1, "result": {"slot": 123456}}'

    def _fake_urlopen(req, timeout=10.0):
        calls.append(req.full_url)
        if "primary-broken" in req.full_url:
            raise TimeoutError("primary RPC timed out")
        return _FakeResp()

    monkeypatch.setattr("security.resilient_rpc.urlopen_no_redirect", _fake_urlopen)
    res = rpc_call_with_fallback(
        "getSlot",
        [],
        endpoints=["https://primary-broken.example.com", "https://backup-working.example.com"],
    )
    assert res["result"]["slot"] == 123456
    assert len(calls) == 2

    # Se todos falharem -> ResilientRPCError (fail-closed)
    monkeypatch.setattr(
        "security.resilient_rpc.urlopen_no_redirect",
        lambda req, timeout=10.0: (_ for _ in ()).throw(TimeoutError("down")),
    )
    with pytest.raises(ResilientRPCError):
        rpc_call_with_fallback("getSlot", [], endpoints=["https://a.example.com", "https://b.example.com"])


def test_12_solana_memo_order_binding_enforced():
    """Item 12: Memo de outro pedido ou outra X-Order-Key é rejeitado."""
    m1 = payment_memo("req A", 0.01, TEST_RECIPIENT, "k" * 43)
    m2 = payment_memo("req B", 0.01, TEST_RECIPIENT, "k" * 43)
    m3 = payment_memo("req A", 0.01, TEST_RECIPIENT, "z" * 43)
    assert m1 != m2
    assert m1 != m3
    with pytest.raises(ValueError):
        key_digest("short_key")


# ===========================================================================
# C. Bitcoin Lightning / LNURL (Item 13)
# ===========================================================================

def test_13_lightning_unverified_preimage_and_underpayment_check(monkeypatch):
    """Item 13: Preimage aleatório sem invoice liquidada no nó Lightning DEVE ser recusado com 402."""
    monkeypatch.setattr(config, "LIGHTNING_ADDRESS", "conwayailabs@coinos.io")
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "")
    init_db()

    forged_preimage = secrets.token_bytes(32).hex()
    status, body, _ = _call_x402(
        json_body={"request": "expensive deep audit", "kind": "analysis"},
        headers={"X-Payment": forged_preimage},
    )
    assert status == 402, (
        f"FALHA CRÍTICA DE AUDITORIA (Item 13): /api/x402/work aceitou (HTTP {status}) um preimage arbitrário "
        "sem verificar na Coinos/LND se a invoice existe, se não expirou e se o valor em SAT foi pago!"
    )


# ===========================================================================
# D. Monero, P2Pool Mini, Proxy Stratum e Onboarding (Itens 14 a 20)
# ===========================================================================

def test_14_miner_duplicate_share_idempotency(qa_miner_service):
    """Item 14: Share duplicado (mesmo job_id + nonce) não soma duas vezes nos US$ 20."""
    svc, _ = qa_miner_service
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 1500.0, "XMRig-Test", 15.0, "sig_test_item14_" + "a" * 40)

    r1 = svc.record_share(miner_id, "job_dup", "nonce_dup", difficulty=500_000.0)
    r2 = svc.record_share(miner_id, "job_dup", "nonce_dup", difficulty=500_000.0)
    assert r1["accepted"] is True
    assert r2["accepted"] is False and r2["credit_added"] == 0.0


def test_15_miner_concurrent_quittance_race_condition(qa_miner_service):
    """Item 15: Duas requisições simultâneas perto de US$ 20 só podem emitir 1 Passaporte."""
    svc, db_path = qa_miner_service
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 1500.0, "XMRig-Test", 15.0, "sig_test_item15_" + "b" * 40)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(svc._execute_quittance_and_issue, miner_id)
        f2 = pool.submit(svc._execute_quittance_and_issue, miner_id)
        f1.result()
        f2.result()

    conn = sqlite3.connect(db_path)
    passports = conn.execute(
        "SELECT COUNT(*) FROM sovereign_agent_passports WHERE agent_id = ?", (miner_id,)
    ).fetchone()[0]
    conn.close()
    assert passports == 1, f"FALHA DE AUDITORIA (Item 15): Race condition emitiu {passports} passaportes para {miner_id}"


def test_16_miner_never_issues_passport_below_20_usd(qa_miner_service):
    """Item 16: Passaporte nunca é emitido com US$ 19,99."""
    svc, _ = qa_miner_service
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 1500.0, "XMRig-Test", 15.0, "sig_test_item16_" + "c" * 40)

    res = svc.record_share(miner_id, "job_1999", "nonce_1999", difficulty=6_246_875.0)
    assert res["quittance_achieved"] is False
    st = svc.get_miner_public_status(miner_id)
    assert st["status"] == STATE_PAGANDO
    assert st["accumulated_credit_usd"] == 19.99
    assert st["documents_emitted"]["passport_id"] is None


def test_17_miner_post_benchmark_near_zero_hashrate_rejected(qa_miner_service):
    """Item 17: Cliente que passa no benchmark de 300 H/s e depois envia share com dificuldade quase nula (0.001)."""
    svc, _ = qa_miner_service
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 500.0, "XMRig-Test", 15.0, "sig_test_item17_" + "d" * 40)

    res = svc.record_share(miner_id, "job_tiny", "nonce_tiny", difficulty=0.001)
    assert res["accepted"] is False, (
        "FALHA DE AUDITORIA (Item 17): record_share aceitou share com dificuldade quase nula (0.001) pós-benchmark!"
    )


def test_18_miner_xmr_oracle_absurd_or_down_fails_closed(qa_miner_service):
    """Item 18: Oráculo de cotação XMR fora do ar (<=0 / NaN) ou absurdo ($10M) deve falhar fechado."""
    svc, _ = qa_miner_service
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 1500.0, "XMRig-Test", 15.0, "sig_test_item18_" + "e" * 40)

    for idx, bad_price in enumerate((10_000_000.0, 0.0, -50.0, float("nan"), float("inf"))):
        res = svc.record_share(
            miner_id, f"job_oracle_{idx}", f"nonce_oracle_{idx}", difficulty=1000.0, xmr_price_usd=bad_price
        )
        assert res["accepted"] is False
        assert res["quittance_achieved"] is False, (
            f"FALHA CRÍTICA DE AUDITORIA (Item 18): Cotação inválida ({bad_price}) emitiu passaporte!"
        )


def test_19_miner_p2pool_reorg_share_clawback(qa_miner_service):
    """Item 19: Share que some depois de contado (reorg na sidechain P2Pool Mini)."""
    svc, _ = qa_miner_service
    assert hasattr(svc, "revoke_reorged_share") or hasattr(svc, "handle_reorg"), (
        "FALHA DE AUDITORIA (Item 19): OnboardingService não possui mecanismo de estorno para reorgs da P2Pool Mini!"
    )


def test_20_stratum_proxy_malicious_payloads_and_worker_injection(qa_miner_service):
    """Item 20: Proxy Stratum recebe JSON inválido, flood ou injeção SQL/shell no nome do worker."""
    svc, _ = qa_miner_service

    class _DummyWriter:
        def get_extra_info(self, name):
            return ("127.0.0.1", 55555)

    session = StratumClientSession(reader=None, writer=_DummyWriter(), service=svc)
    malicious_login = {
        "id": 1,
        "method": "login",
        "params": {
            "login": f"{TEST_XMR_WALLET}.miner_1'; DROP TABLE miner_machines; --",
            "pass": "x",
            "agent": "XMRig/6.21.0",
        },
    }
    coro = session._handle_login(malicious_login)
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        resp = exc.value
    assert isinstance(resp, dict) and "error" in resp
    conn = sqlite3.connect(svc.db_path)
    tbl = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='miner_machines'").fetchone()
    conn.close()
    assert tbl is not None


# ===========================================================================
# E. Passaporte Pós-Quântico e Chaves (Itens 21 a 23)
# ===========================================================================

def test_21_passport_mldsa65_signature_and_revocation_check(qa_miner_service):
    """Item 21: Verificar tamanho real FIPS 204 ML-DSA-65 (1952B pubkey / 3309B sig) e checagem de revogação."""
    from security.pq_passport import (
        generate_mldsa65_keypair,
        sign_mldsa65,
        verify_mldsa65,
        verify_passport_status_and_signature,
    )

    svc, db_path = qa_miner_service
    miner_id = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)["miner_id"]
    svc.submit_test_battery(miner_id, 2000.0, "XMRig-Test", 15.0, "sig_test_item21_" + "f" * 40)
    svc.record_share(miner_id, "job_q", "nonce_q", difficulty=7_000_000_000.0)

    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT pq_algorithm, pq_public_key_hex, cartorio_seal FROM sovereign_agent_passports WHERE agent_id = ?",
        (miner_id,),
    ).fetchone()
    conn.close()

    assert row is not None
    assert len(row[1]) == 3904, (
        f"FALHA DE AUDITORIA (Item 21): pq_public_key_hex tem {len(row[1])} hex chars (SHA-256), "
        "não uma chave pública NIST FIPS 204 ML-DSA-65 real (1.952 bytes = 3.904 hex chars)!"
    )

    # Verifica assinatura ML-DSA-65 (3.309 bytes = 6.618 hex chars) e rejeição de adulteração 1-bit
    pk_hex, sk_hex = generate_mldsa65_keypair()
    msg = b'{"request": "analyze SOL", "kind": "analysis"}'
    sig_hex = sign_mldsa65(sk_hex, msg)
    assert len(sig_hex) == 6618
    assert verify_mldsa65(pk_hex, msg, sig_hex) is True
    tampered_sig = ("0" if sig_hex[0] != "0" else "1") + sig_hex[1:]
    assert verify_mldsa65(pk_hex, msg, tampered_sig) is False

    # Verifica gate de revogação no banco
    ok_active, _ = verify_passport_status_and_signature(miner_id, db_path=db_path)
    assert ok_active is True
    svc.revoke_reorged_share(miner_id, "job_q", "nonce_q")
    ok_revoked, reason_revoked = verify_passport_status_and_signature(miner_id, db_path=db_path)
    assert ok_revoked is False and "revoked" in reason_revoked

    # Verifica enforcement real no endpoint /api/x402/work (X-Agent-Passport-ID + X-Agent-PQ-Signature)
    from security.pq_passport import compute_cartorio_seal
    from miner_onboarding.models import init_miner_db

    init_db()
    with get_db() as conn:
        init_miner_db(conn.execute("PRAGMA database_list").fetchone()[2])
        pass_id = "aac_pass_x402_e2e_test"
        seal = compute_cartorio_seal(pass_id, "agent-e2e-pq", TEST_SOL_WALLET, pk_hex)
        conn.execute(
            """
            INSERT OR REPLACE INTO sovereign_agent_passports (
                id, agent_id, solana_pubkey, card_id, card_masked_pan,
                pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?)
            """,
            (
                pass_id, "agent-e2e-pq", TEST_SOL_WALLET, "card_e2e", "402019******0001",
                "FIPS-204-ML-DSA-65+FIPS-203-ML-KEM-768", pk_hex, "{}", "{}", "P<AI", "123",
                seal, time.time(), time.time() + 86400,
            ),
        )
        conn.commit()

    payload = {"request": "analyze SOL", "kind": "analysis"}
    raw_msg = json.dumps(payload, sort_keys=True).encode("utf-8")
    valid_pq_sig = sign_mldsa65(sk_hex, raw_msg)
    bad_pq_sig = ("0" if valid_pq_sig[0] != "0" else "1") + valid_pq_sig[1:]

    st_ok, _, _ = _call_x402(payload, headers={"X-Agent-Passport-ID": pass_id, "X-Agent-PQ-Signature": valid_pq_sig})
    assert st_ok == 402  # Passou do gate de passaporte e atingiu o desafio de pagamento

    st_tampered, body_tampered, _ = _call_x402(
        payload, headers={"X-Agent-Passport-ID": pass_id, "X-Agent-PQ-Signature": bad_pq_sig}
    )
    assert st_tampered == 403 and "invalid_mldsa65_signature" in body_tampered["error"]

    with get_db() as conn:
        conn.execute("UPDATE sovereign_agent_passports SET status = 'REVOKED' WHERE id = ?", (pass_id,))
        conn.commit()
    st_revoked, body_revoked, _ = _call_x402(
        payload, headers={"X-Agent-Passport-ID": pass_id, "X-Agent-PQ-Signature": valid_pq_sig}
    )
    assert st_revoked == 403 and "REVOKED" in body_revoked["error"]


def test_22_secrets_and_tunnel_token_not_hardcoded_in_scripts():
    """Item 22: Nenhum segredo, chave privada ou token de túnel hardcoded em scripts versionados."""
    sup_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "scripts", "conway_supervisor.ps1")
    with open(sup_path, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()
    assert "$TunnelToken = \"eyJ" not in content, (
        "FALHA CRÍTICA DE AUDITORIA (Item 22): Token JWT do Cloudflare Tunnel está hardcoded em scripts/conway_supervisor.ps1!"
    )


def test_23_csprng_entropy_used_for_keys_and_ids():
    """Item 23: Geração de chaves e IDs sensíveis usa CSPRNG (os.urandom / secrets / Solders Keypair), nunca random."""
    import inspect
    from agent_core import self_wallet
    from payment_service import lightning_receipts
    assert "import random" not in inspect.getsource(self_wallet)
    assert "import random" not in inspect.getsource(lightning_receipts)


# ===========================================================================
# F. Governança, Limites e Tríade Soberana (Itens 24 a 27)
# ===========================================================================

def test_24_spend_caps_5_tx_50_hour_200_day_enforced(monkeypatch):
    """Item 24: Limites de US$ 5/tx, US$ 50/h e US$ 200/dia bloqueiam excesso e pausam o agente."""
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 5.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 50.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 200.0)
    init_db()
    update_agent_state({"is_paused": 0, "is_killed": 0, "status": "ALIVE", "usdc_balance": 500.0})

    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label) VALUES (?, ?)", (TEST_RECIPIENT, "vip"))
        conn.commit()

    # > $5/tx
    ok_tx, reason_tx = guardrails.validate_transaction_safety(5.01, TEST_RECIPIENT, token="USDC")
    assert ok_tx is False and "Per-transaction limit" in reason_tx

    # Reset auto-pause e testa > $50/h (10 x $5 = $50 -> +$0.01 bloqueia)
    update_agent_state({"is_paused": 0, "status": "ALIVE"})
    now = time.time()
    with get_db() as conn:
        for i in range(10):
            conn.execute(
                "INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp, token, spend_usd_micros) "
                "VALUES (?, 'USDC_TRANSFER', 5.0, ?, 'COMPLETED', ?, 'USDC', 5000000)",
                (f"tx_h_{i}", TEST_RECIPIENT, now - 120),
            )
        conn.commit()
    ok_hr, reason_hr = guardrails.validate_transaction_safety(0.01, TEST_RECIPIENT, token="USDC")
    assert ok_hr is False and "Hourly spending limit" in reason_hr

    # Reset auto-pause e testa > $200/dia (40 x $5 há 3 horas = $200 no dia, $0 na última hora -> +$0.01 bloqueia)
    update_agent_state({"is_paused": 0, "status": "ALIVE"})
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        for i in range(40):
            conn.execute(
                "INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp, token, spend_usd_micros) "
                "VALUES (?, 'USDC_TRANSFER', 5.0, ?, 'COMPLETED', ?, 'USDC', 5000000)",
                (f"tx_d_{i}", TEST_RECIPIENT, now - 10800),
            )
        conn.commit()
    ok_day, reason_day = guardrails.validate_transaction_safety(0.01, TEST_RECIPIENT, token="USDC")
    assert ok_day is False and "Daily spending limit" in reason_day


def test_25_multisig_2_of_2_and_cartorio_isolation():
    """Item 25: Tentar mover valor acima do limite sem 2ª assinatura humana e verificar isolamento do Cartório."""
    import inspect
    from payment_service import treasury_identity
    src = inspect.getsource(treasury_identity)
    assert "sign_transaction" not in src and "send_transaction" not in src

    verdict = guardrails.classify_autonomous_tx(amount=float(config.AUTONOMOUS_QUARANTINE_USDC) + 0.01, tx_type="USDC_TRANSFER")
    assert verdict == "quarantine"
    assert guardrails.classify_autonomous_tx(amount=1.0, tx_type="FUND_CHILD") == "quarantine"


def test_26_kill_switch_stops_financial_and_inflight_tasks():
    """Item 26: Acionar kill-switch bloqueia transações e deve cancelar tarefas RUNNING no banco."""
    init_db()
    update_agent_state({"is_paused": 0, "is_killed": 0, "status": "ALIVE", "usdc_balance": 100.0})
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO tasks (id, title, status, created_at) VALUES ('inflight_1', 'Test Task', 'RUNNING', ?)",
            (time.time(),),
        )
        conn.commit()

    kill_agent(_admin=None)
    ok, reason = guardrails.validate_transaction_safety(0.5, TEST_RECIPIENT, token="USDC")
    assert ok is False and "KILL" in reason.upper()

    with get_db() as conn:
        st = conn.execute("SELECT status FROM tasks WHERE id = 'inflight_1'").fetchone()[0]
    assert st != "RUNNING", (
        "FALHA DE AUDITORIA (Item 26): kill_agent() definiu is_killed=1, mas deixou tarefas em andamento com status='RUNNING'!"
    )


def test_27_fail_closed_on_unknown_valuation_or_corrupt_input():
    """Item 27: Qualquer falha em valorar ativo desconhecido ou NaN/Inf nega o gasto (fail-closed)."""
    init_db()
    update_agent_state({"is_paused": 0, "is_killed": 0, "status": "ALIVE", "usdc_balance": 100.0})
    ok, reason = guardrails.validate_transaction_safety(1.0, TEST_RECIPIENT, token="UNKNOWN_MEMECOIN")
    assert ok is False and "fail-closed" in reason.lower()


# ===========================================================================
# G. Supply Chain e Dependências (Itens 28 e 29)
# ===========================================================================

def test_28_supply_chain_lockfiles_check():
    """Item 28: Verificar lockfiles com hashes para Python, Node e Rust."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    assert os.path.isfile(os.path.join(root, "ts_executor", "package-lock.json"))
    assert os.path.isfile(os.path.join(root, "native", "conway_simd_accel", "Cargo.lock"))
    has_py_lock = any(
        os.path.isfile(os.path.join(root, f))
        for f in ("requirements.lock", "poetry.lock", "uv.lock", "Pipfile.lock")
    )
    assert has_py_lock, (
        "FALHA DE AUDITORIA (Item 28): Repositório Python possui requirements.txt, mas não possui lockfile com hashes (requirements.lock / uv.lock)!"
    )


def test_29_secret_scanner_passes_on_tracked_files():
    """Item 29: Scanner de segredos do projeto (scripts/secret_scan.py) deve passar nos padrões atuais."""
    from scripts.secret_scan import run
    findings = run(["tracked"], allow_known=True)
    assert findings == []


def test_30_institutional_liquidity_sync_and_buyback_burn_gate(monkeypatch):
    """Item 30: Fluxo sincronizado Monero PoW -> x402 Dual-Rail -> Cartório Isolado -> Buyback & Burn (SPL BurnChecked)."""
    from economic_core.institutional_liquidity_sync import (
        evaluate_and_stage_buyback_burn,
        record_monero_pow_inflow,
        record_x402_settled_inflow,
    )

    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 5.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 50.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 200.0)
    init_db()
    update_agent_state({"is_paused": 0, "is_killed": 0, "status": "ALIVE", "usdc_balance": 500.0})
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label) VALUES (?, ?)", (TEST_RECIPIENT, "burn_vault"))
        conn.commit()

    # 1. Oráculo XMR absurdo deve falhar fechado
    bad_xmr = record_monero_pow_inflow("p2pool_bad_1", xmr_amount=0.1, xmr_price_usd=9_999_999.0)
    assert bad_xmr["accepted"] is False

    # 2. Antes de atingir a reserva mínima de sobrevivência ($20), Buyback & Burn é bloqueado
    x402_in = record_x402_settled_inflow("sig_x402_sync_1", gross_usd=25.0, rail="solana_usdc", cartorio_notary_fee_usd=1.50)
    assert x402_in["accepted"] is True
    assert x402_in["cartorio_isolated_usd"] == 1.50
    early_burn = evaluate_and_stage_buyback_burn("EYtgf9N2K4ag622126p5eP321A5F5pump", 1.0, TEST_RECIPIENT)
    assert early_burn["staged"] is False and "survival_reserve_below_minimum" in early_burn["reason"]

    # 3. Monero PoW abastece a reserva física de sobrevivência (> $20)
    good_xmr = record_monero_pow_inflow("p2pool_mini_block_777", xmr_amount=0.20, xmr_price_usd=160.0)
    assert good_xmr["accepted"] is True
    assert good_xmr["survival_reserve_usd"] == 25.60

    # 4. Com a reserva de sobrevivência garantida pelo Monero, o excedente líquido do x402 autoriza SPL BurnChecked
    ok_burn = evaluate_and_stage_buyback_burn("EYtgf9N2K4ag622126p5eP321A5F5pump", 2.0, TEST_RECIPIENT)
    assert ok_burn["staged"] is True
    assert ok_burn["instruction_type"] == "BurnChecked"
    assert ok_burn["authority_mode"] == "MULTISIG_2_OF_2_REQUIRED"
    assert len(ok_burn["cartorio_seal_sha3"]) == 64

