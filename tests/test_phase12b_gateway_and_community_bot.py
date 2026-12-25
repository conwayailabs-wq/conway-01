"""Tests for /.well-known/agent.json gateway exposure and upgraded Community Telegram Bot."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import agent_core.community_bot as cb
import scripts.public_gateway as pg


def test_well_known_agent_json_allowed_and_served():
    import api.routes_x402 as rx402

    assert pg._allowed("GET", "/.well-known/agent.json") is True
    assert pg._allowed("GET", "/.well-known/agent-card.json") is True

    app = FastAPI()
    app.include_router(rx402.router)
    c = TestClient(app)

    r = c.get("/.well-known/agent.json")
    assert r.status_code == 200
    assert "name" in r.json()


def test_community_bot_vision_cri_cartorio_and_inline_markup(monkeypatch):
    live_stub = {
        "treasury": {
            "status": "ok",
            "active_passports": 4,
            "cartorio_treasury_wallet": "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
            "x402_work": {"orders_count": 10, "revenue_usd": 1.902},
        },
        "pool": {"pool": {"status": "ONLINE", "hashrate": 568.0}},
        "cri": {"maturity": "BETA", "domains": [{"id": f"d{i}"} for i in range(7)]},
    }

    for cmd in ("/start", "/vision", "/cri", "/cartorio", "/stats", "/ca", "/burn", "/p2pool", "/links", "/status"):
        txt, markup = cb.get_command_response_with_markup(cmd, live=live_stub)
        assert txt and len(txt) > 50, f"empty response for {cmd}"
        assert markup and "inline_keyboard" in markup

    vision_txt, _ = cb.get_command_response_with_markup("/vision", live=live_stub)
    assert "Triple-Rail" in vision_txt
    assert "CRI 2PL IRT" in vision_txt
    assert "ML-DSA-65" in vision_txt

    assert cb._match_natural_intent("qual a visao de futuro?") == "/vision"
    assert cb._match_natural_intent("quero fazer o teste cri") == "/cri"
    assert cb._match_natural_intent("como emitir passaporte no cartorio") == "/cartorio"

    calls = []
    monkeypatch.setattr(cb, "_telegram_api_post", lambda tok, method, body, timeout_s=6.0: calls.append((method, body)) or True)
    monkeypatch.setattr(cb, "_fetch_live_snapshot", lambda: live_stub)
    cb._USER_COMMAND_COOLDOWNS.clear()

    cb.process_single_update(
        {
            "update_id": 101,
            "callback_query": {
                "id": "cb_1",
                "from": {"id": 999},
                "data": "cmd:/vision",
                "message": {"message_id": 42, "chat": {"id": 12345, "type": "private"}},
            },
        },
        bot_token="fake-token",
    )
    methods = [m for m, _ in calls]
    assert "answerCallbackQuery" in methods
    assert "editMessageText" in methods


def test_community_bot_verify_leaderboard_bilingual_and_welcome(monkeypatch):
    def fake_fetch(path: str, timeout_s: float = 1.5):
        if path.startswith("/api/cartorio/lookup/aac_pass_ok"):
            return {
                "found": True,
                "certificates": [
                    {"cert_type": "SOVEREIGN_PASSPORT", "passport_id": "aac_pass_ok", "agent_id": "conway-01", "status": "ACTIVE", "digital_seal": "abcd" * 16},
                    {"cert_type": "CRI_BENCHMARK", "cri_score": 118.4, "cri_proof_hash": "beef" * 16},
                ],
            }
        if path == "/api/miner/leaderboard":
            return {"leaderboard": [{"miner_id": "pc1_ryzen_p2pool", "hashrate_hps": 568.0}]}
        if path == "/api/treasury/summary":
            return {"status": "ok", "active_passports": 4, "x402_work": {"orders_count": 10, "revenue_usd": 1.902}}
        if path == "/api/pool/stats":
            return {"pool": {"status": "ONLINE", "hashrate": 568.0}}
        return {}

    monkeypatch.setattr(cb, "_fetch_json_local", fake_fetch)
    cb._USER_COMMAND_COOLDOWNS.clear()
    cb._USER_LANG_PREFS.clear()

    # /verify <id>
    v_txt, _ = cb.get_command_response_with_markup("/verify aac_pass_ok", lang="pt")
    assert "aac_pass_ok" in v_txt
    assert "CRI_BENCHMARK" in v_txt
    assert "118.4" in v_txt

    # /leaderboard
    lb_txt, _ = cb.get_command_response_with_markup("/leaderboard", lang="en")
    assert "pc1_ryzen_p2pool" in lb_txt
    assert "568.0 H/s" in lb_txt

    # Bilingual lang:en toggle + new_chat_members welcome
    calls = []
    monkeypatch.setattr(cb, "_telegram_api_post", lambda tok, method, body, timeout_s=6.0: calls.append((method, body)) or True)

    cb.process_single_update(
        {
            "update_id": 102,
            "callback_query": {
                "id": "cb_lang",
                "from": {"id": 777},
                "data": "lang:en",
                "message": {"message_id": 50, "chat": {"id": 555, "type": "private"}},
            },
        },
        bot_token="fake-token",
    )
    assert cb._USER_LANG_PREFS[777] == "en"
    assert any("Autonomous Sovereign Infrastructure" in b.get("text", "") for m, b in calls if m == "editMessageText")

    calls.clear()
    cb.process_single_update(
        {
            "update_id": 103,
            "message": {
                "message_id": 60,
                "chat": {"id": -100999, "type": "supergroup"},
                "new_chat_members": [{"id": 888, "is_bot": False, "first_name": "Alice"}],
            },
        },
        bot_token="fake-token",
    )
    assert any("Alice" in b.get("text", "") for m, b in calls if m == "sendMessage")


def test_community_bot_city_and_six_languages(monkeypatch):
    def fake_fetch(path: str, timeout_s: float = 1.5):
        if path == "/api/miner/leaderboard":
            return {"leaderboard": [{"miner_id": "pc1_ryzen_p2pool", "hashrate_hps": 568.0}]}
        if path == "/api/treasury/summary":
            return {"status": "ok", "active_passports": 4}
        if path == "/api/pool/stats":
            return {"pool": {"status": "ONLINE", "hashrate": 568.0, "miners_count": 2}}
        return {}

    monkeypatch.setattr(cb, "_fetch_json_local", fake_fetch)

    for lang_code in ("pt", "en", "es", "zh", "fr", "ja"):
        txt, markup = cb.get_command_response_with_markup("/start", lang=lang_code)
        assert txt and len(txt) > 50
        assert markup and "inline_keyboard" in markup
        v_txt, _ = cb.get_command_response_with_markup("/vision", lang=lang_code)
        assert v_txt and len(v_txt) > 50

    city_txt, _ = cb.get_command_response_with_markup("/city", lang="pt")
    assert "pc1_ryzen_p2pool" in city_txt
    assert "Guilda Ativa" in city_txt

    lang_txt, lang_markup = cb.get_command_response_with_markup("/lang", lang="pt")
    assert "lang:zh" in str(lang_markup)
    assert "lang:ja" in str(lang_markup)


def test_community_bot_interactive_quiz_citysim_inline_and_webapp(monkeypatch):
    cb._ACTIVE_QUIZZES.clear()
    cb._USER_QUIZ_STREAKS.clear()
    cb._USER_COMMAND_COOLDOWNS.clear()

    # 1. Private chat uses Telegram Mini App (web_app) button
    mk_priv = cb.build_inline_keyboard("/start", lang="pt", chat_type="private")
    assert any(
        btn.get("web_app", {}).get("url") == "https://conwayagent.net/cri"
        for row in mk_priv["inline_keyboard"]
        for btn in row
    )

    # 2. Interactive CRI quiz + streak increment
    q_txt, q_mk = cb._build_cri_quiz_card(user_id=4242, lang="pt", chat_type="private")
    assert "Desafio Rápido CRI" in q_txt
    first_cb = q_mk["inline_keyboard"][0][0]["callback_data"]
    qid = first_cb.split(":")[1]
    correct_idx = cb._ACTIVE_QUIZZES[qid]["correct_index"]

    calls = []
    monkeypatch.setattr(cb, "_telegram_api_post", lambda tok, method, body, timeout_s=6.0: calls.append((method, body)) or True)
    cb.process_single_update(
        {
            "update_id": 201,
            "callback_query": {
                "id": "cb_q",
                "from": {"id": 4242, "language_code": "pt"},
                "data": f"quiz:{qid}:{correct_idx}",
                "message": {"message_id": 88, "chat": {"id": 4242, "type": "private"}},
            },
        },
        bot_token="fake-token",
    )
    assert cb._USER_QUIZ_STREAKS[4242] == 1
    assert any("Correto!" in b.get("text", "") for m, b in calls if m == "editMessageText")

    # 3. City Storefront Simulator
    calls.clear()
    cb.process_single_update(
        {
            "update_id": 202,
            "callback_query": {
                "id": "cb_sim",
                "from": {"id": 4243},
                "data": "citysim:physical",
                "message": {"message_id": 89, "chat": {"id": 4243, "type": "private"}},
            },
        },
        bot_token="fake-token",
    )
    assert any("Physical Goods" in b.get("text", "") for m, b in calls if m == "editMessageText")

    # 4. Inline query (@bot) shareable cards
    calls.clear()
    cb.process_single_update(
        {
            "update_id": 203,
            "inline_query": {"id": "iq_1", "from": {"id": 4244, "language_code": "en"}, "query": "city"},
        },
        bot_token="fake-token",
    )
    assert any(m == "answerInlineQuery" and len(b.get("results", [])) >= 1 for m, b in calls)


def test_community_bot_buy_sell_alerts_and_buy_command(monkeypatch):
    buy_txt, buy_mk = cb.get_command_response_with_markup("/buy", lang="en")
    assert cb.TOKEN_MINT in buy_txt
    assert "Buy $Conway-Sol" in buy_txt
    assert any(
        "jup.ag/swap/SOL-" in btn.get("url", "")
        for row in buy_mk["inline_keyboard"]
        for btn in row
    )

    buy_alert = cb.format_token_trade_alert(
        side="BUY",
        sol_amount=0.716,
        usd_amount=65.89,
        token_amount=1267706,
        wallet_address="7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
        tx_signature="5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSV",
        market_cap_usd=49764,
        position_pct=38.39,
    )
    assert "Conway-Sol [CONWAY-SOL] Buy!" in buy_alert
    assert "0.716 SOL" in buy_alert
    assert "1,267,706 CONWAY-SOL" in buy_alert
    assert "38.39%" in buy_alert
    assert "$49,764" in buy_alert

    sell_alert = cb.format_token_trade_alert(
        side="SELL",
        sol_amount=1.25,
        usd_amount=115.0,
        token_amount=2100000,
        wallet_address="7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
        tx_signature="3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exq",
        market_cap_usd=48200,
    )
    assert "Conway-Sol [CONWAY-SOL] Sell!" in sell_alert
    assert "Sold:" in sell_alert
    assert "📉" in sell_alert

    sent = []
    monkeypatch.setattr(cb, "_telegram_api_post", lambda tok, method, body, timeout_s=8.0: sent.append((method, body)) or True)
    ok = cb.send_token_trade_alert(
        bot_token="fake-token",
        chat_id="-10012345",
        side="BUY",
        sol_amount=0.716,
        usd_amount=65.89,
        token_amount=1267706,
        wallet_address="7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
        tx_signature="5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSV",
        market_cap_usd=49764,
        position_pct=38.39,
    )
    assert ok is True
    assert sent[0][0] == "sendPhoto"
    assert sent[0][1]["photo"] == cb.CONWAY_SOL_LOGO_URL
    assert "Conway-Sol [CONWAY-SOL] Buy!" in sent[0][1]["caption"]
    assert "inline_keyboard" in sent[0][1]["reply_markup"]

