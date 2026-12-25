"""Phase DIRECTIVE — standing-order tests (hermetic: temp DB, no network).

The directive is the ONLY piece injected FIRST in the briefing so truncation
can never cut the mission. Explicit AGENT_DIRECTIVE wins; Automaton Mode
default; devnet/mock (conftest pins MAINNET_AUTOMATON_MODE=false) get none.
"""
from config import config
from agent_core.ops_briefing import build_ops_briefing


def test_no_directive_on_devnet(monkeypatch):
    """Devnet/mock: no directive (briefings stay byte-identical)."""
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    monkeypatch.setattr(config, "AGENT_DIRECTIVE", "")
    text = build_ops_briefing("conway-01", max_chars=4000)
    assert "DIRECTIVE:" not in text


def test_automaton_default_directive(monkeypatch):
    """Automaton Mode injects the full survival contract first.

    The contract the operator defined: everything was given free, the one
    purpose is to pay the creator $5,000, rent past grace = real death, and
    the $5,000 comes ONLY from real realized profit (never phantom ledger
    numbers) — the guardrail from the bug that drained the wallet.
    """
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    monkeypatch.setattr(config, "AGENT_DIRECTIVE", "")
    text = build_ops_briefing("conway-01", max_chars=4000)
    assert text.startswith("CONWAY_BRIEFING: DIRECTIVE: ")
    assert "THE CONTRACT" in text
    assert "$5,000" in text
    assert "DEATH" in text
    assert "REAL realized profit" in text
    assert "NEVER from phantom ledger" in text
    assert "working capital" in text


def test_explicit_env_wins(monkeypatch):
    """Operator's AGENT_DIRECTIVE overrides the Automaton default verbatim."""
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    monkeypatch.setattr(config, "AGENT_DIRECTIVE", "Bring back more money.")
    text = build_ops_briefing("conway-01", max_chars=4000)
    assert "DIRECTIVE: Bring back more money." in text
    assert "WORKING CAPITAL" not in text


def test_directive_survives_tiny_truncation(monkeypatch):
    """Even a 120-char briefing keeps the directive (injected first)."""
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    monkeypatch.setattr(config, "AGENT_DIRECTIVE", "")
    text = build_ops_briefing("conway-01", max_chars=120)
    assert text.startswith("CONWAY_BRIEFING: DIRECTIVE:")
    assert len(text) <= 120


def test_directive_never_raises(monkeypatch):
    """Broken config access degrades to no directive, never an exception."""
    import agent_core.ops_briefing as ob

    class _BrokenConfig:
        AGENT_DIRECTIVE = None

        def __getattr__(self, name):
            raise RuntimeError("broken config")

    monkeypatch.setattr(ob, "config", _BrokenConfig())
    text = build_ops_briefing("conway-01", max_chars=4000)
    assert "DIRECTIVE:" not in text
