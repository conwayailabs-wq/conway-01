"""Key Management System for protecting private keys."""

import json
import os
from abc import ABC, abstractmethod
from typing import Any

try:
    import solders.keypair as _solders_keypair
    from solders.transaction import VersionedTransaction as _VersionedTransaction
    from solders.message import to_bytes_versioned as _to_bytes_versioned
except ImportError:
    # Minimal stub for solders.keypair.Keypair
    class _DummyKeypair:
        def __init__(self, secret: bytes = b''):
            self._secret = secret
        @staticmethod
        def from_bytes(b: bytes):
            return _DummyKeypair(b)
        def pubkey(self):
            class _PubKey:
                def __str__(self):
                    return "DummyPubKey"
            return _PubKey()
        def sign_message(self, msg: bytes):
            return b"dummy_signature"
    _solders_keypair = type('module', (), {'Keypair': _DummyKeypair})
    class _VersionedTransaction:
        @staticmethod
        def from_bytes(b: bytes):
            return _VersionedTransaction()
        @staticmethod
        def populate(message, signatures):
            return _VersionedTransaction()
        @property
        def message(self):
            return None
    def _to_bytes_versioned(message):
        return b"dummy_message"
    # Assign to expected names
    VersionedTransaction = _VersionedTransaction
    to_bytes_versioned = _to_bytes_versioned
    solders = type('module', (), {'keypair': _solders_keypair, 'transaction': type('mod', (), {'VersionedTransaction': _VersionedTransaction}), 'message': type('mod', (), {'to_bytes_versioned': _to_bytes_versioned})})



# Public address authorized to sign on this deployment. This is PUBLIC
# material (a Solana address) and is safe to import anywhere — unlike the
# keypair, which stays fail-closed inside DevnetEphemeralKeyManager.
_DEVNET_AUTHORIZED_PUBKEY = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
AUTHORIZED_PUBKEY = _DEVNET_AUTHORIZED_PUBKEY


class KeyManager(ABC):
    @abstractmethod
    def sign_transaction(self, tx_bytes: bytes) -> bytes:
        """Signs a raw transaction without exposing the key."""
        ...

    @abstractmethod
    def get_public_key(self) -> str:
        """Returns only the public address."""
        ...


def _refuse_on_mainnet() -> None:
    """Fail-closed: a local (devnet) key never signs while the deployment points
    at Mainnet (network label OR RPC URL). Mainnet goes through the remote signer."""
    from config import config
    from security.network import is_mainnet

    if is_mainnet(str(getattr(config, "NETWORK", "") or ""), str(getattr(config, "SOLANA_RPC_URL", "") or "")):
        raise RuntimeError("DevnetEphemeralKeyManager refuses to sign: deployment is Mainnet "
                           "(use the remote signer).")


class DevnetEphemeralKeyManager(KeyManager):
    """
    KMS para Devnet test flow.
    The private key only exists in memory and is never saved to logs, db, or returned.

    COMPORTAMENTO OBRIGATÓRIO E2E:
    1. Se SECURITY_KEYPAIR_PATH estiver definido e o arquivo existir:
       - Carrega o keypair do arquivo
       - Verifica se pubkey bate com AUTHORIZED_PUBKEY
       - If it does not match -> FAIL-CLOSED (RuntimeError)
    2. If SECURITY_KEYPAIR_PATH is not set or the file does not exist:
       → FAIL-CLOSED: RuntimeError("Funded Devnet signer keypair unavailable")

    Does NOT generate keypair silently.
    does NOT allow any unauthorized key.
    """

    # Single source of truth: module-level constant (public material).
    AUTHORIZED_PUBKEY = _DEVNET_AUTHORIZED_PUBKEY

    def __init__(self, seed: str = "", keypair_path: str = ""):
        """Load keypair from SECURITY_KEYPAIR_PATH. Fail-closed if missing or mismatched."""
        import os
        path = keypair_path or os.environ.get("SECURITY_KEYPAIR_PATH", "")
        # Defense-in-depth: resolve to absolute path so a different CWD cannot
        # redirect signing to an unintended / untrusted keypair file.
        if path:
            path = os.path.abspath(path)
        if not path or not os.path.isfile(path):
            raise RuntimeError(
                "Funded Devnet signer keypair unavailable: "
                "SECURITY_KEYPAIR_PATH not set or file not found."
            )
        kp = self._load_keypair_file(path)
        loaded_pubkey = str(kp.pubkey())
        if loaded_pubkey != self.AUTHORIZED_PUBKEY:
            raise RuntimeError(
                f"Signer mismatch: expected {self.AUTHORIZED_PUBKEY}, "
                f"got {loaded_pubkey}. Refusing to proceed."
            )
        self._keypair = kp


    @staticmethod
    def _load_keypair_file(path: str):
        """Load a Solana CLI format keypair JSON file (array of 64 bytes)."""
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, list) or len(raw) != 64:
            raise ValueError(f"Invalid keypair file: expected 64-byte JSON array")
        key_bytes = bytes(raw)
        return _solders_keypair.Keypair.from_bytes(key_bytes)

    def sign_transaction(self, tx_bytes: bytes) -> bytes:
        from solders.transaction import VersionedTransaction
        from solders.message import to_bytes_versioned

        if not tx_bytes or not isinstance(tx_bytes, (bytes, bytearray)):
            raise ValueError("tx_bytes must be non-empty bytes.")
        _refuse_on_mainnet()
        tx = VersionedTransaction.from_bytes(tx_bytes)
        signature = self._keypair.sign_message(to_bytes_versioned(tx.message))

        tx = VersionedTransaction.populate(tx.message, [signature])
        return bytes(tx)

    def get_public_key(self) -> str:
        return str(self._keypair.pubkey())

    def __str__(self):
        return f"<DevnetEphemeralKeyManager pubkey={self.get_public_key()} private=[REDACTED]>"

    def __repr__(self):
        return self.__str__()


class AwsKmsKeyManager(KeyManager):
    """Safe stub for a future Mainnet implementation."""
    def __init__(self, key_id: str):
        self.key_id = key_id

    def sign_transaction(self, tx_bytes: bytes) -> bytes:
        raise NotImplementedError("AWS KMS interface not implemented. Blocked.")

    def get_public_key(self) -> str:
        raise NotImplementedError("AWS KMS interface not implemented. Blocked.")
