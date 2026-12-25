"""Tests for Conway-01 Community Telegram Bot Engine."""

import pytest
from unittest.mock import patch, MagicMock
from agent_core.community_bot import (
    get_command_response,
    is_user_rate_limited,
    format_community_burn_alert,
    format_community_daily_bulletin,
    broadcast_community_message,
    process_single_update,
    TOKEN_MINT,
    _USER_COMMAND_COOLDOWNS,
)


def test_command_start_and_help():
    resp_start = get_command_response("/start")
    assert resp_start is not None
    assert "Conway-01 Sovereign Autonomous Agent" in resp_start
    assert "/ca" in resp_start

    resp_help = get_command_response("/help")
    assert resp_help == resp_start


def test_command_ca_with_bot_suffix():
    # In Telegram groups, commands often arrive as /ca@conway_alerts_bot
    resp = get_command_response("/ca@conway_alerts_bot")
    assert resp is not None
    assert TOKEN_MINT in resp
    assert "Solana Mainnet" in resp
    assert "Anti-Scam" in resp


def test_command_burn_metrics():
    from agent_core.onchain_telemetry import VERIFIED_BASELINE_BURN
    resp = get_command_response("/burn")
    assert resp is not None
    assert f"{int(VERIFIED_BASELINE_BURN):,}" in resp
    assert "3.86%" in resp
    assert "513,827" in resp
    assert "Solscan" in resp


def test_command_stats():
    from agent_core.onchain_telemetry import VERIFIED_BASELINE_LOCKED_TOTAL
    resp = get_command_response("/stats")
    assert resp is not None
    assert f"{int(VERIFIED_BASELINE_LOCKED_TOTAL):,}" in resp
    assert "P2Pool" in resp


def test_command_links():
    resp = get_command_response("/links")
    assert resp is not None
    assert "conwayagent.net/facts" in resp
    assert "conwayagent.net/try" in resp
    assert "conwayagent.net/mining" in resp
    assert "dexscreener" not in resp.lower()
    assert "Solscan" in resp
    assert "GitHub" in resp


def test_command_p2pool():
    resp = get_command_response("/p2pool")
    assert resp is not None
    assert "rx/0" in resp
    assert "xmrig" in resp
    assert ":3333" in resp


def test_command_status():
    resp = get_command_response("/status")
    assert resp is not None
    assert "Operational Status" in resp
    assert "P2Pool" in resp


def test_unknown_command():
    resp = get_command_response("/unknown_command_xyz")
    assert resp is None


def test_user_rate_limiting():
    _USER_COMMAND_COOLDOWNS.clear()
    uid = 999888
    # First call: allowed
    assert is_user_rate_limited(uid, cooldown_s=2.0) is False
    # Immediate second call: rate limited
    assert is_user_rate_limited(uid, cooldown_s=2.0) is True


def test_format_community_burn_alert():
    msg = format_community_burn_alert(
        burn_amount=50000.0,
        total_burned=35565177.55,
        tx_signature="5xTestTxSigXYZ",
        usd_val=25.0,
    )
    assert "ON-CHAIN BURN ALERT" in msg
    assert "50,000.00 $Conway-Sol" in msg
    assert "5xTestTxSigXYZ" in msg
    assert "$25.00 USD" in msg


def test_format_community_daily_bulletin():
    from agent_core.onchain_telemetry import VERIFIED_BASELINE_BURN
    bulletin = format_community_daily_bulletin()
    assert "CONWAY-01 DAILY ECOSYSTEM BULLETIN" in bulletin
    assert TOKEN_MINT in bulletin
    assert f"{int(VERIFIED_BASELINE_BURN):,}" in bulletin


def test_broadcast_community_message_mock(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test_token_123")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "999999")
    with patch("agent_core.community_bot.urllib.request.urlopen") as mock_urlopen:
        mock_resp = MagicMock()
        mock_resp.read.return_value = b'{"ok": true, "result": {"message_id": 1234}}'
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        ok = broadcast_community_message("Teste de Mensagem", force=True)
        assert ok is True


def test_process_single_update_valid_command():
    update_data = {
        "update_id": 401,
        "message": {
            "message_id": 77,
            "text": "/ca",
            "chat": {"id": 123456, "type": "supergroup"},
            "from": {"id": 888777, "username": "trader1"},
        },
    }
    with patch("agent_core.community_bot.urllib.request.urlopen") as mock_urlopen:
        mock_resp = MagicMock()
        mock_resp.read.return_value = b'{"ok": true}'
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        uid = process_single_update(update_data, bot_token="fake_token")
        assert uid == 401
        assert mock_urlopen.called
