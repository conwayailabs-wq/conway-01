"""Regression: on a Mainnet deployment nothing signs with a LOCAL key.

Before this fix:
  * finance.signing.sign_for_operation signed with any non-remote key manager
    without approvals, policy or limits (the remote-only checks were skipped);
  * SolanaAdapter / own_token picked the local DevnetEphemeralKeyManager unless
    NETWORK was the exact string "solana-mainnet" (e.g. NETWORK=mainnet, or a
    devnet label with a mainnet RPC URL, used the local key);
  * chain.devnet_tx accepted Mainnet in Automaton Mode and signed locally.

Hermetic: fake key managers, synthetic transactions, no network, no real key.
"""
import pytest
from solders.hash import Hash
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

from config import config

MAINNET_SHAPES = [
    ("solana-mainnet", "https://api.mainnet-beta.solana.com"),
    ("mainnet", "https://api.devnet.solana.com"),                     # label only
    ("solana-devnet", "https://api.mainnet-beta.solana.com"),         # RPC only
]


class _LocalKM:
    """Any local key manager (never the RemoteSignerClient)."""

    def __init__(self):
        self.kp = Keypair()
        self.calls = 0

    def get_public_key(self):
        return str(self.kp.pubkey())

    def sign_transaction(self, tx_bytes):
        self.calls += 1
        tx = VersionedTransaction.from_bytes(tx_bytes)
        return bytes(VersionedTransaction(tx.message, [self.kp]))


def _tx(km):
    ix = transfer(TransferParams(from_pubkey=km.kp.pubkey(), to_pubkey=Pubkey.new_unique(), lamports=1))
    msg = Message.new_with_blockhash([ix], km.kp.pubkey(), Hash.new_unique())
    return bytes(VersionedTransaction.populate(msg, [Signature.default()]))


@pytest.mark.parametrize("network,rpc", MAINNET_SHAPES)
def test_sign_for_operation_refuses_a_local_key_on_mainnet(monkeypatch, network, rpc):
    from finance.signing import SigningRefused, operation_state, sign_for_operation

    monkeypatch.setattr(config, "NETWORK", network)
    monkeypatch.setattr(config, "SOLANA_RPC_URL", rpc)
    km = _LocalKM()
    op = f"op_local_{network}_{rpc[-12:]}"
    with pytest.raises(SigningRefused, match="remote signer"):
        sign_for_operation(km, _tx(km), operation_type="transfer", operation_id=op)
    assert km.calls == 0
    assert operation_state(op) is None          # refused before any state was recorded


def test_sign_for_operation_still_signs_locally_on_devnet(monkeypatch):
    from finance.signing import operation_state, sign_for_operation

    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com")
    km = _LocalKM()
    sign_for_operation(km, _tx(km), operation_type="transfer", operation_id="op_local_devnet_ok")
    assert km.calls == 1 and operation_state("op_local_devnet_ok") == "SIGNED"


@pytest.mark.parametrize("network,rpc", MAINNET_SHAPES)
def test_devnet_key_manager_refuses_to_sign_on_mainnet(monkeypatch, network, rpc):
    from security.kms import DevnetEphemeralKeyManager

    monkeypatch.setattr(config, "NETWORK", network)
    monkeypatch.setattr(config, "SOLANA_RPC_URL", rpc)
    km = DevnetEphemeralKeyManager.__new__(DevnetEphemeralKeyManager)   # no key file needed
    km._keypair = Keypair()
    with pytest.raises(RuntimeError, match="deployment is Mainnet"):
        km.sign_transaction(b"never-decoded")


@pytest.mark.parametrize("network,rpc", MAINNET_SHAPES)
def test_adapter_and_own_token_pick_the_remote_signer_on_any_mainnet_shape(monkeypatch, network, rpc):
    import security.remote_signer as rs
    from agent_core import own_token
    from finance.solana_adapter import SolanaAdapter

    sentinel = object()
    monkeypatch.setattr(config, "NETWORK", network)
    monkeypatch.setattr(config, "SOLANA_RPC_URL", rpc)
    monkeypatch.setattr(rs, "get_mainnet_signer", lambda: sentinel)
    adapter = SolanaAdapter.__new__(SolanaAdapter)
    adapter._network, adapter._key_manager = network, None
    assert adapter._get_key_manager() is sentinel
    assert own_token._get_key_manager() is sentinel


@pytest.mark.parametrize("network,rpc", MAINNET_SHAPES)
def test_devnet_tx_refuses_mainnet_even_in_automaton_mode(monkeypatch, network, rpc):
    from chain import devnet_tx

    monkeypatch.setattr(config, "NETWORK", network)
    monkeypatch.setattr(config, "SOLANA_RPC_URL", rpc)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    with pytest.raises(Exception, match="devnet-only"):
        devnet_tx._require_devnet()
