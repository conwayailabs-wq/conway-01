"""Phase LEARN-2 — operational briefing tests (hermetic: temp DB, no network).

Covers: build_ops_briefing never raises (fail-closed), includes the six
collectors (survival, gate, ecosystem, trades, positions, lesson), degrades
an empty ecosystem table to no-data instead of raising, and the ecosystem
collector reads the latest stored snapshot when present.
"""
import pytest

from config import config
from database import get_db, init_db, log_audit
from agent_core.ops_briefing import (
    build_ops_briefing,
    _gather_survival,
    _gather_gate,
    _gather_ecosystem,
    _gather_trades,
    _gather_positions,
    _gather_lesson,
    _gather_skills,
    _gather_inbox,
)

AGENT_ID = "conway-01"


@pytest.fixture(autouse=True)
def _reset_db(monkeypatch):
    init_db()
    with get_db() as conn:
        for table in [
            "audit_logs",
            "agent_memory_v3",
            "ecosystem_observations",
        ]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()
    # Briefing reads are read-only and must never depend on config toggles.
    monkeypatch.setattr(config, "AGENT_OPS_BRIEFING", True)
    yield


def test_build_never_raises_on_empty_db():
    """Fail-closed: empty treasury/memory/ecosystem -> string, no exception."""
    text = build_ops_briefing(AGENT_ID)
    assert isinstance(text, str)
    assert text.startswith("CONWAY_BRIEFING:")
    # Survival always reports a value or UNKNOWN, gate too; the rest may be
    # empty sections that simply join away.
    assert "TIER=" in text or "no data" in text
    assert "GATE=" in text or "no data" in text


def test_build_returns_full_briefing_with_ecosystem_section():
    """With a stored ecosystem snapshot, the briefing embeds the ECO line."""
    from economic_core.solana_ecosystem import store_ecosystem_observation

    snap = {
        "captured_at": 1_700_000_000.0,
        "source": "defillama",
        "native_count": 400,
        "top_by_tvl": [
            {"name": "Lido", "category": "Liquid Staking",
             "tvl_usd": 24_000_000_000, "change_7d": 2.3},
            {"name": "Kamino Lend", "category": "Lending",
             "tvl_usd": 1_300_000_000, "change_7d": 1.5},
        ],
        "categories": {"Liquid Staking": 42, "Lending": 18},
        "movers_7d": [{"name": "FluxBeam", "category": "Lending",
                       "tvl_usd": 5_000_000, "change_7d": 61.0}],
    }
    out = store_ecosystem_observation(snap, AGENT_ID)
    assert out["memory_id"]
    text = build_ops_briefing(AGENT_ID)
    assert "ECO native=400" in text


def test_gather_ecosystem_empty_returns_empty_string():
    """No snapshot stored -> empty string (section simply omitted)."""
    assert _gather_ecosystem(AGENT_ID) == ""


def test_gather_survival_healthy_or_unknown():
    """Survival gathering is fail-closed: real tier or UNKNOWN, never raise."""
    s = _gather_survival(AGENT_ID)
    assert isinstance(s, str)
    assert "TIER=" in s


def test_gather_gate_healthy_or_unknown():
    """Mainnet gate gathering is fail-closed: READY/BLOCKED/UNKNOWN."""
    g = _gather_gate()
    assert isinstance(g, str)
    assert g.startswith("GATE=")


def test_gather_trades_empty_tolerated():
    """Empty trade history -> empty section, no exception."""
    assert isinstance(_gather_trades(AGENT_ID), str)


def test_gather_positions_empty_tolerated():
    """No open positions -> empty section, no exception."""
    assert isinstance(_gather_positions(AGENT_ID), str)


def test_gather_lesson_empty_tolerated():
    """No lesson memory -> empty section, no exception."""
    assert isinstance(_gather_lesson(AGENT_ID), str)


def test_briefing_caps_length():
    """Very large briefing is truncated at max_chars."""
    # Force the lesson section long via a direct call with a tiny cap.
    text = build_ops_briefing(AGENT_ID, max_chars=40)
    assert len(text) <= 40


def test_gather_skills_filters_generic_noise(monkeypatch):
    """MAX-CONHECIMENTO: non-distinctive clusters never reach the brain.

    A `task_type:generic last_action:none` cluster is statistical noise for a
    3B model; only distinctive patterns should be surfaced.
    """
    import agent_core.skill_evolution as se

    monkeypatch.setattr(se, "recall_skills", lambda agent_id, limit=20: [
        {"name": "g1", "label": "task_type:generic last_action:none outcome:SUCCE",
         "description": "task_type:generic last_action:none outcome:SUCCESS",
         "occurrences": 2598, "times_used": 0},
        {"name": "k1", "label": "task_type:KNOWLEDGE_WORK last_action:non",
         "description": "task_type:KNOWLEDGE_WORK last_action:none outcome:PARTIAL_SUCCESS",
         "occurrences": 8, "times_used": 3},
    ])
    out = _gather_skills(AGENT_ID)
    assert "KNOWLEDGE_WORK" in out
    assert "task_type:generic" not in out


def test_gather_skills_all_generic_is_honest(monkeypatch):
    """All-generic corpus -> explicit 'no distinct pattern yet', not noise."""
    import agent_core.skill_evolution as se

    monkeypatch.setattr(se, "recall_skills", lambda agent_id, limit=20: [
        {"name": "g1", "label": "task_type:generic last_action:none outcome:SUCCE",
         "description": "task_type:generic last_action:none outcome:SUCCESS",
         "occurrences": 2598, "times_used": 0},
    ])
    out = _gather_skills(AGENT_ID)
    assert out == "SKILLS: 1 generic (no distinct pattern yet)"


def test_gather_skills_empty_tolerated(monkeypatch):
    """No skills -> empty section (fail-closed)."""
    import agent_core.skill_evolution as se

    monkeypatch.setattr(se, "recall_skills", lambda agent_id, limit=20: [])
    assert _gather_skills(AGENT_ID) == ""


def test_gather_inbox_read_only_and_formats(monkeypatch):
    """Inbox section reads WITHOUT consuming (consume=False) and formats items."""
    import agent_core.work_inbox as wi

    seen = {}

    def _fake_poll(agent_id, limit=5, consume=True):
        seen["consume"] = consume
        seen["agent_id"] = agent_id
        return [{"msg_type": "CUSTOMER_REQUEST", "priority": 1,
                 "payload": {"service": "on-chain market research"}}]

    monkeypatch.setattr(config, "INBOX_POLL_ENABLED", True)
    monkeypatch.setattr(wi, "poll_inbox", _fake_poll)
    out = _gather_inbox(AGENT_ID)
    assert seen["consume"] is False, "briefing must never consume the inbox"
    assert seen["agent_id"] == AGENT_ID
    assert out.startswith("INBOX(1):")
    assert "on-chain market research" in out


def test_gather_inbox_disabled_is_empty(monkeypatch):
    """INBOX_POLL_ENABLED=False -> no inbox section at all."""
    monkeypatch.setattr(config, "INBOX_POLL_ENABLED", False)
    assert _gather_inbox(AGENT_ID) == ""


def test_gather_inbox_empty_tolerated(monkeypatch):
    """Empty inbox -> empty section (fail-closed)."""
    import agent_core.work_inbox as wi

    monkeypatch.setattr(config, "INBOX_POLL_ENABLED", True)
    monkeypatch.setattr(
        wi, "poll_inbox", lambda agent_id, limit=5, consume=True: []
    )
    assert _gather_inbox(AGENT_ID) == ""