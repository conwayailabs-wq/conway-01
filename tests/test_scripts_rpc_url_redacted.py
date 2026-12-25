"""Operator scripts must not print the raw RPC URL (it may carry an API key).

Same rule as M2 (security.network.redact_rpc_url) for the API/logs, applied to
scripts/mainnet_preflight_v2.py, scripts/preflight_check.py and
scripts/status_check.py. No network: urlopen is stubbed.
"""
import io
import os

import pytest

from config import config

ROOT = os.path.join(os.path.dirname(__file__), "..")
SECRET_RPC = "https://mainnet.helius-rpc.com/?api-key=NOT-A-REAL-KEY-123"  # secret-scan: allow (synthetic test value)


@pytest.mark.parametrize("rel", ["scripts/mainnet_preflight_v2.py", "scripts/preflight_check.py",
                                 "scripts/status_check.py"])
def test_scripts_never_format_the_raw_rpc_url(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        assert "{config.SOLANA_RPC_URL}" not in fh.read()


def test_preflight_v2_rpc_check_prints_redacted_url(monkeypatch, capsys):
    import urllib.request

    from scripts import mainnet_preflight_v2 as pf

    monkeypatch.setattr(config, "SOLANA_RPC_URL", SECRET_RPC)
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: io.BytesIO(b'{"jsonrpc":"2.0","result":"ok","id":1}'))
    assert pf.check_rpc_connectivity() is True
    out = capsys.readouterr().out
    assert "NOT-A-REAL-KEY-123" not in out
    assert "https://mainnet.helius-rpc.com" in out
