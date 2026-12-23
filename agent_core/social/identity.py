"""Row 22 - the agent's SOCIAL identity.

A dedicated Ed25519 key that only signs relay poll requests. It holds no
funds and is never the treasury / self-wallet / remote-signer key, so a leak
can at most impersonate the agent on the relay (rotate the file).

File format: one line, base64 of the 32-byte Ed25519 seed. A 64-byte Solana
wallet keypair (the self-wallet / signer format) is refused by length.
"""
from __future__ import annotations

import base64
import binascii
import os
from typing import Optional

import base58
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from config import config

SEED_BYTES = 32
PUBKEY_BYTES = 32
SIGNATURE_BYTES = 64


class SocialIdentityError(RuntimeError):
    """The social key is missing, malformed, or collides with a treasury key."""


def decode_pubkey(value: str) -> bytes:
    """base58 Ed25519 public key -> 32 raw bytes, ValueError otherwise."""
    if not isinstance(value, str) or not 32 <= len(value) <= 44:
        raise ValueError("pubkey must be a base58 string")
    raw = base58.b58decode(value)
    if len(raw) != PUBKEY_BYTES:
        raise ValueError("pubkey must decode to 32 bytes")
    return raw


def verify_signature(pubkey_b58: str, data: bytes, signature_b58: str) -> bool:
    """Local Ed25519 verification. Any malformed input is a failed check."""
    try:
        public = Ed25519PublicKey.from_public_bytes(decode_pubkey(pubkey_b58))
        if not isinstance(signature_b58, str) or len(signature_b58) > 100:
            return False
        sig = base58.b58decode(signature_b58)
        if len(sig) != SIGNATURE_BYTES:
            return False
        public.verify(sig, data)
        return True
    except (InvalidSignature, ValueError):
        return False


class SocialIdentity:
    def __init__(self, seed: bytes):
        if len(seed) != SEED_BYTES:
            raise SocialIdentityError("social key must be a 32-byte Ed25519 seed")
        self._key = Ed25519PrivateKey.from_private_bytes(seed)
        raw = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.pubkey = base58.b58encode(raw).decode("ascii")

    def sign(self, data: bytes) -> str:
        return base58.b58encode(self._key.sign(data)).decode("ascii")

    def __repr__(self) -> str:
        return f"SocialIdentity(pubkey={self.pubkey})"


def _norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _treasury_key_paths() -> set:
    paths = (
        os.getenv("SIGNER_KEY_FILE", ""),
        os.getenv("CONWAY_SELF_WALLET_KEY", ""),
        os.path.join(".secrets", "agent_wallet.key"),
        r"C:\conway-secrets\signer.key",
    )
    return {_norm(p) for p in paths if p}


def _refuse_treasury_path(path: str) -> None:
    if _norm(path) in _treasury_key_paths():
        raise SocialIdentityError("social key path is a treasury/self-wallet/signer key path")


def _treasury_pubkeys() -> set:
    keys = {(getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()}
    try:
        from database import autonomy_kv_get

        keys.add((autonomy_kv_get("self_wallet_pubkey") or "").strip())
    except Exception:  # noqa: BLE001 - no DB: the signer pubkey check still applies
        pass
    keys.discard("")
    return keys


def generate_social_key(path: str) -> str:
    """Create a NEW social key file (never overwrites) and return its pubkey."""
    _refuse_treasury_path(path)
    seed = os.urandom(SEED_BYTES)
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)  # FileExistsError if it already exists
    with os.fdopen(fd, "wb") as fh:
        fh.write(base64.b64encode(seed) + b"\n")
    return SocialIdentity(seed).pubkey


def load_social_identity(path: Optional[str] = None) -> SocialIdentity:
    path = path or config.SOCIAL_KEY_PATH
    _refuse_treasury_path(path)
    try:
        with open(path, "rb") as fh:
            seed = base64.b64decode(fh.read().strip(), validate=True)
    except FileNotFoundError as exc:
        raise SocialIdentityError(
            "social key missing; the operator creates it with scripts/social_keygen.py"
        ) from exc
    except (OSError, binascii.Error) as exc:
        raise SocialIdentityError("social key unreadable or not base64") from exc
    if len(seed) != SEED_BYTES:
        raise SocialIdentityError(
            "social key must be a 32-byte Ed25519 seed (a 64-byte wallet keypair is refused)"
        )
    identity = SocialIdentity(seed)
    if identity.pubkey in _treasury_pubkeys():
        raise SocialIdentityError("social key equals a treasury/self-wallet pubkey")
    return identity
