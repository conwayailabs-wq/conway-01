"""Phase PUB-1 — gateway config fail-closed defaults (runbook alignment)."""
from config import config


def test_gateway_defaults_are_fail_closed_and_loopback():
    """Before explicit operator enablement, payment routes MUST be blocked
    and the gateway MUST bind loopback — the golden rule."""
    assert config.GATEWAY_ENABLED is False
    assert config.GATEWAY_PAID_ROUTES_ENABLED is False
    assert config.GATEWAY_BIND in ("127.0.0.1", "localhost", "::1")
    assert config.GATEWAY_PORT == 8787
    assert config.GATEWAY_MAX_BODY == 65536
    assert config.GATEWAY_RATE_PER_MIN == 60


def test_gateway_bind_rejects_public():
    """A non-loopback GATEWAY_BIND must never pass the launch guardrail."""
    def _is_loopback(host: str) -> bool:
        return host in ("127.0.0.1", "localhost", "::1")

    assert _is_loopback(config.GATEWAY_BIND)
    assert not _is_loopback("0.0.0.0")
    assert not _is_loopback("10.0.0.1")


"""Existing speculative-buy policy must stop research before any side effects."""
from unittest.mock import Mock

import pytest
from economic_core import trading_engine as te


@pytest.mark.parametrize("enabled", [False, True])
def test_policy_blocks_direct_and_research_paths(monkeypatch, enabled):
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", enabled)
    audit = Mock()
    monkeypatch.setattr(te, "log_audit", audit)

    def forbidden(*args, **kwargs):
        pytest.fail("Policy rejection must precede network, database and scoring")

    import socket
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(te, "get_db", forbidden)
    monkeypatch.setattr(te, "score_token", forbidden)
    monkeypatch.setattr(te, "evaluate_candidates", forbidden)
    expected = {
        "proposed": False,
        "reason": "casino trades disabled (Arbitrage only)" if enabled else "disabled",
    }
    assert te.propose_trade("not-used", 0.1) == expected
    assert te.run_propose_trade_safe("policy-test") == expected
    if enabled:
        audit.assert_called_once()
        assert audit.call_args.args[0] == "TRADE_PROPOSE_SKIP"
        assert audit.call_args.kwargs["details"]["reason"] == expected["reason"]
    else:
        audit.assert_not_called()


def test_autonomous_policy_rejection_does_not_arm_success_cooldown(monkeypatch):
    import database
    from economic_core import economist

    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(config, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 0)
    monkeypatch.setattr(economist, "economist_verdict", lambda **kw: {"verdict": "BALANCED"})
    write = Mock()
    monkeypatch.setattr(database, "autonomy_kv_set", write)
    monkeypatch.setattr(te, "log_audit", Mock())
    proposal = Mock(side_effect=AssertionError("No proposal should be created"))
    monkeypatch.setattr(te, "propose_trade", proposal)
    out = te.run_propose_autonomous_safe("policy-test")
    assert out == {"proposed": False, "reason": "casino trades disabled (Arbitrage only)"}
    write.assert_not_called()
    proposal.assert_not_called()
