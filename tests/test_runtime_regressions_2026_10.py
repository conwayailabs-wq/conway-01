"""Regressions for runtime defects confirmed by the CI lint gate (2026-10).

Each one was silently swallowed by a broad ``except`` and turned into a wrong
result: an undefined name in the LP block, a non-existent import that made a
balance read as 0.0, a buyback calling a function that does not exist, a
duplicated module body overriding the real one, a health endpoint importing a
missing helper, and a gate that failed OPEN on an ImportError.

Hermetic: no network, no signing, fakes only.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from config import config
from tests.strict_quote import strict_quote

ROOT = Path(__file__).resolve().parents[1]


def _tree(rel: str) -> ast.Module:
    return ast.parse((ROOT / rel).read_text(encoding="utf-8-sig"))


# ── autonomy_loop LP block ────────────────────────────────────────────────


def test_lp_block_calls_scan_only_with_defined_names():
    calls = [n for n in ast.walk(_tree("agent_core/autonomy_loop.py"))
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "scan_lp_opportunities"]
    assert len(calls) == 1
    kw = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(kw["adapter"], ast.Constant) and kw["adapter"].value is None   # scan only
    assert ast.unparse(kw["agent_id"]) == "self.agent_id"


# ── no module may silently redefine its own functions ─────────────────────


@pytest.mark.parametrize("rel", ["agent_core/work_fulfillment.py", "agent_core/autonomy_loop.py",
                                 "finance/signing.py", "security/signer_policy.py",
                                 "security/network.py", "agent_core/debt_service_converter.py"])
def test_no_duplicate_top_level_functions(rel):
    names = [n.name for n in _tree(rel).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    dupes = sorted({n for n in names if names.count(n) > 1})
    assert not dupes, f"{rel} redefines {dupes}"


def test_work_fulfillment_keeps_the_effective_contract(monkeypatch):
    """The surviving definitions are the ones that were in effect: the
    caller owns cadence (no hidden interval gate), counts are reported."""
    import agent_core.work_fulfillment as wf

    calls = []
    monkeypatch.setattr(config, "WORK_FULFILLMENT_ENABLED", True, raising=False)
    monkeypatch.setattr(wf, "process_pending_orders",
                        lambda limit=3: calls.append(limit) or {"claimed": 0, "delivered": 0, "failed": 0})
    for _ in range(2):
        out = wf.run_work_fulfillment_safe()
        assert out["counts"] == {"claimed": 0, "delivered": 0, "failed": 0} and out["observed"] is False
    assert len(calls) == 2
    monkeypatch.setattr(config, "WORK_FULFILLMENT_ENABLED", False, raising=False)
    assert wf.run_work_fulfillment_safe()["skipped"] == "disabled"


# ── debt service converter ────────────────────────────────────────────────


class _Adapter:
    is_real_money = True

    def __init__(self, sol=None, usdc=None, pubkey="Agent1111111111111111111111111111111111111"):
        self._sol, self._usdc = sol, usdc

        class _KM:
            @staticmethod
            def get_public_key():
                return pubkey
        self.key_manager = _KM()

    def get_sol_balance(self):
        if self._sol is None:
            raise RuntimeError("RPC getBalance failed")
        return self._sol

    def get_usdc_balance(self):
        if self._usdc is None:
            raise RuntimeError("RPC down")
        return self._usdc


@pytest.fixture
def debt(monkeypatch):
    import agent_core.debt_service_converter as d
    import finance

    monkeypatch.setattr(config, "DEBT_SOL_CONVERTER_ENABLED", True, raising=False)
    monkeypatch.setattr(d, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(d, "_get_debt_due_usdc", lambda: 1.0)
    state = {"adapter": _Adapter()}
    monkeypatch.setattr(finance, "get_finance_adapter", lambda: state["adapter"])
    return d, state


def test_debt_converter_has_no_phantom_import():
    import security.network as net

    for node in ast.walk(_tree("agent_core/debt_service_converter.py")):
        if isinstance(node, ast.ImportFrom) and node.module == "security.network":
            for alias in node.names:
                assert hasattr(net, alias.name), f"security.network has no {alias.name}"


def test_unknown_usdc_balance_never_triggers_a_conversion(debt):
    d, state = debt
    state["adapter"] = _Adapter(sol=5.0, usdc=None)        # RPC failure used to read as 0 USDC
    out = d._run(signer=object())
    assert out == {"converted": False, "reason": "USDC balance unknown (fail-closed)"}


def test_unknown_sol_balance_is_fail_closed(debt):
    d, state = debt
    state["adapter"] = _Adapter(sol=None, usdc=0.0)
    assert d._run(signer=object())["reason"] == "SOL balance unknown (fail-closed)"


def test_real_sol_balance_is_read_through_the_adapter(debt, monkeypatch):
    d, state = debt
    state["adapter"] = _Adapter(sol=1.25, usdc=0.0)
    assert d._get_sol_balance() == 1.25


def test_failed_swap_still_starts_the_cooldown(debt, monkeypatch):
    """A swap that raised after signing may be on-chain (UNKNOWN): the next
    cycle must not immediately convert again."""
    d, state = debt
    import economic_core.sol_price as sp
    import finance.jupiter_swap as js
    import security.mainnet_gate as mg
    import security.multisig as ms

    state["adapter"] = _Adapter(sol=1.0, usdc=0.0)
    monkeypatch.setattr(sp, "get_sol_spend_quote", strict_quote(100.0))
    monkeypatch.setattr(mg, "assert_mainnet_ready", lambda: None)
    monkeypatch.setattr(ms, "require_multisig", lambda *a, **k: None)
    marks = []
    monkeypatch.setattr(d, "_set_last_convert", lambda: marks.append(1))

    def boom(*a, **k):
        raise RuntimeError("send raised after signing")
    monkeypatch.setattr(js, "execute_jupiter_swap_sol_to_usdc", boom)
    out = d._run(signer=object())
    assert out["converted"] is False and out["reason"].startswith("swap_failed")
    assert marks == [1]


def test_missing_wallet_pubkey_blocks_execution(debt, monkeypatch):
    d, state = debt
    import economic_core.sol_price as sp
    import security.mainnet_gate as mg
    import security.multisig as ms

    state["adapter"] = _Adapter(sol=1.0, usdc=0.0, pubkey="")
    monkeypatch.setattr(sp, "get_sol_spend_quote", strict_quote(100.0))
    monkeypatch.setattr(mg, "assert_mainnet_ready", lambda: None)
    monkeypatch.setattr(ms, "require_multisig", lambda *a, **k: None)
    assert d._run(signer=object())["reason"] == "agent wallet public key unknown (fail-closed)"


# ── auto-buyback stays blocked (never a phantom success) ───────────────────


def test_auto_buyback_is_explicitly_blocked(monkeypatch):
    import agent_core.auto_buyback as ab
    import economic_core.economist as eco
    import finance
    import security.mainnet_gate as mg
    import security.multisig as ms

    src = (ROOT / "agent_core/auto_buyback.py").read_text(encoding="utf-8")
    assert "execute_jupiter_buy(" not in src
    monkeypatch.setattr(ab, "economist_pnl", lambda *a, **k: {"pnl_usdc": 1_000.0}, raising=False)
    monkeypatch.setattr(eco, "economist_pnl", lambda *a, **k: {"pnl_usdc": 1_000.0}, raising=False)
    monkeypatch.setattr(ab, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(ab, "_get_conway_mint", lambda: "Mint111111111111111111111111111111111111111")
    monkeypatch.setattr(finance, "get_finance_adapter", lambda: _Adapter(sol=1.0, usdc=1_000.0))
    monkeypatch.setattr(mg, "assert_mainnet_ready", lambda: None)
    monkeypatch.setattr(ms, "require_multisig", lambda *a, **k: None)
    out = ab._check_and_buyback("conway-01")
    assert out["executed"] is False


# ── trading engine gates ──────────────────────────────────────────────────


def test_trading_engine_logger_is_defined_at_module_level():
    import economic_core.trading_engine as te

    assert te._logger.name == "conway.trading"


def test_trading_engine_sol_balance_uses_the_real_wallet(monkeypatch):
    import economic_core.trading_engine as te
    import wallet

    sol = {"value": 0.42, "source": "onchain", "persisted": 0.1}
    monkeypatch.setattr(wallet.agent_wallet, "get_balance_snapshot", lambda *a, **k: {"SOL": sol})
    assert te._get_sol_balance() == 0.42

    def boom(*a, **k):
        raise RuntimeError("rpc")
    monkeypatch.setattr(wallet.agent_wallet, "get_balance_snapshot", boom)
    assert te._get_sol_balance() is None


def test_unknown_sol_balance_never_opens_the_micro_trade_gate():
    src = (ROOT / "economic_core/trading_engine.py").read_text(encoding="utf-8")
    assert "if _sol_liquidity is not None and" not in src
    assert '"day_to_earn_sol_balance_unknown"' in src


# ── misc runtime contracts ────────────────────────────────────────────────


def test_db_health_endpoint_reports_ok_on_a_healthy_db():
    from fastapi.testclient import TestClient
    from main import app

    resp = TestClient(app).get("/api/health/db")
    assert resp.status_code == 200 and resp.json()["status"] == "ok"


def test_raydium_launcher_builds_the_adapter_without_arguments(monkeypatch):
    import agent_core.raydium_launcher as rl
    import finance.solana_adapter as sa

    seen = {}

    class _FakeAdapter:
        def __init__(self, *args):
            seen["args"] = args

        def get_sol_balance(self):
            return 0.01

    monkeypatch.setattr(sa, "SolanaAdapter", _FakeAdapter)
    assert rl.check_sol_balance("conway-01") == 0.01 and seen["args"] == ()


def test_approve_operation_cli_has_no_relative_imports():
    rel = [n for n in ast.walk(_tree("scripts/approve_operation.py"))
           if isinstance(n, ast.ImportFrom) and n.level]
    assert not rel


def test_empty_controlled_mainnet_checklist_blocks(monkeypatch):
    import security.mainnet_gate as mg
    import security.mainnet_readiness as mr

    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(mr, "cached_controlled_mainnet", lambda: {"checks": []})
    res = mg.evaluate_mainnet_readiness()
    cm = [c for c in res["checks"] if c["id"] == "controlled_mainnet_checklist"]
    assert cm and cm[0]["ok"] is False and not res["ready"]

def test_controlled_mainnet_accounting_query_error_fails_closed(monkeypatch):
    """A missing accounting table is UNKNOWN, never an empty in-flight ledger."""
    import database
    import finance.reconciliation_state as reconciliation_state
    import security.mainnet_readiness as readiness
    import security.multisig as multisig
    import agent_core.scheduling_authority as scheduling_authority

    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(config, "MAINNET_CONTROLLED_MAX_DAILY_USD", 100.0, raising=False)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 1.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 5.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 10.0)
    monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.01, raising=False)
    monkeypatch.setattr(config, "SELF_CODING_ENABLED", False, raising=False)
    monkeypatch.setattr(config, "LLM_PROVIDER", "mock", raising=False)
    monkeypatch.setattr(readiness, "_latest_summary",
                        lambda: {"balance": {"onchain_now_lamports": 100_000_000}})

    monkeypatch.setattr(reconciliation_state, "current_state",
                        lambda: {"status": reconciliation_state.RECONCILED, "reason": "test"})
    monkeypatch.setattr(multisig, "is_multisig_enabled", lambda: True)
    monkeypatch.setattr(scheduling_authority, "get_authority_state",
                        lambda: {"mode": "single", "generation": 1, "active_cycle_status": "IDLE"})

    class BrokenConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, _sql):
            raise RuntimeError("simulated missing accounting table")

    monkeypatch.setattr(database, "get_db", lambda: BrokenConnection())

    report = readiness.evaluate_controlled_mainnet(
        signer_health=lambda: {"gate": "OPEN", "network": config.NETWORK}
    )
    accounting = next(c for c in report["checks"] if c["id"] == "accounting_no_unknown")
    assert accounting["ok"] is False
    assert "RuntimeError" in accounting["detail"]
    assert report["ready"] is False

def test_controlled_mainnet_readiness_is_recomputed_each_time(monkeypatch):
    import security.mainnet_readiness as readiness

    reports = [
        {"ready": True, "checks": [{"id": "accounting", "ok": True}]},
        {"ready": False, "checks": [{"id": "accounting", "ok": False}]},
    ]
    calls = []

    def evaluate():
        calls.append(True)
        return reports.pop(0)

    monkeypatch.setattr(readiness, "evaluate_controlled_mainnet", evaluate)
    assert readiness.cached_controlled_mainnet()["ready"] is True
    assert readiness.cached_controlled_mainnet()["ready"] is False
    assert len(calls) == 2

