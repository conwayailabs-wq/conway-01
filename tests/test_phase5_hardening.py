"""Phase 5 — Production Hardening test suite.

Covers the newly added hardening modules:

  - security/roles.py        : RBAC (admin > operator > viewer), back-compat
                               with the single OPERATOR_TOKEN model
  - security/wallet_registry.py : keyless multi-wallet registry per agent
  - api/routes_wallets.py    : role-aware wallet endpoints
"""

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402

TEST_PUBKEY = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
TEST_PUBKEY_2 = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    """Each test gets its own SQLite file (wallet registry is persistent)."""
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "phase5_test.db"))
    from database import init_db

    init_db()
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "admin-token")
    monkeypatch.setattr(config, "VIEWER_TOKEN", "viewer-token")
    yield


# ===========================================================================
# 1. security/roles.py — RBAC
# ===========================================================================

class TestRoles:
    def test_admin_token_resolves_admin(self):
        from security.roles import resolve_role

        assert resolve_role("admin-token") == "admin"

    def test_viewer_token_resolves_viewer(self):
        from security.roles import resolve_role

        assert resolve_role("viewer-token") == "viewer"

    def test_bad_token_raises_401(self):
        from fastapi import HTTPException

        from security.roles import resolve_role

        with pytest.raises(HTTPException) as exc:
            resolve_role("wrong-token")
        assert exc.value.status_code == 401

    def test_auth_disabled_is_anonymous_operator(self, monkeypatch):
        monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
        from security.roles import resolve_role

        assert resolve_role("") == "operator"

    def test_require_operator_backcompat_accepts_admin(self):
        from security.roles import require_operator

        require_operator(x_operator_token="admin-token")  # must not raise

    def test_role_hierarchy_viewer_cannot_operate(self):
        from fastapi import HTTPException

        from security.roles import require_role

        dep = require_role("operator")
        with pytest.raises(HTTPException) as exc:
            dep(x_operator_token="viewer-token")
        assert exc.value.status_code == 403

    def test_admin_passes_any_gate(self):
        from security.roles import require_admin, require_role

        require_admin(x_operator_token="admin-token")
        require_role("viewer")(x_operator_token="admin-token")

    def test_no_tokens_configured_fails_closed_503(self, monkeypatch):
        from fastapi import HTTPException

        from security.roles import resolve_role

        monkeypatch.setattr(config, "OPERATOR_TOKEN", "")
        monkeypatch.setattr(config, "VIEWER_TOKEN", "")
        with pytest.raises(HTTPException) as exc:
            resolve_role("")
        assert exc.value.status_code == 503

    def test_timing_safe_against_partial_tokens(self):
        """A prefix of the admin token must NOT authenticate."""
        from fastapi import HTTPException

        from security.roles import resolve_role

        with pytest.raises(HTTPException):
            resolve_role("admin")  # prefix of "admin-token"


# ===========================================================================
# 2. security/wallet_registry.py — keyless multi-wallet registry
# ===========================================================================

class TestWalletRegistry:
    def test_register_and_list(self):
        from security.wallet_registry import list_wallets, register_wallet

        register_wallet("conway-01", "hot", TEST_PUBKEY, make_primary=True)
        register_wallet("conway-01", "treasury", TEST_PUBKEY_2)
        wallets = list_wallets("conway-01")
        assert len(wallets) == 2
        labels = {w["label"] for w in wallets}
        assert labels == {"hot", "treasury"}

    def test_primary_flips_exclusively(self):
        from security.wallet_registry import get_primary_wallet, register_wallet

        register_wallet("conway-01", "a", TEST_PUBKEY, make_primary=True)
        register_wallet("conway-01", "b", TEST_PUBKEY_2, make_primary=True)
        primary = get_primary_wallet("conway-01")
        assert primary["label"] == "b"

    def test_invalid_pubkey_rejected(self):
        from security.wallet_registry import register_wallet

        with pytest.raises(ValueError):
            register_wallet("conway-01", "bad", "not-base58!!")

    def test_empty_label_rejected(self):
        from security.wallet_registry import register_wallet

        with pytest.raises(ValueError):
            register_wallet("conway-01", "  ", TEST_PUBKEY)

    def test_no_secret_material_stored(self):
        """The registry schema must never hold key material fields."""
        from database import get_db
        from security.wallet_registry import ensure_wallets_schema, register_wallet

        register_wallet("conway-01", "hot", TEST_PUBKEY)
        with get_db() as conn:
            cursor = conn.cursor()
            ensure_wallets_schema(cursor)
            cursor.execute("PRAGMA table_info(agent_wallets)")
            cols = {row[1] for row in cursor.fetchall()}
        forbidden = {"secret", "private_key", "seed", "mnemonic", "keypair"}
        assert not (cols & forbidden)

    def test_remove_primary_blocked(self):
        from security.wallet_registry import register_wallet, remove_wallet

        register_wallet("conway-01", "hot", TEST_PUBKEY, make_primary=True)
        with pytest.raises(ValueError):
            remove_wallet("conway-01", "hot")

    def test_remove_secondary_ok(self):
        from security.wallet_registry import (
            list_wallets,
            register_wallet,
            remove_wallet,
        )

        register_wallet("conway-01", "hot", TEST_PUBKEY, make_primary=True)
        register_wallet("conway-01", "cold", TEST_PUBKEY_2)
        assert remove_wallet("conway-01", "cold") is True
        assert {w["label"] for w in list_wallets("conway-01")} == {"hot"}

    def test_remove_missing_returns_false(self):
        from security.wallet_registry import remove_wallet

        assert remove_wallet("conway-01", "ghost") is False



# ===========================================================================
# 3. api/routes_wallets.py — role-aware endpoints
# ===========================================================================

class TestWalletsAPI:
    def _client(self):
        from main import app

        return TestClient(app)

    def test_viewer_can_list_wallets(self):
        client = self._client()
        res = client.get(
            "/api/wallets", headers={"X-Operator-Token": "viewer-token"}
        )
        assert res.status_code == 200
        body = res.json()
        assert body["count"] == 0

    def test_viewer_cannot_register(self):
        client = self._client()
        res = client.post(
            "/api/wallets",
            headers={"X-Operator-Token": "viewer-token"},
            json={"agent_id": "conway-01", "label": "hot", "public_key": TEST_PUBKEY},
        )
        assert res.status_code == 403

    def test_operator_registers_and_listing_reflects(self):
        client = self._client()
        res = client.post(
            "/api/wallets",
            headers={"X-Operator-Token": "admin-token"},
            json={
                "agent_id": "conway-01",
                "label": "hot",
                "public_key": TEST_PUBKEY,
                "make_primary": True,
            },
        )
        assert res.status_code == 200
        assert res.json()["status"] == "REGISTERED"
        listing = client.get(
            "/api/wallets", headers={"X-Operator-Token": "viewer-token"}
        ).json()
        assert listing["count"] == 1
        assert listing["primary"]["label"] == "hot"

    def test_unauthenticated_rejected(self):
        client = self._client()
        assert client.get("/api/wallets").status_code == 401
        assert client.post("/api/wallets", json={}).status_code == 401

    def test_invalid_payload_400(self):
        client = self._client()
        res = client.post(
            "/api/wallets",
            headers={"X-Operator-Token": "admin-token"},
            json={"agent_id": "conway-01", "label": "bad", "public_key": "!!!"},
        )
        assert res.status_code in (400, 422)

    def test_remove_missing_404(self):
        client = self._client()
        res = client.request(
            "DELETE",
            "/api/wallets",
            headers={"X-Operator-Token": "admin-token"},
            json={"agent_id": "conway-01", "label": "ghost"},
        )
        assert res.status_code == 404


# ===========================================================================
# 4. Deployment artifacts — security invariants
# ===========================================================================

class TestDeploymentArtifacts:
    ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    def test_dockerfile_non_root_user(self):
        with open(os.path.join(self.ROOT, "Dockerfile"), encoding="utf-8") as f:
            content = f.read()
        assert "USER conway" in content
        assert "curl" in content  # healthcheck dependency installed

    def test_dockerfile_uses_correct_db_env(self):
        with open(os.path.join(self.ROOT, "Dockerfile"), encoding="utf-8") as f:
            content = f.read()
        assert "CONWAY_DB_PATH=" in content
        assert "DB_PATH=" not in content.replace("CONWAY_DB_PATH=", "")

    def test_dockerignore_blocks_secrets(self):
        with open(os.path.join(self.ROOT, ".dockerignore"), encoding="utf-8") as f:
            content = f.read()
        for entry in (".env", "devnet-keypair", "conway_agent.db", ".git"):
            assert entry in content

    def test_compose_defaults_safe(self):
        import re

        with open(
            os.path.join(self.ROOT, "docker-compose.yml"), encoding="utf-8"
        ) as f:
            content = f.read()
        assert 'NETWORK: "solana-devnet"' in content
        assert 'ALLOW_ONCHAIN_BROADCAST: "false"' in content
        # Port must be bound to loopback only
        assert re.search(r'127\.0\.0\.1:8000:8000', content)

