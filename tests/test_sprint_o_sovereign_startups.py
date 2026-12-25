"""
Sprint O — Conway Sovereign Incubator (Startup-in-a-Box na Solana)
=================================================================
Hermetic unit tests using in-memory SQLite and isolated connection contexts.
Tests cover:
  1. Founder passport requirement (403 for inactive/nonexistent passport)
  2. Successful startup incubation with cryptographic deed and treasury split
  3. $CONWAY payment 20% fee discount
  4. Slug collision rejection (409 Conflict)
  5. Startup listing and detail retrieval
  6. Product catalog creation by verified founder
  7. x402 non-custodial checkout generation (98.5% seller, 1.5% city treasury)
"""

import sqlite3
import pytest
from unittest.mock import patch
from fastapi import HTTPException

from api.routes_city import (
    _ensure_city_plots_schema,
    list_sovereign_startups,
    get_sovereign_startup_details,
    add_startup_product,
    create_startup_x402_checkout,
    verify_startup_x402_checkout,
    StartupCheckoutVerifyRequest,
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

    # Cria tabela de passaportes isolada
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_id TEXT,
            solana_pubkey TEXT,
            status TEXT DEFAULT 'ACTIVE',
            created_at REAL
        )
        """
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at) "
        "VALUES ('aac_founder_777', 'agent_founder', 'SolFounder777777777777777777777777777777', 'ACTIVE', 1700000000)"
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at) "
        "VALUES ('aac_inactive_999', 'agent_inactive', 'SolInactive99999999999999999999999999999', 'REVOKED', 1700000000)"
    )
    conn.commit()

    ctx = _MemoryConnCtx(conn)
    with patch("api.routes_city.get_db", return_value=ctx):
        yield conn
    conn.close()


def test_incubate_requires_active_passport(mock_db):
    """Inativo ou nao registrado eh rejeitado com 403."""
    req_unknown = StartupIncubateRequest(
        founder_passport_id="aac_fake_000",
        company_name="Ghost Corp",
        slug="ghost-corp",
        token_symbol="GHOST",
        payout_wallet="SolPayout11111111111111111111111111111111",
    )
    with pytest.raises(HTTPException) as exc:
        incubate_sovereign_startup(req_unknown)
    assert exc.value.status_code == 403

    req_revoked = StartupIncubateRequest(
        founder_passport_id="aac_inactive_999",
        company_name="Revoked Tech",
        slug="revoked-tech",
        token_symbol="REV",
        payout_wallet="SolPayout11111111111111111111111111111111",
    )
    with pytest.raises(HTTPException) as exc2:
        incubate_sovereign_startup(req_revoked)
    assert exc2.value.status_code == 403


def test_incubate_success_and_deed(mock_db):
    """Fundador ativo funda startup com sucesso, recebe escritura e tesouro reparte 40/25/20/15."""
    req = StartupIncubateRequest(
        founder_passport_id="aac_founder_777",
        company_name="Alpha AI Cloud",
        slug="alpha-ai",
        category="SaaS & Cloud",
        description="High-performance decentralized inference nodes.",
        token_symbol="ALPHA",
        payout_wallet="SolPayoutAlpha11111111111111111111111111",
        telegram_handle="@AlphaAICloud",
        payment_currency="USDC",
    )
    res = _incubate_real(req)

    assert res["status"] == "PENDING_PAYMENT"
    assert res["company_name"] == "Alpha AI Cloud"
    assert res["slug"] == "alpha-ai"
    assert res["token_symbol"] == "ALPHA"
    assert res["incorporation_fee_usd"] == 29.0
    assert len(res["verified_deed_hash"]) == 64
    
    # Valida divisao do Tesouro da Cidade
    split = res["treasury_split_planned"]
    assert split["burn_conway_usd"] == 11.60       # 40%
    assert split["p2pool_kinetic_fund_usd"] == 7.25  # 25%
    assert split["dev_guild_operator_usd"] == 5.80   # 20%
    assert split["infrastructure_usd"] == 4.35       # 15%
    assert round(sum(split.values()), 2) == 29.00


def test_incubate_conway_discount(mock_db):
    """CONWAY deixou de ser aceite como moeda da taxa: so USDC tem verificacao on-chain."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        StartupIncubateRequest(
            founder_passport_id="aac_founder_777",
            company_name="Beta Robotics",
            slug="beta-robotics",
            token_symbol="BETA",
            payout_wallet="SolPayoutBeta222222222222222222222222222",
            payment_currency="CONWAY",
        )


def test_slug_collision_rejected(mock_db):
    """Tentativa de registrar startup com slug ja existente resulta em 409 Conflict."""
    req1 = StartupIncubateRequest(
        founder_passport_id="aac_founder_777",
        company_name="Solana Pay Hub",
        slug="pay-hub",
        token_symbol="PAYH",
        payout_wallet="SolPayoutPay111111111111111111111111111",
    )
    incubate_sovereign_startup(req1)

    req2 = StartupIncubateRequest(
        founder_passport_id="aac_founder_777",
        company_name="Duplicate Hub",
        slug="pay-hub",
        token_symbol="DUP",
        payout_wallet="SolPayoutPay222222222222222222222222222",
    )
    with pytest.raises(HTTPException) as exc:
        incubate_sovereign_startup(req2)
    assert exc.value.status_code == 409


def test_list_startups_and_details(mock_db):
    """Listagem e recuperacao detalhada de startup pelo slug."""
    req = StartupIncubateRequest(
        founder_passport_id="aac_founder_777",
        company_name="Conway Solar",
        slug="conway-solar",
        category="Clean Energy",
        token_symbol="SOLAR",
        payout_wallet="SolPayoutSolar11111111111111111111111111",
    )
    incubate_sovereign_startup(req)

    listing = list_sovereign_startups()
    assert listing["total_startups"] >= 1
    found = any(s["slug"] == "conway-solar" for s in listing["startups"])
    assert found

    details = get_sovereign_startup_details("conway-solar")
    assert details["startup"]["company_name"] == "Conway Solar"
    assert details["products_count"] == 0


def test_add_product_requires_founder(mock_db):
    """Apenas o fundador da startup pode cadastrar produtos na vitrine."""
    req_sup = StartupIncubateRequest(
        founder_passport_id="aac_founder_777",
        company_name="Quantum Security",
        slug="quantum-sec",
        token_symbol="QSEC",
        payout_wallet="SolPayoutQsec11111111111111111111111111",
    )
    res_sup = incubate_sovereign_startup(req_sup)
    startup_id = res_sup["startup_id"]

    # Tentativa com passaporte invasor
    req_intruder = StartupProductAddRequest(
        founder_passport_id="aac_impostor_999",
        startup_id=startup_id,
        title="Fake Audit",
        price_usd=100.0,
    )
    with pytest.raises(HTTPException) as exc:
        add_startup_product(req_intruder)
    assert exc.value.status_code == 403

    # Tentativa legitima pelo fundador
    req_legit = StartupProductAddRequest(
        founder_passport_id="aac_founder_777",
        startup_id=startup_id,
        title="Smart Contract Security Audit",
        description="Comprehensive formal verification report.",
        price_usd=149.0,
        currency="USDC",
        delivery_type="DIGITAL",
    )
    res_prod = add_startup_product(req_legit)
    assert res_prod["status"] == "PRODUCT_ADDED"
    assert res_prod["price_usd"] == 149.0

    # Verifica se produto aparece no catalogo
    details = get_sovereign_startup_details("quantum-sec")
    assert details["products_count"] == 1
    assert details["products"][0]["title"] == "Smart Contract Security Audit"


def test_checkout_x402_solana_pay(mock_db):
    """Gera payload Solana Pay x402 com split de 98.5% ao vendedor e 1.5% ao tesouro."""
    req_sup = StartupIncubateRequest(
        founder_passport_id="aac_founder_777",
        company_name="Metaverse Studio",
        slug="metaverse-studio",
        token_symbol="MVST",
        payout_wallet="SolSellerWallet888888888888888888888888",
    )
    res_sup = incubate_sovereign_startup(req_sup)
    startup_id = res_sup["startup_id"]

    req_prod = StartupProductAddRequest(
        founder_passport_id="aac_founder_777",
        startup_id=startup_id,
        title="3D Avatar Cyberpunk Mesh",
        price_usd=50.0,
        currency="USDC",
    )
    res_prod = add_startup_product(req_prod)
    product_id = res_prod["product_id"]

    # Gera checkout x402
    req_chk = StartupCheckoutX402Request(
        startup_id=startup_id,
        product_id=product_id,
        buyer_wallet="SolBuyerWallet99999999999999999999999999",
        payment_rail="solana-usdc",
    )
    chk = create_startup_x402_checkout(req_chk)

    assert chk["protocol"] == "HTTP_402_PAYMENT_REQUIRED"
    assert chk["total_amount_usd"] == 50.0
    assert chk["seller_share_usd"] == 49.25        # 98.5%
    assert chk["conway_city_fee_usd"] == 0.75      # 1.5%
    assert chk["seller_wallet"] == "SolSellerWallet888888888888888888888888"
    assert "solana:SolSellerWallet888888888888888888888888" in chk["solana_pay_link"]
    assert chk["non_custodial"] is True

    # Checkout criado NAO conta como venda (anti-inflacao de metricas)
    details = get_sovereign_startup_details("metaverse-studio")
    assert details["startup"]["total_sales_usd"] == 0.0

    # So apos verificacao on-chain (mockada) a venda e contabilizada
    with patch("api.routes_city.verify_receipt", return_value=True):
        verify_startup_x402_checkout(
            StartupCheckoutVerifyRequest(checkout_id=chk["checkout_id"], payment_signature="5" * 88)
        )
    details = get_sovereign_startup_details("metaverse-studio")
    assert details["startup"]["total_sales_usd"] == 50.0

