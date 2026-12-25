"""Real-money gas refill (USDC -> SOL swap) must obey the treasury spend caps.

Before this fix execute_gas_refill only checked its own GAS_REFILL_MAX_COST_USDC
and cooldown, so a refill could exceed PER_TX/HOURLY/DAILY/MONTHLY_LIMIT_USD.
No real swap: execute_jupiter_swap is stubbed and must not be reached.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from economic_core.gas_refill import execute_gas_refill  # noqa: E402

_DECISION = {"refill": True, "reason": "gas_below_floor", "amount_usdc": 1.0}


def _setup(monkeypatch):
    calls = []

    class _KM:
        def get_public_key(self):
            return "FakePublicKey11111111111111111111111111111111"

    class _RealAdapter:
        is_real_money = True
        key_manager = _KM()

        def get_usdc_balance(self):
            return 100.0

    import database as _db
    import finance as _fin
    import finance.jupiter_swap as _jup
    import security.mainnet_gate as _mg
    import security.multisig as _ms

    monkeypatch.setattr(_fin, "get_finance_adapter", lambda: _RealAdapter())
    monkeypatch.setattr(_db, "log_audit", lambda *a, **kw: None)
    monkeypatch.setattr(_mg, "assert_mainnet_ready", lambda: {"ready": True, "blocking": []})
    monkeypatch.setattr(_ms, "require_multisig", lambda tx_id, amount: None)
    monkeypatch.setattr(_jup, "execute_jupiter_swap",
                        lambda amount, pubkey, signer: calls.append(amount) or "stub_txid")
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 5.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 10.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 20.0)
    monkeypatch.setattr(config, "MONTHLY_LIMIT_USD", 200.0)
    return calls


def _spent(monkeypatch, micros):
    from guardrails import SecurityGuardrails
    monkeypatch.setattr(SecurityGuardrails, "_spent_usd_micros_since",
                        staticmethod(lambda since, agent_id=None, conn=None: micros))


def test_refill_above_per_tx_cap_never_swaps(monkeypatch):
    calls = _setup(monkeypatch)
    _spent(monkeypatch, 0)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 0.5)

    result = execute_gas_refill(_DECISION, agent_id="conway-01")

    assert result["ok"] is False
    assert result["reason"].startswith("spend_cap_denied")
    assert calls == []


def test_refill_over_daily_window_never_swaps(monkeypatch):
    calls = _setup(monkeypatch)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 1e9)
    _spent(monkeypatch, 19_500_000)  # $19.50 already spent; +$1 > $20 daily

    result = execute_gas_refill(_DECISION, agent_id="conway-01")

    assert result["ok"] is False
    assert "Daily" in result["reason"]
    assert calls == []


def test_refill_over_monthly_window_never_swaps(monkeypatch):
    calls = _setup(monkeypatch)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 1e9)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 1e9)
    _spent(monkeypatch, 199_500_000)

    result = execute_gas_refill(_DECISION, agent_id="conway-01")

    assert result["ok"] is False
    assert "Monthly" in result["reason"]
    assert calls == []


def test_refill_unvaluable_window_fails_closed(monkeypatch):
    calls = _setup(monkeypatch)
    from finance.spend_valuation import ValuationError
    from guardrails import SecurityGuardrails

    def _boom(since, agent_id=None, conn=None):
        raise ValuationError("no quote")

    monkeypatch.setattr(SecurityGuardrails, "_spent_usd_micros_since", staticmethod(_boom))

    result = execute_gas_refill(_DECISION, agent_id="conway-01")

    assert result["ok"] is False
    assert result["reason"].startswith("spend_cap_denied")
    assert calls == []


def test_refill_within_caps_reaches_swap(monkeypatch):
    calls = _setup(monkeypatch)
    _spent(monkeypatch, 0)
    import economy as _econ
    monkeypatch.setattr(_econ, "apply_gas_refill", lambda amount, agent_id=None: {"amount": amount})
    import economic_core.gas_refill as _gr
    monkeypatch.setattr(_gr, "_set_last_refill", lambda ts: None)

    result = execute_gas_refill(_DECISION, agent_id="conway-01")

    assert calls == [1.0]
    assert result["ok"] is True
