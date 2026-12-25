"""Tests for agent_core/notifier.py and agent_core/db_maintenance.py."""

import sqlite3
import pytest
from unittest.mock import patch

from agent_core.notifier import (
    dispatch_proactive_alert,
    notify_onchain_burn,
    notify_wallet_low_balance,
    notify_system_improvements,
    _is_rate_limited,
    _NOTIFICATION_COOLDOWNS,
)
from agent_core.db_maintenance import (
    run_passive_checkpoint,
    check_db_integrity,
    run_full_maintenance,
)


def test_notifier_rate_limiting():
    _NOTIFICATION_COOLDOWNS.clear()
    cat = "test_category"
    assert not _is_rate_limited(cat, cooldown_s=60.0)
    assert _is_rate_limited(cat, cooldown_s=60.0)


def test_notifier_dispatch_without_credentials_deferred():
    with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "", "DISCORD_WEBHOOK_URL": ""}), \
         patch("agent_core.notifier._load_telegram_creds", return_value=("", "")):
        res = dispatch_proactive_alert("system", "Test Title", "Test Message", force=True)
        assert res["dispatched"] is False
        assert res["telegram"] is False
        assert res["discord"] is False


def test_notify_onchain_burn_formatting():
    with patch("agent_core.notifier.dispatch_proactive_alert") as mock_dispatch:
        mock_dispatch.return_value = {"dispatched": True}
        res = notify_onchain_burn(tokens=10000.0, tx_signature="5ksTfcNBg9aCd...", usd_est=5.0)
        assert mock_dispatch.called
        args, kwargs = mock_dispatch.call_args
        assert "10,000 $Conway-Sol" in args[1]
        assert "5ksTfcNBg9aCd..." in args[2]


def test_notify_wallet_low_balance():
    with patch("agent_core.notifier.dispatch_proactive_alert") as mock_dispatch:
        mock_dispatch.return_value = {"dispatched": True}
        res = notify_wallet_low_balance(current_sol=0.009, floor_sol=0.015)
        assert mock_dispatch.called
        args, kwargs = mock_dispatch.call_args
        assert "0.009000 SOL" in args[2]


def test_notify_system_improvements_formatting():
    with patch("agent_core.notifier.dispatch_proactive_alert") as mock_dispatch:
        mock_dispatch.return_value = {"dispatched": True}
        res = notify_system_improvements(
            sol_balance=0.0217,
            token_balance=429463.8,
            improvements=["Melhoria A", "Melhoria B"],
        )
        assert mock_dispatch.called
        args, kwargs = mock_dispatch.call_args
        assert "Relatório de Melhorias" in args[1]
        assert "Melhoria A" in args[2]


def test_db_maintenance_in_sqlite(tmp_path):
    test_db = str(tmp_path / "test_maint.db")
    conn = sqlite3.connect(test_db)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE test_data (id INTEGER PRIMARY KEY, val TEXT);")
    conn.execute("INSERT INTO test_data (val) VALUES ('conway_invariant');")
    conn.commit()
    conn.close()

    integrity = check_db_integrity(test_db)
    assert integrity is True

    chk = run_passive_checkpoint(test_db)
    assert chk["success"] is True
    assert chk["checkpoint_mode"] == "PASSIVE"

    maint = run_full_maintenance(test_db)
    assert maint["integrity_ok"] is True
    assert maint["checkpoint"]["success"] is True

