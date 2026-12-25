"""
tests/test_loop_detector.py
===========================
Regression tests for the LoopDetector noop-exemption (Phase LOOP-FIX).

History: 357 LOOP_DETECTED events/day were LEGITIMATE `noop` decisions being
blocked as stuck-agent bugs (core.py act() blocks the step on the 3rd
identical repeat). The fix: `noop` is exempt from blocking (idle is a valid
state); all other actions still block at MAX_IDENTICAL_REPEATS.
"""
from agent_core.loop_detector import (
    LoopDetector,
    MAX_IDENTICAL_REPEATS,
    NOOP_MAX_REPEATS,
)


def test_identical_non_noop_action_blocks_at_limit():
    d = LoopDetector()
    args = {"query": "sol price"}
    assert d.record("web_research", args) is False      # 1st
    assert d.record("web_research", args) is False      # 2nd
    assert d.record("web_research", args) is True       # 3rd -> loop


def test_noop_never_blocks_even_after_many_repeats():
    d = LoopDetector()
    for _ in range(NOOP_MAX_REPEATS + 5):
        assert d.record("noop", {}) is False


def test_noop_repeats_tracks_consecutive_noops():
    d = LoopDetector()
    assert d.noop_repeats() == 0
    d.record("noop", {})
    d.record("noop", {})
    assert d.noop_repeats() == 2
    d.record("web_research", {"q": "x"})                # breaks the streak
    assert d.noop_repeats() == 0


def test_is_idle_after_noop_max_repeats():
    d = LoopDetector()
    for _ in range(NOOP_MAX_REPEATS - 1):
        d.record("noop", {})
    assert d.is_idle() is False
    d.record("noop", {})
    assert d.is_idle() is True


def test_reset_clears_state():
    d = LoopDetector()
    args = {"q": "x"}
    d.record("web_research", args)
    d.record("web_research", args)
    assert d.repeats == 2
    d.reset()
    assert d.repeats == 0
    # after reset the same action must NOT count as a repeat
    assert d.record("web_research", args) is False


def test_repeats_property_counts_current_streak():
    d = LoopDetector()
    d.record("call_tools", {"a": 1})
    assert d.repeats == 1
    d.record("call_tools", {"a": 1})
    assert d.repeats == 2
    d.record("call_tools", {"a": 2})                    # new fingerprint
    assert d.repeats == 1


def test_different_args_are_not_a_repeat():
    d = LoopDetector()
    assert d.record("web_research", {"q": "a"}) is False
    assert d.record("web_research", {"q": "b"}) is False
    assert d.record("web_research", {"q": "c"}) is False


def test_limits_are_sane():
    assert MAX_IDENTICAL_REPEATS >= 2
    assert NOOP_MAX_REPEATS > MAX_IDENTICAL_REPEATS
