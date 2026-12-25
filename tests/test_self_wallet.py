"""Phase SELF-WALLET tests — the agent generates its own wallet.

No network access: everything runs against the hermetic test DB + tmp dir.
"""
import base64

import pytest

from agent_core.self_wallet import (
    _KV_KEY,
    ensure_self_wallet,
    get_self_wallet_pubkey,
)


def test_generates_key_once_and_never_overwrites(tmp_path, monkeypatch):
    key_path = tmp_path / "agent_wallet.key"

    first = ensure_self_wallet("conway-01", key_path=str(key_path))
    assert first["created"] is True
    assert first["pubkey"]
    assert first["key_path"] == str(key_path)
    assert key_path.exists()

    raw = base64.b64decode(key_path.read_bytes().strip())
    assert len(raw) == 64  # full keypair

    # Second call: idempotent — same pubkey, created=False, file untouched.
    mtime_before = key_path.stat().st_mtime_ns
    second = ensure_self_wallet("conway-01", key_path=str(key_path))
    assert second["created"] is False
    assert second["pubkey"] == first["pubkey"]
    assert key_path.stat().st_mtime_ns == mtime_before

    # KV mirrors the pubkey.
    assert get_self_wallet_pubkey() == first["pubkey"]


def test_registers_primary_wallet_in_registry(tmp_path):
    out = ensure_self_wallet(
        "conway-01", key_path=str(tmp_path / "w.key")
    )
    from security.wallet_registry import get_primary_wallet

    primary = get_primary_wallet("conway-01")
    assert primary is not None
    assert primary["public_key"] == out["pubkey"]
    assert primary["label"] == "self-owned"


def test_corrupt_existing_file_never_overwritten(tmp_path):
    key_path = tmp_path / "agent_wallet.key"
    key_path.write_bytes(b"not-a-valid-keypair")

    with pytest.raises(ValueError, match="unreadable/corrupt"):
        ensure_self_wallet("conway-01", key_path=str(key_path))

    # Content untouched.
    assert key_path.read_bytes() == b"not-a-valid-keypair"


def test_kv_mismatch_logs_and_file_wins(tmp_path, monkeypatch):
    """Outside the sandbox profile the key file is the signing material: it wins."""
    monkeypatch.setattr("config.sandbox_profile_active", lambda: False)
    from database import autonomy_kv_set

    out1 = ensure_self_wallet("conway-01", key_path=str(tmp_path / "w1.key"))
    # Simulate a stale KV entry disagreeing with the key file.
    autonomy_kv_set(_KV_KEY, "StalePubkey11111111111111111111111111111111")

    out2 = ensure_self_wallet("conway-01", key_path=str(tmp_path / "w1.key"))
    assert out2["pubkey"] == out1["pubkey"]
    assert get_self_wallet_pubkey() == out1["pubkey"]
