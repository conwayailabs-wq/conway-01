"""L-6 regressions (2026-10): an unknown balance stays unknown.

Before: a failed RPC read kept the persisted DB figure and reported it as if it
were on-chain (autonomy snapshot `onchain_read=True` after USDC succeeded even
when SOL failed; wallet.get_balances returned DB values when both reads failed
and survival priced them as real liquidity; merge_onchain_usdc ignored a real
$0 reading); guardrails fell back to the DB value alone when the on-chain read
raised. Now every figure says where it comes from, and spend checks block on
an unknown balance.

Hermetic: fake adapters, temp DB (conftest), no network.
"""
import math

import pytest

import finance
import finance.balances as fb
import wallet as wallet_mod
from agents_store import DEFAULT_AGENT_ID, update_agent
from config import config
from database import get_db
from guardrails import guardrails


class Adapter:
    is_real_money = True

    def __init__(self, sol=1.0, usdc=10.0):
        self.answers = {"SOL": sol, "USDC": usdc}

    def _read(self, asset):
        a = self.answers[asset]
        if isinstance(a, BaseException):
            raise a
        return a

    def get_sol_balance(self):
        return self._read("SOL")

    def get_usdc_balance(self):
        return self._read("USDC")


@pytest.fixture
def adapter(monkeypatch):
    a = Adapter()
    for target in (finance, fb, wallet_mod):
        monkeypatch.setattr(target, "get_finance_adapter", lambda *x, **k: a)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 500.0, "sol_balance": 9.0, "is_paused": 0, "is_killed": 0,
                                    "status": "ALIVE"})
    return a


BAD = [TimeoutError("timed out"), ConnectionError("down"), None, float("nan"), float("inf"), -1.0, True, "12"]


@pytest.mark.parametrize("answer", BAD)
def test_timeout_or_invalid_answer_is_unknown_never_zero_or_cached(adapter, answer):
    adapter.answers["USDC"] = answer
    assert fb.read_onchain_balance(adapter, "USDC") == (None, "unknown")


def test_a_real_zero_is_an_observation(adapter):
    adapter.answers["USDC"] = 0.0
    assert fb.read_onchain_balance(adapter, "USDC") == (0.0, "onchain")
    merged = fb.merge_onchain_usdc({"usdc_balance": 500.0})
    assert merged["usdc_balance"] == 0.0 and merged["usdc_balance_source"] == "onchain"


def test_merge_keeps_the_cache_as_history_and_says_so(adapter):
    adapter.answers["USDC"] = TimeoutError("timed out")
    merged = fb.merge_onchain_usdc({"usdc_balance": 500.0})
    assert merged["usdc_balance"] == 500.0                       # history kept (no false death)
    assert merged["usdc_balance_source"] == "persisted" and merged["usdc_balance_onchain"] is None
    assert "usdc_balance_observed_at" not in merged


def test_revalidation_after_a_failure(adapter):
    adapter.answers["USDC"] = TimeoutError("timed out")
    assert fb.merge_onchain_usdc({"usdc_balance": 500.0})["usdc_balance_source"] == "persisted"
    adapter.answers["USDC"] = 42.5
    merged = fb.merge_onchain_usdc({"usdc_balance": 500.0})
    assert (merged["usdc_balance"], merged["usdc_balance_source"]) == (42.5, "onchain")


def test_wallet_snapshot_separates_value_from_history(adapter):
    adapter.answers["SOL"] = TimeoutError("timed out")
    snap = wallet_mod.agent_wallet.get_balance_snapshot(DEFAULT_AGENT_ID)
    assert snap["SOL"] == {"value": None, "source": "unknown", "persisted": 9.0}
    assert snap["USDC"] == {"value": 10.0, "source": "onchain", "persisted": 500.0}
    # display helper: the persisted figure for the unreadable asset, labelled nowhere as on-chain
    assert wallet_mod.agent_wallet.get_balances(DEFAULT_AGENT_ID) == (9.0, 10.0)
    eff = wallet_mod.agent_wallet.get_effective_balance(DEFAULT_AGENT_ID)
    assert eff["source"] == "onchain"
    adapter.answers["USDC"] = ConnectionError("down")
    assert wallet_mod.agent_wallet.get_effective_balance(DEFAULT_AGENT_ID)["source"] == "persisted"


def test_autonomy_snapshot_marks_onchain_only_when_every_asset_was_read(adapter, monkeypatch):
    import agent_core.autonomy_loop as al
    import security.network as net

    monkeypatch.setattr(al, "assert_network_allowed", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(al, "assert_devnet_autonomy_allowed", lambda *a, **k: None)   # gates: not under test
    monkeypatch.setattr(net, "assert_network_allowed", lambda *a, **k: None)
    adapter.answers["SOL"] = TimeoutError("timed out")
    snap = al.get_devnet_balance_snapshot(DEFAULT_AGENT_ID)
    assert snap["onchain_read"] is False and snap["observed_at"] is None
    assert (snap["usdc_balance"], snap["usdc_balance_source"]) == (10.0, "onchain")
    assert (snap["sol_balance"], snap["sol_balance_source"]) == (9.0, "persisted")
    adapter.answers["SOL"] = 1.5
    snap = al.get_devnet_balance_snapshot(DEFAULT_AGENT_ID)
    assert snap["onchain_read"] is True and snap["sol_balance"] == 1.5 and snap["observed_at"]


# ── spend checks never authorize on an unknown balance ─────────────────────


@pytest.fixture
def spend(adapter, monkeypatch):
    rcpt = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, 'l6', 0)",
                     (rcpt,))
        conn.commit()
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(guardrails, "trigger_auto_pause", lambda *a, **k: None)
    return rcpt


@pytest.mark.parametrize("answer", BAD)
def test_unknown_onchain_balance_blocks_the_spend(spend, adapter, answer):
    adapter.answers["USDC"] = answer
    ok, msg = guardrails.validate_transaction_safety(1.0, spend, tx_type="USDC_TRANSFER",
                                                     agent_id=DEFAULT_AGENT_ID)
    assert not ok and "balance unknown" in msg                      # DB says $500: irrelevant


def test_the_lower_of_cache_and_fresh_reading_applies(spend, adapter):
    adapter.answers["USDC"] = 0.5                                    # fresh read < DB $500
    ok, msg = guardrails.validate_transaction_safety(1.0, spend, tx_type="USDC_TRANSFER",
                                                     agent_id=DEFAULT_AGENT_ID)
    assert not ok and "Insufficient USDC balance (0.5 USDC)" in msg
    adapter.answers["USDC"] = 10.0
    ok, _ = guardrails.validate_transaction_safety(1.0, spend, tx_type="USDC_TRANSFER", agent_id=DEFAULT_AGENT_ID)
    assert ok
    assert not math.isnan(fb.read_onchain_balance(adapter, "USDC")[0])


def test_unavailable_finance_backend_blocks_the_spend(spend, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("adapter init failed")

    monkeypatch.setattr(finance, "get_finance_adapter", broken)
    ok, msg = guardrails.validate_transaction_safety(1.0, spend, tx_type="USDC_TRANSFER",
                                                     agent_id=DEFAULT_AGENT_ID)
    assert not ok and "balance unknown" in msg
