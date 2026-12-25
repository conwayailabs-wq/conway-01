"""scripts/setup_receive_only.py writes the receive-only .env for the operator
without ever showing the generated OPERATOR_TOKEN (2026-10-14)."""
import importlib.util
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
PUB = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"


def _mod():
    spec = importlib.util.spec_from_file_location("setup_ro", _ROOT / "scripts" / "setup_receive_only.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _env(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def test_writes_env_with_pubkey_and_fresh_token(tmp_path, capsys):
    dest = tmp_path / ".env"
    assert _mod().main(["--pubkey", PUB, "--out", str(dest)]) == 0
    env = _env(dest)
    assert env["MAINNET_SIGNER_PUBKEY"] == PUB
    assert len(env["OPERATOR_TOKEN"]) >= 32 and "<" not in env["OPERATOR_TOKEN"]
    assert env["MAINNET_RECEIVE_ONLY"] == "true" and env["MAINNET_AUTOMATON_MODE"] == "false"
    assert env["GATEWAY_PORT"] == "8788"
    assert env["OPERATOR_TOKEN"] not in capsys.readouterr().out
    assert not any("<" in v for v in env.values())


def test_two_runs_get_different_tokens(tmp_path):
    m = _mod()
    a, b = tmp_path / "a", tmp_path / "b"
    m.main(["--pubkey", PUB, "--out", str(a)])
    m.main(["--pubkey", PUB, "--out", str(b)])
    assert _env(a)["OPERATOR_TOKEN"] != _env(b)["OPERATOR_TOKEN"]


def test_never_overwrites_an_existing_env(tmp_path):
    dest = tmp_path / ".env"
    dest.write_text("KEEP=1\n", encoding="utf-8")
    assert _mod().main(["--pubkey", PUB, "--out", str(dest)]) != 0
    assert dest.read_text(encoding="utf-8") == "KEEP=1\n"


@pytest.mark.parametrize("bad", ["", "abc", "0" * 44, PUB + "x", "2FhK O"])
def test_refuses_an_invalid_pubkey(tmp_path, bad):
    dest = tmp_path / ".env"
    assert _mod().main(["--pubkey", bad, "--out", str(dest)]) != 0
    assert not dest.exists()
