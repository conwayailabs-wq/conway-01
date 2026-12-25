"""Row 20 — credit topup is a devnet simulation.

`topup_credits` converts USDC into compute credits by DECREMENTING the persisted
`agents.usdc_balance`; no transfer happens. On Mainnet that column mirrors the
real wallet, so a topup would make it lie. It must refuse on Mainnet and leave
both the balance and the credits untouched.
"""
import pytest

from config import config
from database import init_db
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from economic_core.credits import bootstrap_topup, get_credits_state, topup_credits


@pytest.fixture(autouse=True)
def _db():
    init_db()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 10.0})
    yield


def _mainnet(monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")


def test_topup_refused_on_mainnet(monkeypatch):
    _mainnet(monkeypatch)
    before = get_credits_state(DEFAULT_AGENT_ID)["credits_cents"]
    with pytest.raises(ValueError, match="Mainnet"):
        topup_credits(DEFAULT_AGENT_ID, 5)
    assert get_agent(DEFAULT_AGENT_ID)["usdc_balance"] == pytest.approx(10.0)
    assert get_credits_state(DEFAULT_AGENT_ID)["credits_cents"] == before


def test_mainnet_rpc_alone_is_enough(monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    with pytest.raises(ValueError, match="Mainnet"):
        topup_credits(DEFAULT_AGENT_ID, 5)
    assert get_agent(DEFAULT_AGENT_ID)["usdc_balance"] == pytest.approx(10.0)


def test_bootstrap_refused_on_mainnet(monkeypatch):
    _mainnet(monkeypatch)
    res = bootstrap_topup(DEFAULT_AGENT_ID)
    assert res["success"] is False
    assert "Mainnet" in res["reason"]
    assert get_agent(DEFAULT_AGENT_ID)["usdc_balance"] == pytest.approx(10.0)


def test_devnet_topup_still_works(monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com")
    res = topup_credits(DEFAULT_AGENT_ID, 5)
    assert res["success"] is True
    assert get_agent(DEFAULT_AGENT_ID)["usdc_balance"] == pytest.approx(5.0)
