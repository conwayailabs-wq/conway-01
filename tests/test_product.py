import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import app
from product.plans import product_catalog

client = TestClient(app)


def test_product_catalog_is_saas_not_investment():
    catalog = product_catalog()
    assert catalog["not_an_investment_product"] is True
    assert catalog["mainnet_enabled"] is False
    assert catalog["guaranteed_returns"] is False
    assert any(p["id"] == "pilot" and p["price_usd_month"] == 149 for p in catalog["plans"])
    assert len(catalog["forbidden_paths"]) >= 3


def test_product_plans_endpoint():
    res = client.get("/api/product/plans")
    assert res.status_code == 200
    body = res.json()
    assert body["commercial_model"] == "saas_software"
    assert body["mainnet_enabled"] is False
    names = [p["name"] for p in body["plans"]]
    assert "Lab" in names
    assert "Pilot" in names


def test_product_positioning_endpoint():
    res = client.get("/api/product/positioning")
    assert res.status_code == 200
    body = res.json()
    assert body["guaranteed_returns"] is False
    assert "Pilot" in body["next_commercial_step"]
