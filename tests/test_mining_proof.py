"""Regression tests for Public Mining -> Burn Proof Dashboard (/mining, /api/mining/proof)."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from fastapi.testclient import TestClient

from api.routes_mining_proof import load_24h_hashrate_samples
from main import app
from scripts.public_gateway import _ALLOWED_EXACT


def test_24h_stability_requires_full_window_and_zero_drops(tmp_path: Path):
    sample_file = tmp_path / "mining_hashrate_24h.jsonl"
    now = datetime.datetime(2026, 12, 10, 12, 0, 0, tzinfo=datetime.timezone.utc)

    # 1. Short window (2 hours, 0 drops) -> NOT yet 24h verified
    rows = []
    for i in range(121):
        ts = now - datetime.timedelta(minutes=120 - i)
        rows.append(
            json.dumps(
                {
                    "ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "hashrate_hps": 65.5,
                    "shares_accepted": 100 + i,
                    "shares_rejected": 0,
                    "xmrig_running": True,
                    "avail_ram_mb": 1200,
                    "mode": "light",
                }
            )
        )
    sample_file.write_text("\n".join(rows) + "\n", encoding="utf-8")
    stats_short = load_24h_hashrate_samples(sample_path=sample_file, now_ts=now.timestamp())
    assert stats_short["samples_24h"] == 121
    assert stats_short["zero_drops_24h"] == 0
    assert stats_short["continuous_24h_verified"] is False
    assert stats_short["window_hours"] == 2.0

    # 2. Full 24h window with 1 drop to 0 H/s -> NOT verified
    rows_drop = []
    for i in range(1441):
        ts = now - datetime.timedelta(minutes=1440 - i)
        rows_drop.append(
            json.dumps(
                {
                    "ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "hashrate_hps": 0.0 if i == 500 else 68.0,
                    "shares_accepted": i,
                    "shares_rejected": 0,
                    "xmrig_running": i != 500,
                    "avail_ram_mb": 1100,
                    "mode": "light",
                }
            )
        )
    sample_file.write_text("\n".join(rows_drop) + "\n", encoding="utf-8")
    stats_drop = load_24h_hashrate_samples(sample_path=sample_file, now_ts=now.timestamp())
    assert stats_drop["zero_drops_24h"] == 1
    assert stats_drop["continuous_24h_verified"] is False

    # 3. Full 24h window with 0 drops -> VERIFIED
    rows_ok = []
    for i in range(1441):
        ts = now - datetime.timedelta(minutes=1440 - i)
        rows_ok.append(
            json.dumps(
                {
                    "ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "hashrate_hps": 68.2, "source": "xmrig_log", "reading": "ok", "hashrate_verified": True,
                    "shares_accepted": i,
                    "shares_rejected": 0,
                    "xmrig_running": True,
                    "avail_ram_mb": 1400,
                    "mode": "light",
                }
            )
        )
    sample_file.write_text("\n".join(rows_ok) + "\n", encoding="utf-8")
    stats_ok = load_24h_hashrate_samples(sample_path=sample_file, now_ts=now.timestamp())
    assert stats_ok["window_hours"] == 24.0
    assert stats_ok["zero_drops_24h"] == 0
    assert stats_ok["uptime_nonzero_pct"] == 100.0
    assert stats_ok["continuous_24h_verified"] is True


def test_mining_proof_endpoints_and_gateway_allowlist():
    assert ("GET", "/mining") in _ALLOWED_EXACT
    assert ("GET", "/api/mining/proof") in _ALLOWED_EXACT

    client = TestClient(app)
    r_json = client.get("/api/mining/proof")
    assert r_json.status_code == 200
    body = r_json.json()
    assert body["dashboard_url"] == "https://conwayagent.net/mining"
    assert body["mining"]["stratum_endpoint"] == "pool.conwayagent.net:3333"
    assert body["burn_pipeline"]["itemized_buyback_burn_tokens"] == 513827
    assert len(body["burn_pipeline"]["transactions"]) == 6
    assert "continuous_24h_verified" in body["stability_24h"]

    r_html = client.get("/mining")
    assert r_html.status_code == 200
    assert "Mining &rarr; Burn Proof Dashboard" in r_html.text
    assert "513,827" in r_html.text
    assert "solscan.io/tx/" in r_html.text
    assert "dexscreener" not in r_html.text.lower()
