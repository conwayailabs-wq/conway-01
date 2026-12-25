"""Phase 38 — Autonomous gas refill (USDC → SOL) test suite (hermetic).

Covers the fail-closed decision ladder of ``economic_core/gas_refill.py``
and the ledger conversion of ``economy.apply_gas_refill``:

  1. Flag OFF -> disabled (default posture unchanged);
  2. Autonomy gate closed -> refused;
  3. Gas at/above floor -> gas_ok (no refill);
  4. Cooldown active -> refused;
  5. Real-adapter mode without GAS_REFILL_ALLOW_REAL_SWAP -> refused;
  6. Happy path (mock ledger): sizing + ledger conversion + kv cursor;
  7. Sizing capped by GAS_REFILL_MAX_COST_USDC and operating funds;
  8. Bad SOL price / insufficient funds -> refused;
  9. run_gas_refill_safe never raises (error containment).

No network, no real RPC, no real money.
"""
import pytest

from config import config
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from database import autonomy_kv_delete


@pytest.fixture(autouse=True)
def _clean_state():
    autonomy_kv_delete("gas_refill_last_at")
    yield
    autonomy_kv_delete("gas_refill_last_at")


def _set_agent(**fields) -> None:
    update_agent(DEFAULT_AGENT_ID, fields)


def _enable(monkeypatch, **overrides) -> None:
    """Open every gate with safe mock-ledger defaults."""
    monkeypatch.setattr(config, "GAS_REFILL_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
    monkeypatch.setattr(config, "GAS_REFILL_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(config, "GAS_REFILL_TARGET_SOL", 0.05)
    monkeypatch.setattr(config, "GAS_REFILL_MAX_COST_USDC", 25.0)
    monkeypatch.setattr(config, "GAS_REFILL_FEE_BPS", 50)
    monkeypatch.setattr(config, "SOL_USD_PRICE", 150.0)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", False)
    for key, value in overrides.items():
        monkeypatch.setattr(config, key, value)


# ===========================================================================
# 1-4. decision ladder
# ===========================================================================

def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "GAS_REFILL_ENABLED", False)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is False
    assert res["reason"] == "disabled"


def test_autonomy_gate_closed_blocks(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", False)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is False
    assert "autonomous execution disabled" in res["reason"]


def test_gas_ok_when_above_floor(monkeypatch):
    _enable(monkeypatch)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.01)
    assert res["refill"] is False
    assert res["reason"] == "gas_ok"


def test_cooldown_blocks_second_refill(monkeypatch):
    _enable(monkeypatch, GAS_REFILL_COOLDOWN_SECONDS=3600.0)
    from database import autonomy_kv_set
    from economic_core import gas_refill as gr

    autonomy_kv_set("gas_refill_last_at", str(__import__("time").time()))
    res = gr.evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is False
    assert res["reason"] == "cooldown"


# ===========================================================================
# 2. sizing + caps
# ===========================================================================

def test_sizing_targets_floor_and_respects_fee(monkeypatch):
    _enable(monkeypatch)
    from economic_core.gas_refill import evaluate_gas_refill

    _set_agent(bucket_operational=10.0, usdc_balance=10.0, sol_balance=0.0)
    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is True
    assert res["reason"] == "gas_below_floor"
    # 0.05 SOL @150 USD + 50bps fee -> ~7.5375 USDC
    assert res["amount_usdc"] == pytest.approx(0.05 * 150.0 / 0.995, abs=1e-3)


def test_sizing_capped_by_max_cost(monkeypatch):
    _enable(monkeypatch, GAS_REFILL_MAX_COST_USDC=1.0)
    _set_agent(bucket_operational=10.0, usdc_balance=10.0, sol_balance=0.0)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is True
    assert res["amount_usdc"] == pytest.approx(1.0, abs=1e-4)


def test_sizing_capped_by_operating_funds(monkeypatch):
    _enable(monkeypatch)
    _set_agent(bucket_operational=2.0, usdc_balance=2.0, sol_balance=0.0)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is True
    assert res["amount_usdc"] == pytest.approx(2.0, abs=1e-4)


def test_bad_sol_price_refuses(monkeypatch):
    _enable(monkeypatch, SOL_USD_PRICE=0.0)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is False
    assert res["reason"] == "bad_sol_price"


def test_zero_operating_funds_refuses(monkeypatch):
    _enable(monkeypatch)
    _set_agent(bucket_operational=0.0, usdc_balance=0.0, sol_balance=0.0)
    from economic_core.gas_refill import evaluate_gas_refill

    res = evaluate_gas_refill(real_sol=0.0)
    assert res["refill"] is False
    assert res["reason"].startswith("insufficient_operating_funds")


# ===========================================================================
# 3. real-money fail-closed
# ===========================================================================

def test_real_money_without_swap_flag_refuses(monkeypatch):
    from finance import factory

    monkeypatch.setenv("FINANCE_BACKEND", "solana_adapter")
    factory.reset_finance_adapter_for_tests()
    try:
        _enable(monkeypatch)
        from economic_core.gas_refill import evaluate_gas_refill

        res = evaluate_gas_refill(real_sol=0.0)
        assert res["refill"] is False
        assert res["reason"] == "real_swap_blocked_by_config"
    finally:
        factory.reset_finance_adapter_for_tests()


def test_real_money_with_swap_flag_allows_decision(monkeypatch):
    from finance import factory

    monkeypatch.setenv("FINANCE_BACKEND", "solana_adapter")
    factory.reset_finance_adapter_for_tests()
    try:
        _enable(monkeypatch)
        monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
        _set_agent(bucket_operational=10.0, usdc_balance=10.0, sol_balance=0.0)
        from economic_core.gas_refill import evaluate_gas_refill

        res = evaluate_gas_refill(real_sol=0.0)
        # Decision may proceed (actual swap goes through the broadcast pipeline).
        assert res["refill"] is True
    finally:
        factory.reset_finance_adapter_for_tests()


# ===========================================================================
# 4. execution + safe wrapper
# ===========================================================================

def test_execute_converts_ledger_and_sets_cursor(monkeypatch):
    _enable(monkeypatch)
    from database import autonomy_kv_get
    from economic_core.gas_refill import evaluate_gas_refill, execute_gas_refill

    _set_agent(bucket_operational=10.0, usdc_balance=10.0, sol_balance=0.001)
    decision = evaluate_gas_refill(real_sol=0.0)
    assert decision["refill"] is True

    result = execute_gas_refill(decision, DEFAULT_AGENT_ID)
    assert result["ok"] is True
    assert result["sol_out"] > 0

    agent = get_agent(DEFAULT_AGENT_ID)
    assert agent["sol_balance"] == pytest.approx(0.001 + result["sol_out"], abs=1e-9)
    assert agent["bucket_operational"] == pytest.approx(
        10.0 - result["amount_usdc"], abs=1e-4
    )
    # kv cursor advanced
    assert float(autonomy_kv_get("gas_refill_last_at") or 0.0) > 0


def test_execute_rejects_non_refill_decision():
    from economic_core.gas_refill import execute_gas_refill

    res = execute_gas_refill({"refill": False, "reason": "gas_ok"})
    assert res == {"ok": False, "reason": "gas_ok"}


def test_safe_wrapper_captures_error(monkeypatch):
    _enable(monkeypatch)
    from economic_core import gas_refill as gr

    def _boom(agent_id):
        raise RuntimeError("simulated ledger outage")

    monkeypatch.setattr(gr, "evaluate_gas_refill", _boom)
    out = gr.run_gas_refill_safe(DEFAULT_AGENT_ID)
    assert out["ok"] is False
    assert "error: simulated ledger outage" in out["reason"]


def test_safe_wrapper_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "GAS_REFILL_ENABLED", False)
    from economic_core.gas_refill import run_gas_refill_safe

    out = run_gas_refill_safe(DEFAULT_AGENT_ID)
    assert out["refill"] is False
    assert out["reason"] == "disabled"
