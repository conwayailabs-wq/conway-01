"""H-1 regressions (2026-10): SOL, USDC and USD are never mixed.

Before: the wallet compared a SOL_TRANSFER's raw amount with USD caps and the
USD multisig threshold (2.9 SOL counted as "$2.90"), and the hourly/daily
windows added SOL and USDC amounts together. Now every spend is valued in
integer USD micro-dollars (finance.spend_valuation) and blocks when it cannot be.

Hermetic: mock ledger, fake broadcast, stubbed price oracle, no network.
"""
import base64
import hashlib
import math
import threading
import time
import uuid

import pytest
from solders.pubkey import Pubkey

import economic_core.sol_price as sp
from agents_store import DEFAULT_AGENT_ID, update_agent
from config import config
from database import get_db
from finance import spend_valuation as sv
from guardrails import guardrails
from wallet import agent_wallet

RCPT = str(Pubkey(hashlib.blake2b(b"h1-recipient", digest_size=32).digest()))
PRICE = 150.0


def _quote(price=PRICE, age=0.0, source="jupiter"):
    return {"price": price, "source": source, "fetched_at": time.time() - age}


@pytest.fixture
def quote(monkeypatch):
    """A fresh Jupiter quote at $150/SOL unless a test sets another one."""
    box = {"q": _quote()}
    monkeypatch.setattr(sp, "get_sol_spend_quote", lambda *a, **k: box["q"])
    return box


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                     (RCPT, "h1", 0.0))
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "sol_balance": 10.0, "is_paused": 0, "is_killed": 0,
                                    "status": "ALIVE", "budget_per_tx_usd": 5.0, "budget_hourly_usd": 3.0,
                                    "budget_daily_usd": 10.0})
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(guardrails, "trigger_auto_pause", lambda *a, **k: None)
    yield
    update_agent(DEFAULT_AGENT_ID, {"is_paused": 0, "status": "ALIVE"})


def _row(amount, status, tx_type="USDC_TRANSFER", token=None, usd_micros=None):
    tx_id = f"h1_{uuid.uuid4().hex[:12]}"
    token = token or ("SOL" if tx_type == "SOL_TRANSFER" else "USDC-MOCK")
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, token, status, timestamp, agent_id,"
                     " spend_usd_micros) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (tx_id, tx_type, amount, RCPT, token, status, time.time(), DEFAULT_AGENT_ID, usd_micros))
        conn.commit()
    return tx_id


def _status(tx_id):
    with get_db() as conn:
        return conn.execute("SELECT status FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def _fake_broadcast(monkeypatch):
    import chain.broadcast as cb
    monkeypatch.setattr(cb, "confirm_transfer", lambda *a, **k: "fake_" + uuid.uuid4().hex)


# ── the reported case ─────────────────────────────────────────────────────


def test_reported_case_sol_amount_no_longer_passes_a_usd_cap(quote):
    """2.9 SOL used to be checked as $2.90 (< $5). At $150/SOL it is $435."""
    v = sv.value_spend("SOL_TRANSFER", 2.9)
    assert (v.base_units, v.usd_micros) == (2_900_000_000, 435_000_000)
    assert guardrails.spend_cap_violation(2.9, "SOL_TRANSFER", DEFAULT_AGENT_ID) \
        == "Per-transaction limit of $5.00 exceeded!"
    ok, msg = guardrails.validate_transaction_safety(2.9, RCPT, tx_type="SOL_TRANSFER", agent_id=DEFAULT_AGENT_ID)
    assert not ok and "Per-transaction limit" in msg


def test_reported_case_end_to_end_through_the_wallet(quote, monkeypatch):
    _fake_broadcast(monkeypatch)
    tx = agent_wallet.stage_sol_transfer(amount=2.9, recipient=RCPT, idempotency_key=uuid.uuid4().hex)
    with pytest.raises(ValueError, match="Per-transaction limit"):
        agent_wallet.execute_approved_transaction(tx["id"])
    assert _status(tx["id"]) == "PENDING_APPROVAL"


# ── comparable values, boundaries ─────────────────────────────────────────


def test_sol_and_usdc_with_different_raw_amounts_have_the_same_value(quote):
    sol = sv.value_spend("SOL_TRANSFER", 0.02)      # 0.02 SOL * $150
    usdc = sv.value_spend("USDC_TRANSFER", 3.0)
    assert sol.usd_micros == usdc.usd_micros == 3_000_000
    assert (sol.asset, sol.base_units, usdc.asset, usdc.base_units) == ("SOL", 20_000_000, "USDC", 3_000_000)


@pytest.mark.parametrize("amount,blocked", [(4.999999, False), (5.0, False), (5.000001, True)])
def test_usdc_per_tx_boundary(amount, blocked):
    reason = guardrails.spend_cap_violation(amount, "USDC_TRANSFER", "")  # global caps: 5/3/10
    assert (reason is not None and "Per-transaction" in reason) is blocked


@pytest.mark.parametrize("sol,blocked", [(0.049999999, False), (0.05, False), (0.050000001, True)])
def test_sol_per_tx_boundary(quote, monkeypatch, sol, blocked):
    quote["q"] = _quote(100.0)                         # 0.05 SOL == exactly $5
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 100.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 100.0)
    reason = guardrails.spend_cap_violation(sol, "SOL_TRANSFER", "")
    assert (reason is not None and "Per-transaction" in reason) is blocked


def test_sol_value_is_rounded_up():
    v = sv.value_spend("SOL_TRANSFER", 0.000000001, quote=_quote(0.5))   # 1 lamport at $0.5
    assert v.usd_micros == 1                                              # 0.0005 micro-$ -> 1


# ── price policy ──────────────────────────────────────────────────────────


# Factories: the quote's age must be measured when the test RUNS, not at collection.
@pytest.mark.parametrize("bad", [
    lambda: None,
    lambda: _quote(age=61),                      # older than SPEND_PRICE_MAX_AGE_SECONDS (60)
    lambda: _quote(age=-30),                     # from the future
    lambda: _quote(source="dexscreener"),        # pairs[0] fallback is not a spend source
    lambda: _quote(source="config"),
    lambda: _quote(price=0.0), lambda: _quote(price=-1.0), lambda: _quote(price=float("nan")),
    lambda: _quote(price=2e6),
    lambda: {"price": "150", "source": "jupiter", "fetched_at": time.time()},
    lambda: {"source": "jupiter", "fetched_at": time.time()},
])
def test_unavailable_stale_or_invalid_price_blocks_a_sol_spend(quote, bad):
    quote["q"] = bad()
    with pytest.raises(sv.ValuationError):
        sv.value_spend("SOL_TRANSFER", 0.01)
    ok, msg = guardrails.validate_transaction_safety(0.01, RCPT, tx_type="SOL_TRANSFER", agent_id=DEFAULT_AGENT_ID)
    assert not ok and "cannot be valued" in msg


def test_strict_quote_never_uses_config_stale_cache_or_dexscreener(monkeypatch):
    import skills.memecoins.tools as tools

    sp.reset_cache()
    monkeypatch.setattr(config, "SOL_PRICE_LIVE_ENABLED", False)
    assert sp.get_sol_spend_quote() is None and sp.get_sol_spend_price() == 0.0
    monkeypatch.setattr(config, "SOL_PRICE_LIVE_ENABLED", True)
    answers = {"r": {"mint": sp.WSOL_MINT, "price_usd": 120.0, "source": "dexscreener", "fetched_at": time.time()}}
    monkeypatch.setattr(tools, "fetch_token_price", lambda mint: answers["r"])
    assert sp.get_sol_spend_quote() is None
    answers["r"] = {"mint": sp.WSOL_MINT, "price_usd": 120.0, "source": "jupiter", "fetched_at": time.time()}
    assert sp.get_sol_spend_quote()["price"] == 120.0
    answers["r"] = {"error": "price unavailable"}
    assert sp.get_sol_spend_quote(now=time.time() + 61) is None      # cached quote expired, no fallback
    sp.reset_cache()


def test_wallet_blocks_a_sol_transfer_without_a_quote(quote, monkeypatch):
    quote["q"] = None
    _fake_broadcast(monkeypatch)
    tx = agent_wallet.stage_sol_transfer(amount=0.001, recipient=RCPT, idempotency_key=uuid.uuid4().hex)
    with pytest.raises(ValueError, match="cannot be valued"):
        agent_wallet.execute_approved_transaction(tx["id"])
    assert _status(tx["id"]) == "PENDING_APPROVAL"


# ── windows across assets ─────────────────────────────────────────────────


def test_hourly_and_daily_windows_add_usd_values_not_raw_amounts(quote):
    _row(1.0, "COMPLETED")                                              # $1.00 USDC
    _row(0.005, "SUBMITTED", "SOL_TRANSFER", usd_micros=750_000)        # reserved at $0.75
    _row(0.004, "UNKNOWN_RECOVERY", "SOL_TRANSFER")                     # legacy row: valued now, $0.60
    _row(9.0, "FAILED")
    assert guardrails.get_hourly_spent(DEFAULT_AGENT_ID) == pytest.approx(2.35)
    assert guardrails.get_daily_spent(DEFAULT_AGENT_ID) == pytest.approx(2.35)
    # raw SUM(amount) would have been 1.009 — under every cap
    assert guardrails.spend_cap_violation(0.005, "SOL_TRANSFER", DEFAULT_AGENT_ID) \
        == "Hourly spending limit ($3.00) reached!"                     # 2.35 + 0.75 > 3
    assert guardrails.spend_cap_violation(0.6, "USDC_TRANSFER", DEFAULT_AGENT_ID) is None   # 2.95


def test_a_counted_sol_row_without_a_price_makes_the_window_unknown(quote):
    _row(0.004, "COMPLETED", "SOL_TRANSFER")
    quote["q"] = None
    with pytest.raises(sv.ValuationError):
        guardrails.get_hourly_spent(DEFAULT_AGENT_ID)
    assert "cannot be valued" in guardrails.spend_cap_violation(0.1, "USDC_TRANSFER", DEFAULT_AGENT_ID)


def test_reservation_records_the_value_it_was_authorized_at(quote, monkeypatch):
    _fake_broadcast(monkeypatch)
    tx = agent_wallet.stage_sol_transfer(amount=0.01, recipient=RCPT, idempotency_key=uuid.uuid4().hex)
    agent_wallet.execute_approved_transaction(tx["id"])
    with get_db() as conn:
        row = conn.execute("SELECT status, spend_asset, spend_base_units, spend_usd_micros, spend_price_source"
                           " FROM transactions WHERE id = ?", (tx["id"],)).fetchone()
    assert tuple(row) == ("COMPLETED", "SOL", 10_000_000, 1_500_000, "jupiter")
    quote["q"] = _quote(10_000.0)          # a later price change does not re-value the reservation
    assert guardrails.get_hourly_spent(DEFAULT_AGENT_ID) == pytest.approx(1.5)


def test_concurrent_spends_that_exceed_the_window_together(quote, monkeypatch):
    """Two threads, $2 each, hourly cap $3: exactly one is reserved."""
    _fake_broadcast(monkeypatch)
    monkeypatch.setattr(guardrails, "validate_transaction_safety", lambda *a, **k: (True, "raced"))
    ids = [agent_wallet.stage_sol_transfer(amount=0.0133, recipient=RCPT,               # $1.995
                                           idempotency_key=uuid.uuid4().hex)["id"] for _ in range(2)]
    barrier, errors = threading.Barrier(2), []

    def run(tx_id):
        barrier.wait()
        try:
            agent_wallet.execute_approved_transaction(tx_id)
        except ValueError as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=run, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(_status(i) for i in ids) == ["COMPLETED", "PENDING_APPROVAL"]
    assert len(errors) == 1 and "Hourly spending limit" in errors[0]


# ── multisig threshold ────────────────────────────────────────────────────


@pytest.fixture
def multisig_on(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    keys = (base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()).decode() for _ in range(2))
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", ",".join(keys))
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", 2)
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", 10.0)
    update_agent(DEFAULT_AGENT_ID, {"budget_per_tx_usd": 1000.0, "budget_hourly_usd": 1000.0,
                                    "budget_daily_usd": 1000.0})
    # MED-3: the global caps also bound the wallet-wide sum.
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 1000.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 1000.0)


def test_sol_above_the_usd_threshold_needs_multisig(quote, multisig_on, monkeypatch):
    """0.09 SOL is "$0.09" as a raw number but $13.50 in value (>= $10)."""
    _fake_broadcast(monkeypatch)
    tx = agent_wallet.stage_sol_transfer(amount=0.09, recipient=RCPT, idempotency_key=uuid.uuid4().hex)
    with pytest.raises(PermissionError, match="Multisig not satisfied"):
        agent_wallet.execute_approved_transaction(tx["id"])
    assert _status(tx["id"]) == "PENDING_APPROVAL"


def test_sol_below_the_usd_threshold_needs_no_multisig(quote, multisig_on, monkeypatch):
    _fake_broadcast(monkeypatch)
    tx = agent_wallet.stage_sol_transfer(amount=0.06, recipient=RCPT, idempotency_key=uuid.uuid4().hex)  # $9
    assert agent_wallet.execute_approved_transaction(tx["id"])["status"] == "COMPLETED"


def test_multisig_threshold_refuses_a_non_usd_value(multisig_on):
    from security.multisig import require_multisig

    for bad in (float("nan"), float("inf"), -1.0, True, "13.5", 13.5, None):
        with pytest.raises(PermissionError, match="SpendValue|no USD valuation"):
            require_multisig("tx_x", bad)


def test_multisig_threshold_without_a_price_blocks_even_in_simulation(quote, multisig_on, monkeypatch):
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    quote["q"] = None
    _fake_broadcast(monkeypatch)
    tx = agent_wallet.stage_sol_transfer(amount=0.09, recipient=RCPT, idempotency_key=uuid.uuid4().hex)
    with pytest.raises(ValueError, match="cannot be valued"):
        agent_wallet.execute_approved_transaction(tx["id"])


# ── mint, decimals, malformed amounts, caller-supplied values ─────────────


def test_unexpected_mint_or_decimals_are_refused(monkeypatch):
    with pytest.raises(sv.ValuationError, match="mint"):
        sv.value_spend("USDC_TRANSFER", 1.0, mint="So11111111111111111111111111111111111111112")
    with pytest.raises(sv.ValuationError, match="decimals"):
        sv.value_spend("USDC_TRANSFER", 1.0, decimals=9)
    with pytest.raises(sv.ValuationError, match="decimals"):
        sv.value_spend("SOL_TRANSFER", 1.0, decimals=6, quote=_quote())
    with pytest.raises(sv.ValuationError, match="unsupported token"):
        sv.value_spend("USDC_TRANSFER", 1.0, token="BONK")
    with pytest.raises(sv.ValuationError):
        sv.value_spend("SOL_TRANSFER", 1.0, token="USDC", quote=_quote())
    with pytest.raises(sv.ValuationError):
        sv.value_spend("USDC_TRANSFER", 1.0, token="SOL")
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", "So11111111111111111111111111111111111111112")
    with pytest.raises(sv.ValuationError, match="canonical"):
        sv.value_spend("USDC_TRANSFER", 1.0)                 # a token NAMED USDC is not USDC


@pytest.mark.parametrize("amount", [0, -1.0, float("nan"), float("inf"), True, "abc", None, [1],
                                    1e30, 0.0000001])
def test_malformed_usdc_amounts_are_refused(amount):
    with pytest.raises(sv.ValuationError):
        sv.value_spend("USDC_TRANSFER", amount)


@pytest.mark.parametrize("amount", [0, -0.5, float("nan"), float("-inf"), 1e-10, 2e10])
def test_malformed_sol_amounts_are_refused(amount):
    with pytest.raises(sv.ValuationError):
        sv.value_spend("SOL_TRANSFER", amount, quote=_quote())


def test_caller_supplied_value_must_be_bound_to_the_transaction(quote):
    cheap = sv.value_spend("SOL_TRANSFER", 0.001)               # $0.15
    ok, msg = guardrails.validate_transaction_safety(2.9, RCPT, tx_type="SOL_TRANSFER",
                                                     agent_id=DEFAULT_AGENT_ID, value=cheap)
    assert not ok and "not bound" in msg
    usdc = sv.value_spend("USDC_TRANSFER", 0.15)
    assert "not bound" in guardrails.spend_cap_violation(0.15, "SOL_TRANSFER", DEFAULT_AGENT_ID, value=usdc)


def test_balance_is_checked_in_the_transactions_own_asset(quote):
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "sol_balance": 0.5})
    ok, _ = guardrails.validate_transaction_safety(0.01, RCPT, tx_type="SOL_TRANSFER", agent_id=DEFAULT_AGENT_ID)
    assert ok                                     # 0 USDC no longer blocks a SOL transfer...
    ok, msg = guardrails.validate_transaction_safety(0.6, RCPT, tx_type="SOL_TRANSFER", agent_id=DEFAULT_AGENT_ID)
    assert not ok and "Insufficient SOL balance" in msg     # ...but 0.5 SOL does


def test_autonomous_quarantine_compares_sol_value_not_raw_amount(quote, monkeypatch):
    monkeypatch.setattr(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0)
    assert guardrails.classify_autonomous_tx(0.5, "SOL_TRANSFER") == "quarantine"   # $75 > $1
    assert guardrails.classify_autonomous_tx(0.005, "SOL_TRANSFER") == "auto"       # $0.75
    quote["q"] = None
    assert guardrails.classify_autonomous_tx(0.005, "SOL_TRANSFER") == "quarantine"


def test_usd_values_are_integers_and_float_noise_is_refused():
    v = sv.value_spend("USDC_TRANSFER", 1.25)
    assert isinstance(v.usd_micros, int) and v.usd_micros == 1_250_000 and not math.isnan(v.usd)
    with pytest.raises(sv.ValuationError, match="decimals"):
        sv.value_spend("USDC_TRANSFER", 0.1 + 0.2)          # 0.30000000000000004
