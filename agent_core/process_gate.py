"""
agent_core/process_gate.py
==========================
HOTFIX — MOCK MODE EXTERNAL PROCESS GATE

Central policy gate that DENIES any external process execution
(subprocess, PowerShell, shell) when the runtime is in MOCK mode.

CONTRACT:
  - Single authoritative check point: all code that may spawn an
    external process MUST call ``assert_process_allowed()`` first.
  - In MOCK mode (FINANCE_BACKEND=mock_ledger and SIMULATION_MODE=true):
      * subprocess / PowerShell / shell calls → DENIED.
      * in-process pure-Python tools → ALLOWED (this gate is not called).
  - A denial is NOT an exception to retry. It returns a structured
    ``ProcessBlockedResult`` with status=MOCK_BLOCKED.
  - Every block is audit-logged ONCE per (tool, caller) per 60s to
    prevent audit log flooding on repeated calls.
  - The gate never kills the runtime. It raises ``ProcessBlockedError``
    only when the caller explicitly asked for a hard stop via
    ``strict=True``; otherwise it returns the result dict.

WHAT IS "MOCK MODE" here?
  MOCK = FINANCE_BACKEND=mock_ledger  AND  SIMULATION_MODE=true
  DEVNET = FINANCE_BACKEND=mock_ledger  AND  SIMULATION_MODE=false (real RPC)
  MAINNET = FINANCE_BACKEND=solana_adapter  (MAINNET_AUTOMATON_MODE=true)

  Only MOCK blocks external process execution.
  DEVNET and MAINNET are allowed (the watchdog and self-coder need real shell).
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

_log = logging.getLogger("agent_core.process_gate")

# ── Audit dedup: (caller_key) → last_logged_ts ────────────────────────────
_AUDIT_DEDUP: Dict[str, float] = {}
_AUDIT_DEDUP_WINDOW_S: float = 60.0


class ProcessBlockedError(RuntimeError):
    """Raised when strict=True and the gate blocks execution."""


def is_mock_mode() -> bool:
    """
    True when the runtime is in pure MOCK mode.

    Uses config lazily (import-safe) so the gate can be imported anywhere
    without creating a circular-import.  Falls back to BLOCKED on any
    import error so the gate is fail-closed.
    """
    try:
        from config import config  # lazy — safe everywhere
        finance_backend = getattr(config, "FINANCE_BACKEND", "mock_ledger")
        simulation_mode = getattr(config, "SIMULATION_MODE", True)
        return (finance_backend == "mock_ledger") and bool(simulation_mode)
    except Exception:
        return True  # fail-closed: unknown → treat as MOCK


def assert_process_allowed(
    *,
    tool_name: str = "unknown",
    caller: str = "unknown",
    command_class: str = "subprocess",
    strict: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Gate check before spawning any external process.

    Parameters
    ----------
    tool_name     : logical name of the tool requesting the process.
    caller        : module/function making the call (for audit).
    command_class : 'subprocess', 'powershell', 'shell', etc.
    strict        : if True raises ProcessBlockedError instead of returning.

    Returns
    -------
    None          → execution is ALLOWED.
    dict          → execution is BLOCKED; the dict is the structured result
                    the caller should return to its own caller.
    """
    if not is_mock_mode():
        return None  # ALLOWED — not mock mode

    key = f"{tool_name}:{caller}:{command_class}"
    now = time.time()
    last = _AUDIT_DEDUP.get(key, 0.0)
    if now - last >= _AUDIT_DEDUP_WINDOW_S:
        if len(_AUDIT_DEDUP) >= 512:
            _AUDIT_DEDUP.pop(next(iter(_AUDIT_DEDUP)))
        _AUDIT_DEDUP[key] = now
        _emit_audit(tool_name, caller, command_class)

    result: Dict[str, Any] = {
        "status": "MOCK_BLOCKED",
        "blocked": True,
        "tool": tool_name,
        "caller": caller,
        "command_class": command_class,
        "reason": (
            "External process execution is denied in MOCK mode "
            "(FINANCE_BACKEND=mock_ledger, SIMULATION_MODE=true). "
            "Use in-process mock tools only."
        ),
        "retry": False,          # callers MUST NOT retry this
        "timestamp": now,
    }

    if strict:
        raise ProcessBlockedError(result["reason"])

    return result


def _emit_audit(tool_name: str, caller: str, command_class: str) -> None:
    """Write one audit log entry (best-effort, never raises)."""
    _log.warning(
        "[PROCESS_GATE] MOCK_BLOCKED: tool=%s caller=%s class=%s — "
        "external process denied in MOCK mode.",
        tool_name, caller, command_class,
    )
    try:
        from database import log_audit
        log_audit(
            "MOCK_PROCESS_BLOCKED",
            "WARN",
            f"[process_gate] External process blocked in MOCK mode: "
            f"tool={tool_name} caller={caller} class={command_class}",
            details={
                "tool": tool_name,
                "caller": caller,
                "command_class": command_class,
                "mode": "MOCK",
                "retry": False,
            },
        )
    except Exception:
        pass  # audit failure must never propagate
