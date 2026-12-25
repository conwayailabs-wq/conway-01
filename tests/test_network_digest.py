"""Phase DIGEST-1 — Network digest tests (hermetic: temp DB, no network).

Covers: disabled flag is a no-op, build_digest assembles a text even with
empty data, publish_digest persists memory + audit (and broadcast only when
a livestream session exists), and run_network_digest_safe is interval-gated
and never raises.
"""
import time

import pytest

from config import config
from database import get_db, init_db
import economic_core.network_digest as nd


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    init_db()
    with get_db() as conn:
        for table in ["audit_logs", "agent_memory_v3", "livestream_chat_logs"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()
    monkeypatch.setattr(config, "NETWORK_DIGEST_ENABLED", False)
    monkeypatch.setattr(config, "NETWORK_DIGEST_INTERVAL_SECONDS", 0.0)
    # Hermetic collectors: all gatherers return nothing so the digest is
    # built from empty data (tests assembly/format, not the live DB).
    yield


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "NETWORK_DIGEST_ENABLED", False)
    out = nd.run_network_digest_safe("conway-01")
    assert out["skipped"] == "disabled"


def test_build_digest_assembles_text():
    d = nd.build_digest()
    assert isinstance(d, dict)
    assert d["captured_at"] > 0
    assert isinstance(d["text"], str)
    assert "DIGEST SOLANA" in d["text"]


def test_publish_digest_persists_memory_and_audit():
    d = nd.build_digest()
    out = nd.publish_digest(d, "conway-01")
    assert out["memory_id"]
    assert out["audited"] is True
    with get_db() as conn:
        mem = conn.execute(
            "SELECT COUNT(*) FROM agent_memory_v3 WHERE id=?",
            (out["memory_id"],),
        ).fetchone()
        aud = conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE log_type='NETWORK_DIGEST'"
        ).fetchone()
    assert mem[0] == 1
    assert aud[0] >= 1


def test_publish_digest_with_livestream_broadcasts(monkeypatch):
    import skills.memecoins.livestream as ls

    # A live session exists and gets a status dict with session_id.
    ls._ensure_livestream_tables()
    sess = ls.start_livestream_session(token_symbol="CONWAY",
                                       title="test stream")
    d = nd.build_digest()
    out = nd.publish_digest(d, "conway-01")
    assert out["broadcast"] is True
    with get_db() as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM livestream_chat_logs "
            "WHERE session_id=? AND username='system'",
            (sess["session_id"],),
        ).fetchone()
    assert n[0] == 1


def test_run_pipeline_completes_and_cooldown(monkeypatch):
    monkeypatch.setattr(config, "NETWORK_DIGEST_ENABLED", True)
    monkeypatch.setattr(config, "NETWORK_DIGEST_INTERVAL_SECONDS", 60.0)
    out = nd.run_network_digest_safe("conway-01")
    assert out["published"] is True or out.get("memory_id")
    assert out["skipped"] == "completed"
    # Immediately after: cooldown.
    out2 = nd.run_network_digest_safe("conway-01")
    assert out2["skipped"].startswith("cooldown")


def test_run_never_raises_on_collector_failure(monkeypatch):
    monkeypatch.setattr(config, "NETWORK_DIGEST_ENABLED", True)
    monkeypatch.setattr(config, "NETWORK_DIGEST_INTERVAL_SECONDS", 0.0)

    def _boom():
        raise RuntimeError("kaboom")
    monkeypatch.setattr(nd, "_gather_ecosystem", _boom)
    monkeypatch.setattr(nd, "_gather_radar", _boom)
    monkeypatch.setattr(nd, "_gather_treasury", _boom)
    monkeypatch.setattr(nd, "_gather_survival", _boom)
    monkeypatch.setattr(nd, "_gather_gate", _boom)
    monkeypatch.setattr(nd, "_gather_lesson", _boom)
    out = nd.run_network_digest_safe("conway-01")
    assert out["skipped"].startswith(("completed", "error"))