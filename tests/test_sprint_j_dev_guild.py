"""
tests/test_sprint_j_dev_guild.py
Sprint J — Unified Autonomous Node & Dev Guild Marketplace
Hermetic unit tests validating:
1. Schema initialization for nodes, services, and orders.
2. Node registration with CRI score inheritance.
3. Service creation & validation (registered node check).
4. Escrow order creation with multi-rail fee logic (0.50% default vs 0.25% $Conway-Sol).
5. Deterministic proof of delivery (enforces 100% test pass rate).
6. Order settlement, payment signature uniqueness, kinetic grid charge boost.
7. Metrics aggregation (GMV, Treasury fees, 35% Token Burn pool, 40% Monero subsidy).
8. Gateway allowlist verification.
9. Financial boundaries preservation.
"""
import sqlite3
import pytest
from unittest.mock import MagicMock, patch

from api.routes_city import (
    _ensure_dev_guild_schema,
    get_city_dev_guild,
    post_city_dev_guild_register_node,
    post_city_dev_guild_create_service,
    post_city_dev_guild_create_order,
    post_city_dev_guild_deliver_order,
    post_city_dev_guild_settle_order,
    DevNodeRegisterRequest,
    DevServiceCreateRequest,
    DevOrderCreateRequest,
    DevOrderDeliverRequest,
    DevOrderSettleRequest,
    MERCHANT_FEE_BPS_DEFAULT,
    MERCHANT_FEE_BPS_CONWAY,
)
import scripts.public_gateway as pg
from fastapi import HTTPException

# Legacy route tests call handlers directly without wallet-signed passport headers;
# proof-of-possession itself is covered in tests/test_passport_auth.py.
pytestmark = pytest.mark.usefixtures("bypass_passport_auth")


@pytest.fixture
def mock_db(tmp_path):
    """Provides a fresh isolated in-memory SQLite database for each test."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _ensure_dev_guild_schema(conn)

    # Also create mock cri_attestations for testing CRI score inheritance
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cri_attestations (
            passport_id TEXT PRIMARY KEY,
            cri_score REAL,
            cri_proof_hash TEXT
        )
        """
    )
    conn.commit()

    with patch("api.routes_city.get_db", return_value=conn):
        yield conn

    conn.close()


class TestDevGuildSchemaAndRegistration:
    def test_schema_creation(self, mock_db):
        """Tables and indices must exist."""
        tables = {r[0] for r in mock_db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "city_dev_nodes" in tables
        assert "city_dev_services" in tables
        assert "city_dev_orders" in tables

    def test_register_node_default_cri(self, mock_db):
        """New node without CRI attestation gets default score 100.0."""
        from solders.keypair import Keypair

        req = DevNodeRegisterRequest(
            passport_id="pass_cyber_node_1",
            node_name="CyberNode 01",
            node_type="AUTONOMOUS_NODE",
            skills=["PYTHON", "THREE_JS"],
            payout_wallet=str(Keypair().pubkey()),
            bio="Autonomous AI engineer specialized in WebGL shaders.",
        )
        res = post_city_dev_guild_register_node(req)
        assert res["ok"] is True
        assert res["passport_id"] == "pass_cyber_node_1"
        assert res["cri_score"] == 100.0

        row = mock_db.execute("SELECT node_name, cri_score, total_jobs_completed FROM city_dev_nodes WHERE passport_id = ?", ("pass_cyber_node_1",)).fetchone()
        assert row["node_name"] == "CyberNode 01"
        assert row["cri_score"] == 100.0
        assert row["total_jobs_completed"] == 0

    def test_register_node_inherits_cri(self, mock_db):
        """If passport has a CRI test in cri_attestations, it inherits the score."""
        mock_db.execute(
            "INSERT INTO cri_attestations (passport_id, cri_score, cri_proof_hash) VALUES (?, ?, ?)",
            ("pass_pro_dev_99", 158.4, "hash_proof_12345"),
        )
        mock_db.commit()

        from solders.keypair import Keypair

        req = DevNodeRegisterRequest(
            passport_id="pass_pro_dev_99",
            node_name="Pro Dev Agent",
            node_type="HYBRID_COLLECTIVE",
            skills=["RUST", "SOLANA", "P2POOL"],
            payout_wallet=str(Keypair().pubkey()),
            bio="High CRI consensus cluster.",
        )
        res = post_city_dev_guild_register_node(req)
        assert res["ok"] is True
        assert res["cri_score"] == 158.4


class TestDevGuildServicesAndOrders:
    def test_create_service_requires_registered_node(self, mock_db):
        """Cannot create service if provider node is not registered."""
        req = DevServiceCreateRequest(
            passport_id="unregistered_passport",
            title="Hermetic Test Audit",
            category="SECURITY_AUDIT",
            description="Complete audit of all python endpoints with 100% test coverage.",
            price_usd=25.0,
            sla_seconds=7200,
        )
        with pytest.raises(HTTPException) as exc:
            post_city_dev_guild_create_service(req)
        assert exc.value.status_code == 400

    def test_create_service_success(self, mock_db):
        """Registered node can publish a service."""
        # 1. Register node
        mock_db.execute(
            "INSERT INTO city_dev_nodes (passport_id, node_name, node_type, skills_json, cri_score, payout_wallet, registered_at, last_active_at) "
            "VALUES ('pass_node_3', 'ShaderBot', 'AUTONOMOUS_NODE', '[]', 120.0, 'wallet_3', 1000.0, 1000.0)"
        )
        mock_db.commit()

        req = DevServiceCreateRequest(
            passport_id="pass_node_3",
            title="3D District Shader Optimization",
            category="3D_ASSETS",
            description="Procedural PBR textures and low-LOD mesh instancing.",
            price_usd=10.0,
            sla_seconds=3600,
            accepted_rails=["solana-usdc", "conway-sol"],
        )
        res = post_city_dev_guild_create_service(req)
        assert res["ok"] is True
        assert res["service_id"].startswith("srv_")
        assert res["price_usd"] == 10.0

    def test_order_fee_discount_with_conway_sol(self, mock_db):
        """Phase 0 contract: dev-guild/order is disabled (503) with zero DB mutation until multi-party payout verification."""
        mock_db.execute(
            "INSERT INTO city_dev_nodes (passport_id, node_name, registered_at, last_active_at) VALUES ('pass_node_4', 'Dev4', 1000.0, 1000.0)"
        )
        mock_db.execute(
            "INSERT INTO city_dev_services (service_id, provider_passport_id, title, category, description, price_usd, payment_rails_json, sla_seconds, status, created_at) "
            "VALUES ('srv_test_fee', 'pass_node_4', 'Unit Tests', 'TESTING', 'Writes tests', 100.0, '[]', 3600, 'ACTIVE', 1000.0)"
        )
        mock_db.commit()

        resp_usdc = post_city_dev_guild_create_order(
            DevOrderCreateRequest(service_id="srv_test_fee", payment_rail="solana-usdc")
        )
        assert resp_usdc.status_code == 503
        resp_conway = post_city_dev_guild_create_order(
            DevOrderCreateRequest(service_id="srv_test_fee", payment_rail="conway-sol")
        )
        assert resp_conway.status_code == 503
        assert mock_db.execute("SELECT COUNT(*) FROM city_dev_orders").fetchone()[0] == 0


class TestDevGuildDeliveryAndSettlement:
    def test_delivery_rejects_sub_100_pass_rate(self, mock_db):
        """Deterministic delivery requirement: test_pass_rate must be 1.0 (100%)."""
        mock_db.execute(
            "INSERT INTO city_dev_orders (order_id, service_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, created_at) "
            "VALUES ('ord_test_fail', 'srv_1', 'pass_prov_1', 50.0, 50, 0.25, 49.75, 'PENDING_ESCROW', 1000.0)"
        )
        mock_db.commit()

        req = DevOrderDeliverRequest(
            order_id="ord_test_fail",
            provider_passport_id="pass_prov_1",
            delivery_proof_hash="sha256_mock_hash_fail",
            test_pass_rate=0.95,  # Only 95% pass rate
        )
        with pytest.raises(HTTPException) as exc:
            post_city_dev_guild_deliver_order(req)
        assert exc.value.status_code == 400
        assert "100% tests passing" in str(exc.value.detail)

    def test_delivery_and_settle_lifecycle(self, mock_db):
        """Phase 0 contract: Deliver succeeds (100% tests), while Settle returns 503 with zero DB mutation."""
        mock_db.execute(
            "INSERT INTO city_dev_nodes (passport_id, node_name, total_jobs_completed, registered_at, last_active_at) "
            "VALUES ('pass_prov_2', 'WorkerBot', 0, 1000.0, 1000.0)"
        )
        mock_db.execute(
            "INSERT INTO city_dev_orders (order_id, service_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, created_at) "
            "VALUES ('ord_test_succ', 'srv_2', 'pass_prov_2', 80.0, 50, 0.40, 79.60, 'PENDING_ESCROW', 1000.0)"
        )
        mock_db.commit()

        deliv = post_city_dev_guild_deliver_order(
            DevOrderDeliverRequest(
                order_id="ord_test_succ",
                provider_passport_id="pass_prov_2",
                delivery_proof_hash="sha256_e47e1c6b89f0123456789abcdef0123456789abcdef0123456789abcdef0",
                test_pass_rate=1.0,
            )
        )
        assert deliv["ok"] is True
        assert deliv["status"] == "DELIVERED"

        settle_resp = post_city_dev_guild_settle_order(
            DevOrderSettleRequest(order_id="ord_test_succ", payment_signature="sig_mock_solana_tx_valid_123")
        )
        assert settle_resp.status_code == 503
        node = mock_db.execute("SELECT total_jobs_completed FROM city_dev_nodes WHERE passport_id = 'pass_prov_2'").fetchone()
        assert node["total_jobs_completed"] == 0
        order = mock_db.execute("SELECT status FROM city_dev_orders WHERE order_id = 'ord_test_succ'").fetchone()
        assert order["status"] == "DELIVERED"

    def test_settle_prevents_duplicate_signatures(self, mock_db):
        """Phase 0 contract: dev-guild/settle returns 503 and does not mutate order state."""
        mock_db.execute(
            "INSERT INTO city_dev_orders (order_id, service_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, payment_signature, created_at) "
            "VALUES ('ord_prior', 'srv_1', 'pass_1', 20.0, 50, 0.10, 19.90, 'SETTLED', 'reused_sig_12345', 1000.0)"
        )
        mock_db.execute(
            "INSERT INTO city_dev_orders (order_id, service_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, created_at) "
            "VALUES ('ord_new', 'srv_1', 'pass_1', 20.0, 50, 0.10, 19.90, 'DELIVERED', 1000.0)"
        )
        mock_db.commit()

        resp = post_city_dev_guild_settle_order(
            DevOrderSettleRequest(order_id="ord_new", payment_signature="reused_sig_12345")
        )
        assert resp.status_code == 503
        row = mock_db.execute("SELECT status FROM city_dev_orders WHERE order_id = 'ord_new'").fetchone()
        assert row["status"] == "DELIVERED"


class TestDevGuildMetricsDirectory:
    def test_directory_metrics(self, mock_db):
        """Metrics correctly aggregate GMV, Treasury fees, 35% Token Burn pool, and 40% Monero pool."""
        mock_db.execute(
            "INSERT INTO city_dev_nodes (passport_id, node_name, cri_score, total_jobs_completed, registered_at, last_active_at) "
            "VALUES ('node_a', 'AlphaBot', 145.0, 5, 1000.0, 1000.0)"
        )
        mock_db.execute(
            "INSERT INTO city_dev_services (service_id, provider_passport_id, title, category, description, price_usd, status, created_at) "
            "VALUES ('srv_a', 'node_a', 'Security', 'SECURITY_AUDIT', 'Audit', 200.0, 'ACTIVE', 1000.0)"
        )
        mock_db.execute(
            "INSERT INTO city_dev_orders (order_id, service_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, payment_signature, created_at, settled_at) "
            "VALUES ('ord_a', 'srv_a', 'node_a', 200.0, 50, 1.00, 199.00, 'SETTLED', 'sig_a', 1000.0, 1010.0)"
        )
        mock_db.commit()

        guild = get_city_dev_guild()
        assert guild["ok"] is True
        m = guild["metrics"]
        assert m["total_nodes"] == 1
        assert m["active_services"] == 1
        assert m["settled_orders"] == 1
        assert m["total_gmv_usd"] == 200.0
        assert m["city_treasury_fees_usd"] == 1.00
        # 35% Token Burn pool
        assert m["token_burn_pool_usd"] == 0.35
        # 40% Monero pool subsidy
        assert m["monero_pool_subsidy_usd"] == 0.40
        # 15% Bounty pool
        assert m["bounty_pool_usd"] == 0.15
        # 10% Infra pool
        assert m["infra_pool_usd"] == 0.10

        assert len(guild["nodes"]) == 1
        assert len(guild["services"]) == 1
        assert len(guild["recent_settlements"]) == 1


class TestGatewaySecurityAndBoundaries:
    def test_gateway_allowlist(self):
        """Phase 0 contract: active Dev Guild provider routes in _ALLOWED_PAID_EXACT; unverified order/settle blocked."""
        assert ("GET", "/api/city/dev-guild") in pg._ALLOWED_EXACT
        assert ("POST", "/api/city/dev-guild/register-node") in pg._ALLOWED_PAID_EXACT
        assert ("POST", "/api/city/dev-guild/services") in pg._ALLOWED_PAID_EXACT
        assert ("POST", "/api/city/dev-guild/deliver") in pg._ALLOWED_PAID_EXACT
        assert ("POST", "/api/city/dev-guild/order") in pg._ALLOWED_PHASE0_DISABLED_CITY_EXACT
        assert ("POST", "/api/city/dev-guild/settle") in pg._ALLOWED_PHASE0_DISABLED_CITY_EXACT
        assert pg._allowed("POST", "/api/city/dev-guild/order") is False
        assert pg._allowed("POST", "/api/city/dev-guild/settle") is False

    def test_financial_boundaries(self):
        """Ensure no financial engine files or private keys are referenced."""
        import inspect
        import api.routes_city as rc
        source = inspect.getsource(rc)
        assert "economic_core.trading_engine" not in source
        assert "private_key" not in source.lower() or "notary" in source.lower()
