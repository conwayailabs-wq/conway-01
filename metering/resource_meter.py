"""
Phase 6C: ResourceMeter — context manager measuring wall time, CPU time,
and memory delta without requiring external billing APIs.

Monetary cost is NEVER derived here.
Usage (duration, cpu_seconds, mem_delta_mb) is recorded as raw resource usage.
Pricing oracle must be applied separately — if pricing is unavailable,
the monetary field stays None (UNMEASURED), never zero.

Safety:
  - No signing, no broadcasting, no private keys, no Solana transactions.
  - Read-only process instrumentation only.
  - Uses stdlib time + resource modules only.
"""
from __future__ import annotations

import math
import os
import time
import threading
from dataclasses import dataclass, field, asdict
from typing import Optional

# Use the process CPU timer where available.
try:
    _HAS_RESOURCE = True
    import resource as _resource  # POSIX only
except ImportError:
    _HAS_RESOURCE = False  # Windows — falls back to time.process_time()

try:
    import psutil as _psutil  # optional — for precise memory deltas
    _HAS_PSUTIL = True
except ImportError:
    _HAS_PSUTIL = False


@dataclass
class ResourceSample:
    """
    Raw resource usage snapshot for one metered block.

    Monetary cost fields are intentionally absent — monetary translation
    must be done by a pricing oracle, not by the meter itself.
    """
    category: str                        # CostCategory value
    task_id: Optional[str] = None
    step_id: Optional[str] = None
    label: Optional[str] = None

    # Wall clock
    wall_time_ms: float = 0.0

    # CPU time (process-level; NOT calendar time)
    cpu_time_ms: Optional[float] = None  # None if not measurable on this platform

    # Memory
    mem_start_mb: Optional[float] = None
    mem_end_mb: Optional[float] = None
    mem_delta_mb: Optional[float] = None  # None if psutil unavailable

    # Platform metadata
    platform: str = ""
    psutil_available: bool = False

    # Monetary cost — always UNMEASURED here; pricing oracle must fill this
    monetary_cost_usd: Optional[float] = None   # None = UNMEASURED
    monetary_status: str = "UNMEASURED"

    def to_dict(self) -> dict:
        return asdict(self)


def _get_process_mem_mb() -> Optional[float]:
    """Return current process RSS in MB, or None if unavailable."""
    if _HAS_PSUTIL:
        try:
            proc = _psutil.Process(os.getpid())
            return proc.memory_info().rss / (1024 * 1024)
        except Exception:
            return None
    return None


def _get_cpu_time_ms() -> Optional[float]:
    """Return cumulative process CPU time in ms."""
    if _HAS_RESOURCE:
        try:
            usage = _resource.getrusage(_resource.RUSAGE_SELF)
            return (usage.ru_utime + usage.ru_stime) * 1000.0
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    # Fallback: Python process_time (user+sys on most platforms)
    try:
        return time.process_time() * 1000.0
    except Exception:
        return None


class ResourceMeter:
    """
    Context manager measuring CPU + wall-time + memory for a block of code.

    Usage:
        with ResourceMeter("tool_execution", task_id="t_abc", step_id="s_001") as m:
            do_work()
        sample = m.sample  # ResourceSample populated after __exit__
    """

    def __init__(
        self,
        category: str,
        task_id: Optional[str] = None,
        step_id: Optional[str] = None,
        label: Optional[str] = None,
    ):
        self._category = category
        self._task_id = task_id
        self._step_id = step_id
        self._label = label
        self.sample: Optional[ResourceSample] = None
        self._t_wall_start: float = 0.0
        self._t_cpu_start: Optional[float] = None
        self._mem_start: Optional[float] = None

    def __enter__(self) -> "ResourceMeter":
        self._t_wall_start = time.monotonic()
        self._t_cpu_start = _get_cpu_time_ms()
        self._mem_start = _get_process_mem_mb()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        t_wall_end = time.monotonic()
        t_cpu_end = _get_cpu_time_ms()
        mem_end = _get_process_mem_mb()

        wall_ms = (t_wall_end - self._t_wall_start) * 1000.0

        cpu_ms: Optional[float] = None
        if (
            self._t_cpu_start is not None
            and t_cpu_end is not None
            and math.isfinite(self._t_cpu_start)
            and math.isfinite(t_cpu_end)
        ):
            cpu_ms = max(0.0, t_cpu_end - self._t_cpu_start)

        mem_delta: Optional[float] = None
        if (
            self._mem_start is not None
            and mem_end is not None
            and math.isfinite(self._mem_start)
            and math.isfinite(mem_end)
        ):
            mem_delta = mem_end - self._mem_start

        def _safe_round(v: Optional[float]) -> Optional[float]:
            if v is None or not math.isfinite(v):
                return None
            return round(v, 3)

        import platform as _platform
        self.sample = ResourceSample(
            category=self._category,
            task_id=self._task_id,
            step_id=self._step_id,
            label=self._label,
            wall_time_ms=_safe_round(wall_ms) or 0.0,
            cpu_time_ms=_safe_round(cpu_ms),
            mem_start_mb=_safe_round(self._mem_start),
            mem_end_mb=_safe_round(mem_end),
            mem_delta_mb=_safe_round(mem_delta),
            platform=_platform.system(),
            psutil_available=_HAS_PSUTIL,
            monetary_cost_usd=None,
            monetary_status="UNMEASURED",
        )
        return False  # never suppress exceptions
