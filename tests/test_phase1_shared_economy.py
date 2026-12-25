"""Phase 1 Shared Human-Machine Economy tests (Universal Passport v2, Delegation, Marketplace)."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from solders.keypair import Keypair

from api import routes_marketplace, routes_passport_v2
from database import get_db, init_db
from scripts import public_gateway as pg
from security.passport_v2 import v2_auth_message


def _req_secret(participant: dict) -> SimpleNamespace:
    return SimpleNamespace(
        headers={
            "X-Participant-ID": participant["participant_id"],
            "X-Participant-Secret": participant["api_secret"],
        }
    )


def _req_signed(participant_id: str, kp: Keypair, action: str, ts: int | None = None) -> SimpleNamespace:
    stamp = int(ts if ts is not None else time.time())
    sig = str(kp.sign_message(v2_auth_message(action, participant_id, stamp)))
    return SimpleNamespace(
        headers={
            "X-Participant-ID": participant_id,
            "X-Passport-Timestamp": str(stamp),
            "X-Passport-Signature": sig,
        }
    )


@pytest.fixture()
def phase1_db(tmp_path, monkeypatch):
    db_file = tmp_path / "phase1_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    return db_file


def test_01_four_participant_categories_and_wallet_optional_human(phase1_db):
    # 1. HUMAN without Solana wallet (wallet-optional)
    h = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(category="HUMAN", display_name="Alice Human")
    )["participant"]
    assert h["category"] == "HUMAN"
    assert h["solana_pubkey"] == ""
    assert h["status"] == "ACTIVE"

    # 2. BUSINESS with independent organization record
    b = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="BUSINESS",
            display_name="Acme Labs",
            legal_entity_name="Acme Labs Ltda",
            owner_participant_id=h["participant_id"],
        ),
        request=_req_secret(h),
    )["participant"]
    assert b["category"] == "BUSINESS"
    assert "organization" in b
    org_id = b["organization"]["org_id"]

    # 3. AI_AGENT and AUTONOMOUS_MACHINE with cryptographic pubkeys
    agent_kp = Keypair()
    machine_kp = Keypair()
    ag = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AI_AGENT",
            display_name="Conway-01",
            solana_pubkey=str(agent_kp.pubkey()),
            owner_participant_id=b["participant_id"],
            operator_participant_id=h["participant_id"],
        ),
        request=_req_secret(b),
    )["participant"]
    mc = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AUTONOMOUS_MACHINE",
            display_name="RandomX-Node-01",
            solana_pubkey=str(machine_kp.pubkey()),
            owner_participant_id=b["participant_id"],
        ),
        request=_req_secret(b),
    )["participant"]

    # Business registers human, AI agent, and machine as members
    for pid, role in [
        (h["participant_id"], "FOUNDER"),
        (ag["participant_id"], "AI_WORKER"),
        (mc["participant_id"], "COMPUTE_NODE"),
    ]:
        res = routes_passport_v2.api_add_org_member(
            org_id,
            routes_passport_v2.OrgMemberAddRequest(participant_id=pid, role=role),
            request=_req_secret(h),
        )
        assert res["ok"] is True


def test_02_scoped_delegation_spend_limit_and_revocation_preserves_agent_identity(phase1_db):
    human = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(category="HUMAN", display_name="Bob Buyer")
    )["participant"]
    agent_kp = Keypair()
    agent = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AI_AGENT",
            display_name="BuyerBot",
            solana_pubkey=str(agent_kp.pubkey()),
            owner_participant_id=human["participant_id"],
        ),
        request=_req_secret(human),
    )["participant"]
    provider_kp = Keypair()
    provider = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AUTONOMOUS_MACHINE",
            display_name="ComputeNode-X",
            solana_pubkey=str(provider_kp.pubkey()),
        )
    )["participant"]

    offer = routes_marketplace.api_publish_offer(
        routes_marketplace.OfferPublishRequest(
            provider_participant_id=provider["participant_id"],
            offer_type="COMPUTE",
            title="RandomX Batch 1h",
            price_usdc=30.0,
        ),
        request=_req_signed(provider["participant_id"], provider_kp, "publish_offer"),
    )["offer"]

    # Grant delegation with $50 spend limit
    dlg = routes_passport_v2.api_grant_delegation(
        routes_passport_v2.DelegationGrantRequest(
            grantor_participant_id=human["participant_id"],
            delegate_participant_id=agent["participant_id"],
            scopes=["marketplace:buy"],
            max_spend_usdc=50.0,
        ),
        request=_req_secret(human),
    )["delegation"]

    # First $30 order succeeds (30 <= 50)
    ord1 = routes_marketplace.api_create_order(
        routes_marketplace.OrderCreateRequest(
            offer_id=offer["offer_id"],
            buyer_participant_id=human["participant_id"],
            acting_delegate_id=agent["participant_id"],
        ),
        request=_req_signed(agent["participant_id"], agent_kp, "create_order"),
    )["order"]
    assert ord1["status"] == "REQUESTED"

    # Second $30 order fails (30 + 30 > 50)
    with pytest.raises(HTTPException) as exc:
        routes_marketplace.api_create_order(
            routes_marketplace.OrderCreateRequest(
                offer_id=offer["offer_id"],
                buyer_participant_id=human["participant_id"],
                acting_delegate_id=agent["participant_id"],
            ),
            request=_req_signed(agent["participant_id"], agent_kp, "create_order", ts=int(time.time()) + 1),
        )
    assert exc.value.status_code == 403

    # Revoke delegation: agent's own identity remains ACTIVE
    rev = routes_passport_v2.api_revoke_delegation(dlg["delegation_id"], request=_req_secret(human))
    assert rev["status"] == "REVOKED"
    ag_after = routes_passport_v2.api_get_participant(agent["participant_id"])["participant"]
    assert ag_after["status"] == "ACTIVE"


def test_03_full_marketplace_lifecycle_and_gated_reputation(phase1_db, monkeypatch):
    buyer = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(category="BUSINESS", display_name="Client Corp")
    )["participant"]
    provider_kp = Keypair()
    provider = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AI_AGENT",
            display_name="AuditAgent",
            solana_pubkey=str(provider_kp.pubkey()),
        )
    )["participant"]

    offer = routes_marketplace.api_publish_offer(
        routes_marketplace.OfferPublishRequest(
            provider_participant_id=provider["participant_id"],
            offer_type="AI_SERVICE",
            title="Smart Contract Audit",
            price_usdc=15.0,
        ),
        request=_req_signed(provider["participant_id"], provider_kp, "publish_offer"),
    )["offer"]
    order = routes_marketplace.api_create_order(
        routes_marketplace.OrderCreateRequest(
            offer_id=offer["offer_id"],
            buyer_participant_id=buyer["participant_id"],
        ),
        request=_req_secret(buyer),
    )["order"]

    # Reputation before CONFIRMED/SETTLED must fail
    with pytest.raises(HTTPException) as exc:
        routes_marketplace.api_submit_reputation(
            order["order_id"],
            routes_marketplace.ReputationSubmitRequest(
                rater_participant_id=buyer["participant_id"],
                score=5,
                comment="Too early",
            ),
            request=_req_secret(buyer),
        )
    assert exc.value.status_code == 400

    # REQUESTED -> ACCEPTED -> IN_PROGRESS -> DELIVERED -> CONFIRMED -> SETTLED
    from economic_core import marketplace as mkt_mod
    monkeypatch.setattr(
        mkt_mod,
        "verify_marketplace_usdc_settlement",
        lambda sig, **kw: {"verified": True, "tx_signature": sig},
    )
    base_ts = int(time.time())
    for idx, (actor, req_ctx, target, proof, sig) in enumerate([
        (provider["participant_id"], _req_signed(provider["participant_id"], provider_kp, "transition_order", ts=base_ts), "ACCEPTED", "", ""),
        (provider["participant_id"], _req_signed(provider["participant_id"], provider_kp, "transition_order", ts=base_ts + 1), "IN_PROGRESS", "", ""),
        (provider["participant_id"], _req_signed(provider["participant_id"], provider_kp, "transition_order", ts=base_ts + 2), "DELIVERED", "sha256_report_abc", ""),
        (buyer["participant_id"], _req_secret(buyer), "CONFIRMED", "", ""),
        (buyer["participant_id"], _req_secret(buyer), "SETTLED", "", "solana_tx_sig_finalized_123"),
    ]):
        res = routes_marketplace.api_transition_order(
            order["order_id"],
            routes_marketplace.OrderTransitionRequest(
                actor_participant_id=actor,
                new_status=target,
                delivery_proof=proof,
                payment_signature=sig,
            ),
            request=req_ctx,
        )
        assert res["status"] == target

    rep = routes_marketplace.api_submit_reputation(
        order["order_id"],
        routes_marketplace.ReputationSubmitRequest(
            rater_participant_id=buyer["participant_id"],
            score=5,
            comment="Delivered on time",
        ),
        request=_req_secret(buyer),
    )["reputation"]
    assert rep["score"] == 5


def test_04_gateway_gates_passport_v2_and_marketplace_by_default(monkeypatch):
    monkeypatch.setattr(pg, "PASSPORT_V2_ENABLED", False)
    monkeypatch.setattr(pg, "MARKETPLACE_ENABLED", False)
    monkeypatch.setattr(pg, "X402_WORK_ENABLED", True)

    assert pg._allowed("POST", "/api/v2/participants") is False
    assert pg._allowed("GET", "/api/v2/marketplace/offers") is False
    assert pg._allowed("POST", "/api/v2/marketplace/orders") is False

    monkeypatch.setattr(pg, "PASSPORT_V2_ENABLED", True)
    monkeypatch.setattr(pg, "MARKETPLACE_ENABLED", True)
    assert pg._allowed("POST", "/api/v2/participants") is True
    assert pg._allowed("GET", "/api/v2/marketplace/offers") is True
    assert pg._allowed("POST", "/api/v2/marketplace/orders/mord_123/transition") is True


def test_05_multiparty_receipt_verifies_seller_and_platform_fee(monkeypatch):
    import pathlib
    import time
    from payment_service import work_receipts as wr

    from solders.signature import Signature

    seller = str(Keypair().pubkey())
    treasury = str(Keypair().pubkey())
    payer = str(Keypair().pubkey())
    sig = str(Signature.from_bytes(b"\x01" * 64))
    mint = wr.config.USDC_MINT
    seller_ata = wr._derive_treasury_usdc_ata(seller, mint)
    treasury_ata = wr._derive_treasury_usdc_ata(treasury, mint)

    fake_tx = {
        "blockTime": int(time.time()),
        "meta": {
            "err": None,
            "preTokenBalances": [
                {"accountIndex": 1, "mint": mint, "owner": seller, "uiTokenAmount": {"amount": "0", "decimals": 6}},
                {"accountIndex": 2, "mint": mint, "owner": treasury, "uiTokenAmount": {"amount": "0", "decimals": 6}},
            ],
            "postTokenBalances": [
                {"accountIndex": 1, "mint": mint, "owner": seller, "uiTokenAmount": {"amount": "9500000", "decimals": 6}},
                {"accountIndex": 2, "mint": mint, "owner": treasury, "uiTokenAmount": {"amount": "500000", "decimals": 6}},
            ],
        },
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": [payer, seller_ata, treasury_ata],
                "instructions": [],
            },
        },
    }
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda s, url: fake_tx)
    monkeypatch.setattr(wr, "_store_diagnostic", lambda s, d: None)

    assert wr.verify_multiparty_receipt(sig, [(seller, 9.5), (treasury, 0.5)]) is True
    # Must fail if platform fee output is missing or short
    assert wr.verify_multiparty_receipt(sig, [(seller, 9.5), (treasury, 1.0)]) is False

    # Verify Conway City UI exposes the Shared Economy v2 panel wired to /api/v2/*
    root = pathlib.Path(__file__).parent.parent
    html = (root / "frontend" / "conway_city.html").read_text(encoding="utf-8")
    main_js = (root / "frontend" / "city" / "main.js").read_text(encoding="utf-8")
    assert "panel-economy" in html
    assert "/api/v2/participants" in main_js
    assert "/api/v2/marketplace/offers" in main_js


def test_06_v2_routes_reject_unauthenticated_impersonation_and_replay(phase1_db):
    victim_kp = Keypair()
    victim = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AI_AGENT",
            display_name="VictimAgent",
            solana_pubkey=str(victim_kp.pubkey()),
        )
    )["participant"]
    attacker_kp = Keypair()
    attacker = routes_passport_v2.api_create_participant(
        routes_passport_v2.ParticipantCreateRequest(
            category="AI_AGENT",
            display_name="AttackerAgent",
            solana_pubkey=str(attacker_kp.pubkey()),
        )
    )["participant"]

    # 1. Unauthenticated requests must fail with 401
    with pytest.raises(HTTPException) as exc:
        routes_marketplace.api_publish_offer(
            routes_marketplace.OfferPublishRequest(
                provider_participant_id=victim["participant_id"],
                offer_type="AI_SERVICE",
                title="Fake Offer",
                price_usdc=10.0,
            ),
            request=SimpleNamespace(headers={}),
        )
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc:
        routes_passport_v2.api_grant_delegation(
            routes_passport_v2.DelegationGrantRequest(
                grantor_participant_id=victim["participant_id"],
                delegate_participant_id=attacker["participant_id"],
                scopes=["*"],
                max_spend_usdc=1000.0,
            ),
            request=SimpleNamespace(headers={}),
        )
    assert exc.value.status_code == 401

    # 2. Attacker signing with own keypair cannot impersonate victim (403)
    with pytest.raises(HTTPException) as exc:
        routes_marketplace.api_publish_offer(
            routes_marketplace.OfferPublishRequest(
                provider_participant_id=victim["participant_id"],
                offer_type="AI_SERVICE",
                title="Impersonated Offer",
                price_usdc=10.0,
            ),
            request=_req_signed(attacker["participant_id"], attacker_kp, "publish_offer"),
        )
    assert exc.value.status_code == 403

    # 3. Replay of a valid Ed25519 signature must be blocked (401)
    signed_req = _req_signed(victim["participant_id"], victim_kp, "publish_offer")
    offer = routes_marketplace.api_publish_offer(
        routes_marketplace.OfferPublishRequest(
            provider_participant_id=victim["participant_id"],
            offer_type="AI_SERVICE",
            title="Real Offer",
            price_usdc=10.0,
        ),
        request=signed_req,
    )["offer"]
    assert offer["provider_participant_id"] == victim["participant_id"]

    with pytest.raises(HTTPException) as exc:
        routes_marketplace.api_publish_offer(
            routes_marketplace.OfferPublishRequest(
                provider_participant_id=victim["participant_id"],
                offer_type="AI_SERVICE",
                title="Replayed Offer",
                price_usdc=10.0,
            ),
            request=signed_req,
        )
    assert exc.value.status_code == 401

