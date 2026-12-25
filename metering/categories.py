"""
Phase 6C: Cost/resource category enumeration.
All cost categories are explicit — no catch-all "other" silently absorbs unknowns.
"""
from enum import Enum


class CostCategory(str, Enum):
    LLM = "llm"
    RPC = "rpc"
    COMPUTE = "compute"
    INFRASTRUCTURE = "infrastructure"
    TOOL_EXECUTION = "tool_execution"
    NETWORK = "network"
    OTHER = "other"
