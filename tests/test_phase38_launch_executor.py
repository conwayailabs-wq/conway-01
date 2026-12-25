"""Phase M3 — autonomous on-chain memecoin launch executor (disabled by policy)."""
import pytest

from skills.memecoins import launch_executor as lex


def test_execute_ready_launch_disabled_by_policy():
    """Token creation is permanently disabled; agent only trades $CONWAY."""
    with pytest.raises(lex.LaunchExecutorError, match="disabled"):
        lex.execute_ready_launch()


def test_execute_ready_launch_safe_never_raises():
    res = lex.execute_ready_launch_safe()
    assert res["launched"] is False
    assert "disabled" in res["reason"].lower()


def test_read_meta_handles_non_dict_and_missing():
    class _FakeConn:
        def __init__(self, payload):
            self._payload = payload

        def execute(self, *_a, **_kw):
            p = self._payload
            return type("R", (), {"fetchone": lambda self: (p,) if p is not None else None})()

    assert lex._read_meta(_FakeConn("[1, 2, 3]"), "l1") == {}
    assert lex._read_meta(_FakeConn("{bad-json"), "l1") == {}
    assert lex._read_meta(_FakeConn(None), "l1") == {}
    assert lex._read_meta(_FakeConn('{"mint": "abc"}'), "l1") == {"mint": "abc"}
