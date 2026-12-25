"""Tests for Phase M1 - Memecoin Intelligence skill."""
import pytest
from fastapi.testclient import TestClient

from main import app
from skills.memecoins import tools

# Every test in this module exercises REAL outbound network I/O (DexScreener,
# Jupiter, etc.). Marked `net` so the default hermetic suite excludes it.
pytestmark = pytest.mark.net

client = TestClient(app)


def _auth():
    import os
    return {"X-Operator-Token": os.environ.get("APPROVER_TOKEN", "test-token")}


class TestMemecoinTools:
    def test_fetch_new_launches_returns_dict(self):
        data = tools.fetch_new_launches(limit=5)
        assert isinstance(data, dict)

    def test_detect_launches_returns_dict_or_error(self):
        result = tools.detect_new_launches(minutes_old=1440)
        assert isinstance(result, dict)
        # API may be unavailable in CI; accept error or success shape
        assert "tokens" in result or "error" in result

    def test_price_is_dict(self):
        sample = "So11111111111111111111111111111111111111112"
        price = tools.fetch_token_price(sample)
        assert isinstance(price, dict)

    def test_analyze_invalid_mint_returns_dict(self):
        result = tools.analyze_token_risk("not-a-base58-mint!!!")
        assert isinstance(result, dict)

    def test_analyze_valid_mint_shape(self):
        result = tools.analyze_token_risk("So11111111111111111111111111111111111111112")
        assert "mint" in result
        assert "risk_score" in result
        assert "verdict" in result

    def test_detect_new_launches_returns_dict_or_error(self):
        result = tools.detect_new_launches(minutes_old=60 * 24 * 30)
        assert isinstance(result, dict)
        assert "tokens" in result or "error" in result

    def test_report_shape_on_invalid_mint(self):
        result = tools.generate_memecoin_report("invalid")
        assert isinstance(result, dict)
        assert "mint" in result

    def test_report_shape_on_valid_mint(self):
        result = tools.generate_memecoin_report("So11111111111111111111111111111111111111112")
        assert isinstance(result, dict)
        assert "mint" in result
        assert "risk_analysis" in result

    def test_whale_tracking_returns_dict(self):
        result = tools.whale_tracking(chain="solana", min_value=5000)
        assert isinstance(result, dict)
        assert "chain" in result

    def test_liquidity_returns_dict(self):
        result = tools.analyze_liquidity("So11111111111111111111111111111111111111112")
        assert isinstance(result, dict)
        assert "mint" in result


class TestMemecoinRoutes:
    def test_trending_endpoint(self):
        resp = client.get("/api/memecoins/trending")
        assert resp.status_code == 200
        body = resp.json()
        assert "tokens" in body or "error" in body

    def test_snipe_endpoint(self):
        resp = client.get("/api/memecoins/snipe?minutes_old=1440")
        assert resp.status_code == 200
        body = resp.json()
        assert "tokens" in body or "error" in body

    def test_analyze_endpoint_invalid(self):
        resp = client.get("/api/memecoins/analyze/not-a-mint!!!")
        assert resp.status_code in (200, 400)

    def test_analyze_endpoint_valid_shape(self):
        resp = client.get("/api/memecoins/analyze/So11111111111111111111111111111111111111112")
        assert resp.status_code == 200

    def test_report_endpoint(self):
        resp = client.get("/api/memecoins/report/So11111111111111111111111111111111111111112")
        assert resp.status_code == 200
        assert "mint" in resp.json()
