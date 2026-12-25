"""Regression test for fix 2/4 (part A): planner + fail-closed gates.

Hermetic: stubbed token accounts, temp DB, fake adapter. No network,
no signing, no live DB.
"""
import sys

sys.path.insert(0, ".")

from tests.fix2_helpers import (  # noqa: E402
    CONWAY, USDC, USDT, JUNK_EMPTY, DEAD_MINT, LIVE_MINT, UNWRITTEN,
    hermetic,
)


def test_disabled_by_default_touches_nothing(monkeypatch, tmp_path):
    inc, _db, _eng, fake = hermetic(monkeypatch, tmp_path)
    from config import config
    monkeypatch.setattr(config, "INCINERATOR_ENABLED", False)
    out = inc.run_incinerator_sweep_safe("conway-01", dry_run=False)
    assert out.get("skipped") == "disabled"
    assert fake.key_manager.sign_calls == 0


def test_mock_backend_refuses(monkeypatch, tmp_path):
    inc, _db, _eng, fake = hermetic(monkeypatch, tmp_path, real=False)
    out = inc.run_incinerator_sweep_safe("conway-01", dry_run=False)
    assert out.get("skipped") == "not_real_money_backend"
    assert fake.key_manager.sign_calls == 0


def test_planner_protects_live_and_protected(monkeypatch, tmp_path):
    import time
    inc, dbmod, _eng, _fake = hermetic(monkeypatch, tmp_path)
    with dbmod.get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES ('trd_live','conway-01',?,'BUY_MEMECOIN','SAFE',"
            " 10.0, 0.0001, 0.01, 'EXECUTED', '{}', ?)",
            (LIVE_MINT, time.time()),
        )
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES ('sel_dead','conway-01',?,'SELL_TOKEN','SAFE',"
            " 10.0, 0.0001, 0.01, 'DEAD_TOKEN_WRITEOFF', '{}', ?)",
            (DEAD_MINT, time.time()),
        )
        conn.commit()
    plan = inc.plan_incinerator_sweep("W", "conway-01", 5)
    assert plan["ok"] is True
    by_mint = {e["mint"]: e["reason"] for e in plan["skipped"]}
    assert by_mint[CONWAY] == "protected_mint"
    assert by_mint[USDC] == "protected_mint"
    assert by_mint[USDT] == "protected_mint"
    assert by_mint[LIVE_MINT] == "live_position"
    assert by_mint[UNWRITTEN] == "balance_not_written_off"
    assert [e["mint"] for e in plan["closable"]] == [JUNK_EMPTY]
    assert [e["mint"] for e in plan["burnable"]] == [DEAD_MINT]
