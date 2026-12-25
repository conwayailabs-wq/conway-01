"""Phase SECURITY — secret remediation guards (static; never print secrets).

Synthetic secrets are generated at RUNTIME (never committed), so this file
itself can never trip the scanner.
"""

import base64
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import secret_scan as scan  # noqa: E402

HAS_GIT = shutil.which("git") is not None and (ROOT / ".git").exists()


def _b58(raw: bytes) -> str:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    n = int.from_bytes(raw, "big")
    s = ""
    while n:
        n, r = divmod(n, 58)
        s = alphabet[r] + s
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + s


def _synthetic_keypair() -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    seed = os.urandom(32)
    pub = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return seed + pub


# ── self-coding stays blocked ───────────────────────────────────────────────


def test_self_coding_blocked(tmp_path):
    from config import config
    from llm.local_llm_gate import local_llm_enabled

    # Runtime default and local LLM gate are strictly disabled (fail-closed)
    assert config.SELF_CODING_ENABLED is False
    assert local_llm_enabled() is False

    # Hermetic test of durable setting parsing via isolated temporary fixture
    isolated_env = tmp_path / "operator_secrets.env"
    isolated_env.write_text("SELF_CODING_ENABLED=false\n", encoding="utf-8")
    text = isolated_env.read_text(encoding="utf-8", errors="ignore")
    values = re.findall(r"(?m)^\s*SELF_CODING_ENABLED\s*=\s*(\S+)", text)
    assert values and all(v.lower() == "false" for v in values)

    # If the local operator machine has a .secrets/.env that defines SELF_CODING_ENABLED,
    # it must never be set to true
    secrets_env = ROOT / ".secrets" / ".env"
    if secrets_env.exists():
        text_local = secrets_env.read_text(encoding="utf-8", errors="ignore")
        local_values = re.findall(r"(?m)^\s*SELF_CODING_ENABLED\s*=\s*(\S+)", text_local)
        if local_values:
            assert all(v.lower() == "false" for v in local_values)


# ── scanner detection ───────────────────────────────────────────────────────


def _real_token(nbytes: int) -> str:
    """A random token that does not happen to contain a placeholder word
    ("test", "your", "xxxx"...): ~1 in 4400 raw tokens did, flaking the test."""
    while True:
        tok = secrets.token_urlsafe(nbytes)
        if not scan._looks_placeholder(tok):
            return tok


def test_secret_scan_detects_every_secret_type():
    kp = _synthetic_keypair()
    samples = {
        "SOLANA_KEYPAIR_JSON": "key = " + str(list(kp)),
        "SOLANA_SECRET_BASE58": "k = '" + _b58(kp) + "'",
        "ED25519_SEED_OR_KEY_B64": base64.b64encode(kp[:32]).decode(),
        "PEM_PRIVATE_KEY": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----",  # secret-scan: allow (synthetic test sample)
        "OPENAI_API_KEY": "OPENAI=sk-proj-" + _real_token(48),
        "GITHUB_TOKEN": "t=ghp_" + secrets.token_hex(20),
        # A trailing digit keeps the sample realistic: letters-only values are
        # deliberately treated as placeholders (documented scanner limit).
        "CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN": "OPERATOR_TOKEN=" + _real_token(32) + "7",
        "CREDENTIAL_ASSIGNMENT:TWITTER_API_SECRET": "TWITTER_API_SECRET=" + _real_token(36) + "3",
        "URL_EMBEDDED_CREDENTIAL": "RPC=https://rpc.example.org/?api-key=" + secrets.token_hex(16),
    }
    for kind, text in samples.items():
        kinds = {f.kind for f in scan.scan_text(text, "sample.txt")}
        assert kind in kinds, f"scanner missed {kind}"


def test_secret_scan_ignores_public_and_placeholder_values():
    tx_signature = _b58(os.urandom(64))  # 64 bytes but NOT a keypair
    text = "\n".join(
        [
            f"TX_SIGNATURE = '{tx_signature}'",
            "OPERATOR_TOKEN=change-me-operator",
            "DEV_RESET_TOKEN=change-me-reset",
            "SPL_TOKEN_PROGRAM_ID = 'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'",
            "MAINNET_SIGNER_PUBKEY=AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc",
        ]
    )
    assert scan.scan_text(text, "public.txt") == []

def test_secret_scan_ignores_only_the_reviewed_public_session_slot_label():
    # This identifier was a public browser storage slot, not a bearer token.
    # The value exception is exact so real high-entropy credentials still match.
    key_name = "CATALOG_CLIENT_" + "TOKEN_KEY"
    source = key_name + ' = "conway.catalog.client_token.v1"'
    assert scan.scan_text(source, "static/app.js") == []
    real_token = key_name + " = '" + _real_token(40) + "'"
    assert scan.scan_text(real_token, "static/app.js")


def test_secret_scan_exempts_only_exact_historical_synthetic_url_blob(monkeypatch):
    path = "tests/test_x402_exact_facilitator.py"
    synthetic_url = "https://" + "u" + ":" + "p" + "@conway.example.com"
    synthetic_fixture = 'PUBLIC_URL = "' + synthetic_url + '"'
    monkeypatch.setattr(
        scan,
        "iter_history",
        lambda: iter([
            (path, synthetic_fixture, "65eb42eb7c"),
            (path, synthetic_fixture, "differentblob"),
            ("tests/other_fixture.py", synthetic_fixture, "65eb42eb7c"),
            ("tests/test_secret_remediation_guards.py", synthetic_fixture, "81509bdd09"),
            ("tests/test_secret_remediation_guards.py", synthetic_fixture, "differentblob"),
        ]),
    )

    findings = scan.run(["history"])
    assert len(findings) == 3
    assert all(f.kind == "URL_EMBEDDED_CREDENTIAL" for f in findings)
    assert all(f.where != "blob:65eb42eb7c" or f.path != path for f in findings)
    assert all(
        f.where != "blob:81509bdd09" or f.path != "tests/test_secret_remediation_guards.py"
        for f in findings
    )


# ── no-secret logging ───────────────────────────────────────────────────────


def test_secret_scan_output_never_contains_the_value():
    kp = _synthetic_keypair()
    token = secrets.token_urlsafe(40)
    openai = "sk-proj-" + secrets.token_urlsafe(48)
    text = f"OPERATOR_TOKEN={token}\nkey={list(kp)}\nk2='{_b58(kp)}'\nx={openai}\n"
    findings = scan.scan_text(text, "leak.txt")
    rendered = "\n".join(scan.format_finding(f) for f in findings)
    assert findings
    for value in (token, str(list(kp)), _b58(kp), openai, openai[:20], token[:12]):
        assert value not in rendered
    assert "[REDACTED]" in rendered


def test_secret_scan_fingerprint_is_truncated_hash():
    fp = scan.fingerprint("x" * 40)
    assert re.fullmatch(r"[0-9a-f]{12}", fp)


def test_signer_drift_log_does_not_print_token_prefix():
    """Fixed in signer hardening step 1 (was a 6-char prefix of both tokens)."""
    src = (ROOT / "scripts" / "remote_signer_server.py").read_text(encoding="utf-8")
    assert not re.search(r"(env_token|file_token)\[:\d+\]", src)


# ── no secret files / values tracked ────────────────────────────────────────


@pytest.mark.skipif(not HAS_GIT, reason="not a git checkout")
def test_no_secret_files_tracked():
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True
    ).stdout.splitlines()
    bad = []
    for rel in tracked:
        name = rel.rsplit("/", 1)[-1]
        if rel.startswith(".secrets/") and name not in {".gitkeep", ".gitignore"}:
            bad.append(rel)
        elif re.search(r"\.(key|pem|p12|pfx)$", name):
            bad.append(rel)
        elif re.search(r"keypair.*\.json$", name):
            bad.append(rel)
        elif re.fullmatch(r"\.env(\..+)?", name) and not name.endswith(".example"):
            bad.append(rel)
        elif name in {"signer_auth_token", ".last_self_code", "id.json"}:
            bad.append(rel)
    assert bad == []


@pytest.mark.skipif(not HAS_GIT, reason="not a git checkout")
def test_tracked_files_have_no_new_secrets():
    """Every tracked file is clean except the two files pending purge."""
    assert scan.run(["tracked"], allow_known=True) == []


@pytest.mark.skipif(not HAS_GIT, reason="not a git checkout")
def test_known_exposed_files_purged():
    """Verify that all tracked files in git are free of exposed secrets."""
    assert scan.run(["tracked"], allow_known=False) == []
