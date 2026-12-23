"""
agent_core/skills/local_skills.py
=================================
Implementation of Phase 13H Local Skills.
"""
from __future__ import annotations

import time
from typing import Dict, Any

from agent_core.skills.registry import Skill, SkillRegistry
from agent_core.survival import get_survival_state
from agent_core.memory import get_recent_memories, save_memory
from agents_store import DEFAULT_AGENT_ID, get_agent

def _handler_system_status(args: Dict[str, Any]) -> Dict[str, Any]:
    survival = get_survival_state()
    return {
        "status": "ONLINE",
        "survival_tier": survival["tier"],
        "runway_days": survival["runway"],
        "timestamp": time.time()
    }

def _handler_economy_status(args: Dict[str, Any]) -> Dict[str, Any]:
    state = get_agent(DEFAULT_AGENT_ID)
    survival = get_survival_state()
    return {
        "agent_id": DEFAULT_AGENT_ID,
        "usdc_balance": float(state.get("usdc_balance") or 0.0),
        "total_spent": float(state.get("total_spent") or 0.0),
        "total_revenue": float(state.get("total_revenue") or 0.0),
        "runway_days": survival["runway"],
        "survival_tier": survival["tier"]
    }

def _handler_memory_read(args: Dict[str, Any]) -> Dict[str, Any]:
    limit = args.get("limit", 10)
    memories = get_recent_memories(DEFAULT_AGENT_ID, limit=limit)
    # We serialize datetime or floats if needed, but dict returns are fine
    return {"memories": memories}

def _handler_memory_append(args: Dict[str, Any]) -> Dict[str, Any]:
    content = args["content"]
    memory_type = args.get("memory_type", "SHORT_TERM")
    mem_id = save_memory(
        agent_id=DEFAULT_AGENT_ID,
        turn_id="manual",
        task_id="manual",
        timestamp=time.time(),
        memory_type=memory_type,
        observation=content
    )
    if not mem_id:
        return {"status": "REFUSED", "length": len(content),
                "reason": "memory not stored (injection markers or storage failure)"}
    return {"status": "APPENDED", "length": len(content)}

def _handler_calculator(args: Dict[str, Any]) -> Dict[str, Any]:
    op = args["operation"]
    a = args["a"]
    b = args["b"]
    if op == "add": result = a + b
    elif op == "sub": result = a - b
    elif op == "mul": result = a * b
    elif op == "div": result = a / b if b != 0 else 0
    else: result = 0
    return {"result": result}


def register_local_skills() -> None:
    registry = SkillRegistry()
    
    registry.register(Skill(
        name="system_status",
        version="1.0.0",
        description="Returns the agent's heartbeat and survival tier status.",
        input_schema={"type": "object", "properties": {}},
        output_schema={"type": "object", "properties": {"status": {"type": "string"}, "survival_tier": {"type": "string"}, "runway_days": {"type": "number"}, "timestamp": {"type": "number"}}},
        timeout_sec=1.0,
        permissions=["read_survival"],
        handler=_handler_system_status
    ))
    
    registry.register(Skill(
        name="economy_status",
        version="1.0.0",
        description="Returns the agent's economic snapshot.",
        input_schema={"type": "object", "properties": {}},
        output_schema={"type": "object"},
        timeout_sec=2.0,
        permissions=["read_economy"],
        handler=_handler_economy_status
    ))
    
    registry.register(Skill(
        name="memory_read",
        version="1.0.0",
        description="Reads recent memories.",
        input_schema={"type": "object", "properties": {"limit": {"type": "number"}}},
        output_schema={"type": "object"},
        timeout_sec=2.0,
        permissions=["read_memory"],
        handler=_handler_memory_read
    ))
    
    registry.register(Skill(
        name="memory_append",
        version="1.0.0",
        description="Appends a free-text observation to memory.",
        input_schema={"type": "object", "properties": {"content": {"type": "string"}, "memory_type": {"type": "string"}}, "required": ["content"]},
        output_schema={"type": "object"},
        timeout_sec=2.0,
        permissions=["write_memory"],
        handler=_handler_memory_append
    ))
    
    registry.register(Skill(
        name="calculator",
        version="1.0.0",
        description="Basic math operations.",
        input_schema={"type": "object", "properties": {"operation": {"type": "string"}, "a": {"type": "number"}, "b": {"type": "number"}}, "required": ["operation", "a", "b"]},
        output_schema={"type": "object", "properties": {"result": {"type": "number"}}},
        timeout_sec=1.0,
        permissions=[],
        handler=_handler_calculator
    ))
