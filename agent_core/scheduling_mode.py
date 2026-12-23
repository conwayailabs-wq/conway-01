"""
agent_core/scheduling_mode.py
==============================
Phase 2G Step 7 — Scheduling Mode Switch

Single source of truth for the AUTONOMY_SCHEDULING_MODE configuration fence.

Rules:
- LEGACY (default): AutonomyLoop is the sole productive scheduling source.
  DurableScheduler runs (for control-plane jobs) but does NOT execute
  CYCLE_AUTONOMOUS_EXECUTION. AutonomyLoop._run_cycle() is fully active.

- DURABLE: DurableScheduler is the sole productive scheduling source.
  AutonomyLoop enters passive idle mode (no _run_cycle() execution).
  Recurring CYCLE_AUTONOMOUS_EXECUTION baton is managed by DurableScheduler.
  Force Wake emits a scheduler job instead of a wake_event.

INVARIANTS:
- Mode is read ONCE from config at startup; never changed at runtime.
- This module NEVER calls signer, Jupiter, broadcast, or any financial executor.
- Financial execution boundaries are UNCHANGED regardless of mode.
- Solana-native scope PRESERVED.
"""
from __future__ import annotations

import logging
from typing import Literal

logger = logging.getLogger(__name__)

SchedulingMode = Literal["LEGACY", "DURABLE"]

_VALID_MODES = {"LEGACY", "DURABLE"}


def get_scheduling_mode() -> SchedulingMode:
    """Return the current scheduling mode from config.

    Defaults to LEGACY if the config value is unrecognised (fail-safe).
    """
    from config import config
    raw = getattr(config, "AUTONOMY_SCHEDULING_MODE", "LEGACY")
    mode = str(raw).upper().strip()
    if mode not in _VALID_MODES:
        logger.warning(
            "Unrecognised AUTONOMY_SCHEDULING_MODE=%r — defaulting to LEGACY (fail-safe).",
            raw,
        )
        return "LEGACY"
    return mode  # type: ignore[return-value]


def is_legacy_mode() -> bool:
    """True when AutonomyLoop is the productive scheduling source."""
    return get_scheduling_mode() == "LEGACY"


def is_durable_mode() -> bool:
    """True when DurableScheduler is the productive scheduling source."""
    return get_scheduling_mode() == "DURABLE"


def assert_durable_mode(context: str = "") -> None:
    """Raise RuntimeError if not in DURABLE mode.

    Used as a guard in DURABLE-only code paths (e.g. recurring baton setup).
    """
    if not is_durable_mode():
        raise RuntimeError(
            f"Operation requires AUTONOMY_SCHEDULING_MODE=DURABLE. "
            f"Current mode: {get_scheduling_mode()}. Context: {context}"
        )


def assert_legacy_mode(context: str = "") -> None:
    """Raise RuntimeError if not in LEGACY mode."""
    if not is_legacy_mode():
        raise RuntimeError(
            f"Operation requires AUTONOMY_SCHEDULING_MODE=LEGACY. "
            f"Current mode: {get_scheduling_mode()}. Context: {context}"
        )
