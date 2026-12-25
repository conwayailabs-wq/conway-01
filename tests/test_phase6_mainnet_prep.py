"""Phase 6 — Mainnet Preparation test suite.

Covers the five fail-closed modules added for mainnet readiness:

  - security/mainnet_gate : readiness report + assert_mainnet_ready gate
  - security/multisig     : N-of-M Ed25519 operator approvals
  - security/remote_signer: HTTPS-only external signer client (SSRF guard)
  - chain/fee_budget      : gas/rent budgeting (assert_gas_affordable)
  - chain/tx_confirm      : post-broadcast settlement polling

Every mainnet-path test monkeypatches config to simulate a mainnet
deployment; devnet/mock behavior must remain untouched (no raise).
"""

import base64
import json
import os
import sys
import uuid
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from database import init_db, save_transaction  # noqa: E402

TEST_RECIPIENT = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _mainnet_config(monkeypatch, **overrides):
    """Configure config to simulate a fully-approved mainnet deployment."""
    monkeypatch.setattr(config, "NETWORK", "mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", True)
    monkeypatch.setattr(config, "FINANCE_BACKEND", "solana_adapter")
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)
    monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", False)
    monkeypatch.setattr(config, "AUTONOMY_ENABLED", False)
    monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "https://signer.example.com")
    monkeypatch.setenv("MAINNET_SIGNER_TOKEN", "mock_test_token")
    monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "b" * 44)
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", ",".join(_operator_keypair()[0] for _ in range(2)))
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "2")
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", "10")
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 10.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 50.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 100.0)
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "a" * 32)
    for key, value in overrides.items():
        monkeypatch.setattr(config, key, value)


# ===========================================================================
# 1. security/mainnet_gate
# ===========================================================================

class TestMainnetGate:
    def test_devnet_is_noop_report_not_ready(self):
        """On devnet the gate reports but NEVER raises (CI keeps flowing)."""
        from security.mainnet_gate import (
            assert_mainnet_ready,
            evaluate_mainnet_readiness,
        )

        report = assert_mainnet_ready()  # must not raise
        assert report["mainnet"] is False
        assert report["ready"] is False
        assert evaluate_mainnet_readiness()["mainnet"] is False

    def test_mainnet_with_all_gates_closed_raises(self, monkeypatch):
        """Default mainnet config blocks: explicit approval is off."""
        _mainnet_config(monkeypatch, MAINNET_EXPLICITLY_APPROVED=False)
        from security.mainnet_gate import assert_mainnet_ready

        with pytest.raises(RuntimeError) as exc:
            assert_mainnet_ready()
        assert "MAINNET GATE BLOCKED" in str(exc.value)
        assert "explicit_approval" in str(exc.value)

    def test_mainnet_missing_everything_lists_all_blockers(self, monkeypatch):
        """Every unmet check must be listed in the blocking failures."""
        _mainnet_config(
            monkeypatch,
            MAINNET_EXPLICITLY_APPROVED=False,
            MAINNET_SIGNER_URL="",
            ALLOW_ONCHAIN_BROADCAST=False,
        )
        from security.mainnet_gate import evaluate_mainnet_readiness

        report = evaluate_mainnet_readiness()
        assert report["mainnet"] is True
        assert report["ready"] is False
        for check_id in ("explicit_approval", "remote_signer", "broadcast_flag"):
            assert check_id in report["blocking"]

    def test_mainnet_fully_approved_is_ready(self, monkeypatch):
        """With every gate satisfied the deployment is allowed to open.

        Block 6 added the controlled-mainnet checklist to this gate; it has its
        own pass/fail tests (test_block6_8_*). Here it is stubbed as passing to
        isolate the Phase 6 checks."""
        _mainnet_config(monkeypatch)
        monkeypatch.setattr("security.mainnet_readiness.cached_controlled_mainnet",
                            lambda: {"ready": True, "checks": [{"id": "stub", "ok": True}]})
        from security.mainnet_gate import evaluate_mainnet_readiness

        report = evaluate_mainnet_readiness()
        assert report["ready"] is True
        assert report["blocking"] == []

    def test_rpc_url_with_mainnet_host_triggers_gate(self, monkeypatch):
        """'api.mainnet' inside the RPC URL counts as mainnet (defensive)."""
        monkeypatch.setattr(config, "NETWORK", "solana-devnet")
        monkeypatch.setattr(
            config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"
        )
        from security.mainnet_gate import evaluate_mainnet_readiness

        assert evaluate_mainnet_readiness()["mainnet"] is True


# ===========================================================================
# 2. security/multisig — N-of-M Ed25519 approvals
# ===========================================================================

def _operator_keypair():
    """Generate one operator Ed25519 keypair -> (pubkey_b64, privkey_obj)."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode()
    return pub_b64, priv


def _sign_payload(priv, tx_id, amount_usd, recipient):
    """Produce (payload_b64, signature_b64) bound to the canonical payload."""
    import time as _time

    from security.multisig import _canonical_payload

    payload = _canonical_payload(tx_id, amount_usd, recipient, _time.time())
    sig = priv.sign(payload.encode("utf-8"))
    return (
        base64.b64encode(payload.encode("utf-8")).decode(),
        base64.b64encode(sig).decode(),
    )


class TestMultisig:
    def test_disabled_with_no_operators(self, monkeypatch):
        """No configured operators -> multisig simply inactive."""
        monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", "")
        monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "2")
        from security.multisig import is_multisig_enabled, multisig_required_for
        from finance.spend_valuation import value_usdc

        assert is_multisig_enabled() is False
        assert multisig_required_for(value_usdc(1_000_000.0)) is False

    def test_enabled_and_threshold_applies(self, monkeypatch):
        monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", ",".join(_operator_keypair()[0] for _ in range(3)))
        monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "2")
        monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", "100")
        from security.multisig import is_multisig_enabled, multisig_required_for
        from finance.spend_valuation import value_usdc

        assert is_multisig_enabled() is True
        assert multisig_required_for(value_usdc(150.0)) is True
        assert multisig_required_for(value_usdc(50.0)) is False

    def test_add_and_check_two_of_two(self, monkeypatch):
        """Happy path: two registered operators reach the threshold."""
        monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", "")
        k1, p1 = _operator_keypair()
        k2, p2 = _operator_keypair()
        monkeypatch.setattr(
            config, "MT_OPERATOR_PUBKEYS", ",".join([k1, k2])
        )
        monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "2")
        monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", "10")

        from security.multisig import add_approval, check_approvals

        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        for priv in (p1, p2):
            payload_b64, sig_b64 = _sign_payload(priv, tx_id, 25.0, TEST_RECIPIENT)
            res = add_approval(
                tx_id=tx_id,
                operator_id=(k1 if priv is p1 else k2),
                payload_b64=payload_b64,
                signature_b64=sig_b64,
                recipient=TEST_RECIPIENT,
                amount_usd=25.0,
            )
            assert res["ok"] is True

        ok, info = check_approvals(tx_id)
        assert ok is True
        assert info["collected"] == 2
        assert info["required"] == 2

    def test_tampered_payload_rejected(self, monkeypatch):
        """A signature over a DIFFERENT tx/amount must never be stored."""
        k1, p1 = _operator_keypair()
        k2, _ = _operator_keypair()
        monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", ",".join([k1, k2]))
        monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "2")

        from security.multisig import add_approval, check_approvals

        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        payload_b64, sig_b64 = _sign_payload(p1, tx_id, 25.0, TEST_RECIPIENT)
        # Replayed onto a different amount -> payload mismatch -> refused.
        with pytest.raises(ValueError, match="does not match"):
            add_approval(
                tx_id=tx_id,
                operator_id=k1,
                payload_b64=payload_b64,
                signature_b64=sig_b64,
                recipient=TEST_RECIPIENT,
                amount_usd=999.0,
            )

    def test_unregistered_operator_rejected(self, monkeypatch):
        k1, p1 = _operator_keypair()
        _k2, _p2 = _operator_keypair()
        monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", str(k1))
        monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "1")

        from security.multisig import add_approval

        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        payload_b64, sig_b64 = _sign_payload(p1, tx_id, 5.0, TEST_RECIPIENT)
        stranger, stranger_priv = _operator_keypair()
        sp, ss = _sign_payload(stranger_priv, tx_id, 5.0, TEST_RECIPIENT)
        with pytest.raises(ValueError, match="not registered"):
            add_approval(
                tx_id=tx_id,
                operator_id=stranger,
                payload_b64=sp,
                signature_b64=ss,
                recipient=TEST_RECIPIENT,
                amount_usd=5.0,
            )


# ===========================================================================
# 3. security/remote_signer — HTTPS-only external signing client
# ===========================================================================

class TestRemoteSigner:
    def test_refuses_http(self, monkeypatch):
        """Plaintext signer endpoints are refused (key transport guard)."""
        monkeypatch.setattr(
            config, "MAINNET_SIGNER_URL", "http://signer.example.com"
        )
        monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "b" * 44)
        # Must clear the CI bypass flag so the real HTTPS guard runs.
        monkeypatch.delenv("MAINNET_SIGNER_ALLOW_HTTP", raising=False)
        from security.remote_signer import RemoteSignerClient, RemoteSignerError

        with pytest.raises(RemoteSignerError, match="HTTPS"):
            RemoteSignerClient()

    def test_refuses_empty_config(self, monkeypatch):
        monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "")
        from security.remote_signer import RemoteSignerClient, RemoteSignerError

        with pytest.raises(RemoteSignerError, match="not configured"):
            RemoteSignerClient()

    def test_ssrf_guard_blocks_private_targets(self, monkeypatch):
        """Loopback/private signer endpoints must be refused (SSRF)."""
        monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "https://127.0.0.1:9500")
        monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "b" * 44)
        # Must clear BOTH bypass flags so the real SSRF guard runs: ALLOW_HTTP
        # (CI) and EXPLICIT_LOOPBACK, which the live .secrets/.env sets to true
        # for the production loopback hot-signer and which therefore leaked into
        # the test process and silently disabled this guard.
        monkeypatch.delenv("MAINNET_SIGNER_ALLOW_HTTP", raising=False)
        monkeypatch.delenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", raising=False)
        from security.remote_signer import RemoteSignerClient, RemoteSignerError

        with pytest.raises(RemoteSignerError, match="SSRF|private|loopback"):
            RemoteSignerClient()

    def test_holds_no_private_key_attribute(self, monkeypatch):
        """The client object must never carry secret material."""
        monkeypatch.setattr(
            config, "MAINNET_SIGNER_URL", "https://signer.example.com"
        )
        monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "b" * 44)
        # Offline CI: the hostname does not resolve, and the DNS-aware SSRF
        # guard fails closed. The guard itself is covered by its own tests;
        # here we are asserting the key-material invariant only.
        monkeypatch.setattr(
            "security.remote_signer.is_internal_network_url", lambda url: False
        )
        from security.remote_signer import RemoteSignerClient

        client = RemoteSignerClient()
        for attr in vars(client):
            assert "secret" not in attr.lower()
            assert "private" not in attr.lower()
            assert "key" not in attr.lower() or attr in ("signer_pubkey", "pq_mldsa65_pubkey")

    def test_sign_roundtrip_via_mock_http(self, monkeypatch):
        """sign_transaction posts base64 tx and returns a re-parsable signed tx.

        The remote signer is fail-closed: it re-parses the tx bytes it signs
        (and verifies the reconstruction), so the roundtrip below uses a REAL
        unsigned legacy transfer transaction instead of arbitrary bytes.
        """
        monkeypatch.setattr(
            config, "MAINNET_SIGNER_URL", "https://signer.example.com"
        )
        monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "b" * 44)
        from security.remote_signer import RemoteSignerClient

        captured = {}

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                sig = base64.b64encode(b"f" * 64).decode()
                fp = captured["body"]["params"][1]["fingerprint"]
                return json.dumps({"result": {"signature": sig, "fingerprint": fp}}).encode()

        def _fake_urlopen(req, timeout=0):
            captured["body"] = json.loads(req.data.decode())
            return _FakeResp()

        # Offline CI: signer.example.com does not resolve; the DNS-aware SSRF
        # guard fails closed, so neutralize it (guard itself has own tests).
        monkeypatch.setattr(
            "security.remote_signer.is_internal_network_url", lambda url: False
        )
        monkeypatch.setattr("security.remote_signer.urlopen_no_redirect", _fake_urlopen)  # L-7 transport

        # Build a real unsigned legacy SOL-transfer transaction locally.
        from solders.hash import Hash
        from solders.keypair import Keypair
        from solders.message import Message
        from solders.signature import Signature
        from solders.system_program import TransferParams, transfer
        from solders.transaction import Transaction, VersionedTransaction

        payer = Keypair()
        to = Keypair().pubkey()
        ix = transfer(
            TransferParams(
                from_pubkey=payer.pubkey(),
                to_pubkey=to,
                lamports=1000,
            )
        )
        msg = Message.new_with_blockhash([ix], payer.pubkey(), Hash.new_unique())
        tx_bytes = bytes(Transaction.new_unsigned(msg))

        from security.remote_signer import RemoteSignerError, SignOperation

        client = RemoteSignerClient()
        with pytest.raises(RemoteSignerError, match="metadata required"):
            client.sign_transaction(tx_bytes)  # no metadata => nothing is sent
        assert "body" not in captured
        op = SignOperation(operation_id="op-1", operation_type="transfer", network="solana-mainnet",
                           source=str(payer.pubkey()), programs=("11111111111111111111111111111111",),
                           destinations=(str(to),), mints=(), amounts={"SOL": 1000})
        out = client.sign_transaction(tx_bytes, operation=op)

        # The result must re-parse cleanly and carry the remote signature.
        reparsed = VersionedTransaction.from_bytes(out)
        assert reparsed.signatures[0] == Signature.from_bytes(b"f" * 64)
        assert captured["body"]["method"] == "sign_raw_transaction"
        assert base64.b64decode(captured["body"]["params"][0]) == tx_bytes
        meta = captured["body"]["params"][1]
        assert meta["operation_id"] == "op-1" and meta["amounts"] == {"SOL": 1000}
        assert meta["destinations"] == [str(to)] and len(meta["fingerprint"]) == 64

    def test_error_response_raises(self, monkeypatch):
        monkeypatch.setattr(
            config, "MAINNET_SIGNER_URL", "https://signer.example.com"
        )
        monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", "b" * 44)
        from security.remote_signer import RemoteSignerClient, RemoteSignerError

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"error": "policy denied"}).encode()

        monkeypatch.setattr(  # L-7: the signer client's transport
            "security.remote_signer.urlopen_no_redirect", lambda req, timeout=0: _FakeResp()
        )
        # Neutralize DNS-aware SSRF guard for offline CI (own tests cover it).
        monkeypatch.setattr(
            "security.remote_signer.is_internal_network_url", lambda url: False
        )
        client = RemoteSignerClient()
        with pytest.raises(RemoteSignerError, match="refused"):
            client._post("sign_raw_transaction", [], "t")
        with pytest.raises(RemoteSignerError, match="metadata required"):
            client.sign_transaction(b"tx")


# ===========================================================================
# 4. chain/fee_budget — gas/rent affordability
# ===========================================================================

class TestFeeBudget:
    def test_default_fee_when_no_input(self):
        from chain.fee_budget import DEFAULT_FEE_LAMPORTS, estimate_tx_fee_lamports

        assert estimate_tx_fee_lamports(None, None) == DEFAULT_FEE_LAMPORTS

    def test_affordable_balance_passes(self, monkeypatch):
        monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.001)
        from chain.fee_budget import assert_gas_affordable

        report = assert_gas_affordable(sol_balance=1.0, tx_fee_lamports=5_000)
        assert report["ok"] is True

    def test_insufficient_balance_fails_closed(self, monkeypatch):
        monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.001)
        from chain.fee_budget import assert_gas_affordable

        report = assert_gas_affordable(sol_balance=0.0, tx_fee_lamports=5_000)
        assert report["ok"] is False
        assert "NOT affordable" in report["message"]

    def test_ata_rent_included_when_needed(self, monkeypatch):
        from chain.fee_budget import (
            ATA_RENT_LAMPORTS,
            DEFAULT_FEE_LAMPORTS,
            assert_gas_affordable,
        )

        # fee=0 is normalized up to DEFAULT_FEE_LAMPORTS (fail-closed),
        # so fund fee + rent + margin.
        ok = assert_gas_affordable(
            sol_balance=(ATA_RENT_LAMPORTS + DEFAULT_FEE_LAMPORTS) / 1_000_000_000
            + 0.000001,
            tx_fee_lamports=0,
            ata_needed=True,
            reserve_sol=0.0,
        )
        assert ok["ok"] is True
        assert ok["rent_lamports"] == ATA_RENT_LAMPORTS
        assert ok["fee_lamports"] == DEFAULT_FEE_LAMPORTS

    def test_never_negative_fee(self):
        from chain.fee_budget import assert_gas_affordable

        report = assert_gas_affordable(sol_balance=10.0, tx_fee_lamports=-5)
        assert report["fee_lamports"] >= 0


# ===========================================================================
# 5. chain/tx_confirm — settlement polling
# ===========================================================================

class TestTxConfirm:
    def test_poll_confirmed_first_attempt(self, monkeypatch):
        from chain.tx_confirm import poll_signature_status

        def _fake_call(rpc, method, params, timeout=0):
            assert method == "getSignatureStatuses"
            return {
                "ok": True,
                "result": {"value": [{"confirmationStatus": "finalized"}]},
            }

        monkeypatch.setattr("chain.rpc.rpc_call", _fake_call)
        res = poll_signature_status(
            "sig123", max_attempts=3, interval_seconds=0.0
        )
        assert res["ok"] is True
        assert res["status"] == "CONFIRMED"
        assert res["attempts"] == 1

    def test_poll_exhaustion_returns_unconfirmed(self, monkeypatch):
        from chain.tx_confirm import poll_signature_status

        monkeypatch.setattr(
            "chain.rpc.rpc_call",
            lambda rpc, method, params, timeout=0: {"ok": True, "result": {"value": [None]}},
        )
        res = poll_signature_status(
            "sig123", max_attempts=3, interval_seconds=0.0
        )
        assert res["ok"] is False
        assert res["status"] == "UNCONFIRMED"

    def test_poll_failed_onchain_error(self, monkeypatch):
        from chain.tx_confirm import poll_signature_status

        monkeypatch.setattr(
            "chain.rpc.rpc_call",
            lambda rpc, method, params, timeout=0: {
                "ok": True,
                "result": {"value": [{"err": "AccountInUse"}]},
            },
        )
        res = poll_signature_status(
            "sig123", max_attempts=2, interval_seconds=0.0
        )
        assert res["ok"] is False
        assert res["status"] == "FAILED"

    def test_mark_tx_status_persists(self):
        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        save_transaction(
            {
                "id": tx_id,
                "tx_hash": "sig_abc",
                "tx_type": "SOL_TRANSFER",
                "amount": 0.001,
                "recipient": TEST_RECIPIENT,
                "token": "SOL",
                "status": "COMPLETED",
                "timestamp": 0.0,
                "approved_by_human": True,
                "task_step_id": "",
                "locked_amount": 0.001,
                "agent_id": "conway-01",
                "idempotency_key": None,
                "status_onchain": "SUBMITTED",
            }
        )
        from chain.tx_confirm import mark_tx_status

        res = mark_tx_status(tx_id, "CONFIRMED", "sig_abc")
        assert res["idempotent"] is False
        # Second call is a no-op (idempotent).
        res2 = mark_tx_status(tx_id, "CONFIRMED", "sig_abc")
        assert res2["idempotent"] is True

    def test_confirm_broadcast_missing_tx(self):
        from chain.tx_confirm import confirm_broadcast

        res = confirm_broadcast("tx_does_not_exist_xyz")
        assert res["ok"] is False
        assert res["status"] == "NOT_FOUND"

    def test_confirm_broadcast_idempotent_confirmed(self):
        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        save_transaction(
            {
                "id": tx_id,
                "tx_hash": "sig_confirmed",
                "tx_type": "SOL_TRANSFER",
                "amount": 0.001,
                "recipient": TEST_RECIPIENT,
                "token": "SOL",
                "status": "COMPLETED",
                "timestamp": 0.0,
                "approved_by_human": True,
                "task_step_id": "",
                "locked_amount": 0.001,
                "agent_id": "conway-01",
                "idempotency_key": None,
                "status_onchain": "CONFIRMED",
            }
        )
        from chain.tx_confirm import confirm_broadcast

        res = confirm_broadcast(tx_id)
        assert res["ok"] is True
        assert res["idempotent"] is True

