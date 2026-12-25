"""Unit and security-invariant tests for Proof-of-Work utility Machine Passport unlock."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import miner_onboarding.p2pool_telemetry as pt  # noqa: E402
import miner_onboarding.pow_passport as pp  # noqa: E402
from security.pq_passport import ML_DSA_65_ALGORITHM  # noqa: E402

_VALID_SOLANA_PUBKEY = "11111111111111111111111111111111"
_TREASURY_XMR_WALLET = (
    "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
)


def test_parse_worker_contributions_strips_ips_ignores_x_and_aggregates_tags() -> None:
    raw = json.dumps(
        {
            "wallet": _TREASURY_XMR_WALLET,
            "workers": [
                "87.196.72.233:10360,2011,2034,67,4AXrHkGBa9E3NyS6uagt6i2JSgdB6xi",
                "198.51.100.10:50001,1500,1200,45.5,x",
                "203.0.113.44:40001,1200,3000,80.0,RigAlpha",
                "203.0.113.45:40002,900,2500,40.0,rigalpha",
                "192.0.2.99:3333,300,1000,25.0,bad tag with spaces",
            ],
        }
    )

    parsed = pt.parse_p2pool_worker_contributions(raw)
    assert len(parsed) == 1
    entry = parsed[0]
    assert entry["worker_tag"] == "rigalpha"
    assert entry["uptime_s"] == 1200
    assert entry["difficulty"] == 3000
    assert entry["hashrate_hps"] == 120.0
    serialized = json.dumps(parsed)
    assert "203.0.113" not in serialized
    assert "87.196.72" not in serialized
    assert "4AXrHk" not in serialized


def test_sync_pow_credits_and_progress_prevents_clock_jump_inflation(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "pow.db")
    try:
        workers = [{"worker_tag": "builder_01", "display_tag": "Builder_01", "uptime_s": 500, "hashrate_hps": 60.0}]
        pp.sync_pow_credits(conn, workers, now=1000.0)
        prog1 = pp.get_pow_progress(conn, "Builder_01", required_hashes=50000)
        assert prog1["observed"] is True
        assert prog1["cumulative_hashes"] == 30000
        assert prog1["eligible"] is False

        # Jump clock forward by 10 hours: delta is capped at 120s so hashes don't inflate wildly
        pp.sync_pow_credits(conn, [{"worker_tag": "builder_01", "display_tag": "Builder_01", "uptime_s": 600, "hashrate_hps": 60.0}], now=37000.0)
        prog2 = pp.get_pow_progress(conn, "Builder_01", required_hashes=50000)
        assert prog2["cumulative_hashes"] == 37200
        assert prog2["eligible"] is False

        # Session reaches 50,400 hashes -> eligible flips True
        pp.sync_pow_credits(conn, [{"worker_tag": "builder_01", "display_tag": "Builder_01", "uptime_s": 840, "hashrate_hps": 60.0}], now=37060.0)
        prog3 = pp.get_pow_progress(conn, "Builder_01", required_hashes=50000)
        assert prog3["cumulative_hashes"] == 50400
        assert prog3["eligible"] is True
        assert prog3["progress_pct"] == 100.0
    finally:
        conn.close()


def test_claim_pow_passport_fails_closed_when_below_threshold_or_invalid_inputs(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "pow_fail.db")
    try:
        # Unknown worker tag -> PermissionError
        with pytest.raises(PermissionError, match="Insufficient verified Proof-of-Work"):
            pp.claim_pow_passport(conn, "unknown_rig", _VALID_SOLANA_PUBKEY, required_hashes=50000)

        # Below threshold -> PermissionError
        pp.sync_pow_credits(
            conn,
            [{"worker_tag": "low_rig", "display_tag": "low_rig", "uptime_s": 100, "hashrate_hps": 50.0}],
            now=2000.0,
        )
        with pytest.raises(PermissionError, match="5000/50000"):
            pp.claim_pow_passport(conn, "low_rig", _VALID_SOLANA_PUBKEY, required_hashes=50000)

        # Invalid Solana pubkey -> ValueError
        with pytest.raises(ValueError, match="Invalid Solana public key"):
            pp.claim_pow_passport(conn, "low_rig", "not_a_valid_solana_pubkey", required_hashes=50000)

        # Invalid worker tag -> ValueError
        with pytest.raises(ValueError):
            pp.claim_pow_passport(conn, "x", _VALID_SOLANA_PUBKEY, required_hashes=50000)
    finally:
        conn.close()


def test_claim_pow_passport_issues_mldsa65_passport_and_is_idempotent(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "pow_claim.db")
    try:
        pp.sync_pow_credits(
            conn,
            [{"worker_tag": "satoshi_rig", "display_tag": "Satoshi_Rig", "uptime_s": 1000, "hashrate_hps": 60.0}],
            now=5000.0,
        )

        issued = pp.claim_pow_passport(conn, "Satoshi_Rig", _VALID_SOLANA_PUBKEY, agent_name="SatoshiNode", required_hashes=50000)
        assert issued["status"] == "ISSUED"
        assert issued["passport_id"].startswith("aac_pass_")
        assert issued["pq_algorithm"] == ML_DSA_65_ALGORITHM
        assert issued["badge"] == "POWER_CONTRIBUTOR"

        row = conn.execute(
            "SELECT id, agent_id, solana_pubkey, pq_algorithm, status FROM sovereign_agent_passports WHERE id = ?",
            (issued["passport_id"],),
        ).fetchone()
        assert row == (issued["passport_id"], "SatoshiNode", _VALID_SOLANA_PUBKEY, ML_DSA_65_ALGORITHM, "ACTIVE")

        # Second claim on same tag must return ALREADY_CLAIMED and NOT duplicate passport rows
        second = pp.claim_pow_passport(conn, "satoshi_rig", _VALID_SOLANA_PUBKEY, required_hashes=50000)
        assert second["status"] == "ALREADY_CLAIMED"
        assert second["passport_id"] == issued["passport_id"]
        count = conn.execute("SELECT COUNT(*) FROM sovereign_agent_passports").fetchone()[0]
        assert count == 1
    finally:
        conn.close()


def test_gateway_allowlist_and_city_html_wire_pow_utility_routes() -> None:
    gateway_py = (REPO_ROOT / "scripts" / "public_gateway.py").read_text(encoding="utf-8")
    assert '("GET", "/api/city/mining/pow-progress")' in gateway_py
    assert '("POST", "/api/city/mining/claim-passport")' in gateway_py

    city_html = (REPO_ROOT / "frontend" / "conway_city.html").read_text(encoding="utf-8")
    assert 'id="pow-worker-tag"' in city_html
    assert 'id="pow-solana-pubkey"' in city_html
    assert "/api/city/mining/pow-progress" in city_html
    assert "/api/city/mining/claim-passport" in city_html
    assert "pool.conwayagent.net:3333" in city_html
    assert "SeuApelido" not in city_html
    assert "50,000" in city_html
    assert "cwp_points" in city_html


def test_cwp_points_streaks_tiers_and_proportional_monthly_split(tmp_path: Path) -> None:
    p1 = pp.compute_cwp_profile(50_000, 3_600, has_passport=False, has_pay_pass=False)
    assert p1["cwp_base"] == 5.0 and p1["streak_multiplier"] == 1.0 and p1["cwp_points"] == 5.0
    assert p1["cwp_tier"] == "BRONZE" and p1["next_tier"] == "SILVER"

    p2 = pp.compute_cwp_profile(400_000, 86_400, has_passport=True, has_pay_pass=False)
    assert p2["streak_multiplier"] == 1.25 and p2["cwp_points"] == 50.0 and p2["cwp_tier"] == "SILVER"

    p3 = pp.compute_cwp_profile(2_000_000, 7 * 86_400, has_passport=True, has_pay_pass=False)
    assert p3["streak_multiplier"] == 1.5 and p3["cwp_points"] == 300.0 and p3["cwp_tier"] == "GOLD"

    p4 = pp.compute_cwp_profile(3_000_000, 3_600, has_passport=True, has_pay_pass=True)
    assert p4["streak_multiplier"] == 2.0 and p4["cwp_points"] == 600.0 and p4["cwp_tier"] == "SOVEREIGN"

    conn = sqlite3.connect(tmp_path / "cwp_board.db")
    try:
        pp.sync_pow_credits(
            conn,
            [
                {"worker_tag": "rig_one", "display_tag": "Rig_One", "uptime_s": 90_000, "hashrate_hps": 10.0},
                {"worker_tag": "rig_two", "display_tag": "Rig_Two", "uptime_s": 100, "hashrate_hps": 100.0},
            ],
            now=90_000.0,
        )
        prog_one = pp.get_pow_progress(conn, "rig_one")
        assert prog_one["monthly_split"] == {"miners_usdc_pct": 50, "conway_burn_pct": 30, "infra_vps_pct": 20}
        assert prog_one["rank"] == 1 and prog_one["total_miners"] == 2
        assert prog_one["streak_multiplier"] == 1.25

        board = pp.get_pow_leaderboard(conn, limit=10)
        assert len(board) == 2
        assert board[0]["rank"] == 1 and board[1]["rank"] == 2
        assert round(board[0]["estimated_pool_share_pct"] + board[1]["estimated_pool_share_pct"], 1) == 100.0
    finally:
        conn.close()
