"""
Phase 6C: Provider-agnostic resource metering package.

Public API:
  ResourceMeter      - context manager; measures CPU+wall-time+memory per block
  RpcCounter         - thread-safe RPC call accumulator
  record_step_usage  - persist ResourceSample to task_resource_usage table
  CostCategory       - enum of recognised cost buckets
"""
from metering.resource_meter import ResourceMeter, ResourceSample
from metering.rpc_counter import RpcCounter
from metering.categories import CostCategory
from metering.persistence import record_step_usage, load_task_usage

__all__ = [
    "ResourceMeter",
    "ResourceSample",
    "RpcCounter",
    "CostCategory",
    "record_step_usage",
    "load_task_usage",
]
