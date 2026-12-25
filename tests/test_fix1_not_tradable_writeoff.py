"""Regression test for fix 1/4: TOKEN_NOT_TRADABLE is terminal no-route.

Forensic 2026-09-22 (mainnet): the SELL leg of the 6VZv... position
failed 8x with Jupiter Lite errorCode TOKEN_NOT_TRADABLE. The old
two-string check ("No routes found"/"NO_ROUTES_FOUND") did not recognise
it, so execute_trade_swap raised a generic JupiterSwapError, the
dead-token writeoff never fired, and the monitor re-staged the SELL
every cycle.

Contract asserted here (fail-closed):
  1. execute_jupiter_sell raises JupiterNoRouteError (not the generic
     JupiterSwapError) when BOTH legs answer TOKEN_NOT_TRADABLE.
  2. execute_trade_swap maps that to DEAD_TOKEN_WRITEOFF (proposal leaves
     the retry loop; mint failure recorded).
  3. A transient on the last leg (e.g. HTTP 500) must NOT write off:
     it stays a generic JupiterSwapError (retry/quarantine path).

Network-free: urllib.request.urlopen is stubbed; no RPC, no DB writes to
the live database (isolated temp DB).
"""
import io
import json
import sqlite3
import urllib.error


def _http_400(payload: dict) -> urllib.error.HTTPError:
    # NOTE: one HTTPError body can be read exactly ONCE (fp is consumed),
    # exactly like the real network object. The SELL leg reads one leg's
    # body once, so return a FRESH object per call via this factory.
    body = json.dumps(payload).encode("utf-8")
    return urllib.error.HTTPError(
        "https://api.jup.ag/swap/v1/quote", 400, "Bad Request", {}, io.BytesIO(body)
    )


def _stub_urlopen(payload: dict):
    def _boom(req, timeout=10.0):
        raise _http_400(payload)
    return _boom


def test_not_tradable_sell_raises_no_route(monkeypatch):
    import finance.jupiter_swap as jsw

    monkeypatch.setattr(
        jsw.urllib.request, "urlopen",
        _stub_urlopen({"error": "The token XYZ is not tradable",
                       "errorCode": "TOKEN_NOT_TRADABLE"}),
    )
    try:
        jsw.execute_jupiter_sell(
            "XYZmint", 10.0, 6, "Wallet11111111111111111111111111111111111111111",
            signer=None,
        )
    except jsw.JupiterNoRouteError:
        return
    raise AssertionError("expected JupiterNoRouteError for TOKEN_NOT_TRADABLE")


def test_legacy_no_routes_still_no_route(monkeypatch):
    import finance.jupiter_swap as jsw

    monkeypatch.setattr(
        jsw.urllib.request, "urlopen",
        _stub_urlopen({"error": "No routes found"}),
    )
    try:
        jsw.execute_jupiter_sell(
            "XYZmint", 10.0, 6, "Wallet11111111111111111111111111111111111111111",
            signer=None,
        )
    except jsw.JupiterNoRouteError:
        return
    raise AssertionError("expected JupiterNoRouteError for legacy wording")


def test_transient_last_leg_is_not_terminal(monkeypatch):
    import finance.jupiter_swap as jsw

    monkeypatch.setattr(
        jsw.urllib.request, "urlopen",
        _stub_urlopen({"error": "internal server error"}),
    )
    try:
        jsw.execute_jupiter_sell(
            "XYZmint", 10.0, 6, "Wallet11111111111111111111111111111111111111111",
            signer=None,
        )
    except jsw.JupiterNoRouteError:
        raise AssertionError("transient must NOT raise JupiterNoRouteError")
    except jsw.JupiterSwapError:
        return
    raise AssertionError("expected JupiterSwapError for transient")


def test_not_tradable_sell_writes_off_position(monkeypatch, tmp_path):
    """End of the chain: JupiterNoRouteError -> DEAD_TOKEN_WRITEOFF."""
    import economic_core.trade_execution as tex
    import finance.jupiter_swap as jsw
    from config import config

    # Hermetic DB: the live DB path is resolved via CONWAY_DB_PATH env.
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "fix1.db"))
    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_SOL", 5.0)
    monkeypatch.setattr(config, "TRADING_MIN_SELL_USDC", 0.01)
    # _get_sol_balance imports AgentWallet lazily and is fail-open (None
    # skips the floor), but pin it hermetically anyway — no RPC in tests.
    import economic_core.trading_engine as eng0

    monkeypatch.setattr(eng0, "_get_sol_balance", lambda: 100.0)

    def _no_route(*a, **k):
        raise jsw.JupiterNoRouteError("Jupiter quote error (both routes failed): "
                                      "TOKEN_NOT_TRADABLE")

    # tex.execute_trade_swap imports execute_jupiter_sell lazily from the
    # finance.jupiter_swap module object, so patching the attribute works.
    monkeypatch.setattr(jsw, "execute_jupiter_sell", _no_route)
    # Mint facts are fetched before the sell leg: stub readable decimals
    # so the test reaches the Jupiter branch it asserts on.
    import skills.memecoins.real_risk as rr

    monkeypatch.setattr(rr, "fetch_mint_facts",
                        lambda m: {"decimals": 6, "ok": True})
    import database as dbmod

    dbmod.init_db()
    import economic_core.trading_engine as eng
    eng._ensure_table()
    # Valid base58 mint format (44 chars) — the invalid-format gate would
    # quarantine before reaching the SELL leg we are testing.
    mint = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
    with dbmod.get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES ('sel_fix1','conway-01',?,'SELL_TOKEN','SAFE',"
            " 10.0, 0.001, 0.05, 'READY', '{}', 1.0)",
            (mint,),
        )
        conn.commit()

    out = tex.execute_trade_swap(
        {"id": "sel_fix1", "mint": mint, "amount_usdc": 0.05,
         "price_usd": 0.001, "action": "SELL_TOKEN"},
        signer=object(),
    )
    assert out.get("terminal") is True, out
    assert out.get("reason") == "dead_token_writeoff", out
    with dbmod.get_db() as conn:
        row = conn.execute(
            "SELECT status FROM trade_proposals WHERE id='sel_fix1'").fetchone()
    assert row[0] == "DEAD_TOKEN_WRITEOFF"
    # sqlite3 import is used to keep the hermetic convention explicit
    assert sqlite3.sqlite_version_info >= (3, 0, 0)
