"""SOL/USD price oracle — single source of truth for money math (Phase PRICE-1).

Covers ``economic_core/sol_price.py``: fail-closed default (flag OFF returns the
configured value and NEVER touches the network), live resolution through the
oracle the codebase already trusts, process cache + TTL, stale-cache preference
over an aging hardcoded default, junk-payload rejection, and the hard guarantee
that the resolver NEVER raises into money code.

Hermetic: ``fetch_token_price`` is always monkeypatched, so no test here opens a
socket. The real oracle was verified manually against mainnet ($101.95 measured
on 2026-09-14 vs the $150.00 hardcoded default).
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from economic_core import sol_price  # noqa: E402

WSOL = "So11111111111111111111111111111111111111112"


@pytest.fixture(autouse=True)
def _clean_cache():
    """Process-local cache must not leak between tests."""
    sol_price.reset_cache()
    yield
    sol_price.reset_cache()


def _configure(monkeypatch, *, live=True, ttl=300.0, configured=150.0):
    monkeypatch.setattr(config, "SOL_PRICE_LIVE_ENABLED", live)
    monkeypatch.setattr(config, "SOL_PRICE_CACHE_TTL_SECONDS", ttl)
    monkeypatch.setattr(config, "SOL_USD_PRICE", configured)


def _stub_fetch(monkeypatch, payload=None, exc=None, calls=None):
    """Patch the existing oracle. ``calls`` collects every mint requested."""
    def _fake(mint, *a, **k):
        if calls is not None:
            calls.append(mint)
        if exc is not None:
            raise exc
        return payload

    monkeypatch.setattr("skills.memecoins.tools.fetch_token_price", _fake)
class TestFailClosedDefault:
    """Flag OFF is the shipped default: deterministic, network-free, config-only."""

    def test_flag_off_returns_configured_value(self, monkeypatch):
        _configure(monkeypatch, live=False, configured=150.0)

        out = sol_price.get_sol_usd_price()
        assert out["price"] == 150.0
        assert out["source"] == "config"
        assert out["live"] is False

    def test_flag_off_never_touches_the_network(self, monkeypatch):
        """A hard bomb proves no HTTP happens while the flag is OFF."""
        _configure(monkeypatch, live=False, configured=150.0)
        calls = []
        _stub_fetch(monkeypatch, exc=AssertionError("network hit while OFF"), calls=calls)

        assert sol_price.get_sol_usd_price_value() == 150.0
        assert calls == []

    def test_value_wrapper_matches_dict(self, monkeypatch):
        _configure(monkeypatch, live=False, configured=123.45)
        assert sol_price.get_sol_usd_price_value() == pytest.approx(123.45)


class TestLiveResolution:
    """Flag ON: the live oracle wins and is cached."""

    def test_live_price_is_used_and_sourced(self, monkeypatch):
        _configure(monkeypatch, live=True, configured=150.0)
        calls = []
        _stub_fetch(monkeypatch, {"price_usd": 101.95, "source": "jupiter"}, calls=calls)

        out = sol_price.get_sol_usd_price()
        assert out["price"] == pytest.approx(101.95)
        assert out["source"] == "live"
        assert out["live"] is True
        # Priced through wrapped SOL — the canonical mint, not an invented one.
        assert calls == [WSOL]

    def test_second_call_served_from_cache(self, monkeypatch):
        _configure(monkeypatch, live=True, ttl=300.0)
        calls = []
        _stub_fetch(monkeypatch, {"price_usd": 101.95}, calls=calls)

        first = sol_price.get_sol_usd_price()
        second = sol_price.get_sol_usd_price()
        assert first["source"] == "live"
        assert second["source"] == "cache"
        assert second["price"] == pytest.approx(101.95)
        assert len(calls) == 1  # no second fetch

    def test_force_refresh_bypasses_cache(self, monkeypatch):
        _configure(monkeypatch, live=True, ttl=300.0)
        calls = []
        _stub_fetch(monkeypatch, {"price_usd": 101.95}, calls=calls)

        sol_price.get_sol_usd_price()
        out = sol_price.get_sol_usd_price(force_refresh=True)
        assert out["source"] == "live"
        assert len(calls) == 2

    def test_expired_ttl_triggers_refetch(self, monkeypatch):
        _configure(monkeypatch, live=True, ttl=0.0)
        calls = []
        _stub_fetch(monkeypatch, {"price_usd": 101.95}, calls=calls)

        sol_price.get_sol_usd_price()
        out = sol_price.get_sol_usd_price()
        assert out["source"] == "live"
        assert len(calls) == 2

    def test_reset_cache_forces_refetch(self, monkeypatch):
        _configure(monkeypatch, live=True, ttl=300.0)
        calls = []
        _stub_fetch(monkeypatch, {"price_usd": 101.95}, calls=calls)

        sol_price.get_sol_usd_price()
        sol_price.reset_cache()
        out = sol_price.get_sol_usd_price()
        assert out["source"] == "live"
        assert len(calls) == 2
class TestDegradationLadder:
    """fetch -> stale cache -> configured value. Never raises, never lies."""

    def test_fetch_failure_without_cache_uses_configured(self, monkeypatch):
        _configure(monkeypatch, live=True, configured=150.0)
        _stub_fetch(monkeypatch, None)  # oracle returned nothing usable

        out = sol_price.get_sol_usd_price()
        assert out["price"] == 150.0
        assert out["source"] == "config"
        assert out["live"] is False

    def test_network_exception_never_propagates(self, monkeypatch):
        """Money code must not crash the autonomy loop on a dead RPC."""
        _configure(monkeypatch, live=True, configured=150.0)
        _stub_fetch(monkeypatch, exc=ConnectionError("RPC down"))

        out = sol_price.get_sol_usd_price()  # must not raise
        assert out["price"] == 150.0
        assert out["source"] == "config"

    def test_stale_cache_beats_aging_hardcoded_default(self, monkeypatch):
        """A previously REAL price is more truthful than the aging default."""
        _configure(monkeypatch, live=True, ttl=0.0, configured=150.0)
        _stub_fetch(monkeypatch, {"price_usd": 101.95})
        sol_price.get_sol_usd_price()  # populate the cache

        # Now the oracle dies: the last real observation must survive.
        _stub_fetch(monkeypatch, exc=TimeoutError("oracle timeout"))
        out = sol_price.get_sol_usd_price()
        assert out["price"] == pytest.approx(101.95)
        assert out["source"] == "stale_cache"

    def test_disabled_after_live_ignores_cache(self, monkeypatch):
        """Turning the flag OFF returns to the operator value, not a stale one."""
        _configure(monkeypatch, live=True, ttl=300.0, configured=150.0)
        _stub_fetch(monkeypatch, {"price_usd": 101.95})
        sol_price.get_sol_usd_price()

        _configure(monkeypatch, live=False, configured=150.0)
        assert sol_price.get_sol_usd_price()["source"] == "config"


class TestJunkPayloadRejection:
    """A corrupt feed must not be allowed to poison the ledger or the tier."""

    @pytest.mark.parametrize(
        "payload",
        [
            None,
            {},
            {"price_usd": 0.0},
            {"price_usd": -5.0},
            {"price_usd": "not-a-number"},
            {"price_usd": 1_000_001.0},  # above the sanity ceiling
            {"other_field": 42.0},       # wrong field name (the old Jupiter bug)
        ],
    )
    def test_junk_is_rejected_in_favor_of_configured(self, monkeypatch, payload):
        _configure(monkeypatch, live=True, configured=150.0)
        _stub_fetch(monkeypatch, payload)

        out = sol_price.get_sol_usd_price()
        assert out["price"] == 150.0
        assert out["source"] == "config"


class TestContract:
    def test_wsol_mint_is_canonical_and_shared(self):
        """Reuses the curated constant — no second, drifting definition."""
        from economic_core.liquid_watchlist import WATCHLIST_MINTS

        assert sol_price.WSOL_MINT == WSOL
        assert any(item.get("mint") == WSOL for item in WATCHLIST_MINTS)

    def test_broken_config_never_raises(self, monkeypatch):
        monkeypatch.setattr(config, "SOL_PRICE_LIVE_ENABLED", True)
        monkeypatch.setattr(config, "SOL_USD_PRICE", None)
        monkeypatch.setattr(config, "SOL_PRICE_CACHE_TTL_SECONDS", "junk")
        _stub_fetch(monkeypatch, {"price_usd": 101.95})

        out = sol_price.get_sol_usd_price()  # must not raise on bad config
        assert out["price"] == pytest.approx(101.95)

    def test_zero_config_reports_zero_not_a_crash(self, monkeypatch):
        monkeypatch.setattr(config, "SOL_PRICE_LIVE_ENABLED", False)
        monkeypatch.setattr(config, "SOL_USD_PRICE", "")
        assert sol_price.get_sol_usd_price_value() == 0.0

    def test_result_shape_is_stable(self, monkeypatch):
        _configure(monkeypatch, live=False)
        out = sol_price.get_sol_usd_price()
        assert set(out) == {"price", "source", "fetched_at", "live"}
        assert isinstance(out["price"], float)
        assert isinstance(out["fetched_at"], float)