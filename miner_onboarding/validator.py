"""
miner_onboarding/validator.py
=============================
Rigorous validation of Monero addresses (Mainnet & Stagenet) and Solana public keys.
Prevents malformed or malicious inputs during machine onboarding.
"""
from __future__ import annotations

import re

try:
    import base58
    def _b58decode(v: str) -> bytes:
        return base58.b58decode(v)
except ImportError:
    _B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    _B58_MAP = {c: i for i, c in enumerate(_B58_ALPHABET)}

    def _b58decode(v: str) -> bytes:
        for c in v:
            if c not in _B58_MAP:
                raise ValueError(f"Invalid Base58 character: {c}")
        num = 0
        for c in v:
            num = num * 58 + _B58_MAP[c]
        b = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
        pad = 0
        for c in v:
            if c == '1':
                pad += 1
            else:
                break
        return b"\x00" * pad + b


# Monero uses a custom Base58 alphabet (same chars as Bitcoin Base58, but block-based)
MONERO_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

# Standard Monero Mainnet addresses start with 4 (primary) or 8 (subaddress), length 95.
# Integrated addresses start with 4, length 106.
# Stagenet addresses start with 5 (primary) or 7 (subaddress), length 95.
MONERO_REGEX_MAINNET = re.compile(r"^[48][1-9A-HJ-NP-Za-km-z]{94}$")
MONERO_REGEX_INTEGRATED = re.compile(r"^4[1-9A-HJ-NP-Za-km-z]{105}$")
MONERO_REGEX_STAGENET = re.compile(r"^[57][1-9A-HJ-NP-Za-km-z]{94}$")


def validate_monero_address(address: str, allow_stagenet: bool = True) -> tuple[bool, str]:
    """Validates Monero address format and character set."""
    if not isinstance(address, str):
        return False, "Endereço deve ser string"
    address = address.strip()
    if len(address) not in (95, 106):
        return False, f"Comprimento inválido para endereço Monero: {len(address)} caracteres (esperado 95 ou 106)"

    # Verify all characters belong to Base58 alphabet
    if not all(c in MONERO_BASE58_ALPHABET for c in address):
        return False, "Endereço contém caracteres inválidos fora do alfabeto Base58"

    if MONERO_REGEX_MAINNET.match(address):
        return True, "mainnet_standard"
    if MONERO_REGEX_INTEGRATED.match(address):
        return True, "mainnet_integrated"
    if allow_stagenet and MONERO_REGEX_STAGENET.match(address):
        return True, "stagenet_standard"

    return False, "Prefixo de rede ou formato Monero inválido"


def validate_solana_address(address: str) -> tuple[bool, str]:
    """Validates Solana Ed25519 public key (Base58, 32 bytes)."""
    if not isinstance(address, str):
        return False, "Endereço Solana deve ser string"
    address = address.strip()
    if not (43 <= len(address) <= 44):
        return False, f"Comprimento inválido para chave pública Solana: {len(address)} caracteres"

    try:
        decoded = _b58decode(address)
        if len(decoded) != 32:
            return False, f"Tamanho decodificado inválido: {len(decoded)} bytes (esperado 32 bytes)"
        return True, "solana_ed25519_valid"
    except Exception as e:
        return False, f"Falha na decodificação Base58 Solana: {e}"

