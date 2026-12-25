"""Tests for Phase 2 — Cofre do Cartório (30/70 split, wallet separation, Metaplex rent rules, /vault, /api/facts)."""
from __future__ import annotations

import pytest

from api import routes_facts, routes_vault
from chain.metaplex_core_registry import get_metaplex_asset_rules
from database import init_db
from economic_core import institutional_liquidity_sync as ils
from scripts import public_gateway as pg


@pytest.fixture()
def vault_env(tmp_path, monkeypatch):
    db_file = tmp_path / "cartorio_vault_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    monkeypatch.setenv("TEST_ENV", "true")
    monkeypatch.setattr(ils.config, "CARTORIO_WALLET", "8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG")
    monkeypatch.setattr(ils.config, "X402_RECEIVER_WALLET", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    monkeypatch.setattr(ils.config, "CARTORIO_VAULT_LIQUIDITY_RATIO", 0.30)
    monkeypatch.setattr(ils, "_live_vault_balances", lambda w: {
        "sol_balance": 0.123456,
        "usdc_balance": 10.5,
        "conway_sol_balance": 1000.0,
        "source": "mock_rpc",
        "checked_at_utc": "2026-12-13T22:00:00Z",
    })
    init_db()
    return db_file


def test_01_metaplex_asset_rules_declare_mint_rent_and_zero_custody():
    rules = get_metaplex_asset_rules()
    classes = {r["asset_class"] for r in rules}
    assert classes == {"passport_soulbound", "reloadable_card", "city_plot_transferable", "access_pass"}
    for r in rules:
        assert r["mint_rent_sol_estimate"] > 0
        assert r["mint_rent_payer"]
        assert r["mint_rent_disclosure"]
        assert r["client_key_custody"] is False
        assert r["solscan_collection_url"].startswith("https://solscan.io/account/")
    passport = next(r for r in rules if r["asset_class"] == "passport_soulbound")
    assert passport["transferable"] is False
    assert passport["soulbound_plugin"] == "PermanentFreezeDelegate"
    plot = next(r for r in rules if r["asset_class"] == "city_plot_transferable")
    assert plot["transferable"] is True
    assert plot["royalty_bps"] == 500


def test_02_vault_30_70_split_idempotency_alerts_and_wallet_separation(vault_env, monkeypatch):
    alerts = []
    monkeypatch.setattr(ils, "_emit_vault_movement_alert", lambda s, d: alerts.append((s, d)) or True)

    # 1. Valid sale split -> 30% liquidity ($0.15) / 70% operation ($0.35)
    res = ils.record_cartorio_vault_sale_split(
        payment_ref="tx_proof_phase2_001",
        gross_usd=0.50,
        asset_class="mint_verdict",
        asset_id="mv_abc123",
        source_rail="solana_usdc",
        tx_signature="5MockSigSolanaPhase2Test11111111111111111111111111",
    )
    assert res["recorded"] is True
    assert res["liquidity_share_usd"] == 0.15
    assert res["operational_share_usd"] == 0.35
    assert res["solscan_url"].endswith("5MockSigSolanaPhase2Test11111111111111111111111111")
    assert len(res["notary_seal_sha3"]) == 64
    assert len(alerts) == 1

    # 2. Duplicate payment_ref is rejected idempotently
    dup = ils.record_cartorio_vault_sale_split(
        payment_ref="tx_proof_phase2_001",
        gross_usd=0.50,
        asset_class="mint_verdict",
    )
    assert dup["recorded"] is False
    assert dup["reason"] == "duplicate_payment_ref"
    assert len(alerts) == 1

    # 3. Fail-closed if vault wallet equals operational wallet
    monkeypatch.setattr(ils.config, "CARTORIO_WALLET", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    bad = ils.record_cartorio_vault_sale_split(
        payment_ref="tx_proof_phase2_002",
        gross_usd=2.50,
        asset_class="city_plot_transferable",
    )
    assert bad["recorded"] is False
    assert bad["reason"] == "vault_wallet_not_separated_from_operational"


def test_03_public_vault_page_api_facts_and_gateway_allowlist(vault_env):
    # Gateway allowlist
    assert pg._allowed("GET", "/vault") is True
    assert pg._allowed("HEAD", "/vault") is True
    assert pg._allowed("GET", "/api/vault/status") is True

    # /api/vault/status
    snap = routes_vault.api_vault_status()
    assert snap["rule"]["liquidity_pct"] == 30
    assert snap["rule"]["operational_pct"] == 70
    assert snap["rule"]["no_price_or_return_promise"] is True
    assert snap["wallets"]["separation_verified"] is True
    assert snap["security_controls"]["client_key_custody"] is False
    assert snap["security_controls"]["alert_on_every_movement"] is True

    # /vault HTML
    resp = routes_vault.vault_public_page()
    assert resp.status_code == 200
    body = resp.body.decode("utf-8")
    assert "Conway Notary Vault" in body
    assert "30% Liquidity / 70% Operations" in body
    assert "8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG" in body
    assert "0.0035 SOL" in body
    assert "Non-Custodial" in body

    # /api/facts includes vault block
    facts = routes_facts.build_verified_facts()
    assert "vault" in facts
    assert facts["vault"]["rule"]["liquidity_pct"] == 30
    assert facts["vault"]["wallets"]["separation_verified"] is True

