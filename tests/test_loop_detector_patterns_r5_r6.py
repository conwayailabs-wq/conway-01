"""Matrix rows 5/6 (2026-10): ports of upstream loop-detector.ts semantics
onto our one-action-per-step model.
Row 5: the same tool with VARIED arguments PATTERN_THRESHOLD times in a row
       => warning; one more consecutive call => block (then reset). Reachable
       inside one turn (MAX_STEPS_ABSOLUTE = 5, detector reset per turn).
Row 6: PATTERN_THRESHOLD consecutive status-only reads => warning, never block.
noop stays exempt; identical (action, args) blocking is unchanged."""
from agent_core.loop_detector import IDLE_ONLY_TOOLS, PATTERN_THRESHOLD, LoopDetector


def test_varied_args_same_tool_warns_then_blocks():
    d = LoopDetector()
    blocked = [d.record("web_research", {"url": f"https://a/{i}"}) for i in range(PATTERN_THRESHOLD)]
    assert blocked == [False] * PATTERN_THRESHOLD
    assert d.warning == "pattern"
    assert d.record("web_research", {"url": "https://b"}) is True
    assert d.last_block_reason == "pattern"
    # Hardened (38173c7): pattern block stays active for subsequent calls of the same tool
    assert d.record("web_research", {"url": "https://c"}) is True


def test_changing_tool_clears_pattern():
    d = LoopDetector()
    for i in range(PATTERN_THRESHOLD - 1):
        d.record("web_research", {"q": i})
    d.record("record_observation", {"note": "x"})
    for i in range(PATTERN_THRESHOLD - 1):
        assert d.record("web_research", {"q": f"n{i}"}) is False
    assert d.warning is None


def test_identical_block_unchanged():
    d = LoopDetector()
    res = [d.record("web_research", {"url": "same"}) for _ in range(3)]
    assert res == [False, False, True]
    assert d.last_block_reason == "identical"


def test_status_only_turns_warn_but_never_block():
    d = LoopDetector()
    tools = sorted(IDLE_ONLY_TOOLS)
    seen_warning = False
    for i in range(PATTERN_THRESHOLD * 4):
        t = tools[i % len(tools)]
        assert d.record(t, {"i": i}) is False
        seen_warning = seen_warning or d.warning == "idle_only"
    assert seen_warning


def test_status_only_list_is_read_only_subset_of_whitelist():
    from agent_core.tools import ALLOWED_TOOLS
    assert IDLE_ONLY_TOOLS <= set(ALLOWED_TOOLS)
    for money_tool in ("transfer_own_token", "create_own_token", "create_service_invoice",
                       "deliver_work", "submit_finding", "learn_skill", "store_lesson"):
        assert money_tool not in IDLE_ONLY_TOOLS


def test_pattern_block_is_reachable_through_agent_core():
    """Reviewer finding (2026-10-13): the block must fire inside one turn."""
    from agent_core.core import MAX_STEPS_ABSOLUTE
    d = LoopDetector()
    res = [d.record("web_research", {"i": i}) for i in range(MAX_STEPS_ABSOLUTE)]
    assert True in res, res
    assert res.index(True) + 1 <= MAX_STEPS_ABSOLUTE


def test_warning_reaches_model_context():
    from agent_core.core import AgentCore
    core = AgentCore()
    core._loop_detector = LoopDetector()
    for i in range(PATTERN_THRESHOLD):
        core._loop_detector.record("web_research", {"i": i})
    entries = core._loop_warning_entries("web_research")
    assert entries and entries[0].role == "system_context" and "WARNING" in entries[0].content


def test_noop_is_exempt_from_pattern():
    d = LoopDetector()
    assert not any(d.record("noop", {"i": i}) for i in range(PATTERN_THRESHOLD * 3))
    assert d.warning is None
