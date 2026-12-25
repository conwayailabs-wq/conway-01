"""Receive-only Mainnet mode (MAINNET_RECEIVE_ONLY, 2026-10-14).

The x402 storefront must verify Mainnet USDC payments without turning on
MAINNET_AUTOMATON_MODE (the master key that also enables autonomous spending).
Receive-only opens READ-ONLY Mainnet RPC and lets the app boot on Mainnet with
the mock ledger; every signing / broadcast path stays blocked.
"""
import asyncio

import pytest

from config import config
from security import network
from security.network import NetworkPolicyError, assert_network_allowed, assert_readonly_rpc_allowed

MAINNET_RPC = "https://api.mainnet-beta.solana.com"


@pytest.fixture
def receive_only(monkeypatch):
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    monkeypatch.setattr(config, "MAINNET_RECEIVE_ONLY", True)


@pytest.fixture
def plain(monkeypatch):
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    monkeypatch.setattr(config, "MAINNET_RECEIVE_ONLY", False)


def test_flag_defaults_off():
    src = open(config.__class__.__module__.replace(".", "/") + ".py", encoding="utf-8").read()
    assert 'os.getenv("MAINNET_RECEIVE_ONLY", "false")' in src


# --- read-only RPC ---------------------------------------------------------

def test_readonly_mainnet_rpc_blocked_without_any_mode(plain):
    with pytest.raises(NetworkPolicyError):
        assert_readonly_rpc_allowed(MAINNET_RPC)


def test_readonly_mainnet_rpc_allowed_in_receive_only(receive_only):
    assert_readonly_rpc_allowed(MAINNET_RPC)


def test_receive_only_still_refuses_unknown_mainnet_endpoint(receive_only):
    with pytest.raises(NetworkPolicyError):
        assert_readonly_rpc_allowed("https://evil.example.com/mainnet")


# --- boot / network policy -------------------------------------------------

def _net(**kw):
    args = {"network": "solana-mainnet", "simulation_mode": True, "allow_onchain_broadcast": False,
            "rpc_url": MAINNET_RPC, "finance_backend": "mock_ledger"}
    args.update(kw)
    assert_network_allowed(**args)


def test_mainnet_boot_blocked_without_any_mode(plain):
    with pytest.raises(NetworkPolicyError):
        _net()


def test_mainnet_boot_allowed_in_receive_only_with_mock_ledger(receive_only):
    _net()


@pytest.mark.parametrize("kw", [
    {"finance_backend": "solana_adapter"},
    {"finance_backend": "solana"},
    {"allow_onchain_broadcast": True, "simulation_mode": False},
    {"rpc_url": "https://evil.example.com/mainnet"},
])
def test_receive_only_never_opens_a_spending_path(receive_only, kw):
    with pytest.raises(NetworkPolicyError):
        _net(**kw)


def test_receive_only_does_not_open_autonomy(receive_only):
    with pytest.raises(NetworkPolicyError):
        network.assert_autonomy_allowed("solana-mainnet", True, MAINNET_RPC)


def test_receive_only_does_not_count_as_automaton_mode(receive_only):
    assert network.automaton_mode_enabled() is False
    assert network.receive_only_enabled() is True


def test_broadcast_still_refused_in_receive_only(receive_only, monkeypatch):
    from chain import broadcast
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", MAINNET_RPC)
    monkeypatch.setattr(config, "FINANCE_BACKEND", "solana_adapter")
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    with pytest.raises(NetworkPolicyError):
        asyncio.run(broadcast.broadcast_raw_transaction(b"\x00"))
    # confirm_transfer is mocked by conftest (mock_broadcast); its gate is the
    # same assert_network_allowed covered by test_receive_only_never_opens_a_spending_path.


# --- fulfillment worker (the autonomy loop idles on Mainnet) ---------------

def test_fulfillment_worker_runs_until_stopped(monkeypatch):
    from agent_core import work_fulfillment as wf
    calls = []
    monkeypatch.setattr(wf, "run_work_fulfillment_safe", lambda agent_id="": calls.append(1) or {})

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(wf.fulfillment_worker(stop, interval_s=0.01))
        await asyncio.sleep(0.08)
        stop.set()
        await asyncio.wait_for(task, 1.0)

    asyncio.run(scenario())
    assert len(calls) >= 2


def test_fulfillment_worker_survives_errors(monkeypatch):
    from agent_core import work_fulfillment as wf
    calls = []

    def boom(agent_id=""):
        calls.append(1)
        raise RuntimeError("x")

    monkeypatch.setattr(wf, "run_work_fulfillment_safe", boom)

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(wf.fulfillment_worker(stop, interval_s=0.01))
        await asyncio.sleep(0.06)
        stop.set()
        await asyncio.wait_for(task, 1.0)

    asyncio.run(scenario())
    assert len(calls) >= 2


@pytest.mark.parametrize("ro,auto,wf_on,expected", [
    (True, False, True, True),
    (True, False, False, False),
    (False, False, True, False),
    (True, True, True, False),  # automaton mode: the autonomy loop already fulfills
])
def test_standalone_worker_only_in_receive_only(monkeypatch, ro, auto, wf_on, expected):
    from agent_core import work_fulfillment as wf
    monkeypatch.setattr(config, "MAINNET_RECEIVE_ONLY", ro)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", auto)
    monkeypatch.setattr(config, "WORK_FULFILLMENT_ENABLED", wf_on)
    assert wf.standalone_worker_wanted() is expected


# --- boot validator ----------------------------------------------------------

def _blocker_keys(**overrides):
    from types import SimpleNamespace
    from config_validator import ConfigValidator, Severity
    base = {k: getattr(config, k) for k in dir(config) if k.isupper()}
    base.update({"IS_MAINNET": True, "NETWORK": "solana-mainnet", "SOLANA_RPC_URL": MAINNET_RPC,
                 "FINANCE_BACKEND": "mock_ledger", "ALLOW_ONCHAIN_BROADCAST": False,
                 "MAINNET_EXPLICITLY_APPROVED": True, "MAINNET_SIGNER_URL": "",
                 "MAINNET_SIGNER_TOKEN": "", "MAINNET_SIGNER_PUBKEY": "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7",
                 "MT_OPERATOR_PUBKEYS": "", "MT_MULTISIG_REQUIRED": 2,
                 "AUTONOMY_ENABLED": False, "MAINNET_AUTOMATON_MODE": False, "MAINNET_RECEIVE_ONLY": True,
                 "WORK_FULFILLMENT_ENABLED": True, "WORK_FULFILLMENT_MODEL": "qwen3:8b"})
    base.update(overrides)
    v = ConfigValidator(SimpleNamespace(**base))
    v._validate_remote_signer()  # pylint: disable=protected-access
    v._validate_multisig()  # pylint: disable=protected-access
    v._validate_mainnet_gate()  # pylint: disable=protected-access
    v._validate_receive_only()  # pylint: disable=protected-access
    return {i.key for i in v.issues if i.severity == Severity.BLOCKER}


def test_validator_receive_only_needs_no_signer_or_multisig():
    assert _blocker_keys() == set()


def test_validator_receive_only_still_needs_the_payment_pubkey_and_approval():
    assert "MAINNET_SIGNER_PUBKEY" in _blocker_keys(MAINNET_SIGNER_PUBKEY="")
    assert "MAINNET_EXPLICITLY_APPROVED" in _blocker_keys(MAINNET_EXPLICITLY_APPROVED=False)


@pytest.mark.parametrize("ov", [
    {"MAINNET_RECEIVE_ONLY": False},
    {"MAINNET_AUTOMATON_MODE": True},
    {"FINANCE_BACKEND": "solana_adapter"},
    {"ALLOW_ONCHAIN_BROADCAST": True},
])
def test_validator_keeps_signer_and_multisig_when_spending_is_possible(ov):
    keys = _blocker_keys(**ov)
    assert "MAINNET_SIGNER_URL" in keys and "MT_OPERATOR_PUBKEYS" in keys


def test_validator_receive_only_needs_an_explicit_fulfillment_model():
    # Rehearsal 2026-10-14: without it the 1B default model answered a paid
    # order with a refusal ("Sinto muito, mas nao posso...") and it was invoiced.
    assert "WORK_FULFILLMENT_MODEL" in _blocker_keys(WORK_FULFILLMENT_MODEL="")
    assert "WORK_FULFILLMENT_MODEL" not in _blocker_keys(WORK_FULFILLMENT_MODEL="", WORK_FULFILLMENT_ENABLED=False)
