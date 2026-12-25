"""ITEM 1 parity tests: page metrics (SSR HTML + JS polling) must come from ONE API (/api/stats)
and never disagree with /api/stats or fall back to stale hardcoded numbers."""
from __future__ import annotations

import re

from fastapi.testclient import TestClient


_SENTINEL_STATS = {
    "status": "ONLINE",
    "node": {
        "synced": True,
        "height": 4012345,
        "target": 4012345,
        "sync_pct": 97.3,
        "rpc_endpoint": "127.0.0.1:18081",
        "zmq_endpoint": "127.0.0.1:18083",
    },
    "solana": {
        "status": "ok",
        "network": "solana:mainnet",
        "cluster": "MAINNET-BETA",
        "slot": 912345678,
        "tps": 3456.7,
        "priority_fee_micro_lamports": 42,
        "epoch": 1111,
        "synced": True,
        "stale": False,
        "source": "rpc_live",
    },
    "survival": {
        "tier": "CONSERVATION",
        "total_available_usd": 101.75,
        "runway_days": 14.5,
        "liquidity_source": "onchain",
        "emancipated": True,
        "target_usdc": 10.0,
        "pct_complete": 100.0,
    },
    "mining": {
        "pool": "Monero P2Pool Mini (rx/0)",
        "fee": "0.00%",
        "hashrate_hps": 1234.5,
        "cluster_capacity_hps": 1234.5,
        "hashrate_display": "1234.5 H/s",
        "shares_accepted": 77,
        "shares_rejected": 0,
        "measured": True,
        "leaderboard": [],
    },
    "treasury": {
        "conway_sol_burned": 44123456,
        "total_supply_burned": 44123456.78,
        "burned_pct": 4.41,
        "itemized_burned": 654321,
        "initial_supply": 1000000000,
        "current_supply": 955876543.22,
        "jupiter_lock": {
            "total_locked_tokens": 15432109.87,
            "locked_tokens": 15432109.87,
            "locks_count": 7,
            "status": "LOCKED",
            "locks": [],
        },
        "hot_signer": {
            "address": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "sol_balance": 2.5,
            "usdc_balance": 99.25,
            "conway_sol_balance": 500000.0,
        },
    },
}


def _extract_tag_text(html: str, elem_id: str) -> str:
    from html.parser import HTMLParser

    class _IdTextParser(HTMLParser):
        def __init__(self, target_id: str) -> None:
            super().__init__()
            self.target_id = target_id
            self.depth = 0
            self.capture_tag = None
            self.chunks: list[str] = []

        def handle_starttag(self, tag, attrs):
            attr_map = dict(attrs)
            if self.depth == 0 and attr_map.get("id") == self.target_id:
                self.depth = 1
                self.capture_tag = tag
            elif self.depth > 0 and tag == self.capture_tag:
                self.depth += 1

        def handle_endtag(self, tag):
            if self.depth > 0 and tag == self.capture_tag:
                self.depth -= 1

        def handle_data(self, data):
            if self.depth > 0:
                self.chunks.append(data)

    parser = _IdTextParser(elem_id)
    parser.feed(html)
    assert parser.chunks, f"Missing element id={elem_id} in rendered HTML"
    return " ".join("".join(parser.chunks).split())


def _strip_embedded_whitepaper(html: str) -> str:
    # Exclude the verbatim Markdown manuscript <pre> blocks; check only UI HTML/JS.
    html = re.sub(r'<pre id="technicalPaperModalPre"[^>]*>.*?</pre>', "", html, flags=re.S)
    return re.sub(r'<pre id="technicalPaperRawSource"[^>]*>.*?</pre>', "", html, flags=re.S)


def test_storefront_page_and_api_stats_values_cannot_diverge(monkeypatch):
    import main as app_main

    monkeypatch.setattr(app_main, "_collect_p2pool_live_stats_sync", lambda use_cache=True: dict(_SENTINEL_STATS))
    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")

    client = TestClient(app_main.app, base_url="http://127.0.0.1:8000")
    api_resp = client.get("/api/stats")
    page_resp = client.get("/")

    assert api_resp.status_code == 200
    assert page_resp.status_code == 200
    api_data = api_resp.json()
    html = page_resp.text

    # Every metric rendered in the HTML must match /api/stats verbatim (fails on divergence).
    assert _extract_tag_text(html, "tickerTps") == f"{api_data['solana']['tps']:,.1f}"
    assert _extract_tag_text(html, "tickerSlot") == f"#{api_data['solana']['slot']:,}"
    assert f"{api_data['solana']['priority_fee_micro_lamports']:,}" in _extract_tag_text(html, "tickerFee")

    expected_lock = f"{api_data['treasury']['jupiter_lock']['total_locked_tokens']:,.2f} $Conway-Sol"
    assert _extract_tag_text(html, "storefrontFooterLocked") == expected_lock
    assert _extract_tag_text(html, "storefrontFooterLockCount") == str(api_data["treasury"]["jupiter_lock"]["locks_count"])
    assert _extract_tag_text(html, "storefrontLockPillVal") == f"{api_data['treasury']['jupiter_lock']['total_locked_tokens'] / 1e6:.2f}M"
    assert _extract_tag_text(html, "storefrontLockPillCount") == str(api_data["treasury"]["jupiter_lock"]["locks_count"])

    expected_burn = int(api_data["treasury"]["total_supply_burned"])
    assert f"{expected_burn:,} CONWAY" == _extract_tag_text(html, "usinaCardBurned")
    assert f"{api_data['treasury']['itemized_burned']:,}" in _extract_tag_text(html, "usinaCardRemaining")
    assert f"{expected_burn:,}" in _extract_tag_text(html, "storefrontFooterBurned")

    assert _extract_tag_text(html, "usinaCardHashrate") == f"Hashrate: {api_data['mining']['hashrate_display']}"
    assert f"{api_data['mining']['shares_accepted']:,} Shares" in _extract_tag_text(html, "usinaCardShares")
    assert f"{api_data['node']['sync_pct']:.1f}% Synced" == _extract_tag_text(html, "usinaCardSyncPct")
    assert f"{api_data['node']['height']:,} / {api_data['node']['target']:,}" in _extract_tag_text(html, "usinaCardBlocks")

    hs = api_data["treasury"]["hot_signer"]
    bal_text = _extract_tag_text(html, "storefrontTreasuryLiveBadge")
    assert f"{hs['sol_balance']:.4f} SOL" in bal_text
    assert f"{hs['usdc_balance']:.2f} USDC" in bal_text

    surv = api_data["survival"]
    assert f"${surv['total_available_usd']:,.2f}" in _extract_tag_text(html, "navRunwayBadge")

    # Old hardcoded literals must never appear in UI metrics when /api/stats reports different live numbers.
    ui_only = _strip_embedded_whitepaper(html)
    for stale in ("4,850", "#458,495,000", "35,525,375", "964.47M", "513,827", "12.00M"):
        assert stale not in ui_only, f"Found stale hardcoded value {stale!r} in rendered storefront UI"


def test_storefront_static_html_has_no_hardcoded_metrics_and_polls_only_api_stats(monkeypatch):
    from api.storefront_page import render_storefront_html

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")
    ui_only = _strip_embedded_whitepaper(html)

    for stale in ("4,850", "#458,495,000", "1,000 &mu;-lamports", "35,525,375", "964.47M", "513,827", "12.00M"):
        assert stale not in ui_only, f"Static UI HTML still embeds hardcoded metric {stale!r}"

    # JS polling must fetch ONE API (/api/stats), never separate telemetry/survival/leaderboard endpoints.
    assert "fetch('/api/stats'" in html
    for other_poll in ("fetch('/api/solana/telemetry'", "fetch('/api/x402/survival'", "fetch('/api/miner/leaderboard'"):
        assert other_poll not in html, f"Storefront JS must not poll secondary API {other_poll!r}"

