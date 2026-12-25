"""Phase RADAR — solana_radar hermetic tests (no network, no money).

Validates the intelligence-only contract:
  - disabled -> no-op (fail-closed);
  - collectors feed candidates with corrupt mints dropped (Gate-0);
  - LLM rank falls back to deterministic when the model fails/misses;
  - sweep persists radar_sweeps + radar_watchlist (learned memory);
  - run_radar_safe never raises.
"""
import time

import pytest

from config import config


@pytest.fixture(autouse=True)
def _enable(monkeypatch, tmp_path):
    import database

    db = str(tmp_path / "radar_test.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db)
    import database as d2

    d2._DB_PATH = db  # pylint: disable=protected-access
    d2.init_db()
    monkeypatch.setattr(config, "SOLANA_RADAR_ENABLED", True)
    monkeypatch.setattr(config, "SOLANA_RADAR_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(config, "SOLANA_RADAR_USE_LLM", False)
    yield


def _mint(seed: bytes) -> str:
    from solders.keypair import Keypair

    return str(Keypair().pubkey())


def _fake_collector(*cands):
    def _fake(*_a, **_k):
        return list(cands)
    return _fake


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "SOLANA_RADAR_ENABLED", False)
    import economic_core.solana_radar as radar

    assert radar.run_radar_sweep() == {"swept": False, "reason": "disabled"}


def test_corrupt_mints_dropped_at_source(monkeypatch):
    """Gate-0: garbage strings never enter the candidate pool."""
    good = _mint(b"a")
    import economic_core.solana_radar as radar

    monkeypatch.setattr(config, "SOLANA_RADAR_SOURCES", "trending")
    cands = [
        {"mint": good, "symbol": "OK", "source": "trending",
         "price_usd": 0.1, "volume_24h": 1000.0, "liquidity_usd": 5000.0},
        {"mint": "notbase58!!!", "symbol": "BAD", "source": "trending",
         "price_usd": 0.1, "volume_24h": 1000.0},
    ]
    monkeypatch.setattr(radar, "_collect_trending", _fake_collector(*cands))
    out = radar.collect_candidates()
    assert len(out) == 1
    assert out[0]["mint"] == good


def test_deterministic_rank_prefers_liquidity(monkeypatch):
    import economic_core.solana_radar as radar

    monkeypatch.setattr(config, "SOLANA_RADAR_SOURCES", "trending")
    m_hi = _mint(b"hi")
    m_lo = _mint(b"lo")
    monkeypatch.setattr(
        radar, "_collect_trending",
        _fake_collector(
            {"mint": m_hi, "symbol": "HI", "source": "trending",
             "price_usd": 1.0, "volume_24h": 1_000_000.0, "liquidity_usd": 900_000.0},
            {"mint": m_lo, "symbol": "LO", "source": "trending",
             "price_usd": 1.0, "volume_24h": 100.0, "liquidity_usd": 100.0},
        ),
    )
    ranked = radar.rank_candidates(radar.collect_candidates())
    assert ranked[0]["symbol"] == "HI"
    assert ranked[0]["llm_rank"] == 1


def test_llm_failure_falls_back_to_deterministic(monkeypatch):
    """If the LLM rank raises (network/model down), ranking degrades, never crashes."""
    import economic_core.solana_radar as radar

    monkeypatch.setattr(config, "SOLANA_RADAR_USE_LLM", True)
    m = _mint(b"x")
    cand = {"mint": m, "symbol": "X", "source": "watchlist",
            "price_usd": 1.0, "volume_24h": 100.0, "liquidity_usd": 500.0}

    def _boom(_c):
        raise RuntimeError("ollama down")
    monkeypatch.setattr(radar, "_ollama_rank", _boom)
    ranked = radar.rank_candidates([cand])
    assert ranked[0]["mint"] == m
    assert ranked[0]["llm_note"] == "deterministic"


def test_sweep_persists_tables(monkeypatch):
    import economic_core.solana_radar as radar

    monkeypatch.setattr(config, "SOLANA_RADAR_SOURCES", "watchlist")
    m = _mint(b"w")
    monkeypatch.setattr(
        radar, "_collect_watchlist",
        _fake_collector({"mint": m, "symbol": "W", "source": "watchlist",
                         "price_usd": 1.0, "volume_24h": 0.0, "liquidity_usd": 500.0}),
    )
    summary = radar.run_radar_sweep()
    assert summary["swept"] is True
    assert summary["candidates"] == 1
    assert summary["top"][0]["mint"] == m[:12]
    assert m in radar.dynamic_watchlist_mints()


def test_safe_wrapper_never_raises(monkeypatch):
    import economic_core.solana_radar as radar

    def _boom(*_a, **_k):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(radar, "run_radar_sweep", _boom)
    out = radar.run_radar_safe()
    assert out["swept"] is False
    assert "error" in out["reason"]