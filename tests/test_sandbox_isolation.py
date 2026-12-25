"""Sandbox isolation: a sandbox runtime never touches the production DB and
never rewrites the registered primary wallet."""
import os

import pytest

import config as config_module
from config import SandboxIsolationError, assert_sandbox_db_isolation


@pytest.fixture
def sandbox_env():
    return {
        "FINANCE_BACKEND": "mock_ledger",
        "SIMULATION_MODE": "true",
        "ALLOW_ONCHAIN_BROADCAST": "false"
    }


def test_sandbox_requires_explicit_db_path(sandbox_env):
    with pytest.raises(SandboxIsolationError, match="CONWAY_DB_PATH is not set"):
        assert_sandbox_db_isolation(environ=sandbox_env)


def test_sandbox_refuses_production_db(sandbox_env):
    sandbox_env["CONWAY_DB_PATH"] = str(config_module.PRODUCTION_DB_PATH)
    with pytest.raises(SandboxIsolationError, match="production DB"):
        assert_sandbox_db_isolation(environ=sandbox_env)


def test_sandbox_refuses_production_db_via_relative_path(sandbox_env, monkeypatch):
    repo = os.path.dirname(os.path.abspath(config_module.__file__))
    monkeypatch.chdir(repo)
    sandbox_env["CONWAY_DB_PATH"] = os.path.join("data", "conway_agent.db")
    with pytest.raises(SandboxIsolationError):
        assert_sandbox_db_isolation(environ=sandbox_env)


def test_sandbox_accepts_isolated_copy(sandbox_env, tmp_path):
    sandbox_env["CONWAY_DB_PATH"] = str(tmp_path / "copy.db")
    assert_sandbox_db_isolation(environ=sandbox_env)


def test_no_sandbox_no_restriction():
    # If not in mock mode, isolation is not strictly enforced by this function
    assert_sandbox_db_isolation(environ={"FINANCE_BACKEND": "solana_adapter"})


def test_sandbox_refuses_symlink_to_production_db(sandbox_env, tmp_path):
    """A symlink that resolves to the production DB must be rejected (samefile check)."""
    prod = config_module.PRODUCTION_DB_PATH
    if not prod.exists():
        pytest.skip("Production DB does not exist on this machine; cannot create symlink")
    link = tmp_path / "link.db"
    try:
        link.symlink_to(prod)
    except (OSError, NotImplementedError):
        pytest.skip("OS does not support symlinks or insufficient privilege")
    sandbox_env["CONWAY_DB_PATH"] = str(link)
    with pytest.raises(SandboxIsolationError, match="production DB"):
        assert_sandbox_db_isolation(environ=sandbox_env)


def test_get_db_guardrail_blocks_production_in_test_env(monkeypatch, tmp_path):
    """database.get_db() has a second-line defence: it raises RuntimeError
    if _is_test_env() is True and the resolved path is the operational DB."""
    import database as db_module
    # Force test-env detection
    monkeypatch.setenv("TEST_ENV", "true")
    # Remove override so get_db_file() returns the operational path
    monkeypatch.delenv("CONWAY_DB_PATH", raising=False)
    path = db_module.get_db_file()
    # Only run the assertion if the path actually hits the production file
    if db_module._is_operational_db_path(path):
        with pytest.raises(RuntimeError, match="operational database"):
            db_module.get_db()
    else:
        pytest.skip("CONWAY_DB_PATH is set in this environment; guardrail not reachable")


def test_conftest_sets_conway_db_path_before_any_db_open():
    """Prove that conftest.py has already redirected CONWAY_DB_PATH away from
    production before any test-session database access can occur."""
    import os
    import database as db_module
    path = db_module.get_db_file()
    prod = str(config_module.PRODUCTION_DB_PATH)
    assert os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.realpath(prod)), (
        "CONWAY_DB_PATH still points at the production DB — conftest isolation failed!"
    )
    # Also verify the second guard agrees
    assert not (db_module._is_test_env() and db_module._is_operational_db_path(path)), (
        "get_db() would raise RuntimeError — DB isolation is broken"
    )

def test_absence_of_sandbox_env_does_not_permit_production_fallback():
    # Even if sandbox.env is absent, the effective mock configuration MUST 
    # trigger isolation.
    env = {
        "FINANCE_BACKEND": "mock_ledger",
        "SIMULATION_MODE": "true",
        "ALLOW_ONCHAIN_BROADCAST": "false",
        "CONWAY_DB_PATH": "" # Not explicitly set
    }
    with pytest.raises(SandboxIsolationError, match="CONWAY_DB_PATH is not set"):
        assert_sandbox_db_isolation(environ=env)
    
    # Try with production DB explicitly
    env["CONWAY_DB_PATH"] = str(config_module.PRODUCTION_DB_PATH)
    with pytest.raises(SandboxIsolationError, match="production DB"):
        assert_sandbox_db_isolation(environ=env)


def test_sandbox_boot_never_rewrites_primary_wallet(sandbox_env, tmp_path, monkeypatch):
    monkeypatch.setattr(config_module, "sandbox_profile_active", lambda env=None: True)
    from agent_core.self_wallet import _KV_KEY, ensure_self_wallet
    from database import autonomy_kv_get, autonomy_kv_set
    from security.wallet_registry import get_primary_wallet, register_wallet

    from solders.keypair import Keypair

    real = str(Keypair().pubkey())  # synthetic "already registered" identity
    autonomy_kv_set(_KV_KEY, real)
    register_wallet(agent_id="conway-01", label="self-owned", public_key=real, make_primary=True)

    out = ensure_self_wallet("conway-01", key_path=str(tmp_path / "sandbox.key"))

    assert out["pubkey"] == real and out.get("sandbox_preserved") is True
    assert autonomy_kv_get(_KV_KEY) == real
    assert get_primary_wallet("conway-01")["public_key"] == real
