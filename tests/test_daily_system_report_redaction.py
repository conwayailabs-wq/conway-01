"""Tests for secret redaction in scripts/daily_system_report_and_improvements.py."""
from __future__ import annotations

import secrets
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import daily_system_report_and_improvements as dsr  # noqa: E402
import secret_scan as scan  # noqa: E402


def test_sanitize_error_strips_helius_full_and_split_urls():
    api_key = secrets.token_hex(16)
    rpc_url = f"https://mainnet.helius-rpc.com/?api-key={api_key}"
    exc_full = RuntimeError(f"POST {rpc_url} failed: timed out")
    exc_split = RuntimeError(
        "HTTPSConnectionPool(host='mainnet.helius-rpc.com', port=443): "
        f"Max retries exceeded with url: /?api-key={api_key} (Caused by ConnectTimeoutError)"
    )

    out_full = dsr._sanitize_error(exc_full, rpc_url=rpc_url)
    out_split = dsr._sanitize_error(exc_split, rpc_url=rpc_url)

    assert api_key not in out_full
    assert api_key not in out_split
    assert "mainnet.helius-rpc.com" in out_full
    assert "mainnet.helius-rpc.com" in out_split
    assert scan.scan_text(out_full, "report.md") == []
    assert scan.scan_text(out_split, "report.md") == []


def test_sanitize_error_strips_quicknode_path_token_and_userinfo():
    token = secrets.token_hex(16)
    rpc_url = f"https://sample-node.solana-mainnet.quiknode.pro/{token}/"
    sample_userinfo = "user" + ":" + "secretpass"  # secret-scan: allow (synthetic fixture)
    sample_url = f"https://{sample_userinfo}@rpc.example.org/?token={token}"
    exc = RuntimeError(
        "HTTPSConnectionPool(host='sample-node.solana-mainnet.quiknode.pro', port=443): "
        f"Max retries exceeded with url: /{token}/ and fallback {sample_url}"
    )

    out = dsr._sanitize_error(exc, rpc_url=rpc_url)
    assert token not in out
    assert "secretpass" not in out
    assert scan.scan_text(out, "report.md") == []


def test_run_diagnostic_offline_never_leaks_rpc_secret(tmp_path, monkeypatch):
    import sqlite3
    from database import init_db

    tmp_db = tmp_path / "diag.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_db))
    init_db()
    with sqlite3.connect(str(tmp_db)) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS trade_proposals (id TEXT PRIMARY KEY, status TEXT)"
        )
        conn.commit()

    api_key = secrets.token_hex(16)
    secret_rpc = f"https://mainnet.helius-rpc.com/?api-key={api_key}"

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(dsr, "RPC", secret_rpc)

    def _boom(*args, **kwargs):
        raise ConnectionError(
            "HTTPSConnectionPool(host='mainnet.helius-rpc.com', port=443): "
            f"Max retries exceeded with url: /?api-key={api_key} (offline)"
        )

    monkeypatch.setattr(dsr.requests, "post", _boom)
    monkeypatch.setattr(dsr.requests, "get", _boom)

    report_rel = dsr.run_diagnostic()
    content = (tmp_path / report_rel).read_text(encoding="utf-8")

    assert api_key not in content
    assert "mainnet.helius-rpc.com" in content
    assert "379,260.17" not in content
    assert scan.scan_text(content, report_rel) == []


def test_notifier_never_reads_live_telegram_creds_in_test_env(monkeypatch):
    from agent_core import notifier

    monkeypatch.setenv("TEST_ENV", "true")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.delenv("ALLOW_TEST_NOTIFICATIONS", raising=False)
    assert notifier._load_telegram_creds() == ("", "")
