"""
tests/test_city_quantized_sync.py
=================================
Hermetic unit and integration tests for Quantized City State & Delta Sync.

Validates:
1. quantize_city_state produces compact format with 12-bit occupancy bitmask.
2. State hash is deterministic and changes when occupancy changes.
3. Quantized payload is substantially smaller than verbose state (~50%+ size reduction).
4. get_conway_city_state returns JSONResponse with ETag header.
5. get_conway_city_state with If-None-Match matching hash returns 304 Not Modified.
6. get_conway_city_state_quantized returns format='quantized-v1' and 200 JSONResponse.
7. Public Gateway allowlist includes /api/city/state/quantized.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock

from api.routes_city import (
    build_city_state,
    quantize_city_state,
    compute_city_state_hash,
    get_conway_city_state,
    get_conway_city_state_quantized,
)
import scripts.public_gateway as pg


def test_quantize_city_state_structure():
    """Verify quantize_city_state returns expected structure and types."""
    mock_state = {
        "metrics": {
            "active_passports": 5,
            "x402_orders": 10,
            "x402_revenue_usd": 15.0,
            "p2pool_hashrate_hps": 2500.0,
            "plots_sold": 1,
            "plots_total": 12,
        },
        "plots": [
            {"plot_id": "PLOT_01", "occupied": True, "district": "C", "price_usd": 10.0, "store_sales_usd": 2.5, "owner_cri_score": 85.0, "store_name": "Store 1"},
            {"plot_id": "PLOT_02", "occupied": False, "district": "N", "price_usd": 5.0, "store_sales_usd": 0.0, "owner_cri_score": None, "store_name": None},
        ],
    }
    quantized = quantize_city_state(mock_state)

    assert quantized["ok"] is True
    assert quantized["format"] == "quantized-v1"
    assert "state_hash" in quantized
    assert len(quantized["state_hash"]) == 16
    assert isinstance(quantized["timestamp"], int)

    metrics = quantized["metrics_quantized"]
    assert metrics["passports"] == 5
    assert metrics["x402_orders"] == 10
    assert metrics["x402_cents"] == 1500
    assert metrics["hashrate_hps"] == 2500
    assert metrics["plots_sold"] == 1
    assert metrics["plots_total"] == 12
    assert quantized["occupancy_bitmask"] == 1  # only plot 0 occupied
    assert len(quantized["plots"]) == 2
    assert quantized["plots"][0]["price_cents"] == 1000
    assert quantized["plots"][0]["sales_cents"] == 250
    assert quantized["plots"][0]["cri_score"] == 85


def test_occupancy_bitmask_calculation():
    """Verify that occupancy bitmask correctly encodes occupied plots."""
    mock_state = {
        "metrics": {"active_passports": 5, "x402_orders": 10, "x402_revenue_usd": 15.0},
        "plots": [
            {"plot_id": "PLOT_01", "occupied": True, "price_usd": 10.0},
            {"plot_id": "PLOT_02", "occupied": False, "price_usd": 5.0},
            {"plot_id": "PLOT_03", "occupied": True, "price_usd": 8.0},
        ],
    }
    quantized = quantize_city_state(mock_state)
    # Bit 0 (PLOT_01) and Bit 2 (PLOT_03) are occupied -> (1 << 0) | (1 << 2) = 1 | 4 = 5
    assert quantized["occupancy_bitmask"] == 5


def test_quantized_payload_compression_ratio():
    """Verify quantized payload has massive reduction in JSON serialized size."""
    # Build a simulated verbose state with all 12 plots
    mock_plots = [
        {
            "plot_id": f"PLOT_{i+1:02d}",
            "lot_number": i + 1,
            "district": "CENTRAL",
            "occupied": i % 3 == 0,
            "store_name": f"Autonomous Merchant {i+1}" if i % 3 == 0 else None,
            "category": "ai_inference",
            "owner_passport_id": f"PASS_{i:04d}",
            "store_url": f"https://merchant{i}.conwayagent.net",
            "logo_url": f"https://conwayagent.net/assets/logo{i}.png",
            "brand_color": "#14f195",
            "price_usd": 15.0,
            "store_sales_usd": 120.50,
            "owner_cri_score": 92.5,
            "accepted_rails": ["solana-usdc", "bitcoin-lightning", "monero-xmr"],
        }
        for i in range(12)
    ]
    verbose_state = {
        "metrics": {"active_passports": 29, "x402_orders": 150, "x402_revenue_usd": 450.75, "p2pool_hashrate_hps": 12500.0, "plots_sold": 4, "plots_total": 12},
        "plots": mock_plots,
        "citizens": [{"passport_id": f"P_{i}", "agent_id": f"agent_{i}"} for i in range(20)],
    }
    quantized = quantize_city_state(verbose_state)

    raw_json = json.dumps(verbose_state)
    quantized_json = json.dumps(quantized)

    assert len(quantized_json) < len(raw_json) * 0.45


def test_state_hash_determinism_and_sensitivity():
    """Verify state hash is stable for identical state, but changes when key metric changes."""
    state_a = {
        "metrics": {"active_passports": 1, "x402_orders": 2, "x402_revenue_usd": 3.0, "p2pool_hashrate_hps": 100.0},
        "plots": [{"occupied": False, "store_sales_usd": 0.0}],
    }
    state_b = {
        "metrics": {"active_passports": 1, "x402_orders": 2, "x402_revenue_usd": 3.0, "p2pool_hashrate_hps": 100.0},
        "plots": [{"occupied": False, "store_sales_usd": 0.0}],
    }
    state_c = {
        "metrics": {"active_passports": 2, "x402_orders": 2, "x402_revenue_usd": 3.0, "p2pool_hashrate_hps": 100.0},
        "plots": [{"occupied": False, "store_sales_usd": 0.0}],
    }

    assert compute_city_state_hash(state_a) == compute_city_state_hash(state_b)
    assert compute_city_state_hash(state_a) != compute_city_state_hash(state_c)


def test_get_conway_city_state_etag_and_304():
    """Verify get_conway_city_state returns ETag and 304 when If-None-Match matches."""
    # First call: no header
    req1 = MagicMock()
    req1.headers = {}
    resp1 = get_conway_city_state(req1)

    assert resp1.status_code == 200
    etag = resp1.headers.get("etag", "")
    assert etag.startswith('"') and etag.endswith('"')
    clean_hash = etag.strip('"')
    assert len(clean_hash) == 16

    # Second call: matching If-None-Match
    req2 = MagicMock()
    req2.headers = {"if-none-match": etag}
    resp2 = get_conway_city_state(req2)
    assert resp2.status_code == 304

    # Third call: mismatched If-None-Match -> returns 200
    req3 = MagicMock()
    req3.headers = {"if-none-match": '"mismatched_hash"'}
    resp3 = get_conway_city_state(req3)
    assert resp3.status_code == 200


def test_get_conway_city_state_quantized_endpoint():
    """Verify get_conway_city_state_quantized returns format='quantized-v1'."""
    req = MagicMock()
    req.headers = {}
    resp = get_conway_city_state_quantized(req)

    assert resp.status_code == 200
    assert "etag" in resp.headers
    data = json.loads(resp.body.decode("utf-8"))
    assert data["ok"] is True
    assert data["format"] == "quantized-v1"
    assert "occupancy_bitmask" in data
    assert "metrics_quantized" in data


def test_public_gateway_allows_quantized_state():
    """Verify Public Gateway allowlist includes /api/city/state/quantized."""
    assert ("GET", "/api/city/state/quantized") in pg._ALLOWED_EXACT
