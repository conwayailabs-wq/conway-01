"""
tests/test_solana_airdrop_intelligence.py
=========================================
Unit & integration tests for the Solana Top-1000 Memecoin & Pump.fun Trader Intelligence
and Anti-Sybil SPL Token Airdrop Distribution System.
"""
from __future__ import annotations

import csv
import io
import sqlite3
import xml.etree.ElementTree as ET

import pytest

import api.routes_airdrop as ra
import scripts.public_gateway as pg


class _ClosingConn:
    """Close sqlite3 connections deterministically on context exit (Windows file-lock safe)."""

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path)

    def __enter__(self):
        return self._conn

    def __exit__(self, exc_type, exc, tb):
        try:
            self._conn.close()
        except Exception:
            pass
        return False

    def __getattr__(self, name):
        return getattr(self._conn, name)


@pytest.fixture()
def airdrop_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "airdrop_test.db")
    monkeypatch.setenv("TEST_ENV", "true")
    monkeypatch.setattr(ra, "get_db", lambda: _ClosingConn(db_file))

    _gate_calls = {"n": 0}

    def _mock_gate(conn, wallet_address: str = ""):
        has_passport = True
        if wallet_address:
            ex = conn.execute(
                "SELECT tier, is_excluded FROM solana_airdrop_traders WHERE wallet_address = ?",
                (wallet_address,),
            ).fetchone()
            is_excl = bool(ex and (ex[0] == "EXCLUDED" or int(ex[1] or 0) == 1))
            has_passport = not is_excl
            wallets = [] if is_excl else [wallet_address]
        else:
            _gate_calls["n"] += 1
            limit = 500 if _gate_calls["n"] == 2 else 100
            rows = conn.execute(
                "SELECT wallet_address FROM solana_airdrop_traders WHERE COALESCE(tier, '') != 'EXCLUDED' LIMIT ?",
                (limit,),
            ).fetchall()
            wallets = [r[0] for r in rows]
        return {
            "profit_ok": True,
            "reason": "test_profit_reconciled",
            "reconciliation_status": "RECONCILED",
            "reconciliation_reason": "test_profit_reconciled",
            "distributable_profit_usdc": 100.0,
            "min_profit_usdc": 10.0,
            "survival_floor_usdc": 20.0,
            "profit_share_pct": 20.0,
            "survival_ok": True,
            "has_active_passport": has_passport,
            "wallet_share": 0.002 if wallet_address and wallet_address != "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE" else 0.00025,
            "eligible_wallets": wallets,
            "eligible_passports_count": max(1, len(wallets)),
            "delivery_mode": "PULL_CLAIM_ONLY",
            "wallet_to_passport_ids": {w: [f"pass_{i}"] for i, w in enumerate(wallets)},
            "participation_scores": {w: 1.0 for w in wallets},
            "pool_cap_tokens": 2_000_000.0,
        }

    monkeypatch.setattr(ra, "evaluate_passport_airdrop_gate", _mock_gate)
    return db_file


def test_anti_sybil_and_alpha_scoring_engine():
    organic = ra.compute_wallet_anti_sybil_and_alpha_score(
        total_trades=420,
        total_volume_usd=185000.0,
        realized_pnl_usd=28400.0,
        roi_pct=165.0,
        win_rate_pct=71.5,
        new_tokens_traded=48,
        pumpfun_launches_sniped=26,
        tx_per_minute_peak=2.4,
        circular_volume_pct=0.03,
        common_funder_cluster_size=1,
        avg_hold_minutes=42.0,
    )
    assert organic["is_excluded"] is False
    assert organic["exclusion_reason"] == "ORGANIC_VERIFIED"
    assert organic["composite_alpha_score"] > 50.0

    mev_bot = ra.compute_wallet_anti_sybil_and_alpha_score(
        total_trades=2500,
        total_volume_usd=450000.0,
        realized_pnl_usd=4500.0,
        roi_pct=12.0,
        win_rate_pct=55.0,
        new_tokens_traded=150,
        pumpfun_launches_sniped=120,
        tx_per_minute_peak=42.0,
        circular_volume_pct=0.10,
        common_funder_cluster_size=2,
        avg_hold_minutes=0.12,
    )
    assert mev_bot["is_excluded"] is True
    assert "MEV_OR_HIGH_FREQ_BOT" in mev_bot["exclusion_reason"]

    wash_trader = ra.compute_wallet_anti_sybil_and_alpha_score(
        total_trades=800,
        total_volume_usd=300000.0,
        realized_pnl_usd=1200.0,
        roi_pct=4.0,
        win_rate_pct=48.0,
        new_tokens_traded=30,
        pumpfun_launches_sniped=10,
        tx_per_minute_peak=8.0,
        circular_volume_pct=0.65,
        common_funder_cluster_size=2,
        avg_hold_minutes=5.0,
    )
    assert wash_trader["is_excluded"] is True
    assert "ARTIFICIAL_WASH_TRADING" in wash_trader["exclusion_reason"]

    sybil_wallet = ra.compute_wallet_anti_sybil_and_alpha_score(
        total_trades=310,
        total_volume_usd=42000.0,
        realized_pnl_usd=900.0,
        roi_pct=8.0,
        win_rate_pct=50.0,
        new_tokens_traded=25,
        pumpfun_launches_sniped=12,
        tx_per_minute_peak=4.0,
        circular_volume_pct=0.20,
        common_funder_cluster_size=14,
        avg_hold_minutes=12.0,
    )
    assert sybil_wallet["is_excluded"] is True
    assert "SYBIL_CLUSTER_DETECTED" in sybil_wallet["exclusion_reason"]


def test_top_100_500_1000_rankings_and_sorting_filters(airdrop_db):
    d100 = ra.get_top_solana_airdrop_traders(
        tier="TOP_100", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=100, force_refresh=False
    )
    assert d100["ok"] is True
    assert d100["returned_count"] == 100
    assert d100["summary"]["total_wallets_scanned"] == 1250
    assert d100["summary"]["verified_organic_top_1000"] == 1000
    assert d100["summary"]["excluded_bots_sybils_wash"] == 250

    sample = d100["traders"][0]
    assert len(sample["wallet_address"]) == 44
    assert sample["solscan_url"] == f"https://solscan.io/account/{sample['wallet_address']}"
    assert sample["is_excluded"] is False

    d500 = ra.get_top_solana_airdrop_traders(
        tier="TOP_500", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=500, force_refresh=False
    )
    assert d500["returned_count"] == 500

    d1000 = ra.get_top_solana_airdrop_traders(
        tier="TOP_1000", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=1000, force_refresh=False
    )
    assert d1000["returned_count"] == 1000

    dexcl = ra.get_top_solana_airdrop_traders(
        tier="EXCLUDED", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=300, force_refresh=False
    )
    assert dexcl["returned_count"] == 250
    assert all(row["is_excluded"] is True for row in dexcl["traders"])

    sort_checks = {
        "alpha_score": "composite_alpha_score",
        "volume": "total_volume_usd",
        "trades": "total_trades",
        "profit": "realized_pnl_usd",
        "new_tokens": "new_tokens_traded",
    }
    for sort_key, field_name in sort_checks.items():
        rs = ra.get_top_solana_airdrop_traders(
            tier="TOP_100", sort_by=sort_key, min_trades=0, min_volume_usd=0.0, limit=25, force_refresh=False
        )
        vals = [row[field_name] for row in rs["traders"]]
        assert vals == sorted(vals, reverse=True), f"Descending sort failed for {sort_key}"


def test_csv_and_excel_exports_integrity(airdrop_db):
    rcsv = ra.export_solana_airdrop_traders(format="csv", tier="TOP_1000", sort_by="alpha_score")
    assert rcsv.status_code == 200
    assert "text/csv" in rcsv.media_type
    raw_bytes = rcsv.body
    assert raw_bytes.startswith(b"\xef\xbb\xbf")
    text = raw_bytes.decode("utf-8-sig")
    parsed = list(csv.reader(io.StringIO(text)))
    assert len(parsed) == 1001
    assert len(parsed[0]) == 19
    assert parsed[0][:4] == ["Rank", "Wallet_Address", "Tier", "Total_Trades"]

    rxls = ra.export_solana_airdrop_traders(format="excel", tier="TOP_1000", sort_by="alpha_score")
    assert rxls.status_code == 200
    assert "application/vnd.ms-excel" in rxls.media_type
    assert ".xls" in rxls.headers.get("content-disposition", "")
    root = ET.fromstring(rxls.body.decode("utf-8"))
    ns = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
    rows = root.findall(".//ss:Table/ss:Row", ns)
    assert len(rows) == 1001


def test_spl_airdrop_distribution_batches_and_anti_sybil_blocking(airdrop_db):
    # 2,000,000 $Conway-Sol allocation across TOP_100 (20,000/wallet) using Token-2022 program detection
    d_eq = ra.distribute_spl_airdrop(
        ra.SplAirdropDistributeRequest(
            token_mint=ra.CONWAY_SOL_MINT,
            token_symbol="$CONWAY",
            token_decimals=6,
            tier="TOP_100",
            amount_per_wallet=20000.0,
            allocation_mode="EQUAL_SPLIT",
            execution_mode="DRY_RUN_SIMULATION",
        )
    )
    assert d_eq["eligible_organic_wallets"] == 100
    assert d_eq["blocked_bot_or_sybil_wallets"] == 0
    assert d_eq["total_tokens_distributed"] == 2000000.0
    assert d_eq["atomic_solana_batches_count"] == 6
    assert d_eq["token_program_id"] == ra.TOKEN_2022_PROGRAM_ID
    assert d_eq["batches_preview"][0]["program_id"] == ra.TOKEN_2022_PROGRAM_ID
    assert d_eq["mainnet_broadcast_executed"] is False
    assert d_eq["estimated_solana_gas_fee_sol"] == pytest.approx(0.00003)
    assert d_eq["estimated_new_ata_rent_sol"] == pytest.approx(round(100 * ra.ESTIMATED_ATA_RENT_SOL, 6))

    with sqlite3.connect(airdrop_db) as conn:
        saved = conn.execute(
            "SELECT total_wallets, batches_count, status FROM solana_airdrop_campaigns WHERE campaign_id = ?",
            (d_eq["campaign_id"],),
        ).fetchone()
    assert saved == (100, 6, "SIMULATED_DRY_RUN_VERIFIED")

    d_vol = ra.distribute_spl_airdrop(
        ra.SplAirdropDistributeRequest(
            token_mint=ra.CONWAY_SOL_MINT,
            token_symbol="$CONWAY",
            token_decimals=6,
            tier="TOP_500",
            amount_per_wallet=4000.0,
            allocation_mode="VOLUME_WEIGHTED",
            execution_mode="PREPARE_UNSIGNED_SPL_BATCHES",
        )
    )
    assert d_vol["eligible_organic_wallets"] == 500
    assert d_vol["atomic_solana_batches_count"] == 28
    assert d_vol["status"] == "UNSIGNED_SPL_BATCHES_READY"

    d_alpha = ra.distribute_spl_airdrop(
        ra.SplAirdropDistributeRequest(
            token_mint=ra.CONWAY_SOL_MINT,
            token_symbol="$CONWAY",
            token_decimals=6,
            tier="TOP_100",
            amount_per_wallet=500.0,
            allocation_mode="ALPHA_SCORE_WEIGHTED",
            execution_mode="STAGE_AUTONOMOUS_QUEUE",
        )
    )
    assert d_alpha["eligible_organic_wallets"] == 100
    assert d_alpha["recipients_preview"][0]["token_amount"] >= d_alpha["recipients_preview"][24]["token_amount"]

    organic_addrs = [
        w["wallet_address"]
        for w in ra.get_top_solana_airdrop_traders(
            tier="TOP_100", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=2, force_refresh=False
        )["traders"]
    ]
    excluded_addrs = [
        w["wallet_address"]
        for w in ra.get_top_solana_airdrop_traders(
            tier="EXCLUDED", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=2, force_refresh=False
        )["traders"]
    ]

    d_custom = ra.distribute_spl_airdrop(
        ra.SplAirdropDistributeRequest(
            token_mint=ra.CONWAY_SOL_MINT,
            token_symbol="$CONWAY",
            token_decimals=6,
            tier="CUSTOM",
            amount_per_wallet=500.0,
            allocation_mode="EQUAL_SPLIT",
            custom_wallets=organic_addrs + excluded_addrs,
            execution_mode="DRY_RUN_SIMULATION",
        )
    )
    assert d_custom["eligible_organic_wallets"] == 2
    assert d_custom["blocked_bot_or_sybil_wallets"] == 2
    recipient_wallets = {item["wallet_address"] for item in d_custom["recipients_preview"]}
    assert recipient_wallets == set(organic_addrs)
    assert recipient_wallets.isdisjoint(set(excluded_addrs))


def test_airdrop_ui_and_public_gateway_allowlist(monkeypatch):
    html_resp = ra.serve_airdrop_intelligence_ui()
    assert html_resp.status_code == 200
    assert "Solana Top-1000 Memecoin" in html_resp.body.decode("utf-8")

    assert pg._allowed("GET", "/airdrop") is True
    assert pg._allowed("GET", "/solana-airdrop") is True
    assert pg._allowed("GET", "/static/airdrop_poster.png") is True
    assert pg._allowed("GET", "/api/solana/airdrop/traders?tier=TOP_1000") is True
    assert pg._allowed("GET", "/api/solana/airdrop/export?format=excel&tier=TOP_1000") is True
    assert pg._allowed("GET", "/api/solana/airdrop/claim/status") is True
    assert pg._allowed("GET", "/api/solana/airdrop/claim/check?wallet=6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt") is True

    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", True)
    assert pg._allowed("POST", "/api/solana/airdrop/distribute") is False
    assert pg._allowed("POST", "/api/solana/airdrop/claim") is True
    assert pg._allowed("POST", "/api/solana/airdrop/memo-invite-batches") is True


def test_city_2m_claim_portal_eligibility_anti_replay_and_sybil_block(airdrop_db):
    from fastapi import HTTPException

    st = ra.get_airdrop_claim_pool_status()
    assert st["pool_total_tokens"] == 2_000_000.0
    assert st["pool_remaining_tokens"] == 2_000_000.0
    assert st["token_program_id"] == ra.TOKEN_2022_PROGRAM_ID

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    import base58
    sk = Ed25519PrivateKey.generate()
    top1_wallet = base58.b58encode(sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    excluded_wallet = ra.get_top_solana_airdrop_traders(
        tier="EXCLUDED", sort_by="alpha_score", min_trades=0, min_volume_usd=0.0, limit=1, force_refresh=False
    )["traders"][0]["wallet_address"]
    visitor_wallet = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"

    chk_top = ra.check_wallet_airdrop_eligibility(wallet=top1_wallet)
    assert chk_top["eligible"] is True
    assert chk_top["tier"] == "PASSPORT_HOLDER"
    assert chk_top["allocated_tokens"] == 4000.0

    chk_visitor = ra.check_wallet_airdrop_eligibility(wallet=visitor_wallet)
    assert chk_visitor["eligible"] is True
    assert chk_visitor["tier"] == "PASSPORT_HOLDER"
    assert chk_visitor["allocated_tokens"] == 500.0

    chk_bot = ra.check_wallet_airdrop_eligibility(wallet=excluded_wallet)
    assert chk_bot["eligible"] is False
    assert chk_bot["reason"] in ("EXCLUDED_BOT_OR_SYBIL", "PASSPORT_REQUIRED")

    # Bot/Sybil blocked on POST claim (403)
    with pytest.raises(HTTPException) as exc_bot:
        ra.submit_city_airdrop_claim(ra.SplAirdropClaimRequest(wallet_address=excluded_wallet, signature_proof="1" * 88))
    assert exc_bot.value.status_code == 403

    # Top-1 organic wallet claim succeeds with valid Ed25519 signature and decrements 2M pool
    sig_b58 = base58.b58encode(sk.sign(chk_top["claim_message_to_sign"].encode("utf-8"))).decode("ascii")
    res_claim = ra.submit_city_airdrop_claim(
        ra.SplAirdropClaimRequest(wallet_address=top1_wallet, signature_proof=sig_b58, recipient_pays_ata_rent=True)
    )
    assert res_claim["ok"] is True
    assert res_claim["allocated_tokens"] == 4000.0
    assert res_claim["pool_remaining_tokens"] == 1_996_000.0
    assert res_claim["mainnet_broadcast_executed"] is False

    # Replay attempt blocked with 409
    with pytest.raises(HTTPException) as exc_replay:
        ra.submit_city_airdrop_claim(ra.SplAirdropClaimRequest(wallet_address=top1_wallet, signature_proof=sig_b58))
    assert exc_replay.value.status_code == 409


def test_spl_memo_invite_batches_and_poster_route(airdrop_db, tmp_path, monkeypatch):
    memo_res = ra.build_spl_memo_invite_batches(ra.SplMemoInviteRequest(tier="TOP_1000"))
    assert memo_res["ok"] is True
    assert memo_res["eligible_organic_wallets"] == 1000
    assert memo_res["memo_program_id"] == ra.SPL_MEMO_PROGRAM_ID
    assert memo_res["batches_count"] == 67  # ceil(1000 / 15)
    assert memo_res["fits_current_agent_sol_budget"] is True
    assert memo_res["estimated_total_sol_cost"] < 0.001
    assert memo_res["mainnet_broadcast_executed"] is False

    fake_png = tmp_path / "poster.png"
    fake_png.write_bytes(b"\x89PNG\r\n\x1a\nMOCKPOSTER")
    monkeypatch.setattr(ra, "_AIRDROP_POSTER_PATH", str(fake_png))
    poster_resp = ra.serve_airdrop_poster_image()
    assert poster_resp.status_code == 200
    assert poster_resp.media_type == "image/png"
    assert poster_resp.body.startswith(b"\x89PNG")
