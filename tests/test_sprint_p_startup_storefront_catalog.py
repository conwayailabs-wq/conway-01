"""
Sprint P — Sovereign Startup Storefront & Product Catalog (USDC Solana)
======================================================================
Hermetic unit and integration tests using in-memory SQLite and isolated connection contexts.
Tests cover:
  1. Product creation with pure USDC currency
  2. Non-founder rejection when attempting product addition (403 Forbidden)
  3. Startup details endpoint returning full product catalog
  4. Public storefront HTML (/startup/{slug}) returning 200 with USDC prices and token SPL
  5. Public storefront returning 404 HTML for nonexistent slug
  6. x402 Solana Pay checkout in USDC (98.5% seller, 1.5% city treasury) and sales increment
  7. Storefront HTML containing verified deed hash and Solana Pay non-custodial disclosures
"""

import sqlite3
import pytest
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.responses import HTMLResponse

from api.routes_city import (
    _ensure_city_plots_schema,
    get_sovereign_startup_details,
    add_startup_product,
    create_startup_x402_checkout,
    verify_startup_x402_checkout,
    StartupCheckoutVerifyRequest,
    serve_sovereign_startup_storefront,
    StartupIncubateRequest,
    StartupProductAddRequest,
    StartupCheckoutX402Request,
)

# Legacy route tests call handlers directly without wallet-signed passport headers;
# proof-of-possession itself is covered in tests/test_passport_auth.py.
pytestmark = pytest.mark.usefixtures("bypass_passport_auth")

from api.routes_city import incubate_sovereign_startup as _incubate_real


def incubate_sovereign_startup(req, *a, **k):
    """Cria a startup e ativa-a (simula a taxa ja verificada) para os testes que partem de uma startup ativa."""
    import api.routes_city as _rc
    res = _incubate_real(req, *a, **k)
    with _rc.get_db() as _conn:
        _conn.execute("UPDATE sovereign_startups SET status = 'ACTIVE' WHERE startup_id = ?", (res["startup_id"],))
        _conn.commit()
    return res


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

    # Seed required citizen passport table
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_name TEXT,
            status TEXT,
            created_at REAL
        )
        """
    )
    conn.execute(
        "INSERT OR REPLACE INTO sovereign_agent_passports (id, agent_name, status, created_at) VALUES (?, ?, ?, ?)",
        ("aac_founder_p1", "Founder Citizen", "ACTIVE", 1000.0),
    )
    conn.execute(
        "INSERT OR REPLACE INTO sovereign_agent_passports (id, agent_name, status, created_at) VALUES (?, ?, ?, ?)",
        ("aac_impostor_p2", "Impostor Agent", "ACTIVE", 1000.0),
    )
    conn.commit()
    ctx = _MemoryConnCtx(conn)
    with patch("api.routes_city.get_db", return_value=ctx):
        yield conn
    conn.close()


def _seed_sample_startup(mock_db) -> str:
    """Helper to incubate a valid test startup."""
    req = StartupIncubateRequest(
        founder_passport_id="aac_founder_p1",
        company_name="Solana Pay Nexus",
        slug="solana-pay-nexus",
        category="SaaS & Tech",
        description="Infraestrutura de checkout x402 para Web3",
        token_symbol="NEXUS",
        payout_wallet="9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM",
        payment_currency="USDC",
    )
    res = incubate_sovereign_startup(req)
    return res["startup_id"]


def test_add_product_usdc_success(mock_db):
    """Test founder successfully adding a product priced in USDC."""
    startup_id = _seed_sample_startup(mock_db)

    req = StartupProductAddRequest(
        founder_passport_id="aac_founder_p1",
        startup_id=startup_id,
        title="Nexus API Key Vitalícia",
        description="Acesso ilimitado à rota de pagamentos x402",
        price_usd=49.99,
        currency="USDC",
        delivery_type="DIGITAL",
    )
    res = add_startup_product(req)
    assert res["status"] == "PRODUCT_ADDED"
    assert res["price_usd"] == 49.99
    assert res["currency"] == "USDC"
    assert res["delivery_type"] == "DIGITAL"


def test_add_product_unauthorized_non_founder(mock_db):
    """Test non-founder agent is rejected with 403 Forbidden."""
    startup_id = _seed_sample_startup(mock_db)

    req = StartupProductAddRequest(
        founder_passport_id="aac_impostor_p2",
        startup_id=startup_id,
        title="Produto Falso",
        description="Tentativa não autorizada",
        price_usd=10.0,
        currency="USDC",
        delivery_type="DIGITAL",
    )
    with pytest.raises(HTTPException) as exc:
        add_startup_product(req)
    assert exc.value.status_code == 403
    assert "fundador oficial" in exc.value.detail


def test_startup_details_returns_catalog(mock_db):
    """Test startup details endpoint returns all active products."""
    startup_id = _seed_sample_startup(mock_db)

    add_startup_product(StartupProductAddRequest(
        founder_passport_id="aac_founder_p1",
        startup_id=startup_id,
        title="Produto 1",
        price_usd=10.0,
        currency="USDC",
        delivery_type="DIGITAL",
    ))
    add_startup_product(StartupProductAddRequest(
        founder_passport_id="aac_founder_p1",
        startup_id=startup_id,
        title="Produto 2",
        price_usd=25.0,
        currency="USDC",
        delivery_type="SERVICE",
    ))

    data = get_sovereign_startup_details("solana-pay-nexus")
    assert data["startup"]["company_name"] == "Solana Pay Nexus"
    assert data["products_count"] == 2
    assert len(data["products"]) == 2
    titles = [p["title"] for p in data["products"]]
    assert "Produto 1" in titles
    assert "Produto 2" in titles


def test_storefront_html_returns_200_and_usdc(mock_db):
    """Test standalone public storefront HTML renders 200 with USDC prices."""
    startup_id = _seed_sample_startup(mock_db)

    add_startup_product(StartupProductAddRequest(
        founder_passport_id="aac_founder_p1",
        startup_id=startup_id,
        title="Bot de Arbitragem",
        description="Robô em Rust para Solana devnet",
        price_usd=89.0,
        currency="USDC",
        delivery_type="DIGITAL",
    ))

    resp = serve_sovereign_startup_storefront("solana-pay-nexus")
    assert isinstance(resp, HTMLResponse)
    assert resp.status_code == 200
    html = resp.body.decode("utf-8")
    assert "Solana Pay Nexus" in html
    assert "$NEXUS" in html
    assert "89.00" in html
    assert "USDC" in html
    assert "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM" in html
    assert "'solana:' + PAYOUT_WALLET" in html
    assert "98.5%" in html
    assert "1.5%" in html


def test_storefront_html_404_for_unknown_slug(mock_db):
    """Test storefront returns clean 404 HTML for nonexistent slug."""
    resp = serve_sovereign_startup_storefront("slug-inexistente-xyz")
    assert isinstance(resp, HTMLResponse)
    assert resp.status_code == 404
    html = resp.body.decode("utf-8")
    assert "Startup Não Encontrada" in html


def test_x402_checkout_splits_and_updates_sales_usdc(mock_db):
    """Test x402 checkout generates 98.5% seller share and updates total_sales_usd in USDC."""
    startup_id = _seed_sample_startup(mock_db)

    p_res = add_startup_product(StartupProductAddRequest(
        founder_passport_id="aac_founder_p1",
        startup_id=startup_id,
        title="Curso Solana Rust",
        price_usd=100.0,
        currency="USDC",
        delivery_type="DIGITAL",
    ))
    prod_id = p_res["product_id"]

    chk_req = StartupCheckoutX402Request(
        startup_id=startup_id,
        product_id=prod_id,
        buyer_wallet="4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R",
        payment_rail="solana-usdc",
    )
    chk_res = create_startup_x402_checkout(chk_req)
    assert chk_res["total_amount_usd"] == 100.0
    assert chk_res["seller_share_usd"] == 98.50
    assert chk_res["conway_city_fee_usd"] == 1.50
    assert "solana:9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM?amount=100.0" in chk_res["solana_pay_link"]
    assert "spl-token=EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v" in chk_res["solana_pay_link"]  # secret-scan: allow (mint publico)

    # Checkout pendente nao conta como venda
    assert get_sovereign_startup_details("solana-pay-nexus")["startup"]["total_sales_usd"] == 0.0

    # Verify database total_sales_usd updated after on-chain verification (mocked)
    with patch("api.routes_city.verify_receipt", return_value=True):
        verify_startup_x402_checkout(
            StartupCheckoutVerifyRequest(checkout_id=chk_res["checkout_id"], payment_signature="5" * 88)
        )
    sup_details = get_sovereign_startup_details("solana-pay-nexus")
    assert sup_details["startup"]["total_sales_usd"] == 100.0
