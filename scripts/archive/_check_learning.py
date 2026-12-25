"""Temp: exercise AgentCore._persist_learning in isolation."""
import inspect
import sqlite3
import sys

sys.path.insert(0, ".")
from types import SimpleNamespace  # noqa: E402

from agent_core.context import ReflectionResult  # noqa: E402
from agent_core.core import AgentCore  # noqa: E402

src = inspect.getsource(AgentCore.run_full_turn)
print("_persist_learning wired in run_full_turn:", "_persist_learning" in src)

core = AgentCore.__new__(AgentCore)
ctx = SimpleNamespace(
    identity=SimpleNamespace(agent_id="conway-01"),
    task=SimpleNamespace(task_id="probe_turn", description="task:generic"),
)
refl = ReflectionResult(
    turn_id="t1", task_id="probe_turn", steps_executed=1, steps_succeeded=1,
    steps_failed=0, total_cost_usd=0.0, budget_consumed_pct=0.0,
    key_observations=[], learnings=["x"], suggested_next_action="",
    final_status=None, terminated_early=False, termination_reason="",
    wall_time_ms=0.0,
)
core._persist_learning(ctx, refl, steps=[])
print("persist_learning executed without error")

c = sqlite3.connect("conway_agent.db")
row = c.execute(
    "SELECT content, metadata_json FROM agent_memory_v3 "
    "WHERE tier='PROCEDURAL' ORDER BY created_at DESC LIMIT 1"
).fetchone()
print("last PROCEDURAL:", row)
