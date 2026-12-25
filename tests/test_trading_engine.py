"""Phase M2.5-B — Trading engine tests (hermetic, no network).

Patches the real market-data layer (skills/memecoins/tools.py) so nothing ever
touches the wire. Verifies the fail-closed gating order of propose_trade() and
the human-approval queue (list/approve/reject — STAGE-ONLY).
"""
import sqlite3
import tempfile
import time
from unittest.mock import patch

import pytest

from config import config
from database import get_db
from economic_core.trading_engine import (
    approve_proposal,
    evaluate_candidates,
    list_proposals,
    propose_trade,
    score_token,
    reject_proposal,
    run_propose_trade_safe,
)
from agents_store import DEFAULT_AGENT_ID


@pytest.fixture(autouse=True)
def _policy_open(monkeypatch):
    """Machinery tests isolate the production policy gate (stays closed live).

    Same convention as test_phase38_autonomous_propose.py: open the documented
    empty-reason path, but preserve the legitimate "disabled" return when the
    engine flag is off (test_propose_disabled_is_noop validates it)."""
    from economic_core import trading_engine as _te

    def _reason() -> str:
        if not getattr(_te.config, "TRADING_ENGINE_ENABLED", False):
            return "disabled"
        return ""

    monkeypatch.setattr(_te, "_proposal_policy_reason", _reason)
    yield


@pytest.fixture(autouse=True)
def _isolated_db(monkeypatch, tmp_path):
    """Each test gets a fresh DB: no cooldown/memory bleed between tests."""
    db = str(tmp_path / "trading_engine_test.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db)
    import database

    database._DB_PATH = db
    database.init_db()
    from economic_core import trading_engine as _te

    _te._ensure_table()
    yield db


def _mint() -> str:
    """A Gate-0-valid Solana mint (fake base58 pubkeys are refused by design)."""
    from solders.keypair import Keypair

    return str(Keypair().pubkey())


_M_MINT111 = _mint()
_M_MINT222 = _mint()
_M_MINT333 = _mint()
_M_MINT444 = _mint()
_M_MINT555 = _mint()
_M_MINT666 = _mint()
_M_MINT777 = _mint()
_M_MINT888 = _mint()
_M_MINT999 = _mint()
_M_MINTA = _mint()
_M_MINTAPPROVE = _mint()
_M_MINTAPPROVE2 = _mint()
_M_MINTB = _mint()
_M_MINTREJECT = _mint()


_PX = 100.0  # stub strict SOL spend price (USD)


def _enable(monkeypatch, max_amount=0.025):
    """Sizing is SOL-native: propose_trade() spends SOL (amount_usdc is the
    legacy column name; the gate reads TRADING_MAX/MIN_PROPOSE_SOL)."""
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_SOL", max_amount)
    # Pin the CODE default floor so operator env never leaks into the gate0e math.
    monkeypatch.setattr(config, "TRADING_MIN_PROPOSE_SOL", 0.005)
    # Live .secrets/.env pins TRADING_ALLOWED_VERDICTS=SAFE; tests exercise
    # the SAFE+MODERATE contract, so pin the allowlist hermetically.
    monkeypatch.setattr(config, "TRADING_ALLOWED_VERDICTS", "SAFE,MODERATE")
    # Pin the clamp fraction to the CODE default (0.8) for the same reason.
    monkeypatch.setattr(config, "TRADING_BALANCE_CLAMP_FRACTION", 0.8)
    # T-1: the row stores USD valued at the strict spend price; pin both the
    # price and a USD cap wide enough that the proposal clamp stays out of the way.
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", lambda *a, **k: _PX)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 10.0)
    # The macro oracle reads the LIVE market; a real RISK_OFF day downgrades
    # MODERATE -> HIGH_RISK. Pin NEUTRAL so verdict tests stay hermetic.
    monkeypatch.setattr("skills.finance.macro_oracle.get_macro_climate",
                        lambda *a, **k: {"climate": "NEUTRAL"})


def _tools_patch(*, price_error=False, verdict="SAFE", risk_score=10, price_usd=0.0012):
    """Return a context that patches skills.memecoins.tools functions."""

    def _fake_price(mint):
        if price_error:
            return {"error": "network down"}
        return {"mint": mint, "price_usd": price_usd, "source": "jupiter", "fetched_at": 1.0}

    def _fake_risk(mint):
        return {
            "mint": mint,
            "risk_score": risk_score,
            "verdict": verdict,
            "factors": {"holder_count": 150},
            "analyzed_at": 1.0,
            "recommendation": "RESEARCH" if verdict == "SAFE" else "NEUTRAL",
        }

    def _fake_liq(mint):
        return {"mint": mint, "total_liquidity_usd": 5000.0, "analyzed_at": 1.0}

    return patch.multiple(
        "skills.memecoins.tools",
        fetch_token_price=_fake_price,
        analyze_token_risk=_fake_risk,
        analyze_liquidity=_fake_liq,
    )


def _count_proposals():
    # Fail-closed: the table only exists once a proposal was actually staged
    # (propose_trade creates it AFTER all gates pass). "No table" => 0 proposals.
    with get_db() as conn:
        try:
            row = conn.execute("SELECT COUNT(*) AS c FROM trade_proposals").fetchone()
        except Exception:
            return 0
    return int(row["c"])


# ---------------------------------------------------------------------------
# score_token — fail-closed on incomplete data
# ---------------------------------------------------------------------------

def test_score_token_price_error_blocks_signal():
    with _tools_patch(price_error=True):
        s = score_token(_M_MINT111)
    assert s["score_ok"] is False
    assert s["reason"] == "price unavailable"


# ---------------------------------------------------------------------------
# propose_trade — gating order (each fail-closed)
# ---------------------------------------------------------------------------

def test_propose_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", False)
    res = propose_trade(_M_MINT333, 0.05)
    assert res == {"proposed": False, "reason": "disabled"}


def test_propose_amount_cap_enforced(monkeypatch):
    _enable(monkeypatch, max_amount=0.25)
    with _tools_patch(verdict="SAFE"):
        res = propose_trade(_M_MINT444, 1.0)
    assert res["proposed"] is False
    assert "amount" in res["reason"]


def test_propose_honeypot_blocked_by_verdict(monkeypatch):
    _enable(monkeypatch)
    with _tools_patch(verdict="HONEYPOT", risk_score=85):
        res = propose_trade(_M_MINT555, 0.01)
    assert res["proposed"] is False
    assert res["reason"].startswith("verdict")


def test_propose_price_error_never_bets(monkeypatch):
    _enable(monkeypatch)
    with _tools_patch(price_error=True):
        res = propose_trade(_M_MINT666, 0.01)
    assert res["proposed"] is False
    assert res["reason"] == "price unavailable"
    assert _count_proposals() == 0


# ---------------------------------------------------------------------------
# evaluate_candidates
# ---------------------------------------------------------------------------

def test_evaluate_candidates_disabled(monkeypatch):
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", False)
    res = evaluate_candidates([_M_MINT999, _M_MINT888])
    assert res["disabled"] is True
    assert res["evaluated"] == 0


def test_evaluate_candidates_scores_and_sorts(monkeypatch):
    _enable(monkeypatch)

    def _fake_price(mint):
        price_map = {_M_MINTA: 0.001, _M_MINTB: 0.02}
        return {"mint": mint, "price_usd": price_map.get(mint, 0.01), "source": "jupiter", "fetched_at": 1.0}

    def _fake_risk(mint):
        score = {_M_MINTA: 10, _M_MINTB: 25}.get(mint, 50)
        verdict = "SAFE" if score < 30 else "MODERATE"
        return {"mint": mint, "risk_score": score, "verdict": verdict, "factors": {}, "analyzed_at": 1.0, "recommendation": "RESEARCH"}

    def _fake_liq(mint):
        return {"mint": mint, "total_liquidity_usd": 1000.0, "analyzed_at": 1.0}

    def _no_rpc(mint):
        raise RuntimeError("on-chain risk read disabled in tests")

    # The Pareto 80/20 market filter is covered by its own tests; here it is
    # opened so the score/sort contract is exercised without any network.
    with patch.multiple(
        "skills.memecoins.tools",
        fetch_token_price=_fake_price,
        analyze_token_risk=_fake_risk,
        analyze_liquidity=_fake_liq,
    ), patch("skills.memecoins.real_risk.analyze_token_risk_real", _no_rpc), patch(
        "economic_core.pareto_filter.compute_pareto_score",
        lambda mint, data: {"pass": True, "tier": "TOP", "score": 100.0, "reasons": []},
    ):
        res = evaluate_candidates([_M_MINTB, _M_MINTA], top=2,
                                  include_watchlist=False)
    assert res["disabled"] is False
    assert res["evaluated"] == 2
    # Sorted by risk ascending → tokA (10) first.
    assert res["scores"][0]["mint"] == _M_MINTA


# ---------------------------------------------------------------------------
# propose_trade — happy path (staging only, never execution)
# ---------------------------------------------------------------------------

def test_propose_safe_token_stages_proposal(monkeypatch):
    _enable(monkeypatch)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINT777, 0.02, agent_id=DEFAULT_AGENT_ID)
    assert res["proposed"] is True
    proposal = res["proposal"]
    assert proposal["status"] == "PENDING_APPROVAL"
    assert proposal["mint"] == _M_MINT777
    assert proposal["amount_sol"] == 0.02
    assert proposal["amount_usdc"] == pytest.approx(0.02 * _PX)  # USD (T-1)
    assert _count_proposals() == 1


def test_propose_is_stage_only_no_money_moves(monkeypatch):
    """A proposal must never touch the wallet/chain — only the DB row + audit."""
    _enable(monkeypatch)
    with _tools_patch(verdict="MODERATE", risk_score=40, price_usd=0.0004):
        res = run_propose_trade_safe(mint=_M_MINT888, amount_usdc=0.01)
    assert res["proposed"] is True, res
    # No signatures, no transactions table side effects from the proposal itself.
    with get_db() as conn:
        tx_count = conn.execute("SELECT COUNT(*) AS c FROM transactions").fetchone()
    assert int(tx_count["c"]) == 0


def test_score_token_returns_real_signal():
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        s = score_token(_M_MINT222)
    assert s["score_ok"] is True
    assert s["price_usd"] == 0.0012
    assert s["verdict"] == "SAFE"
    assert s["source"] == "jupiter"



# ─── Gate 0e: balance-aware sizing (real money only) ────────────────────────


class _FakeRealAdapter:
    """Stands in for the Solana adapter: is_real_money=True, injectable SOL."""

    def __init__(self, sol, raise_on_read=False):
        self._sol = sol
        self._raise = raise_on_read
        self.is_real_money = True

    def get_sol_balance(self):
        if self._raise:
            raise RuntimeError("rpc down")
        return self._sol


class _UnreachableWallet:
    """The wallet fallback must never reach a real RPC/keypair in tests."""

    def __init__(self, *a, **k):
        raise RuntimeError("wallet unavailable in tests")


def _patch_real_adapter(monkeypatch, sol, raise_on_read=False):
    import finance as _finance
    import wallet as _wallet

    monkeypatch.setattr(
        _finance, "get_finance_adapter", lambda: _FakeRealAdapter(sol, raise_on_read)
    )
    monkeypatch.setattr(_wallet, "SolanaAgentWallet", _UnreachableWallet)


def test_gate0e_clamps_proposal_to_live_balance(monkeypatch):
    """0.05 SOL proposed with 0.05 SOL live -> (0.05 - 0.01 gas) * 0.8 = 0.032."""
    _enable(monkeypatch, max_amount=0.05)
    _patch_real_adapter(monkeypatch, sol=0.05)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINT999, 0.05, agent_id=DEFAULT_AGENT_ID)
    assert res["proposed"] is True
    assert res["proposal"]["amount_sol"] == pytest.approx(0.032, abs=1e-6)
    assert res["proposal"]["amount_usdc"] == pytest.approx(0.032 * _PX, abs=1e-4)


def test_gate0e_refuses_when_affordable_below_floor(monkeypatch):
    """Tiny wallet (0.015 SOL -> affordable 0.004 < floor 0.005) = honest refusal."""
    _enable(monkeypatch)
    _patch_real_adapter(monkeypatch, sol=0.015)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINTA, 0.02, agent_id=DEFAULT_AGENT_ID)
    assert res["proposed"] is False
    assert "insufficient SOL" in res["reason"]


def test_gate0e_fail_closed_on_balance_read_error(monkeypatch):
    """RPC down during sizing (and no wallet fallback) -> never propose blindly."""
    _enable(monkeypatch)
    _patch_real_adapter(monkeypatch, sol=5.0, raise_on_read=True)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINTB, 0.02, agent_id=DEFAULT_AGENT_ID)
    assert res["proposed"] is False
    assert "insufficient SOL" in res["reason"]
    assert _count_proposals() == 0


def test_gate0e_adapter_failure_is_fail_closed(monkeypatch):
    """The adapter itself unavailable -> explicit refusal, nothing staged."""
    import finance as _finance

    _enable(monkeypatch)

    def _boom():
        raise RuntimeError("adapter down")

    monkeypatch.setattr(_finance, "get_finance_adapter", _boom)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINTB, 0.02, agent_id=DEFAULT_AGENT_ID)
    assert res == {"proposed": False, "reason": "sol balance read failed"}
    assert _count_proposals() == 0


def test_gate0e_mock_ledger_unaffected(monkeypatch):
    """Mock-ledger adapter (is_real_money=False) skips the clamp entirely."""
    _enable(monkeypatch)
    # Real finance adapter in tests is the mock ledger; no patch needed.
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINTREJECT, 0.02, agent_id=DEFAULT_AGENT_ID)
    assert res["proposed"] is True
    assert res["proposal"]["amount_sol"] == 0.02  # unclamped
    assert res["proposal"]["amount_usdc"] == pytest.approx(0.02 * _PX)

def test_score_token_invalid_mint():
    assert score_token("")["score_ok"] is False


# ---------------------------------------------------------------------------
# Human-approval queue (STAGE-ONLY: approval authorizes intent, not execution)
# ---------------------------------------------------------------------------

def test_list_proposals_empty_when_none_staged(monkeypatch):
    _enable(monkeypatch)
    assert list_proposals() == []


def test_approve_proposal_transitions_ready(monkeypatch):
    _enable(monkeypatch)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINTAPPROVE, 0.01, agent_id=DEFAULT_AGENT_ID)
    assert res["proposed"] is True
    pid = res["proposal"]["id"]

    updated = approve_proposal(pid)
    assert updated["status"] == "READY"
    assert [r["id"] for r in list_proposals(status="READY")] == [pid]
    # The staged row is no longer awaiting approval.
    assert list_proposals(status="PENDING_APPROVAL") == []


def test_approve_twice_fails(monkeypatch):
    _enable(monkeypatch)
    with _tools_patch(verdict="SAFE", risk_score=10, price_usd=0.0012):
        res = propose_trade(_M_MINTAPPROVE2, 0.01)
    assert res["proposed"] is True, res
    pid = res["proposal"]["id"]
    approve_proposal(pid)
    with pytest.raises(ValueError, match="not found or already processed"):
        approve_proposal(pid)


def test_reject_proposal_transitions_rejected(monkeypatch):
    _enable(monkeypatch)
    with _tools_patch(verdict="MODERATE", risk_score=40, price_usd=0.0004):
        res = propose_trade(_M_MINTREJECT, 0.01)
    assert res["proposed"] is True, res
    pid = res["proposal"]["id"]

    rejected = reject_proposal(pid)
    assert rejected["status"] == "REJECTED"
    assert [r["id"] for r in list_proposals(status="REJECTED")] == [pid]
    assert list_proposals(status="PENDING_APPROVAL") == []


def test_transition_unknown_proposal_fails():
    with pytest.raises(ValueError, match="not found or already processed"):
        approve_proposal("trd_does_not_exist")
