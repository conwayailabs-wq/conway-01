"""Phase 0 Controlled Hardening & Non-Custodial Acceptance Tests."""
from __future__ import annotations

import os
import sqlite3
import time

import pytest

os.environ.setdefault("TEST_ENV", "true")


def test_01_zero_custodial_copy_and_pay_pass_rename():
    from api.storefront_vision import render_vision_section
    from chain.conway_pay_pass import build_pay_pass_collection_metadata, render_pay_pass_portal_html

    vision_html = render_vision_section()
    lower_v = vision_html.lower()
    for forbidden in (
        "refundable deposit",
        "stays in custody",
        "100% of outstanding obligations",
        "reserve vault collateral",
        "reserve design",
        "2 sat htlc",
    ):
        assert forbidden not in lower_v, f"Forbidden custodial/stale phrase found in storefront_vision: {forbidden}"

    pay_html = render_pay_pass_portal_html()
    assert "Non-Custodial USDC Wallet Pass &amp; Directory" in pay_html
    assert "Global USDC Card" not in pay_html
    assert "Reloadable Digital Card" not in pay_html

    meta = build_pay_pass_collection_metadata("8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG")
    assert "Non-Custodial USDC Wallet Pass & Directory" in meta["description"]


def test_02_marketplace_settlement_verification_role_checks_and_replay_guard(tmp_path, monkeypatch):
    import database as db_mod
    from economic_core import marketplace as mkt
    from payment_service import replay_guard as rg
    from security import passport_v2 as pv2

    tables = dict(rg.ALL_PAYMENT_SIGNATURE_TABLES)
    assert "marketplace_orders" in tables
    assert "mint_verdict_reports" in tables

    db_file = str(tmp_path / "phase0_mkt.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)
    db_mod.init_db()

    with db_mod.get_db() as conn:
        prov = pv2.create_participant(
            conn, category="BUSINESS", display_name="Acme Merchant",
            solana_pubkey="8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG",
        )
        buyer = pv2.create_participant(
            conn, category="HUMAN", display_name="Alice Buyer",
            solana_pubkey="6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        )
        outsider = pv2.create_participant(
            conn, category="HUMAN", display_name="Eve Outsider",
            solana_pubkey="3ooaYsL5W63UNCdkYMD4VReNQjvoLngX5NNRtPqHVnhd",
        )
        offer = mkt.publish_offer(
            conn,
            provider_participant_id=prov["participant_id"],
            offer_type="BUSINESS_SERVICE",
            title="Security Review",
            price_usdc=2.50,
            payout_destination="8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG",
        )
        order = mkt.create_order(
            conn, offer_id=offer["offer_id"], buyer_participant_id=buyer["participant_id"],
        )
        oid = order["order_id"]
        mkt.transition_order(conn, order_id=oid, actor_participant_id=prov["participant_id"], new_status="ACCEPTED")
        mkt.transition_order(conn, order_id=oid, actor_participant_id=prov["participant_id"], new_status="IN_PROGRESS")
        mkt.transition_order(conn, order_id=oid, actor_participant_id=prov["participant_id"], new_status="DELIVERED", delivery_proof="sha256:ok")

        # Outsider cannot open DISPUTED
        with pytest.raises(PermissionError):
            mkt.transition_order(conn, order_id=oid, actor_participant_id=outsider["participant_id"], new_status="DISPUTED")

        # Buyer opens DISPUTED, buyer cannot mark REFUNDED (only provider can record non-custodial refund)
        mkt.transition_order(conn, order_id=oid, actor_participant_id=buyer["participant_id"], new_status="DISPUTED")
        with pytest.raises(PermissionError):
            mkt.transition_order(conn, order_id=oid, actor_participant_id=buyer["participant_id"], new_status="REFUNDED", payment_signature="5RefundTx111111111111111111111111111111111111")

        # Fabricated signature on SETTLED must fail closed when RPC returns None
        import payment_service.reconciliation as recon
        monkeypatch.setattr(recon, "_rpc_get_transaction", lambda sig: None)
        with pytest.raises(ValueError, match="tx_not_found_or_not_finalized"):
            mkt.transition_order(
                conn,
                order_id=oid,
                actor_participant_id=buyer["participant_id"],
                new_status="SETTLED",
                payment_signature="5FakeSignature111111111111111111111111111111111111",
            )

        # Valid verified settlement succeeds and registers in global replay guard
        valid_sig = "5VerifiedSettlementSig1111111111111111111111111111"
        res = mkt.transition_order(
            conn,
            order_id=oid,
            actor_participant_id=buyer["participant_id"],
            new_status="SETTLED",
            payment_signature=valid_sig,
            verifier_fn=lambda sig, **kw: {"verified": True, "tx_signature": sig},
        )
        assert res["status"] == "SETTLED"
        assert rg.is_payment_signature_reused(conn, valid_sig) is True

        # Second order attempting to replay the same signature is rejected
        order2 = mkt.create_order(conn, offer_id=offer["offer_id"], buyer_participant_id=buyer["participant_id"])
        oid2 = order2["order_id"]
        mkt.transition_order(conn, order_id=oid2, actor_participant_id=prov["participant_id"], new_status="ACCEPTED")
        mkt.transition_order(conn, order_id=oid2, actor_participant_id=prov["participant_id"], new_status="IN_PROGRESS")
        mkt.transition_order(conn, order_id=oid2, actor_participant_id=prov["participant_id"], new_status="DELIVERED", delivery_proof="sha256:ok2")
        mkt.transition_order(conn, order_id=oid2, actor_participant_id=buyer["participant_id"], new_status="CONFIRMED")
        with pytest.raises(ValueError, match="payment_signature_already_used"):
            mkt.transition_order(
                conn,
                order_id=oid2,
                actor_participant_id=buyer["participant_id"],
                new_status="SETTLED",
                payment_signature=valid_sig,
                verifier_fn=lambda sig, **kw: {"verified": True, "tx_signature": sig},
            )


def test_03_parity_llms_agent_card_and_facts():
    from api.routes_facts import build_verified_facts
    from api.routes_x402 import build_agent_card
    from main import llms_txt

    facts = build_verified_facts()
    card = build_agent_card()
    llms_body = llms_txt().body.decode("utf-8")

    # No stale pricing or stale HTLC claim in /llms.txt
    assert "0.05 USDC-$10.00" not in llms_body
    assert "2 SAT HTLC" not in llms_body
    assert "2.50 USDC" in llms_body
    assert "15.00 USDC" in llms_body
    assert "35.00 USDC" in llms_body
    assert "0.50 USDC" in llms_body

    # Lightning status parity
    facts_ln_status = facts["payment_rails"]["bitcoin_lightning"]["status"]
    assert f"status={facts_ln_status}" in llms_body
    assert card["paymentRails"]["bitcoinLightning"]["status"] == facts_ln_status

    # agent-card.json uses USDC (never USD) and matches facts prices
    svc_by_name = {s["name"]: s for s in card["services"]}
    assert svc_by_name["paidWork"]["pricing"]["currency"] == "USDC"
    assert svc_by_name["mintVerdictStarService"]["pricing"]["currency"] == "USDC"
    assert svc_by_name["mintVerdictStarService"]["pricing"]["amount"] == f"{float(facts['star_service']['active_price_usdc']):.2f}"
    assert svc_by_name["founderAndSecurityPacks"]["pricing"]["founder-venture-dossier"] == "2.50"
    assert svc_by_name["founderAndSecurityPacks"]["pricing"]["founder-launch-pack"] == "15.00"
    assert svc_by_name["founderAndSecurityPacks"]["pricing"]["cyber-security-audit-pack"] == "35.00"
    assert "verifiedFacts" in svc_by_name
    assert "notaryVault" in svc_by_name
    assert "Pay 5.00 USDC" not in llms_body

    # /openapi.json parity (USDC currency + synced verdict/work prices + /api/facts & /api/vault/status)
    import json
    from api.routes_x402 import openapi_spec
    oa_res = openapi_spec()
    if oa_res.status_code == 200:
        oa = json.loads(oa_res.body.decode("utf-8"))
        assert oa["paths"]["/api/v1/verdict/run"]["post"]["x-payment-info"]["price"]["currency"] == "USDC"
        assert oa["paths"]["/api/x402/work"]["post"]["x-payment-info"]["price"]["currency"] == "USDC"
        assert "/api/facts" in oa["paths"]
        assert "/api/vault/status" in oa["paths"]

    # /api-docs parity
    from api.public_docs_page import render_public_api_docs_html
    docs_html = render_public_api_docs_html()
    assert "/api/facts" in docs_html
    assert "/api/vault/status" in docs_html
    assert "/api/v1/verdict/run" in docs_html
    assert "35.00 USDC" in docs_html


def test_04_vault_includes_creator_rewards_pending_lp_and_usdc_labels(tmp_path, monkeypatch):
    import database as db_mod
    from api.routes_vault import vault_public_page
    from economic_core import institutional_liquidity_sync as ils

    db_file = str(tmp_path / "phase0_vault.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)
    db_mod.init_db()
    monkeypatch.setattr(ils, "_emit_vault_movement_alert", lambda s, d: True)
    monkeypatch.setattr(
        ils,
        "_live_vault_balances",
        lambda w: {"sol_balance": 0.0, "usdc_balance": 0.0, "conway_sol_balance": 0.0, "source": "mock", "checked_at_utc": "2026-12-14T05:30:00Z"},
    )

    ils.record_cartorio_vault_sale_split(
        payment_ref="pump_creator_reward:test_tx_01",
        gross_usd=8.208917,
        asset_class="pump_creator_rewards",
        asset_id="crw_test_01",
        source_rail="solana_pumpswap",
        tx_signature="4THCEgWqJuz3XMfejiR6vdiTqaYn41gRr6eHQ9b9Aj9csYkVqnxCLmadNQ7C2Wuzi1jrmR43Rcz1UkEGAMy8fZjV",
        movement_type="CREATOR_REWARDS_SPLIT",
    )

    snap = ils.get_cartorio_vault_snapshot(include_onchain_balances=True)
    assert snap["status"] == "RECORDING_SPLITS_PENDING_LP_TX"
    tot = snap["totals"]
    assert tot["currency"] == "USDC"
    assert tot["creator_rewards_recorded"] == 1
    assert tot["total_split_events_recorded"] == 1
    assert round(tot["gross_usdc_recorded"], 4) == 8.2089
    assert round(tot["liquidity_allocated_usdc"], 4) == round(8.208917 * 0.30, 4)
    assert round(tot["pending_lp_allocation_usdc"], 4) == round(8.208917 * 0.30, 4)
    assert tot["lp_execution_status"] == "PENDING_ONCHAIN_LP_EXECUTION"
    # Zero duplicate legacy *_usd keys in totals or security_controls
    assert not any(k.endswith("_usd") or "_usd_" in k for k in tot.keys())
    assert not any(k.endswith("_usd") or "_usd_" in k for k in snap["security_controls"].keys())

    # Public LP error recording works fail-closed
    err_rec = ils.record_cartorio_vault_lp_error(
        error_code="signer_multisig_required",
        detail="Remote signer :8443 requires 2-of-2 operator approval",
        pending_lp_usdc=tot["pending_lp_allocation_usdc"],
    )
    assert err_rec["recorded"] is True
    snap2 = ils.get_cartorio_vault_snapshot(include_onchain_balances=True)
    assert snap2["totals"]["last_lp_execution_error"]["error_code"] == "signer_multisig_required"

    html_page = vault_public_page().body.decode("utf-8")
    assert "USDC LP" in html_page
    assert "Pending LP:" in html_page
    assert "1 creator rewards" in html_page


def test_05_automated_isolated_restore_drill(tmp_path, monkeypatch):
    import database as db_mod
    from scripts.backup_restore import restore_drill

    src_db = str(tmp_path / "source_live.db")
    monkeypatch.setenv("CONWAY_DB_PATH", src_db)
    db_mod.init_db()

    res = restore_drill(db_path=src_db)
    assert res["ok"] is True, res
    assert res["isolated"] is True
    assert res["integrity_ok"] is True
    assert res["tables_count"] >= 5
