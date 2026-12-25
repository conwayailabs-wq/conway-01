"""Tests for SPL USDC transfer architecture, ATA derivation, signer validation, and broadcast guard."""

import os
import struct
import json
from unittest.mock import patch, mock_open

import pytest

# Ensure test environment
os.environ.setdefault("SIMULATION_MODE", "false")
os.environ.setdefault("NETWORK", "solana-devnet")
os.environ.setdefault("SOLANA_RPC_URL", "https://api.devnet.solana.com")
os.environ.setdefault("FINANCE_BACKEND", "solana_adapter")
os.environ.setdefault("ALLOW_ONCHAIN_BROADCAST", "false")  # dry-run only

from solders.pubkey import Pubkey
from solders.keypair import Keypair

from finance.solana_adapter import (
    SolanaAdapter,
    SolanaAdapterError,
    get_associated_token_address,
    build_transfer_checked_instruction,
    build_create_ata_instruction,
    DEVNET_USDC_MINT,
    TOKEN_PROGRAM_ID,
    ASSOCIATED_TOKEN_PROGRAM_ID,
    USDC_DECIMALS,
)
from chain.broadcast import confirm_transfer
from config import config

# The authorized public key
AUTHORIZED_PUBKEY = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"

# We need a valid keypair bytes for the authorized pubkey to mock it in tests.
# Generating a random one and overriding the AUTHORIZED_PUBKEY just for tests, 
# OR we mock the keypair loading completely.
# Let's mock the Keypair itself so we can force it to have the authorized pubkey.

@pytest.fixture
def mock_authorized_keypair():
    # We create a random keypair and mock its pubkey to return the authorized one
    kp = Keypair()
    with patch("solders.keypair.Keypair.pubkey", return_value=Pubkey.from_string(AUTHORIZED_PUBKEY)):
        with patch("security.kms.DevnetEphemeralKeyManager._load_keypair_file", return_value=kp):
            yield kp

@pytest.fixture
def mock_security_env(monkeypatch):
    monkeypatch.setenv("SECURITY_KEYPAIR_PATH", "/fake/path/id.json")
    with patch("os.path.isfile", return_value=True):
        yield

# ── ATA Derivation ──

def test_ata_derivation_is_deterministic():
    """Same owner + mint must always produce the same ATA."""
    owner = Pubkey.from_string("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")
    mint = Pubkey.from_string(DEVNET_USDC_MINT)
    ata1 = get_associated_token_address(owner, mint)
    ata2 = get_associated_token_address(owner, mint)
    assert ata1 == ata2
    assert ata1 != owner
    assert ata1 != mint

def test_different_owners_produce_different_atas():
    """Different owners must produce different ATAs for the same mint."""
    mint = Pubkey.from_string(DEVNET_USDC_MINT)
    owner_a = Pubkey.from_string("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")
    owner_b = Pubkey.from_string("11111111111111111111111111111112")
    ata_a = get_associated_token_address(owner_a, mint)
    ata_b = get_associated_token_address(owner_b, mint)
    assert ata_a != ata_b

# ── SPL Token Instruction ──

def test_transfer_checked_instruction_format():
    """TransferChecked instruction must use program index 12 with correct layout."""
    source_ata = Pubkey.from_string("11111111111111111111111111111112")
    mint = Pubkey.from_string(DEVNET_USDC_MINT)
    dest_ata = Pubkey.from_string("11111111111111111111111111111113")
    owner = Pubkey.from_string("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")

    ix = build_transfer_checked_instruction(source_ata, mint, dest_ata, owner, 10_000, 6)
    assert ix.program_id == TOKEN_PROGRAM_ID
    assert len(ix.data) == 10
    tag, amount, decimals = struct.unpack("<BQB", ix.data)
    assert tag == 12
    assert amount == 10_000
    assert decimals == 6

def test_system_program_transfer_not_used_for_usdc(mock_security_env, mock_authorized_keypair):
    """The SolanaAdapter must NOT use system_program.transfer for USDC."""
    adapter = SolanaAdapter()
    meta = adapter.build_spl_transfer_instructions(
        10_000, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    )
    ix = meta["transfer_ix"]
    system_program = Pubkey.from_string("11111111111111111111111111111111")
    assert ix.program_id != system_program
    assert ix.program_id == TOKEN_PROGRAM_ID

# ── Base Units / Decimals ──

def test_usdc_decimals_are_6():
    """USDC on Solana must have 6 decimals."""
    assert USDC_DECIMALS == 6

def test_amount_base_units_calculation():
    """0.01 USDC must equal exactly 10_000 base units."""
    amount_usdc = 0.01
    base_units = int(round(amount_usdc * 10 ** USDC_DECIMALS))
    assert base_units == 10_000

def test_zero_amount_rejected(mock_security_env, mock_authorized_keypair):
    """Zero or negative amounts must be rejected."""
    adapter = SolanaAdapter()
    with pytest.raises(SolanaAdapterError, match="greater than 0"):
        adapter.build_spl_transfer_instructions(0, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")

# ── Signer Validation ──

def test_signer_missing(monkeypatch):
    """If SECURITY_KEYPAIR_PATH is missing, it must FAIL-CLOSED."""
    monkeypatch.delenv("SECURITY_KEYPAIR_PATH", raising=False)
    adapter = SolanaAdapter()
    with pytest.raises(RuntimeError, match="Funded Devnet signer keypair unavailable"):
        _ = adapter.key_manager  # Force lazy KMS initialization

def test_signer_mismatch(mock_security_env):
    """If the loaded keypair does not match AUTHORIZED_PUBKEY, it must FAIL-CLOSED."""
    kp = Keypair()  # Random keypair — pubkey will NOT match AUTHORIZED_PUBKEY
    with patch("security.kms.DevnetEphemeralKeyManager._load_keypair_file", return_value=kp):
        adapter = SolanaAdapter()
        with pytest.raises(RuntimeError, match="Signer mismatch: expected"):
            _ = adapter.key_manager  # Force lazy KMS initialization

def test_signer_correct(mock_security_env, mock_authorized_keypair):
    """If the loaded keypair matches, it PASSES."""
    adapter = SolanaAdapter()
    assert adapter.key_manager.get_public_key() == AUTHORIZED_PUBKEY

def test_private_key_never_exposed_in_describe(mock_security_env, mock_authorized_keypair):
    """The describe() output must NOT contain any private key material."""
    adapter = SolanaAdapter()
    desc = adapter.describe()
    desc_str = str(desc).lower()
    assert "private" not in desc_str or "private=[redacted]" in desc_str or "private_key" not in desc_str
    assert "secret" not in desc_str
    assert "pubkey" in desc

# ── Network Lock ──

@pytest.mark.security_network
def test_mainnet_blocked_in_adapter(mock_security_env, mock_authorized_keypair, monkeypatch):
    """SolanaAdapter must refuse if NETWORK is not solana-devnet."""
    adapter = SolanaAdapter()
    monkeypatch.setenv("NETWORK", "solana-mainnet")
    
    # We must patch config itself since it was already imported
    with patch("config.config.NETWORK", "solana-mainnet"):
        with pytest.raises(SolanaAdapterError, match="solana-devnet"):
            adapter.build_spl_transfer_instructions(
                10_000, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
            )

@pytest.mark.security_network
def test_mainnet_blocked_in_broadcast_guard(mock_security_env, mock_authorized_keypair, monkeypatch):
    """broadcast.confirm_transfer must refuse Mainnet even with real adapter."""
    monkeypatch.setenv("NETWORK", "solana-mainnet")
    monkeypatch.setenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setenv("SIMULATION_MODE", "false")
    monkeypatch.setenv("ALLOW_ONCHAIN_BROADCAST", "true")
    
    # Patch config directly
    with patch("config.config.NETWORK", "solana-mainnet"):
        with patch("config.config.SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"):
            with patch("config.config.SIMULATION_MODE", False):
                with patch("config.config.ALLOW_ONCHAIN_BROADCAST", True):
                    with pytest.raises(Exception):
                        confirm_transfer(0.01, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")

# ── Mint Validation ──

def test_correct_usdc_devnet_mint():
    """The adapter must use the correct USDC Devnet mint."""
    assert DEVNET_USDC_MINT == "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"

def test_build_instructions_uses_correct_mint(mock_security_env, mock_authorized_keypair):
    """Built instructions must reference the correct USDC mint."""
    adapter = SolanaAdapter()
    meta = adapter.build_spl_transfer_instructions(
        10_000, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    )
    assert meta["mint"] == DEVNET_USDC_MINT
    assert meta["decimals"] == 6

# ── Invalid Recipient ──

def test_invalid_recipient_rejected(mock_security_env, mock_authorized_keypair):
    """Non-Base58 recipients must be rejected."""
    adapter = SolanaAdapter()
    with pytest.raises(SolanaAdapterError, match="Invalid recipient"):
        adapter.build_spl_transfer_instructions(10_000, "not-a-valid-base58-address!!!")
