"""scripts/rotate_local_tokens.py — tested on FAKE files only (never the real .secrets)."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def rot(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rotate_local_tokens_ut", ROOT / "scripts" / "rotate_local_tokens.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    env = tmp_path / ".env"
    env.write_bytes(b"# comment\r\nA=1\r\nOPERATOR_TOKEN=old-op-value-123456\r\nDEV_RESET_TOKEN=old-dev-value-123456\r\n"  # secret-scan: allow (synthetic test values)
                    b"MAINNET_SIGNER_TOKEN=old-signer-value-1234\r\nB=2\r\n")  # secret-scan: allow (synthetic test values)
    sig = tmp_path / "signer_auth_token"
    sig.write_bytes(b"old-signer-value-1234")
    monkeypatch.setattr(mod, "ENV", env)
    monkeypatch.setattr(mod, "OLDREG", tmp_path / "old.json")
    monkeypatch.setattr(mod, "NEWREG", tmp_path / "cur.json")
    monkeypatch.setattr(mod, "SIGNER_FILE", sig)
    return mod, env, sig, tmp_path


def _vals(env: Path):
    out = {}
    for line in env.read_bytes().decode().split("\r\n"):
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v
    return out


def test_rotates_only_named_keys_and_preserves_the_rest(rot, capsys):
    mod, env, sig, tmp = rot
    before = env.read_bytes()
    assert mod.main(["OPERATOR_TOKEN", "DEV_RESET_TOKEN"]) == 0
    after = env.read_bytes()
    v = _vals(env)
    assert v["A"] == "1" and v["B"] == "2" and after.startswith(b"# comment\r\n")
    assert v["MAINNET_SIGNER_TOKEN"] == "old-signer-value-1234"  # untouched
    assert v["OPERATOR_TOKEN"] != "old-op-value-123456" and v["DEV_RESET_TOKEN"] != "old-dev-value-123456"
    assert v["OPERATOR_TOKEN"] != v["DEV_RESET_TOKEN"] and len(v["OPERATOR_TOKEN"]) == 64
    assert after.count(b"\r\n") == before.count(b"\r\n")
    out = capsys.readouterr().out
    assert "OPERATOR_TOKEN: NEW" in out and "DEV_RESET_TOKEN: NEW" in out
    for secret in (v["OPERATOR_TOKEN"], v["DEV_RESET_TOKEN"]):
        assert secret not in out and secret[:8] not in out
    old = json.loads((tmp / "old.json").read_text())["hashes"]
    assert hashlib.sha256(b"old-op-value-123456").hexdigest() in old["OPERATOR_TOKEN"]
    assert "old-op-value" not in (tmp / "old.json").read_text()  # hashes only


def test_signer_rotation_keeps_file_and_env_equal(rot, capsys):
    mod, env, sig, tmp = rot
    assert mod.main(["--signer"]) == 0
    v = _vals(env)
    assert sig.read_text() == v["MAINNET_SIGNER_TOKEN"] != "old-signer-value-1234"
    out = capsys.readouterr().out
    assert "MATCH" in out and v["MAINNET_SIGNER_TOKEN"] not in out


def test_refuses_unknown_keys(rot):
    mod, env, *_ = rot
    before = env.read_bytes()
    assert mod.main(["TWITTER_API_KEY"]) == 2
    assert env.read_bytes() == before
