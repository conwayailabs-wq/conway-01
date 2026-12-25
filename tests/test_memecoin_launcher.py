"""Phase M2 — Agent-launched memecoin tests (hermetic, no chain)."""
import pytest
from unittest.mock import patch

from config import config
from database import get_db
from agents_store import DEFAULT_AGENT_ID
from skills.memecoins.launcher import (
    approve_launch,
    list_proposals,
    propose_launch,
    run_memecoin_propose_safe,
)


@pytest.fixture(autouse=True)
def _clean_launches():
    with get_db() as conn:
        try:
            conn.execute("DROP TABLE IF EXISTS memecoin_launches")
            conn.commit()
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    yield


def _enabled(monkeypatch, required=True, max_supply=1_000_000_000):
    monkeypatch.setattr(config, "MEMECOIN_LAUNCH_ENABLED", True)
    monkeypatch.setattr(config, "MEMECOIN_HUMAN_APPROVAL_REQUIRED", required)
    monkeypatch.setattr(config, "MEMECOIN_MAX_SUPPLY", max_supply)


def test_disabled_is_rejected(monkeypatch):
    monkeypatch.setattr(config, "MEMECOIN_LAUNCH_ENABLED", False)
    with pytest.raises(ValueError, match="disabled"):
        propose_launch("Conway", "CNWY", 1_000_000)


def test_propose_rejected_by_conway_only_policy(monkeypatch):
    _enabled(monkeypatch)
    with pytest.raises(ValueError, match="disabled"):
        propose_launch("Conway", "CNWY", 1_000_000, agent_id=DEFAULT_AGENT_ID)


def test_approve_unknown_fails(monkeypatch):
    _enabled(monkeypatch)
    with pytest.raises(ValueError, match="not found or already processed"):
        approve_launch("meme_nonexistent")


def test_safe_wrapper_captures_error(monkeypatch):
    monkeypatch.setattr(config, "MEMECOIN_LAUNCH_ENABLED", False)
    res = run_memecoin_propose_safe("Conway", "CNWY", 1_000)
    assert res["proposed"] is False
    assert "disabled" in res["error"].lower()