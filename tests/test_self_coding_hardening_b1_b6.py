"""Self-modification audit (2026-10-13), findings B1-B6 in agent_core/self_coding.py.

Hermetic: tests/conftest.py redirects sc.ROOT to a throwaway sandbox and wraps
shutil.copy2; the LLM (urlopen) is stubbed; no subprocess, no network.
"""
import json
import os
import pathlib

import pytest

import agent_core.self_coding as sc
from config import config

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
ORIGINAL = "def f():\n    return 1\n" * 5


class _Resp:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps({"choices": [{"message": {"content": self._body}}]}).encode()


@pytest.fixture
def enabled(monkeypatch):
    """Flag ON inside the sandbox; the LLM proposes `return 2`."""
    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    calls = []
    monkeypatch.setattr(sc.urllib.request, "urlopen",
                        lambda *a, **k: calls.append(a) or _Resp(ORIGINAL.replace("return 1", "return 2")))
    monkeypatch.setattr(sc, "_compile_check", lambda p: True)
    return calls


def _sandbox_file(rel, text=ORIGINAL):
    root = pathlib.Path(sc.ROOT).resolve()
    assert root != REPO_ROOT and REPO_ROOT not in root.parents, root  # B6
    p = pathlib.Path(sc.ROOT) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# ── B1: paths escaping the repository ───────────────────────────────────────

@pytest.mark.parametrize("target", [
    "/Windows/x.py",
    "\\Windows\\System32\\x.py",
    "\\\\srv\\share\\x.py",
    "//srv/share/x.py",
])
def test_b1_rooted_and_unc_paths_are_protected(target):
    assert sc.is_financially_protected(target), target


def test_b1_rooted_target_never_reaches_llm(enabled):
    assert sc.propose_and_apply_fix("/Windows/x.py") is False
    assert enabled == []


def test_b1_symlink_into_protected_file_is_refused(enabled):
    real = _sandbox_file("finance/x.py")
    link = pathlib.Path(sc.ROOT) / "agent_core" / "link_b1.py"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(real, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted on this machine")
    try:
        assert sc.propose_and_apply_fix("agent_core/link_b1.py") is False
        assert enabled == []
        assert real.read_text(encoding="utf-8") == ORIGINAL
    finally:
        link.unlink(missing_ok=True)
        real.unlink(missing_ok=True)


def test_b1_junction_into_protected_dir_is_refused(enabled):
    """Directory junctions need no privilege on Windows (symlinks do)."""
    _winapi = pytest.importorskip("_winapi")
    real = _sandbox_file("finance/x.py")
    junction = pathlib.Path(sc.ROOT) / "agent_core" / "jx_b1"
    junction.parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(real.parent), str(junction))
    try:
        assert sc.is_financially_protected("agent_core/jx_b1/x.py") is False  # name alone looks ordinary
        assert sc.propose_and_apply_fix("agent_core/jx_b1/x.py") is False
        assert enabled == []
        assert real.read_text(encoding="utf-8") == ORIGINAL
    finally:
        os.rmdir(junction)
        real.unlink(missing_ok=True)


def test_b1_ordinary_sandbox_module_still_patchable(enabled, monkeypatch):
    monkeypatch.setattr(sc, "log_audit", lambda *a, **k: None)
    p = _sandbox_file("agent_core/planner_b1.py")
    try:
        assert sc.propose_and_apply_fix("agent_core/planner_b1.py") is True
        assert "return 2" in p.read_text(encoding="utf-8")
    finally:
        p.unlink(missing_ok=True)


# ── B2: sensitive files the denylist missed ─────────────────────────────────

@pytest.mark.parametrize("target", [
    "SOUL.md", "soul.md", ".env", ".env.local", "data/conway_agent.db",
    "memory/learned_lessons.json", "agent_core/process_gate.py",
    "agent_core/inference_router.py", "agent_core/skills/registry.py",
    "agent_core/memory.py", "agent_core/learner.py", "Agent_Core/Process_Gate.py",
])
def test_b2_sensitive_files_are_protected(target):
    assert sc.is_financially_protected(target), target


# ── B3: a blocked compile check must not approve the write ──────────────────

def test_b3_mock_blocked_compile_check_fails_closed(monkeypatch, tmp_path):
    import agent_core.process_gate as pg
    monkeypatch.setattr(pg, "assert_process_allowed", lambda **k: {"status": "MOCK_BLOCKED"})
    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\n", encoding="utf-8")
    assert sc._compile_check(bad) is False


def test_b3_mock_blocked_compile_check_leaves_target_untouched(monkeypatch):
    import agent_core.process_gate as pg
    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    monkeypatch.setattr(sc.urllib.request, "urlopen",
                        lambda *a, **k: _Resp(ORIGINAL.replace("return 1", "return (")))
    monkeypatch.setattr(pg, "assert_process_allowed", lambda **k: {"status": "MOCK_BLOCKED"})
    p = _sandbox_file("agent_core/planner_b3.py")
    try:
        assert sc.propose_and_apply_fix("agent_core/planner_b3.py") is False
        assert p.read_text(encoding="utf-8") == ORIGINAL
        assert not p.with_suffix(".tmp.py").exists()
    finally:
        p.unlink(missing_ok=True)


# ── B4: snapshot + diff audited BEFORE the write; failure aborts ────────────

def _audit_rows():
    from database import get_db
    with get_db() as conn:
        return conn.execute("SELECT log_type, level, message, details_json FROM audit_logs"
                            " WHERE log_type = 'SELF_CODING' ORDER BY id").fetchall()


def test_b4_patch_is_backed_up_and_diff_audited(enabled):
    p = _sandbox_file("agent_core/planner_b4.py")
    n0 = len(_audit_rows())
    try:
        assert sc.propose_and_apply_fix("agent_core/planner_b4.py") is True
        rows = _audit_rows()[n0:]
        assert len(rows) == 1
        log_type, level, message, details = rows[0]
        assert (log_type, level) == ("SELF_CODING", "INFO")
        d = json.loads(details)
        assert d["target"] == "agent_core/planner_b4.py"
        assert "-    return 1" in d["diff"] and "+    return 2" in d["diff"]
        backup = pathlib.Path(d["backup"])
        assert pathlib.Path(sc.ROOT).resolve() in backup.resolve().parents
        assert backup.read_text(encoding="utf-8") == ORIGINAL
        assert "return 2" in p.read_text(encoding="utf-8")
    finally:
        p.unlink(missing_ok=True)


def test_b4_audit_failure_aborts_before_write(enabled, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("audit down")
    monkeypatch.setattr(sc, "log_audit", _boom)
    p = _sandbox_file("agent_core/planner_b4b.py")
    try:
        assert sc.propose_and_apply_fix("agent_core/planner_b4b.py") is False
        assert p.read_text(encoding="utf-8") == ORIGINAL
        assert not p.with_suffix(".tmp.py").exists()
    finally:
        p.unlink(missing_ok=True)


def test_b4_backup_failure_aborts_before_write(enabled, monkeypatch):
    def _boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(sc, "_snapshot", _boom)
    p = _sandbox_file("agent_core/planner_b4c.py")
    n0 = len(_audit_rows())
    try:
        assert sc.propose_and_apply_fix("agent_core/planner_b4c.py") is False
        assert p.read_text(encoding="utf-8") == ORIGINAL
        assert len(_audit_rows()) == n0
    finally:
        p.unlink(missing_ok=True)


# ── B5: rate-limit state fails closed; oversized output refused ─────────────

def test_b5_unreadable_rate_limit_state_fails_closed(monkeypatch):
    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)
    called = []
    monkeypatch.setattr(sc, "propose_and_apply_fix", lambda *a, **k: called.append(a) or False)
    state = pathlib.Path(sc.ROOT) / ".secrets" / ".last_self_code"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("not-a-number", encoding="utf-8")
    try:
        assert sc.run_self_coding_safe() is False
        assert called == []
    finally:
        state.unlink(missing_ok=True)


def test_b5_oversized_llm_output_is_refused(enabled, monkeypatch):
    monkeypatch.setattr(sc.urllib.request, "urlopen",
                        lambda *a, **k: _Resp(ORIGINAL + "x = 1\n" * 30_000))
    p = _sandbox_file("agent_core/planner_b5.py")
    try:
        assert sc.propose_and_apply_fix("agent_core/planner_b5.py") is False
        assert p.read_text(encoding="utf-8") == ORIGINAL
    finally:
        p.unlink(missing_ok=True)
