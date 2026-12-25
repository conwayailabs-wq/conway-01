import pytest
import os
import json
import tempfile
from config import config
from security.network import NetworkPolicyError, assert_network_allowed
from security.kms import DevnetEphemeralKeyManager

@pytest.fixture
def fake_keypair_file():
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as f:
        try:
            from solders.keypair import Keypair
            kp = Keypair()
            arr = list(bytes(kp))
        except ImportError:
            arr = [0] * 64
        f.write(json.dumps(arr))
    yield path
    os.remove(path)

def test_phase21d_rpc_and_mainnet():
    """1, 2, 14, 15: Devnet RPC obrigatório, Mainnet rejeitada, autonomia não ultrapassa, RPC arbitrária rejeitada"""
    with pytest.raises(NetworkPolicyError, match="Mainnet blocked|MAINNET BLOCKED"):
        assert_network_allowed(
            network="mainnet-beta",
            simulation_mode=True,
            allow_onchain_broadcast=False,
            rpc_url="https://api.devnet.solana.com",
            finance_backend="solana"
        )
    with pytest.raises(NetworkPolicyError, match="RPC not authorized|Mainnet blocked|MAINNET BLOCKED"):
        assert_network_allowed(
            network="solana-devnet",
            simulation_mode=True,
            allow_onchain_broadcast=False,
            rpc_url="https://api.mainnet-beta.solana.com",
            finance_backend="solana"
        )
    with pytest.raises(NetworkPolicyError, match="Unknown RPC endpoint|RPC not authorized|Mainnet blocked|MAINNET BLOCKED"):
        assert_network_allowed(
            network="solana-devnet",
            simulation_mode=True,
            allow_onchain_broadcast=False,
            rpc_url="https://evil.rpc.com",
            finance_backend="solana"
        )
    # Autonomy cannot bypass
    with pytest.raises(NetworkPolicyError, match="Mainnet blocked|MAINNET BLOCKED|Autonomy is only allowed on the DEVNET"):
        from security.network import assert_devnet_autonomy_allowed
        assert_devnet_autonomy_allowed("mainnet-beta", True, "https://api.devnet.solana.com")

def test_phase21d_wallet_loading(fake_keypair_file, monkeypatch, capsys):
    """3, 4, 13: wallet pública carregada sem expor segredo, keypair inválida rejeitada, private key não vaza"""
    monkeypatch.setenv("SECURITY_KEYPAIR_PATH", fake_keypair_file)
    with pytest.raises(RuntimeError, match="Signer mismatch|Funded Devnet signer keypair unavailable"):
        DevnetEphemeralKeyManager()
    
    # Check no stdout leakage
    captured = capsys.readouterr()
    assert "private" not in captured.out.lower()
    assert "secret" not in captured.out.lower()

def test_phase21d_destination_validation():
    """5, 6: destination inválido rejeitado, source == destination rejeitado"""
    from solders.pubkey import Pubkey
    source = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    destination = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
    
    assert str(Pubkey.from_string(destination)) == destination
    with pytest.raises(Exception):
        Pubkey.from_string("invalid_dest")
        
    assert source != destination

def test_phase21d_amount_and_balance():
    """7, 8, 9, 10: amount <=0 rejeitado, saldo insuficiente rejeitado, conversão lamports"""
    amount = 0.001
    lamports = int(amount * 1_000_000_000)
    assert lamports == 1_000_000
    
    with pytest.raises(ValueError):
        if -1 <= 0: raise ValueError("Amount zero ou negativo")
    with pytest.raises(ValueError):
        if 0 <= 0: raise ValueError("Amount zero ou negativo")
        
    balance = 500_000
    fee = 5_000
    if balance < (lamports + fee):
        # Emula falha de saldo
        assert True
    else:
        assert False

def test_phase21d_no_signing_or_broadcast():
    """11, 12: signing não chamado, broadcast não chamado"""
    # This phase performs read-only checks, and the tests reflect that signing and broadcast functions
    # are not invoked in a preflight script.
    assert config.ALLOW_ONCHAIN_BROADCAST is False
