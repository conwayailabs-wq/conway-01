"""T-1 / T-2 (audit 2026-10-12): BUY units, strict spend price, on-chain balance.

Hermetic: no network, isolated DB, every price/balance reader stubbed.
Contract:
  * a BUY proposal is SIZED in SOL but STORED in USD (`amount_usdc`), valued
    with the strict spend price; unknown price -> no proposal;
  * execution compares that USD value with the USD cap (0 cap = block) and
    converts USD -> SOL exactly once with the strict spend price;
  * balance decisions only use an on-chain-sourced SOL reading.
"""
import time

import pytest

from config import config
from tests.strict_quote import strict_quote

LENIENT_PX = 105.0  # config.SOL_USD_PRICE-style fallback: must never decide a spend
STRICT_PX = 150.0


@pytest.fixture(autouse=True)
def _isolated_db(monkeypatch, tmp_path):
    db = str(tmp_path / "t1_units.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db)
    import database

    database._DB_PATH = db
    database.init_db()
    from economic_core import trading_engine as te

    te._ensure_table()
    yield db


def _mint() -> str:
    from solders.keypair import Keypair

    return str(Keypair().pubkey())


def _prices(monkeypatch, strict):
    import economic_core.sol_price as sp

    monkeypatch.setattr(sp, "get_sol_price", lambda *a, **k: LENIENT_PX)
    monkeypatch.setattr(sp, "get_sol_spend_quote", strict_quote(strict))


# ── propose_trade ────────────────────────────────────────────────────────


class _Adapter:
    is_real_money = True

    def __init__(self, sol=None):
        self._sol = sol

    def get_sol_balance(self):
        if self._sol is None:
            raise RuntimeError("rpc down")
        return self._sol


class _PersistedWallet:
    """get_balances() returns the persisted DB figure when RPC failed."""

    def get_balances(self, *a, **k):
        return 5.0, 0.0


def _propose(monkeypatch, *, sol, strict, amount=0.02, cap=10.0):
    import finance
    import wallet
    from economic_core import trading_engine as te

    monkeypatch.setattr(te, "_proposal_policy_reason", lambda: "")
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_SOL", 0.025)
    monkeypatch.setattr(config, "TRADING_MIN_PROPOSE_SOL", 0.005)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", cap)
    monkeypatch.setattr(config, "TRADING_BALANCE_CLAMP_FRACTION", 0.8)
    monkeypatch.setattr(config, "TRADING_ALLOWED_VERDICTS", "SAFE")
    monkeypatch.setattr(finance, "get_finance_adapter", lambda: _Adapter(sol))
    monkeypatch.setattr(wallet, "SolanaAgentWallet", _PersistedWallet)
    _prices(monkeypatch, strict)
    score = {"score_ok": True, "verdict": "SAFE", "risk_score": 10, "price_usd": 0.001}
    return te.propose_trade(_mint(), amount, risk_override=score)


def test_buy_proposal_stores_usd_value_of_the_sol_size(monkeypatch):
    out = _propose(monkeypatch, sol=1.0, strict=STRICT_PX)
    assert out["proposed"] is True
    p = out["proposal"]
    assert p["amount_usdc"] == pytest.approx(0.02 * STRICT_PX)  # USD, not SOL
    assert p["amount_sol"] == pytest.approx(0.02)
    from database import get_db

    with get_db() as conn:
        row = conn.execute("SELECT amount_usdc FROM trade_proposals WHERE id = ?",
                           (p["id"],)).fetchone()
    assert float(row[0]) == pytest.approx(0.02 * STRICT_PX)


def test_buy_proposal_blocks_on_unknown_strict_price(monkeypatch):
    out = _propose(monkeypatch, sol=1.0, strict=0.0)
    assert out["proposed"] is False
    assert "price" in out["reason"]


def test_buy_proposal_never_sizes_on_a_persisted_balance(monkeypatch):
    """RPC down: the wallet's persisted 5 SOL must not size a proposal."""
    out = _propose(monkeypatch, sol=None, strict=STRICT_PX)
    assert out["proposed"] is False


def test_buy_proposal_clamped_down_to_usd_cap(monkeypatch):
    """0.02 SOL @150 = $3 > $1 cap -> SOL size cut to floor(1/150), USD <= cap."""
    out = _propose(monkeypatch, sol=1.0, strict=STRICT_PX, cap=1.0)
    assert out["proposed"] is True
    p = out["proposal"]
    assert p["amount_sol"] < 0.02
    assert p["amount_sol"] <= 1.0 / STRICT_PX
    assert p["amount_sol"] == pytest.approx(1.0 / STRICT_PX, abs=1e-9)
    assert p["amount_usdc"] <= 1.0
    assert p["amount_usdc"] == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize("cap", [0.0101, 0.333333, 0.7777777, 1.0, 2.5, 2.9999999])
def test_buy_proposal_never_exceeds_usd_cap(monkeypatch, cap):
    out = _propose(monkeypatch, sol=1.0, strict=STRICT_PX, cap=cap, amount=0.025)
    if out["proposed"]:
        p = out["proposal"]
        assert p["amount_usdc"] <= cap
        assert p["amount_sol"] * STRICT_PX <= cap
    else:  # clamped below the SOL minimum -> refused, never staged
        assert "minimum" in out["reason"]


def test_buy_proposal_clamped_below_sol_minimum_is_refused(monkeypatch):
    out = _propose(monkeypatch, sol=1.0, strict=STRICT_PX, cap=0.5)  # 0.0033 SOL < 0.005
    assert out["proposed"] is False
    assert "minimum" in out["reason"]


@pytest.mark.parametrize("cap", [0.0, -1.0])
def test_buy_proposal_refused_when_usd_cap_not_positive(monkeypatch, cap):
    out = _propose(monkeypatch, sol=1.0, strict=STRICT_PX, cap=cap)
    assert out["proposed"] is False
    assert "cap" in out["reason"]
    from database import get_db

    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM trade_proposals").fetchone()[0] == 0


# ── execute_trade_swap (BUY leg) ─────────────────────────────────────────


@pytest.fixture
def wired(monkeypatch):
    import economic_core.trade_execution as tex
    import finance.jupiter_swap as jsw

    monkeypatch.setattr("security.mainnet_gate.assert_mainnet_ready", lambda: None,
                        raising=False)
    monkeypatch.setattr("security.multisig.require_multisig", lambda *a, **k: None,
                        raising=False)
    calls = []

    def _fake_buy(amount_sol, mint, pubkey, signer):
        calls.append(amount_sol)
        return "BUY_SIG"

    monkeypatch.setattr(jsw, "execute_jupiter_swap_generic", _fake_buy)
    monkeypatch.setattr(tex, "execute_jupiter_swap_generic", _fake_buy, raising=False)
    return tex, calls


class _Signer:
    def get_public_key(self):
        return "WALLET"


def _ready_buy(amount_usdc):
    from database import get_db

    pid = f"t1_{time.time_ns()}"
    mint = _mint()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score,"
            " price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES (?, 'conway-01', ?, 'BUY_MEMECOIN', 'SAFE', 10, 0.001, ?, 'READY', '{}', ?)",
            (pid, mint, amount_usdc, time.time()),
        )
        conn.commit()
    return {"id": pid, "mint": mint, "amount_usdc": amount_usdc,
            "price_usd": 0.001, "action": "BUY_MEMECOIN"}


def test_buy_converts_usd_to_sol_once_with_strict_price(wired, monkeypatch):
    tex, calls = wired
    _prices(monkeypatch, STRICT_PX)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 5.0)
    out = tex.execute_trade_swap(_ready_buy(3.0), _Signer())
    assert out["ok"] is True
    assert calls == [pytest.approx(3.0 / STRICT_PX)]


def test_buy_blocks_when_strict_price_unknown(wired, monkeypatch):
    tex, calls = wired
    _prices(monkeypatch, 0.0)  # lenient would still say 105
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 5.0)
    out = tex.execute_trade_swap(_ready_buy(3.0), _Signer())
    assert out["ok"] is False
    assert calls == []


def test_zero_usd_cap_blocks_every_buy(wired, monkeypatch):
    tex, calls = wired
    _prices(monkeypatch, STRICT_PX)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 0.0)
    out = tex.execute_trade_swap(_ready_buy(0.10), _Signer())
    assert out["ok"] is False
    assert "exceeds cap" in out["reason"]
    assert calls == []


# ── T-2: _get_sol_balance only trusts an on-chain reading ─────────────────


def _snapshot(monkeypatch, value, source):
    import wallet

    snap = {"SOL": {"value": value, "source": source, "persisted": 0.42},
            "USDC": {"value": None, "source": "unknown", "persisted": 1.0},
            "observed_at": time.time()}
    monkeypatch.setattr(wallet.agent_wallet, "get_balance_snapshot", lambda *a, **k: snap)


def test_sol_balance_unknown_when_rpc_failed(monkeypatch):
    from economic_core import trading_engine as te

    _snapshot(monkeypatch, None, "unknown")
    assert te._get_sol_balance() is None


def test_sol_balance_from_onchain_reading(monkeypatch):
    from economic_core import trading_engine as te

    _snapshot(monkeypatch, 0.42, "onchain")
    assert te._get_sol_balance() == 0.42
