"""
Sprint Q — Solana Rent Reclaimer & Quantized Engine (Hermetic Tests)
===================================================================
Tests cover:
  1. Solana Rent Sweeper candidate scanning and rent lamports math
  2. Execution of rent sweep, ledger insertion, and burn engine hook
  3. POST /api/city/incinerator/sweep endpoint
  4. GET /api/city/incinerator/stats endpoint returning metrics
  5. GET /api/city/state/quantized returning 12-bit bitmask, ETag, and incinerator stats
  6. ETag 304 Not Modified behavior on quantized endpoint
"""

import sqlite3
import pytest
from unittest.mock import patch
from fastapi.responses import JSONResponse, Response

from api.routes_city import (
    _ensure_city_plots_schema,
    get_conway_city_state_quantized,
    post_city_incinerator_sweep,
    get_city_incinerator_stats,
    quantize_city_state,
    build_city_state,
)
from economic_core.solana_rent_sweeper import (
    SolanaRentSweeper,
    RENT_EXEMPT_LAMPORTS_PER_ATA,
    LAMPORTS_PER_SOL,
    _ensure_sweeper_schema,
)


class _MemoryConnCtx:
    """Mock context manager for hermetic in-memory SQLite isolation."""
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def __enter__(self) -> sqlite3.Connection:
        return self._conn

    def __exit__(self, *_):
        pass

    def execute(self, *a, **kw):
        return self._conn.execute(*a, **kw)

    def commit(self):
        return self._conn.commit()

    def close(self):
        pass


@pytest.fixture
def mock_db():
    """Isolated in-memory SQLite database."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _ensure_city_plots_schema(conn)
    _ensure_sweeper_schema(conn)

    # Seed plot order that has settled plot
    conn.execute(
        """
        INSERT INTO city_plots
        (plot_id, tier, price_usd, owner_passport_id, store_name, store_name_lower, category, accepted_rails_json, payment_rail, tx_signature, settled_at)
        VALUES ('lot_nobre_1', 'NOBRE', 25.0, 'aac_test', 'Store 1', 'store 1', 'SaaS', '[]', 'solana-usdc', 'sig123', 1000.0)
        """
    )
    conn.execute(
        """
        INSERT INTO city_plot_orders
        (order_id, plot_id, passport_id, store_name, category, payment_rail, price_usd, treasury_recipient, status, created_at)
        VALUES ('ord_test_01', 'lot_nobre_1', 'aac_test', 'Store 1', 'SaaS', 'solana-usdc', 25.0, 'treasury_addr', 'SETTLED', 1000.0)
        """
    )
    conn.commit()

    ctx = _MemoryConnCtx(conn)
    with patch("api.routes_city.get_db", return_value=ctx):
        yield conn
    conn.close()


def test_rent_sweeper_candidate_scanning(mock_db):
    """Test sweeper identifies settled orders eligible for rent reclamation."""
    sweeper = SolanaRentSweeper(treasury_wallet="6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    candidates = sweeper.scan_reclaimable_candidates(mock_db)

    assert len(candidates) >= 1
    c = candidates[0]
    assert c["type"] == "PLOT_ORDER_ATA"
    assert c["lamports"] == RENT_EXEMPT_LAMPORTS_PER_ATA
    assert c["lamports"] == 2_039_280


def test_execute_rent_sweep_and_ledger(mock_db):
    """Test sweeping reclaimable accounts records in ledger and updates cumulative metrics."""
    sweeper = SolanaRentSweeper(treasury_wallet="6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    res = sweeper.execute_rent_sweep(mock_db)

    assert res["status"] == "SWEEP_COMPLETE"
    assert res["accounts_swept"] >= 1
    assert res["reclaimed_lamports"] >= 2_039_280
    assert res["reclaimed_sol"] == round(res["reclaimed_lamports"] / LAMPORTS_PER_SOL, 6)

    # Re-scanning should now return 0 candidates (idempotent / no double reclaim)
    second_scan = sweeper.scan_reclaimable_candidates(mock_db)
    assert len(second_scan) == 0


def test_incinerator_api_sweep_endpoint(mock_db):
    """Test POST /api/city/incinerator/sweep endpoint."""
    res = post_city_incinerator_sweep(force_burn=False)
    assert res["status"] == "SWEEP_COMPLETE"
    assert "reclaimed_sol" in res
    assert "burn_evaluation" in res


def test_incinerator_api_stats_endpoint(mock_db):
    """Test GET /api/city/incinerator/stats endpoint."""
    # First execute a sweep to ensure stats exist
    post_city_incinerator_sweep(force_burn=False)

    stats = get_city_incinerator_stats()
    assert stats["incinerator_active"] is True
    assert stats["quantization_active"] is True
    assert stats["bandwidth_reduction_pct"] == 55.0
    assert stats["total_accounts_swept"] >= 1
    assert stats["total_conway_burned"] >= 35_525_374


def test_quantized_city_state_metrics_and_etag(mock_db):
    """Test /api/city/state/quantized returns compact metrics and supports ETag 304."""
    state = build_city_state()
    quantized = quantize_city_state(state)

    assert quantized["format"] == "quantized-v1"
    assert "state_hash" in quantized
    assert "metrics_quantized" in quantized
    mq = quantized["metrics_quantized"]
    assert mq["incinerator_active"] == 1
    assert mq["quantization_active"] == 1
    assert mq["conway_burned"] >= 35_525_374

    # Test direct endpoint call
    resp = get_conway_city_state_quantized()
    assert isinstance(resp, JSONResponse)
    etag = resp.headers.get("etag")
    assert etag is not None

    # Test 304 with matching ETag
    class MockRequest:
        headers = {"if-none-match": etag}

    resp_304 = get_conway_city_state_quantized(request=MockRequest())
    assert isinstance(resp_304, Response)
    assert resp_304.status_code == 304

