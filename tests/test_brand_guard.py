"""tests/test_brand_guard.py - radar brand impersonation protection.

Any candidate using a protected brand name (CONWAY/CWAY) on a mint that
is not the official one must be excluded from ranking (fail-closed) and
audit-logged. Same-symbol/multi-mint copycats must be tagged name_clash.
"""
import pytest

import economic_core.solana_radar as radar
from economic_core.solana_radar import _apply_brand_guard


@pytest.fixture(autouse=True)
def _brands(monkeypatch):
    monkeypatch.setattr(radar.config, "AGENT_BRAND_SYMBOLS", "conway,cway")
    monkeypatch.setattr(radar.config, "AGENT_BRAND_MINT", "")


def _cand(symbol, mint, **kw):
    base = {"mint": mint, "symbol": symbol, "source": "launches"}
    base.update(kw)
    return base


def test_impersonator_excluded_and_flagged(monkeypatch):
    audit = []
    monkeypatch.setattr(radar, "log_audit", lambda *a, **kw: audit.append((a, kw)))
    cands = [
        _cand("CONWAY", "FakeMint11111111111111111111111111111111"),
        _cand("SPC", "GoodMint1111111111111111111111111111111111"),
    ]
    kept = _apply_brand_guard(cands, "conway-01")
    assert [c["symbol"] for c in kept] == ["SPC"]
    fake = cands[0]
    assert fake["verdict"] == "IMPERSONATION"
    assert fake["risk_score"] == 100.0
    assert audit and audit[0][0][0] == "BRAND_IMPERSONATION"


def test_official_mint_passes_through(monkeypatch):
    monkeypatch.setattr(radar.config, "AGENT_BRAND_MINT", "OfficialMint111111111111111111111111111")
    cands = [_cand("CONWAY", "OfficialMint111111111111111111111111111")]
    kept = _apply_brand_guard(cands, "conway-01")
    assert kept == cands
    assert "verdict" not in kept[0]


def test_variant_symbols_caught(monkeypatch):
    cands = [
        _cand("CWAY", "MintA11111111111111111111111111111111111"),
        _cand("$CONWAY", "MintB11111111111111111111111111111111111"),
        _cand("conway 2.0", "MintC111111111111111111111111111111111"),
    ]
    kept = _apply_brand_guard(cands, "conway-01")
    assert kept == []
    assert all(c["verdict"] == "IMPERSONATION" for c in cands)


def test_name_substring_caught(monkeypatch):
    cands = [_cand("GPT", "MintD111111111111111111111111111111111111", name="CONWAYGPT agent")]
    kept = _apply_brand_guard(cands, "conway-01")
    assert kept == []


def test_name_clash_tagged():
    cands = [
        _cand("KRABS", "MintE111111111111111111111111111111111111"),
        _cand("Krabs", "MintF111111111111111111111111111111111111"),
        _cand("SPC", "MintG111111111111111111111111111111111111"),
    ]
    kept = _apply_brand_guard(cands, "conway-01")
    krabs = [c for c in kept if _norm(c["symbol"]) == "krabs"]
    assert len(krabs) == 2
    assert all(c.get("name_clash") for c in krabs)
    assert not any(c.get("name_clash") for c in kept if _norm(c["symbol"]) == "spc")


def _norm(s):
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum())


def test_no_brands_configured_is_noop(monkeypatch):
    monkeypatch.setattr(radar.config, "AGENT_BRAND_SYMBOLS", "")
    cands = [_cand("CONWAY", "MintH111111111111111111111111111111111111")]
    assert _apply_brand_guard(cands, "conway-01") == cands


def test_guard_inside_collect_candidates(monkeypatch):
    """End-to-end: collect_candidates must drop the impersonator."""
    monkeypatch.setattr(radar.config, "SOLANA_RADAR_SOURCES", "launches")
    monkeypatch.setattr(radar.config, "AGENT_BRAND_SYMBOLS", "conway,cway")
    monkeypatch.setattr(radar.config, "AGENT_BRAND_MINT", "")
    good = _cand("SPC", "So11111111111111111111111111111111111111112", volume_24h=100.0)
    fake = _cand("CONWAY", "Fake11111111111111111111111111111111111111", volume_24h=999.0)
    monkeypatch.setattr(radar, "_collect_launches", lambda: [good, fake])
    monkeypatch.setattr(radar, "_memory_skips", lambda mint, aid: False)
    out = radar.collect_candidates("conway-01")
    mints = [c["mint"] for c in out]
    assert good["mint"] in mints
    assert fake["mint"] not in mints
