"""Tests for Telegram bot timeout, retry/backoff, and /api/health heartbeat (Check G)."""
import io
import json
import urllib.error
from unittest.mock import patch

import agent_core.community_bot as cb
from api.routes_status import healthcheck


class _FakeResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_telegram_api_post_retries_transient_error_and_succeeds():
    calls = []

    def _fake_urlopen(req, timeout=None):
        calls.append(timeout)
        if len(calls) == 1:
            raise urllib.error.URLError("transient network blip")
        return _FakeResp({"ok": True, "result": True})

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
         patch("time.sleep", return_value=None):
        ok = cb._telegram_api_post("123:fake", "sendMessage", {"chat_id": "1", "text": "hi"}, timeout_s=4.5, max_retries=2)

    assert ok is True
    assert len(calls) == 2
    assert all(t == 4.5 for t in calls)


def test_telegram_bot_heartbeat_visible_in_api_health():
    cb.write_telegram_heartbeat("OK", "unit_test")
    health = healthcheck()
    tg = health.get("telegram_bot_health")
    assert isinstance(tg, dict), f"telegram_bot_health missing from /api/health: {health}"
    assert tg.get("state") == "FRESH"
    assert tg.get("status") == "OK"
    assert isinstance(tg.get("last_heartbeat_at"), float)


def test_telegram_bot_auto_clears_webhook_on_http_409():
    called_urls = []

    def _fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        called_urls.append(url)
        if "getUpdates" in url:
            body = io.BytesIO(
                b'{"ok":false,"error_code":409,"description":"Conflict: can\'t use getUpdates method while webhook is active"}'
            )
            raise urllib.error.HTTPError(url, 409, "Conflict", {}, body)
        return _FakeResp({"ok": True, "result": True})

    runner = cb.CommunityBotRunner(bot_token="123:fake")
    runner._commands_registered = True
    recorded = []
    with patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
         patch.object(cb, "write_telegram_heartbeat", side_effect=lambda s, d="": recorded.append((s, d))):
        res = runner.poll_once(timeout_s=1)

    assert res == 0
    assert any("deleteWebhook" in u for u in called_urls)
    assert recorded == [("DEGRADED", "HTTPError:409")]

