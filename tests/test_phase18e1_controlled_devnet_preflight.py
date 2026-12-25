import os
import pytest
from config import config

WALLET_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "wallet.py")
SOLANA_ADAPTER_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "finance", "solana_adapter.py")
GUARDRAILS_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "guardrails.py")

def test_phase18e1_configuration_assertions():
    assert config.ALLOW_ONCHAIN_BROADCAST is False
    assert config.REQUIRE_HUMAN_APPROVAL is True
    assert config.NETWORK == "solana-devnet"
    assert "mainnet" not in config.SOLANA_RPC_URL.lower()

def test_phase18e1_sol_builder():
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    sol_builder = content.split("def build_sol_transfer_instructions")[1].split("def ")[0]
    assert "lamports <= 0" in sol_builder
    assert "isinstance(lamports, int)" in sol_builder
    assert "sign_transaction" not in sol_builder

def test_phase18e1_destination_required():
    # As part of the preflight, we verify the adapter will raise on invalid base58
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    sol_builder = content.split("def build_sol_transfer_instructions")[1].split("def ")[0]
    assert "Invalid recipient" in sol_builder
    assert "Pubkey.from_string(recipient)" in sol_builder

def test_phase18e1_no_signing_in_builder():
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    sol_builder = content.split("def build_sol_transfer_instructions")[1].split("def ")[0]
    assert "send_transaction" not in sol_builder
    assert "send_raw_transaction" not in sol_builder
