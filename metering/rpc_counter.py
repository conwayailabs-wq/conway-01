"""
Phase 6C: Thread-safe RPC call counter.

Counts RPC calls attributable to the listener and any agent operations.
Monetary pricing per RPC call is NOT applied here — it requires a billing
contract with the RPC provider.  Count is REAL; cost is UNMEASURED.

Safety: read-only instrumentation only.  No signing, no broadcasting.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class RpcCallRecord:
    method: str
    count: int = 0
    total_latency_ms: float = 0.0
    errors: int = 0


class RpcCounter:
    """
    Thread-safe counter for Solana RPC calls.

    Usage:
        counter = RpcCounter()
        counter.record("getSignaturesForAddress", latency_ms=12.4)
        snapshot = counter.snapshot()
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._records: Dict[str, RpcCallRecord] = {}

    def record(
        self,
        method: str,
        latency_ms: float = 0.0,
        error: bool = False,
    ) -> None:
        clean_method = str(method or "unknown").strip() or "unknown"
        if isinstance(latency_ms, bool):
            safe_lat = 0.0
        else:
            try:
                lat_val = float(latency_ms)
                safe_lat = lat_val if (math.isfinite(lat_val) and lat_val >= 0.0) else 0.0
            except (TypeError, ValueError):
                safe_lat = 0.0
        with self._lock:
            if clean_method not in self._records:
                self._records[clean_method] = RpcCallRecord(method=clean_method)
            rec = self._records[clean_method]
            rec.count += 1
            rec.total_latency_ms += safe_lat
            if error:
                rec.errors += 1

    def total_calls(self) -> int:
        with self._lock:
            return sum(r.count for r in self._records.values())

    def total_errors(self) -> int:
        with self._lock:
            return sum(r.errors for r in self._records.values())

    def snapshot(self) -> Dict[str, dict]:
        with self._lock:
            return {
                method: {
                    "count": r.count,
                    "total_latency_ms": round(r.total_latency_ms, 3),
                    "errors": r.errors,
                    "avg_latency_ms": (
                        round(r.total_latency_ms / r.count, 3) if r.count else 0.0
                    ),
                }
                for method, r in self._records.items()
            }

    def reset(self) -> None:
        with self._lock:
            self._records.clear()


# Module-level singleton used by the listener and agent.
# Each component that needs isolation should create its own RpcCounter instance.
_global_counter = RpcCounter()


def get_global_rpc_counter() -> RpcCounter:
    """Return the process-wide RPC counter singleton."""
    return _global_counter
