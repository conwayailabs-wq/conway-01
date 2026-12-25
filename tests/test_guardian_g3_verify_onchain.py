"""G3 verification: unit tests for scripts/verify_onchain.py and HTML Jupiter Lock regex."""
from __future__ import annotations

import pytest

import scripts.readiness_check as rc
import scripts.verify_onchain as vo


def test_verify_onchain_computes_6_escrows_and_comparisons(monkeypatch, tmp_path):
    balances = {
        "EJeTu2sCKebJBS2sjwf35EGwW2Dwu4Mux52FMn3oP2qC": "4546584.390888",
        "3nRDXv2KmzYV97tEPsGenPQujtkqvfvZ4D5wBKeUnv3E": "3005242.655808",
        "9v5n5f5JQGZE2hRSbyPJmTrXq7DsyjZBcbfcErJFE6zo": "1592563.723379",
        "6iQGP4oaETPBK1NohFQzqJ3ULWyYjBBeuiunKUXTpyjm": "1458383.373283",
        "ASwKogC7ByFRaT5GQkqDcDrhiQxtYyeKb8kYFK8jm7bj": "1395442.961111",
        "987xURai5FXgrWyvXy4icbxXrqCBPzjt2bc9mNXyThQK": "1525558.105643",
    }

    def _fake_rpc(_url, method, params, timeout=20.0):
        if method == "getTokenAccountBalance":
            return {"value": {"uiAmountString": balances[params[0]]}}, None
        if method == "getTokenSupply":
            return {"value": {"uiAmountString": "964469005.668190"}}, None
        raise AssertionError(f"Unexpected RPC method: {method}")

    monkeypatch.setattr(vo, "rpc_call", _fake_rpc)
    monkeypatch.setattr(
        vo,
        "fetch_json_get",
        lambda _url, timeout=20.0: (
            200,
            {
                "treasury": {
                    "total_supply_burned": 35530994.33181,
                    "jupiter_lock": {"total_locked_tokens": 13523775.210112},
                }
            },
            None,
        ),
    )
    claims_file = tmp_path / "claims.json"
    claims_file.write_text(
        '{"burns":{"total_supply_burned":35515177.55},"jupiter_locks":{"announced_total_tokens":6139148.114267}}',
        encoding="utf-8",
    )

    res = vo.verify_onchain(claims_path=claims_file)
    assert len(res["escrows"]) == 6
    assert res["onchain"]["locked_total_tokens"] == pytest.approx(13523775.210112, abs=1e-6)
    assert res["onchain"]["burned_tokens"] == pytest.approx(35530994.33181, abs=1e-6)
    assert res["comparisons"]["locks_onchain_vs_stats"] == "PASS"
    assert res["comparisons"]["burns_onchain_vs_stats"] == "PASS"
    assert res["comparisons"]["locks_onchain_vs_claims"] == "FAIL"
    assert res["comparisons"]["burns_onchain_vs_claims"] == "FAIL"


def test_verify_onchain_marks_missing_fields_as_nao_verificado(monkeypatch, tmp_path):
    monkeypatch.setattr(vo, "rpc_call", lambda *a, **kw: (None, "offline"))
    monkeypatch.setattr(vo, "fetch_json_get", lambda *a, **kw: (None, None, "offline"))
    res = vo.verify_onchain(claims_path=tmp_path / "missing.json")
    assert all(r["status"] == "NAO_VERIFICADO" for r in res["escrows"])
    assert all(v == "NAO_VERIFICADO" for v in res["comparisons"].values())


def test_storefront_html_jupiter_lock_regex_never_returns_none_with_live_stats(monkeypatch):
    from api.storefront_page import render_storefront_html

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html(
        {
            "stats": {
                "treasury": {
                    "jupiter_lock": {"total_locked_tokens": 13_523_775.210112, "locks_count": 6},
                    "total_supply_burned": 35_530_994.33,
                    "itemized_burned": 513_827,
                }
            }
        },
        0.05,
        "",
    )
    extracted = rc._extract_html_jupiter_lock_total(html)
    assert extracted == pytest.approx(13_523_775.21, abs=0.05)

    # Also verify compact pill fallback
    assert rc._extract_html_jupiter_lock_total('<span id="storefrontLockPillVal">12.00M</span>') == 12_000_000.0

