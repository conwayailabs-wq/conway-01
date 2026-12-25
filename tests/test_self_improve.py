"""Phase SI-1 — self-improvement policy gate & safe pipeline tests."""
import json
import time

import pytest

from config import config
from economic_core import self_improve as si


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        import json

        return json.dumps(self._payload).encode("utf-8")


# ─── Regression: digest resilience + LLM output-shape normalization ────────


def test_digest_survives_missing_position_exits_table(clean_state):
    """Regression: a missing position_exits table used to abort the whole
    digest inside the shared DB block, discarding the trade_proposals rows
    already fetched (digest returned 0 despite 12 real proposals)."""
    import sqlite3

    from database import get_db

    with get_db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS trade_proposals ("
            "id TEXT PRIMARY KEY, agent_id TEXT, mint TEXT, action TEXT, "
            "verdict TEXT, risk_score REAL, price_usd REAL, "
            "amount_usdc REAL, status TEXT, metadata TEXT, created_at REAL)"
        )
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
            " risk_score, price_usd, amount_usdc, status, created_at)"
            " VALUES ('t1', 'conway-01', 'Mint1111', 'BUY', 'SAFE', 0.1,"
            " 1.0, 1.0, 'EXECUTED', ?)",
            (time.time() - 60,),
        )
        # position_exits deliberately NOT created.
        conn.commit()

    digest = si.collect_performance_digest("conway-01")
    assert digest["proposals"] == 1
    assert digest["executed"] == 1
    assert digest["exits"] == []


def test_ask_llm_flattens_nested_change_values(monkeypatch):
    """Regression: gemma3:1b returns {"KEY": {"value": 0.1}} instead of the
    flat {"KEY": 0.1}; the policy gate rejected every change as non-numeric.
    The parser must flatten dict-shaped values to numbers."""
    payload = {
        "changes": {
            "TRADING_MAX_PROPOSE_USDC": {"value": 0.1},
            "TAKE_PROFIT_PCT": {"value": 5.0},
            "BAD_KEY": {"nonsense": True},
        },
        "reason": "reduce risk",
    }
    wrapped = {
        "choices": [{"message": {"content": json.dumps(payload)}}],
    }
    # Local LLM is opt-in (llm/local_llm_gate): this test exercises that path.
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    monkeypatch.setattr(
        si.urllib.request, "urlopen",
        lambda req, timeout=None: _FakeResp(wrapped),
    )
    out = si.ask_llm_for_tuning({"proposals": 10, "failed": 8})
    assert out["changes"] == {
        "TRADING_MAX_PROPOSE_USDC": 0.1,
        "TAKE_PROFIT_PCT": 5.0,
    }
    assert out["reason"] == "reduce risk"


def test_ask_llm_drops_all_non_numeric_changes(monkeypatch):
    payload = {"changes": {"TRADING_MAX_PROPOSE_USDC": {"value": "high"}}, "reason": "x"}
    wrapped = {"choices": [{"message": {"content": json.dumps(payload)}}]}
    monkeypatch.setattr(
        si.urllib.request, "urlopen",
        lambda req, timeout=None: _FakeResp(wrapped),
    )
    assert si.ask_llm_for_tuning({"proposals": 1}) == {}

"""Phase SI-1 — self-improvement policy gate & safe pipeline tests."""
import pytest

from config import config
from economic_core import self_improve as si


# ─── Policy gate: validate_tunables ────────────────────────────────────────


def test_gate_rejects_non_whitelisted_key():
    accepted, rejected = si.validate_tunables({"OPENAI_API_KEY": "x"})
    assert accepted == {}
    assert any("not whitelisted" in r for r in rejected)


def test_gate_rejects_non_numeric_value():
    accepted, rejected = si.validate_tunables({"TAKE_PROFIT_PCT": "high"})
    assert accepted == {}
    assert any("non-numeric" in r for r in rejected)


def test_gate_rejects_out_of_bounds():
    # LLM tries to RAISE per-proposal size above the boot ceiling
    accepted, rejected = si.validate_tunables({"TRADING_MAX_PROPOSE_USDC": 5.0})
    assert accepted == {}
    assert any("outside" in r for r in rejected)


def test_gate_accepts_in_bounds_change():
    accepted, rejected = si.validate_tunables({"TRADING_MAX_PROPOSE_USDC": 0.15})
    assert accepted == {"TRADING_MAX_PROPOSE_USDC": 0.15}
    assert rejected == []


def test_gate_mixed_changes_partial_accept():
    accepted, rejected = si.validate_tunables({
        "TAKE_PROFIT_PCT": 12.0,            # ok
        "STOP_LOSS_PCT": -90.0,             # out of bounds
        "MYSTERY_KEY": 1.0,                 # unknown
    })
    assert accepted == {"TAKE_PROFIT_PCT": 12.0}
    assert len(rejected) == 2


# ─── Safe pipeline: run_self_improve_safe ──────────────────────────────────


@pytest.fixture()
def clean_state(tmp_path, monkeypatch):
    """Point DB at a temp file and reset self-improve state."""
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "true")
    monkeypatch.setattr(config, "SELF_IMPROVE_ENABLED", True)
    monkeypatch.setattr(si, "_STATE_TABLE",
                        si._STATE_TABLE.replace("self_improve_state",
                                                "self_improve_state"))
    yield config


def test_safe_disabled_when_flag_off(clean_state, monkeypatch):
    monkeypatch.setattr(config, "SELF_IMPROVE_ENABLED", False)
    out = si.run_self_improve_safe()
    assert out["skipped"] == "disabled"
    assert out["applied"] == []


def test_safe_respects_interval_cooldown(clean_state, monkeypatch):
    monkeypatch.setattr(si, "_state_get", lambda k, d="": "9999999999.0"
                        if k == "last_run_ts" else d)
    out = si.run_self_improve_safe()
    assert out["skipped"] and "cooldown" in out["skipped"]


def test_safe_skips_when_no_trading_activity(clean_state, monkeypatch):
    monkeypatch.setattr(si, "_state_get", lambda k, d="": "0")
    monkeypatch.setattr(si, "collect_performance_digest",
                        lambda *a, **k: {"proposals": 0})
    out = si.run_self_improve_safe()
    assert "no recent trading activity" in out["skipped"]


def test_safe_applies_validated_llm_changes(clean_state, monkeypatch):
    monkeypatch.setattr(si, "_state_get", lambda k, d="": "0")
    monkeypatch.setattr(si, "collect_performance_digest",
                        lambda *a, **k: {"proposals": 10, "failed": 8})
    monkeypatch.setattr(si, "ask_llm_for_tuning", lambda digest, timeout=60.0:
                        {"changes": {"TRADING_MAX_PROPOSE_USDC": 0.12},
                         "reason": "many failures, reduce size"})
    seen = {}
    monkeypatch.setattr(si, "apply_tunables",
                        lambda acc, reason, agent_id="conway-01":
                        seen.update(acc) or [f"{k} applied" for k in acc])
    out = si.run_self_improve_safe()
    assert out["applied"] and seen == {"TRADING_MAX_PROPOSE_USDC": 0.12}


def test_safe_never_raises_on_internal_error(clean_state, monkeypatch):
    monkeypatch.setattr(si, "_state_get", lambda k, d="": "0")

    def boom(*a, **k):
        raise RuntimeError("digest exploded")
    monkeypatch.setattr(si, "collect_performance_digest", boom)
    out = si.run_self_improve_safe()
    assert "error" in (out["skipped"] or "")
