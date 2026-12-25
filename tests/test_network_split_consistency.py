"""
tests/test_network_split_consistency.py
=======================================
Regression tests for the 2026-09-14 devnet/mainnet contamination audit.

ROOT CAUSE UNDER TEST
---------------------
Each layer used to decide "am I on Mainnet?" on its own, with slightly
different rules:

  * security/mainnet_gate._is_mainnet       → ``"api.mainnet" in rpc``
  * chain/rpc._assert_rpc_safe              → ``"mainnet" in rpc`` + env re-read
  * api/routes_status (capability probe)    → own check + hardcoded mints
  * finance/solana_adapter._get_usdc_mint   → ``config.NETWORK == "solana-mainnet"``

As a consequence the DEVNET USDC mint (and a devnet-only RPC refusal) leaked
into Mainnet-capable payment paths: invoices could never be paid, the balance
observer always read 0 USDC (false near-death signal) and reconciliation was
hard-blocked on the live server.

INVARIANTS ASSERTED HERE
------------------------
1. ``security.network.is_mainnet`` is the only implementation of the rule.
2. Every mint resolver agrees with ``config.USDC_MINT`` on both networks.
3. The read-only RPC policy allows Mainnet ONLY in Automaton Mode AND ONLY on
   the allowlisted endpoint; devnet behavior is byte-for-byte unchanged.
4. Invoice/payment instructions carry the mint + CAIP-2 label of the CONFIGURED
   network.

Hermetic: no RPC I/O (transport is injected), no key material, config restored
by monkeypatch.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from config import config
from security.network import (
    MAINNET_RPC_ALLOWLIST,
    NetworkPolicyError,
    assert_readonly_rpc_allowed,
    is_mainnet,
)

DEVNET_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
MAINNET_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
MAINNET_RPC = sorted(MAINNET_RPC_ALLOWLIST)[0]
DEVNET_RPC = "https://api.devnet.solana.com"
OTHER_MAINNET_RPC = "https://mainnet.example-rpc.com"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def devnet_deployment(monkeypatch):
    """A plain devnet deployment (what the whole test-suite runs on)."""
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", DEVNET_RPC)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    return config


@pytest.fixture
def mainnet_deployment(monkeypatch):
    """The live Automaton-Mode Mainnet deployment."""
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", MAINNET_RPC)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    return config


# ---------------------------------------------------------------------------
# 1. Single source of truth
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "network,rpc,expected",
    [
        ("solana-devnet", DEVNET_RPC, False),
        ("solana-mainnet", MAINNET_RPC, True),
        ("mainnet-beta", "", True),
        # Fail-safe: a half-configured env (devnet label + Mainnet RPC URL)
        # MUST be treated as Mainnet, otherwise the devnet mint leaks again.
        ("solana-devnet", MAINNET_RPC, True),
        ("", "", False),
    ],
)
def test_is_mainnet_is_the_single_rule(network, rpc, expected):
    assert is_mainnet(network, rpc) is expected


def test_mainnet_gate_delegates_to_network_module():
    """security.mainnet_gate must not re-implement the rule (helius-style RPC)."""
    import security.mainnet_gate as gate

    original = (config.NETWORK, config.SOLANA_RPC_URL)
    try:
        config.NETWORK = "solana-devnet"
        config.SOLANA_RPC_URL = "https://mainnet.helius-rpc.com"
        assert gate._is_mainnet() is True
        assert gate.evaluate_mainnet_readiness()["mainnet"] is True
    finally:
        config.NETWORK, config.SOLANA_RPC_URL = original


# ---------------------------------------------------------------------------
# 2. Mint resolution: every path agrees with config.USDC_MINT
# ---------------------------------------------------------------------------

def test_devnet_mint_unchanged(devnet_deployment):
    assert devnet_deployment.IS_MAINNET is False
    assert devnet_deployment.USDC_MINT == DEVNET_MINT
    assert devnet_deployment.CAIP2_NETWORK == "solana:devnet"
    assert devnet_deployment.PAYMENT_NETWORK == "solana-devnet"


def test_mainnet_mint_resolved(mainnet_deployment):
    assert mainnet_deployment.IS_MAINNET is True
    assert mainnet_deployment.USDC_MINT == MAINNET_MINT
    assert mainnet_deployment.CAIP2_NETWORK == "solana:mainnet"
    assert mainnet_deployment.PAYMENT_NETWORK == "solana-mainnet"


def test_all_mint_resolvers_agree_on_mainnet(mainnet_deployment):
    from finance.solana_adapter import SolanaAdapter
    from payment_service import reconciliation, treasury_identity

    assert reconciliation._effective_usdc_mint() == MAINNET_MINT
    assert reconciliation.MAINNET_USDC_MINT == MAINNET_MINT
    assert SolanaAdapter()._get_usdc_mint() == MAINNET_MINT
    assert treasury_identity._default_mint() == MAINNET_MINT


def test_all_mint_resolvers_agree_on_devnet(devnet_deployment):
    from finance.solana_adapter import SolanaAdapter
    from payment_service import reconciliation, treasury_identity

    assert reconciliation._effective_usdc_mint() == DEVNET_MINT
    assert SolanaAdapter()._get_usdc_mint() == DEVNET_MINT
    assert treasury_identity._default_mint() == DEVNET_MINT


def test_observer_reads_the_network_mint(monkeypatch, mainnet_deployment):
    """The keyless observer must query the mint that exists on the network."""
    from finance import observer

    seen = {}

    def _fake_rpc(url, method, params=None, timeout=8.0):
        if method == "getBalance":
            return {"ok": True, "result": {"value": 0}}
        if method == "getTokenAccountsByOwner":
            seen["mint"] = params[1]["mint"]
            return {"ok": True, "result": {"value": []}}
        return {"ok": False, "error": f"unexpected method {method}"}

    monkeypatch.setattr("chain.rpc.rpc_call", _fake_rpc)
    out = observer.read_devnet_balances(
        owner="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    )

    assert out["ok"] is True, out["error"]
    assert seen["mint"] == MAINNET_MINT
    assert out["usdc_mint"] == MAINNET_MINT


# ---------------------------------------------------------------------------
# 3. Read-only RPC policy
# ---------------------------------------------------------------------------

def test_devnet_rpc_always_allowed(devnet_deployment):
    assert_readonly_rpc_allowed(DEVNET_RPC)
    assert_readonly_rpc_allowed("http://127.0.0.1:8899")  # local validator
    assert_readonly_rpc_allowed("")


def test_mainnet_rpc_blocked_without_automaton_mode(devnet_deployment):
    from chain.rpc import _assert_rpc_safe

    with pytest.raises(NetworkPolicyError):
        assert_readonly_rpc_allowed(MAINNET_RPC)
    with pytest.raises(NetworkPolicyError):
        _assert_rpc_safe(MAINNET_RPC)
    # ...while a plain devnet URL still goes through untouched.
    assert _assert_rpc_safe(DEVNET_RPC) == DEVNET_RPC


def test_mainnet_rpc_allowed_only_on_allowlist(mainnet_deployment):
    from chain.rpc import _assert_rpc_safe

    assert_readonly_rpc_allowed(MAINNET_RPC)
    assert _assert_rpc_safe(MAINNET_RPC) == MAINNET_RPC
    with pytest.raises(NetworkPolicyError):
        assert_readonly_rpc_allowed(OTHER_MAINNET_RPC)
    with pytest.raises(NetworkPolicyError):
        _assert_rpc_safe(OTHER_MAINNET_RPC)


def test_reconciliation_guard_opens_only_in_automaton_mode(
    monkeypatch, devnet_deployment
):
    from payment_service.reconciliation import (
        ReconciliationError,
        _assert_devnet_rpc,
    )

    # Devnet-only deployment: Mainnet RPC is refused (fail-closed).
    with pytest.raises(ReconciliationError):
        _assert_devnet_rpc(MAINNET_RPC)

    # Automaton Mode + allowlisted endpoint: read-only reconciliation allowed.
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    _assert_devnet_rpc(MAINNET_RPC)

    # ...but an unknown Mainnet endpoint stays blocked.
    with pytest.raises(ReconciliationError):
        _assert_devnet_rpc(OTHER_MAINNET_RPC)


# ---------------------------------------------------------------------------
# 4. Payment instructions follow the configured network
# ---------------------------------------------------------------------------

def _instruction_fixture():
    return {"invoice_id": "inv_regression", "expected_amount_base_units": 1_000_000}


def test_payment_instructions_on_mainnet(mainnet_deployment):
    from payment_service.reconciliation import _build_payment_instructions

    pi = _build_payment_instructions(_instruction_fixture(), 1_000_000)
    assert pi["payment_network"] == "solana-mainnet"
    assert pi["expected_mint"] == MAINNET_MINT
    assert pi["payment_asset"] == "USDC"


def test_payment_instructions_on_devnet(devnet_deployment):
    from payment_service.reconciliation import _build_payment_instructions

    pi = _build_payment_instructions(_instruction_fixture(), 1_000_000)
    assert pi["payment_network"] == "solana-devnet"
    assert pi["expected_mint"] == DEVNET_MINT


def test_x402_network_label_follows_config(mainnet_deployment):
    import api.routes_x402 as x402

    assert x402.X402_NETWORK == "solana:mainnet"
    card = x402.build_agent_card()
    endpoint = next(
        s["endpoint"] for s in card["services"] if s["name"] == "agentWallet"
    )
    assert endpoint.startswith("solana:mainnet:")


# ---------------------------------------------------------------------------
# 5. Static guards: no module may re-implement the rule / hardcode a mint
# ---------------------------------------------------------------------------

def _source(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def test_production_modules_delegate_network_decisions():
    # The Mainnet mint literal lives ONLY in config.py + reconciliation.py
    # (+ the RPC allowlist); every other module must resolve it via config.
    for rel in (
        "finance/solana_adapter.py",
        "api/routes_status.py",
        "chain/rpc.py",
        "finance/observer.py",
        "payment_service/api.py",
        "payment_service/treasury_identity.py",
    ):
        assert MAINNET_MINT not in _source(rel), f"{rel} hardcodes the Mainnet mint"

    # ...and the devnet mint must not be hardcoded in the observability /
    # payment-API layers either.
    for rel in (
        "api/routes_status.py",
        "payment_service/api.py",
        "finance/observer.py",
    ):
        assert DEVNET_MINT not in _source(rel), f"{rel} hardcodes the devnet mint"

    assert "config.USDC_MINT" in _source("finance/solana_adapter.py")
    assert "config.IS_MAINNET" in _source("api/routes_status.py")
    assert "assert_readonly_rpc_allowed" in _source("chain/rpc.py")
    assert "config.USDC_MINT" in _source("finance/observer.py")
    assert "assert_readonly_rpc_allowed" in _source("payment_service/reconciliation.py")