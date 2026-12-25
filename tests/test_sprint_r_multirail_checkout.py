"""
Sprint R — Multi-Rail x402 Checkout Tests
Lei do Comércio Multi-Rail (LAW_04_ANONYMOUS_COMMERCE)
Rails: solana-usdc | conway-sol | solana-sol | bitcoin-lightning | monero-xmr

Hermetic in-memory SQLite isolation matching Sprint O and Sprint P architecture.
Verifica:
  R-01  Checkout Solana USDC gera payload correto com solana_pay_link e mint USDC
  R-02  Checkout Bitcoin Lightning gera payload com payment_hash SHA-256 e amount_sats
  R-03  Checkout Monero XMR gera payload com subendereço '8...' e amount_xmr
  R-04  Checkout Conway ($CONWAY) funciona como sub-rail Solana
  R-05  Rail inválido retorna 422 ValidationError do Pydantic
  R-06  Garantias não-custodiais presentes em todos os 5 rails (non_custodial=True, zero_kyc=True)
  R-07  Storefront HTML contém seletor de rail Multi-Rail (5 botões e modal x402)
  R-08  Taxa do protocolo é sempre 1.5% (150 bps) em todos os rails
  R-09  Cálculo financeiro: 98.5% vendedor + 1.5% Tesouro = 100% preciso
"""

import sqlite3
import pytest
from unittest.mock import patch
from pydantic import ValidationError

from api.routes_city import (
    CONWAY_SOL_MINT,
    _ensure_city_plots_schema,
    _solana_pay_uri,
    get_sovereign_startup_details,
    verify_startup_x402_checkout,
    StartupCheckoutVerifyRequest,
    incubate_sovereign_startup,
    add_startup_product,
    create_startup_x402_checkout,
    serve_sovereign_startup_storefront,
    StartupIncubateRequest,
    StartupProductAddRequest,
    StartupCheckoutX402Request,
)

# Legacy route tests call handlers directly without wallet-signed passport headers;
# proof-of-possession itself is covered in tests/test_passport_auth.py.
pytestmark = pytest.mark.usefixtures("bypass_passport_auth")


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
        ("aac_founder_r1", "MultiRail Founder", "ACTIVE", 1000.0),
    )
    conn.commit()
    ctx = _MemoryConnCtx(conn)
    with patch("api.routes_city.get_db", return_value=ctx):
        yield conn
    conn.close()


def _seed_startup_and_product(mock_db):
    """Helper to incubate a valid test startup and add a test product."""
    inc_req = StartupIncubateRequest(
        founder_passport_id="aac_founder_r1",
        company_name="MultiRail Global",
        slug="multirail-global",
        category="Fintech",
        description="Plataforma de comércio multi-rail sob a LAW_04",
        token_symbol="MRAIL",
        payout_wallet="MRaiLWaLLetXxXxXxXxXxXxXxXxXxXxXxXxXx11111",
        payment_currency="USDC",
    )
    res_inc = incubate_sovereign_startup(inc_req)
    startup_id = res_inc["startup_id"]
    mock_db.execute("UPDATE sovereign_startups SET status = 'ACTIVE' WHERE startup_id = ?", (startup_id,))
    mock_db.commit()

    prod_req = StartupProductAddRequest(
        founder_passport_id="aac_founder_r1",
        startup_id=startup_id,
        title="Multi-Rail License Key",
        description="Chave de acesso ao gateway não-custodial",
        price_usd=100.0,
        currency="USDC",
        delivery_type="DIGITAL",
    )
    res_prod = add_startup_product(prod_req)
    product_id = res_prod["product_id"]

    return {
        "startup_id": startup_id,
        "product_id": product_id,
        "payout_wallet": "MRaiLWaLLetXxXxXxXxXxXxXxXxXxXxXxXxXx11111",
    }


# ── R-01: Solana USDC ────────────────────────────────────────────────────────

def test_R01_checkout_solana_usdc(mock_db):
    """R-01: Checkout Solana USDC — Solana Pay URI presente com SPL USDC mint."""
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail="solana-usdc",
    )
    data = create_startup_x402_checkout(req)
    assert data["payment_rail"] == "solana-usdc"
    rp = data["rail_payload"]
    assert rp["payment_uri"].startswith("solana:")
    assert ids["payout_wallet"] in rp["payment_uri"]
    assert "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v" in rp["payment_uri"]
    assert rp["token"] == "USDC"
    assert rp["network"] == "solana-mainnet"


# ── R-02: Bitcoin Lightning ──────────────────────────────────────────────────

def test_R02_checkout_bitcoin_lightning(mock_db):
    """R-02: Checkout Bitcoin Lightning — payment_hash SHA-256 e amount_sats."""
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail="bitcoin-lightning",
    )
    data = create_startup_x402_checkout(req)
    assert data["payment_rail"] == "bitcoin-lightning"
    rp = data["rail_payload"]
    assert "payment_hash" in rp
    assert len(rp["payment_hash"]) == 64
    assert rp["amount_sats"] > 0
    assert rp["network"] == "bitcoin-lightning-simulated"
    assert rp["simulated"] is True and rp["payable"] is False
    assert "L402" in rp.get("l402_spec", "")
    assert rp["payment_uri"].startswith("lightning:")


# ── R-03: Monero XMR ────────────────────────────────────────────────────────

def test_R03_checkout_monero_xmr(mock_db):
    """R-03: Checkout Monero XMR — subendereço '8...' e amount_xmr."""
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail="monero-xmr",
    )
    data = create_startup_x402_checkout(req)
    assert data["payment_rail"] == "monero-xmr"
    rp = data["rail_payload"]
    assert rp["monero_subaddress"].startswith("8")
    assert rp["amount_xmr"] > 0
    assert rp["network"] == "monero-simulated"
    assert rp["simulated"] is True and rp["payable"] is False
    assert "MAXIMUM" in rp.get("privacy_level", "")
    assert rp["payment_uri"].startswith("monero:")


# ── R-04: Conway ($CONWAY) ──────────────────────────────────────────────────

def test_R04_checkout_conway_sol(mock_db, monkeypatch):
    """R-04: Checkout Conway ($CONWAY) como sub-rail Solana, cotado em $CONWAY."""
    monkeypatch.setenv("CONWAY_TOKEN_PRICE_USDC", "0.002")
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail="conway-sol",
    )
    data = create_startup_x402_checkout(req)
    assert data["payment_rail"] == "conway-sol"
    rp = data["rail_payload"]
    assert rp["payment_uri"].startswith("solana:")
    assert f"spl-token={CONWAY_SOL_MINT}" in rp["payment_uri"]
    assert rp["amount_token"] == 50000.0  # 100 USDC / 0.002
    assert "amount=50000.0&" in rp["payment_uri"]
    assert rp["token"] == "CONWAY"
    assert rp["payable"] is True
    assert rp["network"] == "solana-mainnet"


# ── R-05: Rail inválido ──────────────────────────────────────────────────────

def test_R05_invalid_rail_rejected():
    """R-05: Rail fora dos permitidos deve lançar ValidationError do Pydantic."""
    with pytest.raises(ValidationError):
        StartupCheckoutX402Request(
            startup_id="sup_test123",
            product_id="prd_test123",
            buyer_wallet="anonymous",
            payment_rail="visa-fiat-card",  # Invalid
        )


# ── R-06: Garantias não-custodiais em todos os rails ─────────────────────────

@pytest.mark.parametrize("rail", [
    "solana-usdc",
    "conway-sol",
    "solana-sol",
    "bitcoin-lightning",
    "monero-xmr",
])
def test_R06_non_custodial_guarantee_all_rails(rail, mock_db):
    """R-06: Em todos os 5 rails: non_custodial=True e zero_kyc=True."""
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail=rail,
    )
    data = create_startup_x402_checkout(req)
    assert data["non_custodial"] is True
    assert data["zero_kyc"] is True
    assert data["law"] == "LAW_04_ANONYMOUS_COMMERCE"


# ── R-07: Storefront HTML contém seletor Multi-Rail ──────────────────────────

def test_R07_storefront_html_contains_multirail_selector(mock_db):
    """R-07: Página /startup/{slug} contém os 5 botões de rail e funções JS."""
    ids = _seed_startup_and_product(mock_db)
    html_resp = serve_sovereign_startup_storefront("multirail-global")
    assert html_resp.status_code == 200
    html = html_resp.body.decode("utf-8")
    assert "rail_btn_solana-usdc" in html
    assert "rail_btn_conway-sol" in html
    assert "rail_btn_solana-sol" in html
    assert "rail_btn_bitcoin-lightning" in html
    assert "rail_btn_monero-xmr" in html
    assert "openMultiRailModal" in html
    assert "confirmMultiRailPayment" in html
    assert "selectRail" in html
    assert "LAW_04_ANONYMOUS_COMMERCE" in html


# ── R-08: Taxa do protocolo é sempre 1.5% (150 bps) ──────────────────────────

@pytest.mark.parametrize("rail", [
    "solana-usdc",
    "bitcoin-lightning",
    "monero-xmr",
])
def test_R08_protocol_fee_always_150bps(rail, mock_db):
    """R-08: Taxa do protocolo é sempre 150 bps (1.5%) independente do rail."""
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail=rail,
    )
    data = create_startup_x402_checkout(req)
    assert data["fee_bps"] == 150


# ── R-09: Matemática financeira 98.5% vendedor + 1.5% Tesouro ───────────────

def test_R09_financial_split_math(mock_db):
    """R-09: seller_share + city_fee == total_amount exato com taxa de 1.5%."""
    ids = _seed_startup_and_product(mock_db)
    req = StartupCheckoutX402Request(
        startup_id=ids["startup_id"],
        product_id=ids["product_id"],
        buyer_wallet="anonymous",
        payment_rail="solana-usdc",
    )
    data = create_startup_x402_checkout(req)
    total = data["total_amount_usdc"]
    seller = data["seller_share_usdc"]
    fee = data["conway_city_fee_usdc"]
    assert abs((seller + fee) - total) < 0.0001
    assert abs(seller / total - 0.985) < 0.001
    assert abs(fee / total - 0.015) < 0.001


# ══ Endurecimento (auditoria 2026-11-20) ═════════════════════════════════════

from fastapi import HTTPException  # noqa: E402


def _checkout(ids, rail="solana-usdc"):
    return create_startup_x402_checkout(
        StartupCheckoutX402Request(
            startup_id=ids["startup_id"],
            product_id=ids["product_id"],
            buyer_wallet="anonymous",
            payment_rail=rail,
        )
    )


def test_R10_sol_rail_is_quoted_by_oracle_not_usdc_price(mock_db):
    """R-10: 100 USDC a 200 USDC/SOL => 0.5 SOL (nunca 100 SOL)."""
    ids = _seed_startup_and_product(mock_db)
    with patch(
        "economic_core.sol_price.get_sol_usd_price",
        return_value={"price": 200.0, "source": "live", "live": True},
    ):
        data = _checkout(ids, "solana-sol")
    rp = data["rail_payload"]
    assert rp["amount_token"] == 0.5
    assert "amount=0.5&" in rp["payment_uri"]
    assert "amount=100" not in rp["payment_uri"]
    assert "spl-token" not in rp["payment_uri"]
    assert rp["payable"] is True and rp["quote_live"] is True


def test_R11_sol_rail_without_price_is_not_payable(mock_db):
    ids = _seed_startup_and_product(mock_db)
    with patch("economic_core.sol_price.get_sol_usd_price", return_value={"price": 0.0, "source": "config", "live": False}):
        rp = _checkout(ids, "solana-sol")["rail_payload"]
    assert rp["payable"] is False and rp["payment_uri"] == ""


def test_R12_conway_rail_without_configured_price_is_not_payable(mock_db, monkeypatch):
    monkeypatch.delenv("CONWAY_TOKEN_PRICE_USDC", raising=False)
    ids = _seed_startup_and_product(mock_db)
    rp = _checkout(ids, "conway-sol")["rail_payload"]
    assert rp["payable"] is False and rp["payment_uri"] == ""


def test_R13_solana_pay_uri_encodes_label_and_memo():
    """R-13: '&' e '=' no nome nao podem injetar parametros no URI."""
    uri = _solana_pay_uri(
        "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM", "1.5",
        spl_token=None, reference="REF", label="A&B amount=999", memo="m 1",
    )
    assert "amount=999" not in uri
    assert "label=A%26B%20amount%3D999" in uri
    assert uri.count("amount=") == 1


def test_R14_reference_is_unique_valid_pubkey_and_canonical_link_is_usdc(mock_db):
    from solders.pubkey import Pubkey

    ids = _seed_startup_and_product(mock_db)
    a, b = _checkout(ids), _checkout(ids)
    ra, rb = a["rail_payload"]["reference"], b["rail_payload"]["reference"]
    assert ra != rb
    Pubkey.from_string(ra)  # levanta se nao for base58 de 32 bytes
    for d in (a, b):
        assert "spl-token=EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v" in d["solana_pay_link"]  # secret-scan: allow (mint publico)
    assert a["status"] == "PENDING"


def test_R15_verify_fails_closed_without_onchain_proof(mock_db):
    ids = _seed_startup_and_product(mock_db)
    chk = _checkout(ids)
    with patch("api.routes_city.verify_receipt", return_value=False):
        with pytest.raises(HTTPException) as exc:
            verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id=chk["checkout_id"], payment_signature="4" * 88))
    assert exc.value.status_code == 402
    assert get_sovereign_startup_details("multirail-global")["startup"]["total_sales_usd"] == 0.0


def test_R16_verify_settles_once_and_blocks_replay(mock_db):
    ids = _seed_startup_and_product(mock_db)
    c1, c2 = _checkout(ids), _checkout(ids)
    sig = "6" * 88
    with patch("api.routes_city.verify_receipt", return_value=True):
        res = verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id=c1["checkout_id"], payment_signature=sig))
        assert res["status"] == "SETTLED"
        # mesmo checkout outra vez
        with pytest.raises(HTTPException) as e1:
            verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id=c1["checkout_id"], payment_signature="7" * 88))
        assert e1.value.status_code == 409
        # mesma assinatura noutro checkout (replay)
        with pytest.raises(HTTPException) as e2:
            verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id=c2["checkout_id"], payment_signature=sig))
        assert e2.value.status_code == 409
    assert get_sovereign_startup_details("multirail-global")["startup"]["total_sales_usd"] == 100.0


def test_R17_verify_rejects_non_verifiable_rail_and_expired(mock_db):
    ids = _seed_startup_and_product(mock_db)
    ln = _checkout(ids, "bitcoin-lightning")
    with patch("api.routes_city.verify_receipt", return_value=True):
        with pytest.raises(HTTPException) as e1:
            verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id=ln["checkout_id"], payment_signature="8" * 88))
        assert e1.value.status_code == 400

        old = _checkout(ids)
        mock_db.execute("UPDATE startup_checkouts SET expires_at = 0 WHERE checkout_id = ?", (old["checkout_id"],))
        with pytest.raises(HTTPException) as e2:
            verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id=old["checkout_id"], payment_signature="9" * 88))
        assert e2.value.status_code == 410

        with pytest.raises(HTTPException) as e3:
            verify_startup_x402_checkout(StartupCheckoutVerifyRequest(checkout_id="chk_x402_naoexiste", payment_signature="9" * 88))
        assert e3.value.status_code == 404
