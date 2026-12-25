"""Unit tests for agent_core/skills/own_token_skills.py."""

import io
import json
import sys
from types import SimpleNamespace

from agent_core.skills import own_token_skills
from agent_core.skills.registry import SkillRegistry


def test_register_own_token_skills_is_idempotent():
    own_token_skills.register_own_token_skills()
    own_token_skills.register_own_token_skills()
    reg = SkillRegistry()
    expected = [
        "get_own_token_status",
        "create_own_token",
        "transfer_own_token",
        "monitor_token_market",
        "launch_raydium_pool",
    ]
    for name in expected:
        assert reg.get_skill(name) is not None


def test_status_create_and_transfer_handlers(monkeypatch):
    monkeypatch.setattr(own_token_skills, "get_own_token_status", lambda: {"mint": "MINT_ABC", "active": True})
    status = own_token_skills._handler_get_own_token_status({})
    assert status["mint"] == "MINT_ABC"
    assert "timestamp" in status

    monkeypatch.setattr(own_token_skills, "get_own_token_status", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert "db down" in own_token_skills._handler_get_own_token_status({})["error"]

    monkeypatch.setattr(own_token_skills, "create_own_token", lambda: {"mint": "NEW_MINT", "created": True})
    created = own_token_skills._handler_create_own_token({})
    assert created["mint"] == "NEW_MINT"

    assert own_token_skills._handler_transfer_own_token({"amount": 0, "destination": "DEST"})["error"]
    assert own_token_skills._handler_transfer_own_token({"amount": 10, "destination": ""})["error"]

    pending = own_token_skills._handler_transfer_own_token({"amount": 25, "destination": "DestWallet111"})
    assert pending["status"] == "pending_manual_approval"
    assert pending["amount"] == 25
    assert pending["destination"] == "DestWallet111"


def test_launch_raydium_pool_handler(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "agent_core.own_token",
        SimpleNamespace(
            get_own_token_status=lambda: {},
            create_own_token=lambda: {},
            get_own_token_mint=lambda: None,
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "agent_core.raydium_launcher",
        SimpleNamespace(execute_raydium_pool_launch=lambda *args: {"success": True}),
    )

    no_token = own_token_skills._handler_launch_raydium_pool({})
    assert no_token["success"] is False
    assert no_token["reason"] == "no_own_token"

    monkeypatch.setitem(
        sys.modules,
        "agent_core.own_token",
        SimpleNamespace(
            get_own_token_status=lambda: {},
            create_own_token=lambda: {},
            get_own_token_mint=lambda: "MINT_OK",
        ),
    )
    ok = own_token_skills._handler_launch_raydium_pool({"sol_amount": 0.1, "token_amount": 5000})
    assert ok["success"] is True
    assert "timestamp" in ok


def test_monitor_token_market_branches(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "agent_core.own_token",
        SimpleNamespace(
            get_own_token_status=lambda: {},
            create_own_token=lambda: {},
            get_own_token_mint=lambda: "MINT_TEST",
        ),
    )

    def make_resp(payload: dict):
        class _Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return _Resp(json.dumps(payload).encode("utf-8"))

    # No pairs indexed yet
    monkeypatch.setattr(own_token_skills.urllib.request, "urlopen", lambda req, timeout=8: make_resp({"pairs": []}))
    no_pairs = own_token_skills._handler_monitor_token_market({})
    assert no_pairs["status"] == "no_pairs_found"

    # Pump.fun pair with BULLISH sentiment
    payload = {
        "pairs": [
            {
                "dexId": "pumpfun",
                "pairAddress": "PAIR_1",
                "priceUsd": "0.000123",
                "liquidity": {"usd": 4250.0},
                "fdv": 123000.0,
                "volume": {"h24": 9800.0},
                "priceChange": {"h24": 15.5},
            }
        ]
    }
    monkeypatch.setattr(own_token_skills.urllib.request, "urlopen", lambda req, timeout=8: make_resp(payload))
    res = own_token_skills._handler_monitor_token_market({})
    assert res["dex"] == "pumpfun"
    assert res["market_sentiment"] == "BULLISH"
    assert res["bonding_curve_progress_pct"] is not None
    assert "Pump.fun bonding curve" in res["bonding_curve_note"]

    # BEARISH sentiment
    payload["pairs"][0]["priceChange"]["h24"] = -25.0
    monkeypatch.setattr(own_token_skills.urllib.request, "urlopen", lambda req, timeout=8: make_resp(payload))
    assert own_token_skills._handler_monitor_token_market({})["market_sentiment"] == "BEARISH"

