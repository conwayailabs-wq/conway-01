"""
tests/test_lp_farming_guards.py
===============================
Meteora DLMM LP farming — fail-closed guards (hermetic: no network, no chain).

Forensic 2026-09-19:
  * ts_executor/dlmm_deposit.ts built NO transaction and printed a hardcoded
    `mock_signature_12345`; the scanner recorded that as a successful deposit, so
    fabricated earnings could reach the survival / runway math;
  * finance/solana_adapter.execute_lp_deposit read the RAW PRIVATE KEY and passed
    it to `npx ts-node` as a command-line argument — readable by any local
    process on Windows (tasklist / WMI).

Contract under test:
  - an API failure returns no_opportunity and NEVER calls the executor;
  - unsafe pairs / thin TVL / low APR pools are filtered out;
  - a receipt without a plausible on-chain signature is NOT executed;
  - execute_lp_deposit is fail-closed, exports no key and spawns no process.
"""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from skills.finance import liquidity_farmer as lf

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
SOL = "So11111111111111111111111111111111111111112"
SCAM = "GNjaZp3tJp8gwZgkNDkFfitybSzEVSsKo97DVDUDpump"
POOL = "8SEqs6f9B1jJ4Q4J4Q4J4Q4J4Q4J4Q4J4Q4J4Q4J4Q4"

#: A realistic 81-char base58 signature (shape of a Solana tx signature).
REAL_SIG = ("5WFP446mHjnCXiHq5sCQRLUEvttSyq27Wf7bF6McGwscmSqHvnnF5Mekn54b7ggnf2hs2"
            "xXYsehCvg7K3ubgGdzD")


def _pool(*, x=USDC, y=USDT, tvl=1_000_000.0, apr=0.20, name="USDC-USDT",
          address=POOL, blacklisted=False):
    """A pool object shaped like the live Meteora Data API.

    UNITS: `apr` is passed as a FRACTION of yearly fee/TVL (0.20 = 20%).
    The live API reports the same figure as a DAILY PERCENT in both `apr` and
    `fee_tvl_ratio["24h"]` (verified 2026-09-19: `fee_tvl_ratio["24h"] == apr
    == fees["24h"]/tvl*100` for every pool sampled), so the fixture must
    publish `yearly_fraction * 100 / 365` in BOTH fields to stay consistent.

    Forensic 2026-09-19: this fixture used `apr / 365 / 100` (off by 10,000x),
    so an intended 20% pool looked like 0.0002% and every test that needed a
    viable pool was filtered out by the perfectly correct `min_apr` guard.
    """
    daily_pct = apr * 100 / 365  # yearly fraction -> percent of TVL per day
    return {
        "address": address,
        "name": name,
        "token_x": {"address": x, "symbol": "X"},
        "token_y": {"address": y, "symbol": "Y"},
        "tvl": tvl,
        "apr": daily_pct,               # API identity: apr == fee_tvl_ratio.24h
        "fee_tvl_ratio": {"24h": daily_pct},
        "volume": {"24h": 250_000.0},
        "pool_config": {"base_fee_pct": 0.01},
        "is_blacklisted": blacklisted,
    }


class _Adapter:
    """Stands in for finance/solana_adapter.SolanaAdapter on the executor seam."""

    def __init__(self, receipt=None, error=None):
        self.receipt = receipt
        self.error = error
        self.calls = []

    def execute_lp_deposit(self, pool_address, amount_atomic, agent_id=""):
        self.calls.append((pool_address, amount_atomic, agent_id))
        if self.error is not None:
            raise self.error
        return self.receipt


def _boom(*_a, **_k):
    raise AssertionError("the LP executor must not be reached")


# ── scanner filters ──────────────────────────────────────────────────────────

def test_api_failure_is_fail_closed_and_never_touches_the_adapter():
    def _fail():
        raise lf.LiquidityFarmerError("Meteora API unreachable")

    adapter = _Adapter(error=_boom)
    out = lf.scan_lp_opportunities(
        usdc_available=5.0, pool_fn=_fail, adapter=adapter, agent_id="conway-01"
    )

    assert out["status"] == "no_opportunity"
    assert out["executed"] is False
    assert adapter.calls == [], "no deposit may be attempted without pool data"


def test_unsafe_pair_is_filtered_out():
    adapter = _Adapter(receipt={"signature": REAL_SIG})
    out = lf.scan_lp_opportunities(
        usdc_available=5.0, pool_fn=lambda: [_pool(x=SCAM, y=SCAM)], adapter=adapter
    )
    assert out["status"] == "no_opportunity"
    assert adapter.calls == []


def test_thin_tvl_is_filtered_out():
    adapter = _Adapter(receipt={"signature": REAL_SIG})
    out = lf.scan_lp_opportunities(
        usdc_available=5.0, pool_fn=lambda: [_pool(tvl=100.0)], adapter=adapter
    )
    assert out["status"] == "no_opportunity"
    assert adapter.calls == []


def test_low_apr_is_filtered_out():
    adapter = _Adapter(receipt={"signature": REAL_SIG})
    out = lf.scan_lp_opportunities(
        usdc_available=5.0, pool_fn=lambda: [_pool(apr=0.001)], adapter=adapter
    )
    assert out["status"] == "no_opportunity"
    assert adapter.calls == []


# ─ receipt verification (no fabricated success) ─────────────────────────────


@pytest.mark.parametrize("bad_receipt", [
    None,
    {},
    {"signature": ""},
    {"signature": "mock_signature_12345"},
    {"signature": "success"},
])
def test_bogus_receipt_is_not_counted_as_executed(bad_receipt):
    """The sidecar's mock signature must never read as a real deposit."""
    adapter = _Adapter(receipt=bad_receipt)
    out = lf.scan_lp_opportunities(
        usdc_available=5.0, pool_fn=lambda: [_pool()], adapter=adapter
    )

    assert out["status"] == "opportunity"
    assert adapter.calls, "the executor is still called (delegation contract)"
    assert out["executed"] is False, f"{bad_receipt!r} must not count as executed"


def test_real_signature_receipt_is_counted_as_executed():
    adapter = _Adapter(receipt={"signature": REAL_SIG})
    out = lf.scan_lp_opportunities(
        usdc_available=5.0, pool_fn=lambda: [_pool()], adapter=adapter
    )

    assert out["executed"] is True
    assert adapter.calls[0][1] == int(out["top_pool"].recommended_usdc * 10**6)


def test_plausible_signature_helper_rejects_placeholders():
    assert lf._is_plausible_signature(REAL_SIG) is True
    assert lf._is_plausible_signature("mock_signature_12345") is False
    assert lf._is_plausible_signature("") is False
    assert lf._is_plausible_signature("jito_bundle_abc") is False
    assert lf._is_plausible_signature("O0Il" * 20) is False  # non-base58 chars


# ─ the adapter itself must stay fail-closed ─────────────────────────────────


def test_execute_lp_deposit_is_fail_closed():
    from finance.solana_adapter import SolanaAdapter

    with pytest.raises(RuntimeError) as exc:
        SolanaAdapter().execute_lp_deposit(POOL, 1_000_000, agent_id="conway-01")

    assert "disabled" in str(exc.value)


def test_execute_lp_deposit_never_exports_a_key_or_spawns_a_process():
    """Guards the exact regression that was fixed: key on the command line."""
    from finance import solana_adapter

    src = inspect.getsource(solana_adapter.SolanaAdapter.execute_lp_deposit)
    for forbidden in (
        "get_base58_private_key",   # raw secret export
        "subprocess",               # process spawn (argv leak surface)
        "Popen",
        "ts-node",                  # the mock sidecar
        "Keypair",                  # in-file signing of a hot key
    ):
        assert forbidden not in src, f"execute_lp_deposit must not reference {forbidden!r}"


def test_the_disabled_sidecar_refuses_to_report_success():
    """ts_executor/dlmm_deposit.ts must not fake a signature any more."""
    ts = Path(__file__).resolve().parents[1] / "ts_executor" / "dlmm_deposit.ts"
    if not ts.exists():
        pytest.skip("ts_executor present only in the full checkout")
    body = ts.read_text(encoding="utf-8")
    assert "mock_signature" in body, "the reason for the disable must stay documented"
    assert "process.exit(78)" in body, "the sidecar must fail loudly, not succeed"


# ─ safe unsigned-build + signer-boundary executor (finance/lp_executor.py) ──


def test_lp_executor_blocks_when_simulation_mode_enabled(monkeypatch):
    import config
    from finance.lp_executor import LPExecutorError, execute_dlmm_deposit

    monkeypatch.setattr(config, "LP_FARMING_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "SIMULATION_MODE", True, raising=False)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True, raising=False)

    with pytest.raises(LPExecutorError, match="SIMULATION_MODE"):
        execute_dlmm_deposit(object(), POOL, 1_000_000)


def test_lp_executor_enforces_sol_rent_reserve(monkeypatch):
    import config
    from finance.lp_executor import LPExecutorError, execute_dlmm_deposit

    monkeypatch.setattr(config, "LP_FARMING_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "SIMULATION_MODE", False, raising=False)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True, raising=False)
    monkeypatch.setattr("finance.lp_executor.assert_network_allowed", lambda *a, **k: None)

    class _LowSolAdapter:
        def get_sol_balance(self):
            return 0.01

    with pytest.raises(LPExecutorError, match="Insufficient SOL reserve"):
        execute_dlmm_deposit(_LowSolAdapter(), POOL, 1_000_000)


def test_lp_executor_unsigned_build_and_signer_boundary(monkeypatch):
    import base64
    import config
    from finance.lp_executor import execute_dlmm_deposit

    monkeypatch.setattr(config, "LP_FARMING_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "SIMULATION_MODE", False, raising=False)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True, raising=False)
    monkeypatch.setattr("finance.lp_executor.assert_network_allowed", lambda *a, **k: None)
    monkeypatch.setattr("security.multisig.require_multisig", lambda *a, **k: None)
    monkeypatch.setattr("finance.lp_executor.log_audit", lambda *a, **k: None)

    signed_calls = []

    class _FakeKeyManager:
        def get_public_key(self):
            return "HN7cABqLq46Es1jh92dQQisAq662SmxELLLsHHe4YWrH"

        def sign_transaction(self, tx_bytes):
            signed_calls.append(tx_bytes)
            return b"signed:" + tx_bytes

    class _FakeAdapter:
        key_manager = _FakeKeyManager()

        def get_sol_balance(self):
            return 0.15

    from solders.hash import Hash
    from solders.keypair import Keypair
    from solders.message import Message
    from solders.system_program import TransferParams, transfer
    from solders.transaction import Transaction

    payer = Keypair()
    ix = transfer(TransferParams(from_pubkey=payer.pubkey(), to_pubkey=payer.pubkey(), lamports=1000))
    msg = Message.new_with_blockhash([ix], payer.pubkey(), Hash.default())
    raw_tx = bytes(Transaction.new_unsigned(msg))
    out = execute_dlmm_deposit(
        _FakeAdapter(),
        POOL,
        2_500_000,
        agent_id="conway-01",
        tx_builder=lambda pool, amt, owner, side=None: {
            "status": "unsigned",
            "pool": pool,
            "position_pubkey": "Pos1111111111111111111111111111111111111111",
            "deposit_side": "Y",
            "transaction_base64": base64.b64encode(raw_tx).decode("ascii"),
        },
        tx_sender=lambda signed: REAL_SIG if signed == b"signed:" + raw_tx else "",
    )

    assert out["ok"] is True
    assert out["signature"] == REAL_SIG
    assert out["deposit_side"] == "Y"
    assert out["amount_atomic"] == 2_500_000
    assert signed_calls == [raw_tx]