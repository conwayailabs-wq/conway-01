"""Item 4 verification: single canonical services & pricing source across API & storefront."""
from __future__ import annotations

import json
import re

import pytest


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    db_file = tmp_path / "item4_services_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    from database import init_db

    init_db()
    return db_file


def test_storefront_services_and_prices_match_canonical_x402_catalog(monkeypatch, temp_db):
    from api.routes_x402 import TARIFFS, get_work_services_catalog, get_work_specification
    from api.storefront_page import render_storefront_html

    catalog = get_work_services_catalog()
    assert len(catalog) == 15

    spec_resp = get_work_specification()
    assert spec_resp.status_code == 200
    spec_data = json.loads(spec_resp.body.decode("utf-8"))
    assert spec_data["services_count"] == len(catalog)
    assert [s["service_id"] for s in spec_data["services"]] == [s["service_id"] for s in catalog]

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")

    # Verify token_2022_spec service card no longer shows mismatched 0.25 USDC tariff
    services_section = html.split("id=\"services\"", 1)[-1].split("</section>", 1)[0]
    assert "0.25 USDC" not in services_section
    assert f"{len(catalog)} SERVICES" in html

    # Visible selectService keys, select options, and JS PRICES_USDC match catalog
    card_keys = re.findall(r"selectService\(\s*['\"]([A-Za-z0-9_:-]+)['\"]", html)
    assert card_keys == [s["service_id"] for s in catalog]

    m_prices = re.search(r"const PRICES_USDC\s*=\s*(\{.*?\});", html)
    assert m_prices is not None
    js_prices = json.loads(m_prices.group(1))
    assert js_prices == {s["service_id"]: s["price_usdc"] for s in catalog}

    # Category pill counts sum to total services
    cat_counts = [int(n) for n in re.findall(r'class="pill-count">\s*(\d+)\s*<', html)]
    assert cat_counts and cat_counts[0] == len(catalog)
    assert sum(cat_counts[1:]) == len(catalog)

    # Dynamic single source check: mutating TARIFFS propagates across API + HTML
    monkeypatch.setitem(TARIFFS, "report", 0.12)
    updated_cat = get_work_services_catalog()
    updated_spec = json.loads(get_work_specification().body.decode("utf-8"))
    updated_html = render_storefront_html({}, 0.05, "")

    assert next(s for s in updated_cat if s["service_id"] == "token_2022_spec")["price_usdc"] == 0.12
    assert next(s for s in updated_spec["services"] if s["service_id"] == "token_2022_spec")["price_usdc"] == 0.12
    assert "$0.12" in updated_html
    m_prices2 = re.search(r"const PRICES_USDC\s*=\s*(\{.*?\});", updated_html)
    assert m_prices2 is not None
    assert json.loads(m_prices2.group(1))["token_2022_spec"] == 0.12

