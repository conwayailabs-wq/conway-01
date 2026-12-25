"""Phase 2F-POST-AUDIT — self-coding must be inert and sandboxed under pytest.

Context: the live .secrets/.env shipped SELF_CODING_ENABLED=true, which makes
agent_core/self_coding.py ask a local LLM to rewrite mainnet trading files
every 300s. A pytest run inherited that flag. These tests pin the containment:

  * pytest forces the flag OFF (tests/conftest.py, before any project import);
  * with the flag OFF no file is selected, no LLM is called, nothing is
    written, no subprocess runs, and the autonomy loop never exits;
  * even with the flag forced ON inside a test, self-coding is sandboxed and
    cannot write into the real repository.

Every external effect is trapped: a trap that fires fails the test.
"""

import hashlib
import os
import pathlib
import sys
from types import SimpleNamespace

import pytest

import agent_core.self_coding as sc
from config import config

# Do NOT import tests/conftest.py directly: tests/ is not a package, so a second
# import would re-run its module-level setup (new temp DB, init_db). The guard
# state is observed through the patched module instead.
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
_REAL_WRITE_TEXT = pathlib.Path.write_text

PROTECTED_FILES = [
    "economic_core/trading_engine.py",
    "economic_core/position_monitor.py",
    "economic_core/trade_execution.py",
    "finance/jupiter_swap.py",
    "wallet.py",
]
PROTECTED_DIRS = ["agent_core", "economic_core", "finance", "skills"]


def _digest(rel: str) -> str:
    return hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest()


class _Trap:
    """Records calls and raises so a triggered side effect can never succeed."""

    def __init__(self, name: str):
        self.name = name
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError(f"TRAP fired: {self.name}")


@pytest.fixture
def traps(monkeypatch):
    t = SimpleNamespace(
        llm=_Trap("urllib.request.urlopen"),
        subprocess=_Trap("subprocess.run"),
        copy=_Trap("shutil.copy2"),
        write=_Trap("Path.write_text"),
        choice=_Trap("random.choice"),
        exit=_Trap("sys.exit"),
    )
    monkeypatch.setattr(sc.urllib.request, "urlopen", t.llm)
    monkeypatch.setattr(sc.subprocess, "run", t.subprocess)
    monkeypatch.setattr(sc, "shutil", SimpleNamespace(copy2=t.copy))
    monkeypatch.setattr(pathlib.Path, "write_text", t.write)
    import random

    monkeypatch.setattr(random, "choice", t.choice)
    monkeypatch.setattr(sys, "exit", t.exit)
    return t


def _no_trap_fired(t) -> None:
    for trap in vars(t).values():
        assert trap.calls == [], f"{trap.name} was called: {trap.calls}"


# ── 1. pytest baseline ──────────────────────────────────────────────────────


def test_pytest_forces_self_coding_disabled():
    assert os.environ.get("SELF_CODING_ENABLED") == "false"
    assert config.SELF_CODING_ENABLED is False
    # Self-coding is sandboxed for every test, not only for this file.
    root = pathlib.Path(sc.ROOT).resolve()
    assert root != REPO_ROOT
    assert REPO_ROOT not in root.parents
    assert root.name.startswith("conway_self_coding_sandbox_")
    assert sc.shutil.copy2.__name__ == "_guarded_copy2"


def test_env_reactivation_does_not_enable_self_coding(monkeypatch, traps):
    """A later env change must not silently turn self-coding back on:
    config is read once at import and the guard fixture pins it to False."""
    monkeypatch.setenv("SELF_CODING_ENABLED", "true")
    assert config.SELF_CODING_ENABLED is False
    assert sc.run_self_coding_safe() is False
    _no_trap_fired(traps)


# ── 2. disabled → inert ─────────────────────────────────────────────────────


def test_self_coding_disabled_cannot_select_file(traps):
    assert sc.run_self_coding_safe() is False
    assert traps.choice.calls == []
    # The rate-limit state file is not even touched.
    assert not (pathlib.Path(sc.ROOT) / ".secrets" / ".last_self_code").exists()
    _no_trap_fired(traps)


@pytest.mark.parametrize("target", PROTECTED_FILES)
def test_self_coding_disabled_cannot_call_llm(traps, target):
    assert sc.propose_and_apply_fix(target, context="x") is False
    assert traps.llm.calls == []
    _no_trap_fired(traps)


@pytest.mark.parametrize("target", PROTECTED_FILES)
def test_self_coding_disabled_cannot_write_file(traps, target):
    before = _digest(target)
    assert sc.propose_and_apply_fix(target) is False
    assert sc.run_self_coding_safe() is False
    assert traps.copy.calls == [] and traps.write.calls == []
    assert traps.subprocess.calls == []
    assert _digest(target) == before
    _no_trap_fired(traps)


class _Sentinel:
    """Stands in for run_self_coding_safe; returns True = "code modified",
    which is exactly the condition that triggers the loop's sys.exit(0)."""

    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return True


def _drive_after_cycle(monkeypatch, traps):
    import agent_core.autonomy_loop as al

    sentinel = _Sentinel()
    monkeypatch.setattr(sc, "run_self_coding_safe", sentinel)
    # _after_cycle legitimately writes audit rows / KV to the isolated test DB;
    # only the self-coding traps matter here, so re-allow Path.write_text.
    monkeypatch.setattr(pathlib.Path, "write_text", _REAL_WRITE_TEXT)

    loop = al.AutonomyLoop.__new__(al.AutonomyLoop)
    loop.agent_id = "conway-01"
    loop._runner = None
    loop._stop_event = False
    loop._cycle_count = 1
    prod = SimpleNamespace(skipped=True, report=None, task_id=None, tier="NORMAL")
    try:
        loop._after_cycle(prod, 1, {})
    except AssertionError as exc:
        # The sys.exit trap raises AssertionError; the loop's own
        # `except Exception` may also swallow it — both are recorded.
        if "TRAP fired: sys.exit" not in str(exc):
            raise
    except Exception:  # noqa: BLE001 - unrelated subsystems on a stub loop
        pass
    return sentinel


def test_self_coding_disabled_cannot_restart_process(monkeypatch, traps):
    """autonomy_loop.py ~1097: with the flag OFF the loop must never call
    run_self_coding_safe nor reach its sys.exit(0), even if the entry point
    would report "code modified"."""
    sentinel = _drive_after_cycle(monkeypatch, traps)
    assert sentinel.calls == 0, "self-coding entry point reached while disabled"
    assert traps.exit.calls == [], "sys.exit reached while self-coding disabled"
    assert traps.llm.calls == [] and traps.subprocess.calls == []
    assert traps.copy.calls == []


def test_restart_probe_reaches_self_coding_branch_when_forced_on(monkeypatch, traps):
    """Positive control for the test above: the same drive DOES reach the
    self-coding branch and its sys.exit when the flag is forced ON, so the
    disabled test cannot pass vacuously (e.g. _after_cycle dying earlier)."""
    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)
    sentinel = _drive_after_cycle(monkeypatch, traps)
    assert sentinel.calls == 1
    assert len(traps.exit.calls) == 1  # trapped — nothing actually exits
    assert traps.llm.calls == [] and traps.copy.calls == []


# ── 3. even if forced ON, the real repository is unreachable ────────────────


def test_guarded_copy_blocks_every_protected_location():
    # Source lives in the guard's own sandbox (not tmp_path) so this test does
    # not depend on pytest's basetemp being writable on this machine.
    src = pathlib.Path(sc.ROOT) / "evil.py"
    src.write_text("x = 1\n", encoding="utf-8")
    before = {rel: _digest(rel) for rel in PROTECTED_FILES}
    targets = [REPO_ROOT / rel for rel in PROTECTED_FILES]
    targets += [REPO_ROOT / d / "any_module.py" for d in PROTECTED_DIRS]
    # Dotted escapes resolve into the repo and are blocked too.
    targets += [REPO_ROOT / "economic_core" / ".." / "wallet.py"]
    targets += [pathlib.Path(sc.ROOT) / ".." / str(REPO_ROOT / "wallet.py")]
    for dst in targets:
        with pytest.raises(RuntimeError, match="blocked during pytest"):
            sc.shutil.copy2(src, dst)
    for d in PROTECTED_DIRS:
        assert not (REPO_ROOT / d / "any_module.py").exists()
    assert {rel: _digest(rel) for rel in PROTECTED_FILES} == before


def test_self_coding_forced_on_only_touches_sandbox(monkeypatch):
    """Worst case: a test turns the flag ON and the LLM returns valid code.
    Every write must land in the sandbox; real protected files stay identical."""
    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)
    # Local LLM is opt-in (llm/local_llm_gate): both keys must be explicit.
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    before = {rel: _digest(rel) for rel in PROTECTED_FILES}

    # Financial code is hard-blocked regardless of flags (2026-09-29): a
    # financial target must be refused outright ...
    assert sc.propose_and_apply_fix("economic_core/trade_execution.py") is False
    # ... so the sandbox write path is exercised with a NON-financial module.
    target = "agent_core/planner.py"
    # B6 (2026-10-13): this test writes then unlinks ROOT/agent_core/planner.py.
    # Without the conftest sandbox that is the REAL tracked file — refuse.
    root = pathlib.Path(sc.ROOT).resolve()
    assert root != REPO_ROOT and REPO_ROOT not in root.parents, root
    sandboxed = pathlib.Path(sc.ROOT) / target
    sandboxed.parent.mkdir(parents=True, exist_ok=True)
    original = "def f():\n    return 1\n" * 5
    sandboxed.write_text(original, encoding="utf-8")

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            import json

            body = original.replace("return 1", "return 2")
            return json.dumps({"choices": [{"message": {"content": body}}]}).encode()

    llm_calls = []
    monkeypatch.setattr(
        sc.urllib.request, "urlopen", lambda *a, **k: llm_calls.append(a) or _Resp()
    )
    monkeypatch.setattr(sc, "_compile_check", lambda p: True)  # no subprocess
    sub = _Trap("subprocess.run")
    monkeypatch.setattr(sc.subprocess, "run", sub)
    monkeypatch.setattr(sc, "log_audit", lambda *a, **k: None)

    try:
        assert sc.propose_and_apply_fix(target) is True
        assert len(llm_calls) == 1  # mocked LLM, never the real Ollama
        assert "return 2" in sandboxed.read_text(encoding="utf-8")
        assert sub.calls == []
        assert {rel: _digest(rel) for rel in PROTECTED_FILES} == before
    finally:
        sandboxed.unlink(missing_ok=True)
