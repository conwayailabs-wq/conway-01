"""Regression test for fix 2/4 (part B): dry-run + fee cap.

Hermetic: stubbed accounts, temp DB, fake adapter. No network/signing.
"""
import sys

sys.path.insert(0, ".")

from tests.fix2_helpers import DEAD_MINT, hermetic  # noqa: E402


def test_dry_run_signs_nothing(monkeypatch, tmp_path):
    import time
    inc, dbmod, _eng, fake = hermetic(monkeypatch, tmp_path)
    with dbmod.get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES ('sel_dead2','conway-01',?,'SELL_TOKEN','SAFE',"
            " 10.0, 0.0001, 0.01, 'DEAD_TOKEN_WRITEOFF', '{}', ?)",
            (DEAD_MINT, time.time()),
        )
        conn.commit()
    out = inc.run_incinerator_sweep_safe("conway-01", dry_run=True)
    assert out.get("skipped") is None
    assert out["planned_batches"] >= 1
    assert out["planned_fee_sol"] <= 0.001
    assert fake.key_manager.sign_calls == 0


def test_fee_cap_refuses_before_signing(monkeypatch, tmp_path):
    import time
    inc, dbmod, _eng, fake = hermetic(monkeypatch, tmp_path)
    from config import config
    monkeypatch.setattr(config, "INCINERATOR_MAX_SOL_FEE_PER_SWEEP", 0.0)
    with dbmod.get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES ('sel_dead3','conway-01',?,'SELL_TOKEN','SAFE',"
            " 10.0, 0.0001, 0.01, 'DEAD_TOKEN_WRITEOFF', '{}', ?)",
            (DEAD_MINT, time.time()),
        )
        conn.commit()
    out = inc.run_incinerator_sweep_safe("conway-01", dry_run=False)
    assert str(out.get("skipped", "")).startswith("fee_cap")
    assert fake.key_manager.sign_calls == 0
