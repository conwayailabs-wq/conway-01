"""Mainnet gate must require operator auth (fail-closed).

With REQUIRE_OPERATOR_AUTH=false (or no OPERATOR_TOKEN) security/auth.py and
security/roles.py return early, so any web page could unpause the agent via
CSRF. The Mainnet gate must block in that case.
"""

import pytest

from tests.test_phase6_mainnet_prep import _mainnet_config

STRONG_TOKEN = "t" * 32  # placeholder, not a real token


def _report(monkeypatch, **overrides):
    _mainnet_config(monkeypatch, **overrides)
    monkeypatch.setattr("security.mainnet_readiness.cached_controlled_mainnet",
                        lambda: {"ready": True, "checks": [{"id": "stub", "ok": True}]})
    from security.mainnet_gate import evaluate_mainnet_readiness

    return evaluate_mainnet_readiness()


@pytest.mark.parametrize("auth,token", [
    (False, STRONG_TOKEN),
    (True, ""),
    (True, "   "),
    (True, "short-token"),
])
def test_gate_blocks_without_operator_auth(monkeypatch, auth, token):
    report = _report(monkeypatch, REQUIRE_OPERATOR_AUTH=auth, OPERATOR_TOKEN=token)
    assert report["ready"] is False
    assert "operator_auth" in report["blocking"]


def test_gate_passes_with_operator_auth(monkeypatch):
    report = _report(monkeypatch, REQUIRE_OPERATOR_AUTH=True, OPERATOR_TOKEN=STRONG_TOKEN)
    assert "operator_auth" not in report["blocking"]
    assert report["ready"] is True


def test_operator_auth_detail_never_contains_token(monkeypatch):
    report = _report(monkeypatch, REQUIRE_OPERATOR_AUTH=True, OPERATOR_TOKEN="short-token")
    assert all("short-token" not in c["detail"] for c in report["checks"])
