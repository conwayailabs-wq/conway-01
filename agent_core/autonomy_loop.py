"""
agent_core/autonomy_loop.py
============================
Phase 35 — Continuous Autonomous Loop (Solana-devnet-first).

The "heart" that lets the agent keep working on its own, inspired by the original
Automaton's index.ts + heartbeat + runAgentLoop triad, but strictly Solana-native.

To match the original's autonomy without sacrificing safety, we implement a
governed loop cycle:

    while running:
        if wake event -> run ONE production cycle -> back to sleep
        elif interval elapsed -> run ONE production cycle -> back to sleep
        elif sleep_until reached -> wake and run
        else sleep briefly

SAFETY INVARIANTS (inherited + reinforced):
  - OFF by default (AUTONOMY_ENABLED=false). Wiring in main.py gates start().
  - Solana-devnet ONLY: the snapshot function rejects non-devnet + mainnet RPC.
  - ZERO signing, ZERO broadcast, ZERO wallet/private-key access.
  - Balance reads are READ-ONLY with graceful fallback to the persisted DB value
    (an API failure must never make the agent believe it is dead/broke on-chain).
  - DEAD survival tier hard-stops all cognition (ProductionRunner already does).
  - MAX_CONSECUTIVE_ERRORS: after N consecutive failures the loop sleeps for a
    cooldown with exponential backoff, never crashing the process.
"""
from __future__ import annotations

import time
import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional, Union

from config import config
from database import (
    log_audit,
    autonomy_kv_get,
    autonomy_kv_set,
    autonomy_kv_delete,
    autonomy_live_balances,
    insert_wake_event,
    consume_next_wake_event,
    count_unconsumed_wake_events,
)
from agent_core.scheduling_authority import (
    acquire_scheduling_authority,
    assert_scheduling_authority,
    begin_productive_cycle,
    end_productive_cycle,
    enter_draining_mode_if_revoked,
    AuthorityRevokedException,
)
from agent_core.scheduling_mode import get_scheduling_mode, is_legacy_mode
from agents_store import DEFAULT_AGENT_ID, get_agent
from security.network import (
    NetworkPolicyError,
    assert_network_allowed,
    assert_devnet_autonomy_allowed,
    redact_rpc_url,
)
from agent_core.production_runner import (
    ProductionRunner,
    ProductionCycleResult,
    ProductionConfig,
)
from agent_core.survival import get_survival_state
from agent_core.context import SurvivalTier

logger = logging.getLogger(__name__)


def _autonomy_gate_enabled() -> bool:
    """Which flag opens the autonomy gate.

    Automaton Mode (MAINNET_AUTOMATON_MODE=true) is the "Chave Mestra": the
    gate is opened by AUTONOMY_ENABLED (the loop's start switch in main.py).
    Legacy devnet autonomy keeps using DEVNET_AUTONOMY_ENABLED as the kill
    switch so existing devnet behavior is unchanged.
    """
    if bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)):
        return bool(getattr(config, "AUTONOMY_ENABLED", False))
    return bool(getattr(config, "DEVNET_AUTONOMY_ENABLED", False))


# ---------------------------------------------------------------------------
# Devnet balance snapshot (READ-ONLY, fail-closed to DB, never signs/broadcasts)
# ---------------------------------------------------------------------------

def get_devnet_balance_snapshot(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """
    Read an agent's real on-chain USDC/SOL Devnet balance (read-only) with a
    safe fallback to the persisted DB figure if the RPC is unavailable.

    INVARIANTS:
      - Raises NetworkPolicyError if the environment is not Solana-devnet.
      - NEVER calls sign_transaction / send_transaction / broadcast.
      - NEVER reads private key material.
      - A failed RPC read never yields $0 (which could trigger a false death);
        it falls back to the last-known persisted value and marks `onchain_read=False`.
    """
    if bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)):
        from security.mainnet_gate import assert_mainnet_ready
        assert_mainnet_ready()
    else:
        assert_devnet_autonomy_allowed(
            config.NETWORK,
            _autonomy_gate_enabled(),
            config.SOLANA_RPC_URL,
        )
    assert_network_allowed(
        config.NETWORK,
        config.SIMULATION_MODE,
        config.ALLOW_ONCHAIN_BROADCAST,
        config.SOLANA_RPC_URL,
        finance_backend=config.FINANCE_BACKEND,
        automaton_mode=bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)),
    )

    # Persisted DB balance is always the safe baseline.
    agent = get_agent(agent_id)
    db_usdc = float(agent.get("usdc_balance") or 0.0)
    db_sol = float(agent.get("sol_balance") or 0.0)

    onchain = {"usdc_balance": db_usdc, "sol_balance": db_sol, "onchain_read": False}
    observer_used = False
    try:
        from finance import get_finance_adapter
        adapter = get_finance_adapter()
        # SolanaAdapter exposes a read-only USDC balance path; keep it behind
        # the real-money backend so MockLedger never pretends to be on-chain.
        if adapter.is_real_money and hasattr(adapter, "get_usdc_balance"):
            # L-6: each asset is labelled with where its figure comes from. A
            # failed read keeps the persisted value as HISTORY ("persisted")
            # and `onchain_read` is True only when EVERY asset was read now, so
            # a stale SOL figure is never synced or charted as an observation.
            from finance.balances import read_onchain_balance

            for asset, key in (("USDC", "usdc_balance"), ("SOL", "sol_balance")):
                value, source = read_onchain_balance(adapter, asset)
                onchain[f"{key}_onchain"] = value
                onchain[f"{key}_source"] = "onchain" if value is not None else "persisted"
                if value is not None:
                    onchain[key] = value
                elif source == "unknown":
                    logger.warning("On-chain %s balance unknown; keeping the persisted value as history.", asset)
            onchain["onchain_read"] = all(onchain.get(f"{k}_source") == "onchain"
                                          for k in ("usdc_balance", "sol_balance"))
        elif config.DEVNET_OBSERVER_ENABLED:
            # Phase R-OBSERVER: mock-ledger accounting still observes REAL
            # devnet balances read-only (no key material, no signing) — the
            # "LIVE DEVNET OBSERVER" concept is independent of the ledger.
            from finance.observer import read_devnet_balances

            obs = read_devnet_balances()
            if obs.get("ok"):
                onchain["usdc_balance"] = float(obs.get("usdc_balance") or 0.0)
                onchain["sol_balance"] = float(obs.get("sol_balance") or 0.0)
                onchain["onchain_read"] = True
                observer_used = True
            else:
                logger.warning(
                    "Devnet observer read failed (%s); using persisted DB value.",
                    obs.get("error"),
                )
    except Exception as exc:
        # Fail-safe: never treat unavailability as $0. Use persisted figure.
        logger.warning("Finance adapter unavailable (%s); using persisted DB value.", exc)

    return {
        "agent_id": agent_id,
        "network": config.NETWORK,
        "rpc": redact_rpc_url(config.SOLANA_RPC_URL),
        "usdc_balance": onchain["usdc_balance"],
        "sol_balance": onchain["sol_balance"],
        "onchain_read": onchain["onchain_read"],
        "usdc_balance_source": onchain.get("usdc_balance_source", "onchain" if observer_used else "persisted"),
        "sol_balance_source": onchain.get("sol_balance_source", "onchain" if observer_used else "persisted"),
        "observed_at": time.time() if onchain["onchain_read"] else None,
        "observer_readonly": observer_used,
        "persisted_usdc_balance": db_usdc,
        "persisted_sol_balance": db_sol,
        "backend": config.FINANCE_BACKEND,
    }



# ---------------------------------------------------------------------------
# Cycle result (what one wake/interval produced)
# ---------------------------------------------------------------------------

@dataclass
class AutonomyCycleResult:
    cycle_number: int
    triggered_by: str
    reason: str
    task_id: Optional[str]
    report: Optional[Any]
    skipped: bool = False
    skip_reason: str = ""
    balance_snapshot: Optional[Dict[str, Any]] = None
    elapsed_ms: float = 0.0


# ---------------------------------------------------------------------------
# The continuous loop
# ---------------------------------------------------------------------------

# Module-level registry (latest instantiated AutonomyLoop wins). Lets the API
# expose loop telemetry without importing main.py (circular-import safe).
_active_loop: Optional["AutonomyLoop"] = None


def get_active_loop() -> Optional["AutonomyLoop"]:
    """Return the most recently created AutonomyLoop instance (may be None)."""
    return _active_loop


class AutonomyLoop:
    """
    Continuously runs autonomous cycles in a governed wake/sleep loop,
    reusing ProductionRunner for a safe, memory+soul aware single turn.

    Does NOT start on import. Call .start() to spawn a background thread.
    """

    def __init__(
        self,
        agent_id: str = DEFAULT_AGENT_ID,
        runner: Optional[ProductionRunner] = None,
    ) -> None:
        self.agent_id = agent_id
        self._runner = runner
        self._stop_event = False
        self._thread = None
        self._cycle_count = 0
        self._consecutive_errors = 0
        # Phase 37: disabled autonomy is an INTENTIONAL idle state (not an error).
        self._idle = False
        self._idle_reason = ""
        self.started_at: Optional[float] = None
        self.last_cycle_at: Optional[float] = None
        self.last_cycle: Optional[Dict[str, Any]] = None
        # Phase 2G Step 6 — Scheduling Authority
        # Populated at start() time after successful authority acquisition.
        import uuid as _uuid
        self._sched_owner_id: str = f"legacy-{_uuid.uuid4()}"
        self._sched_generation: Optional[int] = None
        self._sched_authority_acquired: bool = False
        # Auto-register the latest instance so the API layer can observe the
        # live loop without a circular import (main.py just instantiates it).
        global _active_loop
        _active_loop = self

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        """Start the autonomy loop in a daemon thread (background, non-blocking)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event = False
        if self._runner is None:
            self._runner = ProductionRunner(
                config=ProductionConfig(db_path=config_db_path()),
                agent_id=self.agent_id,
            )
        import threading
        self._thread = threading.Thread(
            target=self._run,
            name="conway-autonomy-loop",
            daemon=True,
        )
        self._thread.start()
        self.started_at = time.time()
        _mode = get_scheduling_mode()
        log_audit(
            "AUTONOMY_START",
            "INFO",
            f"[35] Autonomy loop started (interval={config.AUTONOMY_INTERVAL_SECONDS}s, "
            f"network={config.NETWORK}, scheduling_mode={_mode}).",
            details={"agent_id": self.agent_id, "network": config.NETWORK, "scheduling_mode": _mode},
        )

    def stop(self, timeout_s: float = 0.0) -> bool:
        """Request a graceful stop.

        timeout_s > 0 additionally waits (blocking) for the current cycle to
        finish so a shutdown never interrupts a mid-cycle DB write. Returns
        True when the thread exited within the budget. Default 0.0 keeps the
        legacy non-blocking contract.
        """
        self._stop_event = True
        log_audit("AUTONOMY_STOP", "INFO", "[35] Autonomy stop requested.")
        if timeout_s <= 0.0:
            self._release_legacy_authority()
            return True
        import threading

        thread = self._thread
        if thread is None or not thread.is_alive():
            self._release_legacy_authority()
            return True
        thread.join(timeout=timeout_s)
        joined = not thread.is_alive()
        if not joined:
            log_audit(
                "AUTONOMY_STOP_TIMEOUT",
                "WARN",
                f"[35] Autonomy thread still running after {timeout_s}s — "
                "cycle in progress; daemon thread will die with the process.",
            )
        else:
            self._release_legacy_authority()
        return joined

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def force_wake(self, reason: str) -> Union[int, str]:
        """Trigger an immediate cycle execution (returns event/job id)."""
        from agent_core.force_wake import trigger_force_wake
        return trigger_force_wake(reason)

    def status_snapshot(self) -> Dict[str, Any]:
        """Read-only telemetry for the /api/autonomy/status endpoint."""
        now = time.time()
        sleep_until = _float_or_default(autonomy_kv_get("sleep_until"), 0.0)
        return {
            "initialized": True,
            "running": self.is_running(),
            "agent_id": self.agent_id,
            "started_at": self.started_at,
            "uptime_seconds": round(now - self.started_at, 1) if self.started_at else 0.0,
            "cycle_count": self._cycle_count,
            "consecutive_errors": self._consecutive_errors,
            "idle": self._idle,
            "idle_reason": self._idle_reason,
            "sleep_until": sleep_until if sleep_until > 0 else None,
            "backoff_remaining_seconds": round(max(0.0, sleep_until - now), 1),
            "last_cycle_at": self.last_cycle_at,
            "last_cycle": self.last_cycle,
        }

    def _persist_last_cycle(self, summary: Dict[str, Any]) -> None:
        """Record the last cycle summary in memory + autonomy KV (observability)."""
        self.last_cycle = summary
        self.last_cycle_at = time.time()
        try:
            autonomy_kv_set("last_cycle", json.dumps(summary))
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        # Sprint A — funding ladder: when the tier degrades, politely beg
        # the creator (cooldown-aware, never raises).
        try:
            tier = str(summary.get("tier") or "")
            if tier:
                from economic_core.funding import maybe_request_funding
                maybe_request_funding(
                    tier, context=f"cycle={summary.get('cycle', '?')} "
                    f"status={summary.get('final_status', '?')}"
                )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    # ------------------------------------------------------------------
    # Autonomy gate (Phase 37): idle-by-config, never error-by-config
    # ------------------------------------------------------------------

    def _autonomy_gate_block(self) -> str:
        """Return the reason the devnet-autonomy guard blocks, or '' if free.

        The security guard is the single source of truth: idle semantics can
        never drift from the fail-closed policy in security/network.py.
        """
        try:
            if bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)):
                from security.mainnet_gate import assert_mainnet_ready
                assert_mainnet_ready()
            else:
                assert_devnet_autonomy_allowed(
                    config.NETWORK,
                    _autonomy_gate_enabled(),
                    config.SOLANA_RPC_URL,
                )
        except Exception as exc:
            return str(exc)
        return ""

    def _handle_autonomy_gate(self) -> bool:
        """Process the autonomy gate for one loop tick.

        Returns True when the loop should idle this tick (gate blocked).
        Logs each idle↔active transition exactly once; while idle, wake
        events are drained (a kill switch also means no forced wakes) and
        no error counter/backoff is ever touched.
        """
        gate_block = self._autonomy_gate_block()
        if gate_block:
            if "reconciliation" in gate_block.lower():
                try:
                    from finance.reconciliation_job import run_reconciliation_refresh_safe
                    run_reconciliation_refresh_safe()
                except Exception as _e:
                    logger.debug("Auto-refresh on stale reconciliation: %s", _e)
            if not self._idle:
                self._idle = True
                self._idle_reason = gate_block
                self._consecutive_errors = 0
                self._persist_last_cycle(
                    {"idle": True, "reason": gate_block, "at": time.time()}
                )
                log_audit(
                    "AUTONOMY_IDLE",
                    "INFO",
                    f"[37] Autonomy idle (intentional): {gate_block}",
                )
            try:
                while consume_next_wake_event():
                    pass
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            return True

        if self._idle:
            if not self._idle_reason.startswith("PASSIVE:"):
                log_audit(
                    "AUTONOMY_RESUME",
                    "INFO",
                    "[37] Autonomy gate re-enabled; resuming cycles.",
                )
            self._idle = False
            self._idle_reason = ""
        return False

    def _sleep_interruptible(self, seconds: float, wake_when=None) -> None:
        """Sleep in small chunks so stop() (or a state change) is honored fast.

        Phase 37: while idling on a blocked autonomy gate, ``wake_when`` lets
        the loop resume within one chunk (0.5s) of the gate re-opening — no
        restart required, and no polling storm (config check per chunk only).
        """
        deadline = time.time() + max(0.0, seconds)
        while not self._stop_event:
            if wake_when is not None:
                try:
                    if wake_when():
                        break
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            time.sleep(min(0.5, remaining))

    # ------------------------------------------------------------------
    # Internal loop
    # ------------------------------------------------------------------

    # --- Block 3: single execution authority in LEGACY mode -------------------
    #: Lease of the scheduling authority; renewed on every pass of the loop.
    LEGACY_LEASE_S = 300.0

    def _hold_legacy_authority(self) -> bool:
        """Acquire/renew the DB scheduling lease for THIS process (same table,
        generation fence and active-cycle registry the DurableScheduler uses).
        Another live owner => this process stays passive (no cycles). A cycle
        left ACTIVE by a crashed owner is moved to UNKNOWN_RECOVERY and is
        never auto-resolved: an operator must reconcile it first."""
        try:
            ok = acquire_scheduling_authority("LEGACY", self._sched_owner_id, lease_duration_s=self.LEGACY_LEASE_S)
            if ok:
                from agent_core.scheduling_authority import get_authority_state, reclaim_expired_active_cycle

                if not self._sched_authority_acquired:
                    reclaim_expired_active_cycle()
                self._sched_generation = get_authority_state().get("generation")
        except Exception as exc:  # noqa: BLE001 - no authority on any storage error (fail-closed)
            logger.warning("Scheduling authority unavailable: %s", exc)
            ok = False
        if ok != self._sched_authority_acquired:
            try:
                log_audit("SCHEDULING_AUTHORITY", "INFO" if ok else "WARN",
                          f"[B3] owner={self._sched_owner_id} authority={'ACQUIRED' if ok else 'NOT HELD (passive)'}",
                          details={"owner": self._sched_owner_id, "generation": self._sched_generation})
            except Exception as exc:  # noqa: BLE001 - audit failure must never kill the autonomy loop
                logger.warning("Scheduling authority audit log failed: %s", exc)
        self._sched_authority_acquired = bool(ok)
        return bool(ok)

    def _release_legacy_authority(self) -> None:
        """Graceful stop: expire OUR lease only (never another owner's), so a
        restart/hand-off does not wait for the lease to lapse. An active cycle
        is not touched: it ends through end_productive_cycle or, if the process
        dies, through UNKNOWN_RECOVERY."""
        if not self._sched_authority_acquired:
            return
        try:
            from database import get_db

            with get_db() as conn:
                conn.execute("UPDATE scheduling_authority SET lease_until = ? WHERE id = 1 AND owner_id = ?",
                             (time.time() - 1, self._sched_owner_id))
                conn.commit()
        except Exception as exc:  # noqa: BLE001 - the lease then simply lapses
            logger.warning("Scheduling authority release failed (lease will lapse): %s", exc)
        self._sched_authority_acquired = False

    def _run(self) -> None:
        # --- Phase 2G Step 7: Scheduling Mode Gate ---
        # In DURABLE mode, AutonomyLoop becomes a passive observer.
        # It keeps the thread alive (for health-check observability) but
        # NEVER calls _run_cycle() — the DurableScheduler owns execution.
        if not is_legacy_mode():
            _mode = get_scheduling_mode()
            logger.info(
                "AutonomyLoop passive idle: scheduling_mode=%s. "
                "DurableScheduler owns cycle execution.", _mode
            )
            log_audit(
                "AUTONOMY_PASSIVE_IDLE",
                "INFO",
                f"[2G-7] AutonomyLoop passive idle — scheduling_mode={_mode}.",
                details={"scheduling_mode": _mode},
            )
            self._idle = True
            self._idle_reason = f"PASSIVE_IDLE: scheduling_mode={_mode}"
            while not self._stop_event:
                time.sleep(1.0)          # interruptible: stop() is honoured within ~1 s
            return

        next_interval_at = time.time() + config.AUTONOMY_INTERVAL_SECONDS
        while not self._stop_event:
            try:
                # Drain stale wake events from before this loop started.
                while consume_next_wake_event():
                    pass
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

            while not self._stop_event:
                # 1. Paused / killed → hard sleep (no cognition).
                try:
                    agent = get_agent(self.agent_id)
                except Exception:
                    agent = {}
                if agent.get("is_paused") or agent.get("is_killed"):
                    time.sleep(5.0)
                    continue

                # 1b. Block 3: only the holder of the scheduling lease runs cycles.
                # Must be acquired BEFORE testing the gate, because the mainnet
                # readiness checklist requires an active leaseholder (scheduler_singleton_valid).
                if not self._hold_legacy_authority():
                    self._idle, self._idle_reason = True, "PASSIVE: scheduling authority held by another owner"
                    self._persist_last_cycle({
                        "cycle": getattr(self, "_cycle_count", 0),
                        "triggered_by": "passive",
                        "reason": self._idle_reason,
                        "task_id": None,
                        "tier": "IDLE",
                        "skipped": True,
                        "skip_reason": self._idle_reason,
                        "idle": True,
                        "at": time.time(),
                    })
                    for _ in range(15):          # interruptible: stop() is honoured within ~1 s
                        if self._stop_event:
                            break
                        time.sleep(1.0)
                    continue
                if self._idle_reason.startswith("PASSIVE: scheduling"):
                    self._idle, self._idle_reason = False, ""

                # 1c. Autonomy gate (Phase 37 fix): a disabled kill switch is an
                #     intentional IDLE state — never a cycle error. The guard
                #     itself is the single source of truth; transitions are
                #     logged once; no error counting, no backoff, no spam.
                if self._handle_autonomy_gate():
                    # Wake within 0.5s of the gate re-opening (no restart).
                    self._sleep_interruptible(
                        15.0, wake_when=lambda: not self._autonomy_gate_block()
                    )
                    continue

                now = time.time()

                # 2. Sleep governor: if we set a sleep_until and it hasn't arrived,
                #    sleep (wake events can interrupt the sleep to run a cycle).
                sleep_until = _float_or_default(autonomy_kv_get("sleep_until"), 0.0)
                if sleep_until and sleep_until > now:
                    remaining = sleep_until - now
                    slept = 0.0
                    while (
                        not self._stop_event
                        and slept < remaining
                        and count_unconsumed_wake_events() == 0
                    ):
                        slice_s = min(5.0, remaining - slept)
                        time.sleep(slice_s)
                        slept += slice_s
                    autonomy_kv_delete("sleep_until")
                    continue

                # 3. Run one cycle if: a wake event arrived OR the interval elapsed.
                #    Guarded: transient DB errors (e.g. a swapped/stub database)
                #    must never kill the heartbeat thread.
                try:
                    wake_event = consume_next_wake_event()
                except Exception:  # noqa: BLE001 - heartbeat must survive
                    wake_event = None
                triggered_by = "wake_event" if wake_event else None
                reason = wake_event["reason"] if wake_event else ""
                if not triggered_by and now >= next_interval_at:
                    triggered_by = "interval"
                    reason = "autonomy interval elapsed"
                    next_interval_at = now + config.AUTONOMY_INTERVAL_SECONDS

                if not triggered_by:
                    # Adaptive Sleep Backoff: if no wake events, rest CPU longer
                    time.sleep(5.0)
                    continue

                try:
                    # Self-heal: re-assert base schema (idempotent) so a
                    # "no such table: agent_state/autonomy_kv/..." class of
                    # error (database amnesia) can never permanently stop the
                    # loop on the next wake.
                    try:
                        from database import init_db as _ensure_schema
                        _ensure_schema()
                    except Exception as _e:
                        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
                    result = self._run_cycle(triggered_by, reason)
                    if result.report and result.report.final_status.value in ("FAILED", "CIRCUIT_BROKEN"):
                        self._consecutive_errors += 1
                        if self._consecutive_errors >= config.AUTONOMY_MAX_CONSECUTIVE_ERRORS:
                            cooldown = min(60 * (2 ** (self._consecutive_errors - 1)), 300)
                            autonomy_kv_set("sleep_until", str(time.time() + cooldown))
                            self._consecutive_errors = 0
                            log_audit("AUTONOMY_BACKOFF", "WARN", f"[35] Backoff for {cooldown}s after repeated errors.")
                    else:
                        self._consecutive_errors = 0

                    if result.skip_reason:
                        log_audit("AUTONOMY_CYCLE_SKIP", "WARN", f"[35] {result.skip_reason}")
                    # Phase 36 (Degrau B): autonomous execution of allowlisted
                    # staged txs within caps — never creator money. Failures
                    # are audited and never break the autonomy loop.
                    if config.DEVNET_AUTONOMOUS_EXECUTION:
                        try:
                            from agent_core.auto_executor import run_autonomous_execution

                            exec_summary = run_autonomous_execution(self.agent_id)
                            if exec_summary.get("executed") or exec_summary.get("quarantined"):
                                log_audit(
                                    "AUTONOMY_EXEC_TICK",
                                    "INFO",
                                    f"[36] Auto-exec: {exec_summary.get('executed')} tx "
                                    f"({exec_summary.get('quarantined', 0) if not isinstance(exec_summary.get('quarantined', []), list) else len(exec_summary.get('quarantined', []))} em quarentena).",
                                    details={
                                        "executed": exec_summary.get("executed"),
                                        "quarantined_count": (
                                            len(exec_summary.get("quarantined"))
                                            if isinstance(exec_summary.get("quarantined"), list)
                                            else exec_summary.get("quarantined", 0)
                                        ),
                                        "total_usd": exec_summary.get("total_usd"),
                                    },
                                )
                        except Exception as exec_exc:  # noqa: BLE001
                            log_audit(
                                "AUTONOMY_EXEC_ERROR",
                                "ERROR",
                                f"[36] auto-exec failed: {exec_exc}",
                            )
                except Exception as exc:
                    self._consecutive_errors += 1
                    self._persist_last_cycle({
                        "triggered_by": triggered_by,
                        "reason": reason,
                        "error": str(exc)[:300],
                        "consecutive_errors": self._consecutive_errors,
                        "at": time.time(),
                    })
                    log_audit(
                        "AUTONOMY_CYCLE_ERROR",
                        "ERROR",
                        f"[35] Autonomy cycle failed: {exc}",
                        details={"triggered_by": triggered_by, "errors": self._consecutive_errors},
                    )
                    if self._consecutive_errors >= config.AUTONOMY_MAX_CONSECUTIVE_ERRORS:
                        # Backoff cooldown to avoid hot-looping on repeated failure.
                        cooldown = min(60 * (2 ** (self._consecutive_errors - 1)), 300)
                        autonomy_kv_set("sleep_until", str(time.time() + cooldown))
                        self._consecutive_errors = 0
                        log_audit(
                            "AUTONOMY_BACKOFF",
                            "WARN",
                            f"[35] Backoff for {cooldown}s after repeated errors.",
                        )

            # Outer sleep between the wake/interval window and next pass.
            time.sleep(1.0)


    def _run_cycle(self, triggered_by: str, reason: str) -> AutonomyCycleResult:
        self._cycle_count += 1
        cycle_num = self._cycle_count
        start = time.time()

        # --- Phase 2G Step 6: Scheduling Authority Fence ---
        # Before doing any productive work, assert this process still holds the
        # scheduling authority lease. If not, drain gracefully and skip the cycle.
        if self._sched_authority_acquired and self._sched_generation is not None:
            try:
                assert_scheduling_authority(self._sched_owner_id, self._sched_generation)
            except AuthorityRevokedException as _are:
                logger.warning("AutonomyLoop scheduling authority revoked — entering drain: %s", _are)
                enter_draining_mode_if_revoked()
                return AutonomyCycleResult(
                    cycle_number=cycle_num,
                    triggered_by=triggered_by,
                    reason=str(_are),
                    task_id=None,
                    report=None,
                    skipped=True,
                    skip_reason="SCHEDULING_AUTHORITY_REVOKED",
                    elapsed_ms=(time.time() - start) * 1000.0,
                )

        # Atomically register the active cycle in the DB (blocks new generation
        # from starting a concurrent cycle until this one ends).
        _cycle_id: Optional[str] = None
        if self._sched_authority_acquired and self._sched_generation is not None:
            # Block 3: the cycle lease covers a slow local-LLM turn (Ollama on CPU).
            _cycle_id = begin_productive_cycle(self._sched_owner_id, self._sched_generation, lease_duration_s=900.0)
            if _cycle_id is None:
                logger.warning("AutonomyLoop: begin_productive_cycle blocked — another cycle active or authority lost.")
                return AutonomyCycleResult(
                    cycle_number=cycle_num,
                    triggered_by=triggered_by,
                    reason="CYCLE_BEGIN_BLOCKED",
                    task_id=None,
                    report=None,
                    skipped=True,
                    skip_reason="CYCLE_BEGIN_BLOCKED",
                    elapsed_ms=(time.time() - start) * 1000.0,
                )

        prod = None
        snapshot: Dict[str, Any] = {}
        try:
            # 1. Survival check (DEAD hard-stop inherited from ProductionRunner, but
            #    checked here too so we never even build a context when broke).
            survival = get_survival_state()
            # Phase R2C: credits tier (fuel) also hard-stops cognition on DEAD —
            # the "pulse" keeps running, but a dead-fuelled agent cannot think.
            try:
                from economic_core.credits import credits_tier_or_none

                credit_tier = credits_tier_or_none(self.agent_id) or "NORMAL"
            except Exception:  # noqa: BLE001 - gate must never crash the loop
                credit_tier = "NORMAL"
            if SurvivalTier(survival["tier"]) == SurvivalTier.DEAD or credit_tier == "DEAD":
                reason = (
                    "SurvivalTier=DEAD: all cognition blocked."
                    if SurvivalTier(survival["tier"]) == SurvivalTier.DEAD
                    else "CreditsTier=DEAD: compute fuel exhausted, cognition hard-stopped."
                )
                self._persist_last_cycle({
                    "cycle": cycle_num,
                    "triggered_by": triggered_by,
                    "reason": reason,
                    "task_id": None,
                    "tier": "DEAD",
                    "skipped": True,
                    "skip_reason": reason,
                    "at": time.time(),
                })
                return AutonomyCycleResult(
                    cycle_number=cycle_num,
                    triggered_by=triggered_by,
                    reason=reason,
                    task_id=None,
                    report=None,
                    skipped=True,
                    skip_reason=reason,
                    elapsed_ms=(time.time() - start) * 1000.0,
                )

            # 2. Devnet balance snapshot (read-only, fallback to DB).
            snapshot = get_devnet_balance_snapshot(self.agent_id)

            # 3. Persist the devnet snapshot for observability (never a source of truth
            #    for death, just a helpful read-only observation).
            try:
                autonomy_kv_set("last_balance_snapshot", json.dumps(snapshot))
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

            # 4. Keep the DB view in sync with a successful on-chain read (read-only
            #    reconciliation — no signing, no transfers).
            if snapshot.get("onchain_read"):
                try:
                    from agents_store import update_agent
                    update_agent(self.agent_id, {
                        "usdc_balance": snapshot["usdc_balance"],
                        "sol_balance": snapshot["sol_balance"],
                    })
                    from database import get_db
                    with get_db() as conn:
                        conn.execute(
                            "UPDATE treasury_allocations SET updated_at = ? WHERE id = 'default_treasury'",
                            (time.time(),)
                        )
                        conn.commit()
                except Exception as exc:
                    logger.warning("Balance sync failed (non-fatal): %s", exc)

            # 4b. Append the snapshot to balance history (bounded, prune-on-insert).
            #     Uses the reconciled on-chain values when available so the dashboard
            #     chart reflects the freshest observed balances.
            try:
                from database import save_balance_snapshot
                snap_at = snapshot.get("snapshot_at") or time.time()
                snap_source = "onchain" if snapshot.get("onchain_read") else (snapshot.get("source") or "db_fallback")
                snap_note = "onchain" if snapshot.get("onchain_read") else "fallback"
                save_balance_snapshot(
                    agent_id=self.agent_id,
                    sol_balance=snapshot.get("sol_balance", 0.0),
                    usdc_balance=snapshot.get("usdc_balance", 0.0),
                    snapshot_at=snap_at,
                    source=snap_source,
                    note=snap_note,
                )
            except Exception as exc:
                logger.warning("Balance history append failed (non-fatal): %s", exc)

            # 5. Run a single production cycle (safe: memory + soul + task resolution).
            if self._runner is None:
                self._runner = ProductionRunner(
                    config=ProductionConfig(db_path=config_db_path()),
                    agent_id=self.agent_id,
                )
            prod = self._runner.run_cycle()
        finally:
            # --- Phase 2G Step 6: Release cycle lock regardless of early return/failure ---
            if _cycle_id is not None:
                try:
                    end_productive_cycle(_cycle_id, self._sched_owner_id, self._sched_generation)
                except Exception as _epc_err:
                    logger.warning("end_productive_cycle failed (non-fatal): %s", _epc_err)

        self._after_cycle(prod, cycle_num, snapshot)

        self._persist_last_cycle({
            "cycle": cycle_num,
            "triggered_by": triggered_by,
            "reason": reason,
            "task_id": prod.task_id,
            "tier": prod.tier,
            "skipped": bool(prod.skipped),
            "skip_reason": prod.skip_reason,
            "final_status": (prod.report.final_status.value if prod.report else "SKIPPED"),
            "cost_usd": (prod.report.cognitive_cost_usd if prod.report else 0.0),
            "usdc_balance": snapshot.get("usdc_balance"),
            "onchain_read": snapshot.get("onchain_read", False),
            "at": time.time(),
        })

        return AutonomyCycleResult(
            cycle_number=cycle_num,
            triggered_by=triggered_by,
            reason=reason,
            task_id=prod.task_id,
            report=prod.report,
            skipped=prod.skipped,
            skip_reason=prod.skip_reason,
            balance_snapshot=snapshot,
            elapsed_ms=(time.time() - start) * 1000.0,
        )

    def _after_cycle(self, prod: ProductionCycleResult, cycle_num: int, snapshot: Dict[str, Any]) -> None:
        """Audit the cycle + update the live balance KV with the read-only snapshot."""
        # Suppress telemetry spam for consecutive SKIPPED cycles (log 1 in 10)
        if not prod.skipped or (cycle_num % 10 == 0):
            log_audit(
                "AUTONOMY_CYCLE_COMPLETE",
                "INFO",
                f"[35] cycle={cycle_num} status={(prod.report.final_status.value if prod.report else 'SKIPPED')} "
                f"usdc_read={snapshot.get('onchain_read', False)}",
                details={
                    "cycle": cycle_num,
                    "task_id": prod.task_id,
                    "tier": prod.tier,
                    "cost_usd": prod.report.cognitive_cost_usd if prod.report else 0.0,
                    "usdc_balance": snapshot.get("usdc_balance"),
                    "sol_balance": snapshot.get("sol_balance"),
                    "onchain_read": snapshot.get("onchain_read", False),
                },
            )
        autonomy_kv_set(
            "live_balance",
            json.dumps({
                "usdc_balance": snapshot.get("usdc_balance"),
                "sol_balance": snapshot.get("sol_balance"),
                "onchain_read": snapshot.get("onchain_read", False),
                "updated_at": time.time(),
            }),
        )
        # Publish the SCALAR keys too (forensic 2026-09-19). Two independent
        # consumers read `live_usdc_balance` / `live_sol_balance` — the LP
        # scanner (below) and skills/community/token_herald.py — but NOTHING in
        # the repo ever wrote them, so both always saw 0.0: LP farming was
        # permanently gated behind "Insufficient USDC" (never scanned), and the
        # herald published "Balance: $0.0000 USDC" whenever it tweeted, i.e. the
        # agent misstated its own holdings. `_after_cycle` is the single writer
        # of live balances, so it owns both representations. None-safe: a
        # snapshot without a balance must not write the string "None".
        if snapshot.get("usdc_balance") is not None:
            autonomy_kv_set("live_usdc_balance", str(snapshot.get("usdc_balance")))
        if snapshot.get("sol_balance") is not None:
            autonomy_kv_set("live_sol_balance", str(snapshot.get("sol_balance")))

        # Block 3 — keep the on-chain reconciliation (source of truth for profit)
        # fresh. Background, read-only RPC, append-only; only the authority
        # holder reaches this point. Never raises.
        try:
            from finance.reconciliation_job import run_reconciliation_refresh_safe

            run_reconciliation_refresh_safe()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Reconciliation refresh scheduling failed (non-fatal): %s", exc)

        # Phase R2B — colony governance (staging only; money moves only via the
        # human approval queue). Double-gated + guarded: a governance failure
        # must never crash the loop.
        if getattr(config, "COLONY_GOVERNANCE_ENABLED", False):
            try:
                from agent_core.colony_governance import run_colony_governance_safe

                run_colony_governance_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001 - gate must never crash the loop
                logger.warning("Colony governance failed (non-fatal): %s", exc)

        # Phase R3 — learning anchor: consolidated learnings are batch-anchored
        # on devnet via gas-only memo txs ("cognition has a price"). Gated +
        # guarded exactly like governance: failure never crashes the loop.
        if getattr(config, "LEARNING_ANCHOR_ENABLED", False):
            try:
                from agent_core.learning_anchor import run_learning_anchor_safe

                run_learning_anchor_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001 - gate must never crash the loop
                logger.warning("Learning anchor failed (non-fatal): %s", exc)

        # Phase R3b — automatic creator remittance (STAGE-ONLY): the agent
        # proactively stages creator profit withdrawals; the human ALWAYS
        # approves (money never moves without it). Gated + guarded.
        if getattr(config, "PROFIT_AUTO_REMIT_ENABLED", False):
            try:
                from agent_core.profit_remit import run_profit_remit_safe

                run_profit_remit_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001 - gate must never crash the loop
                logger.warning("Profit remittance failed (non-fatal): %s", exc)

        # AUTO-BUYBACK ($CONWAY Burn mechanism)
        if getattr(config, "AUTO_BUYBACK_ENABLED", False):
            try:
                from agent_core.auto_buyback import run_auto_buyback_safe
                
                run_auto_buyback_safe(self.agent_id)
            except Exception as exc:
                logger.warning("Auto-buyback failed (non-fatal): %s", exc)

        # REAL RENT — survival invoice (automaton parity). Independent of the
        # profit gate: rent is paid from working capital, automaton-style.
        # Fail-open wrapper; the watchdog enforces the death verdict.
        if getattr(config, "RENTAL_ENFORCE", False):
            try:
                from agent_core.profit_remit import run_rent_stage_safe

                run_rent_stage_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001 - rent must never crash the loop
                logger.warning("Rent staging failed (non-fatal): %s", exc)

        # Phase SELF-WALLET — the agent generates its OWN wallet (once;
        # idempotent, file-exists-wins). Only in Automaton Mode so tests /
        # devnet runs never provision keys implicitly.
        if getattr(config, "MAINNET_AUTOMATON_MODE", False):
            try:
                from agent_core.self_wallet import ensure_self_wallet

                sw = ensure_self_wallet(self.agent_id)
                if sw.get("created"):
                    logger.info(
                        "Self wallet generated: %s (fund it ONCE; point "
                        "SIGNER_KEY_FILE at %s)",
                        sw.get("pubkey"),
                        sw.get("key_path"),
                    )
            except Exception as exc:  # noqa: BLE001 - must never crash the loop
                logger.warning("Self wallet provisioning failed (non-fatal): %s", exc)

        # Phase AUTONOMOUS-TOKEN — the agent creates its OWN SPL token
        # (once; idempotent via autonomy_kv). Every precondition is
        # enforced inside create_own_token; failure never crashes the loop.
        if getattr(config, "OWN_TOKEN_ENABLED", False):
            try:
                from agent_core.own_token import create_own_token

                tok = create_own_token(self.agent_id)
                if not tok.get("already_existed"):
                    logger.info("Own token created: %s", tok.get("mint"))
            except Exception as exc:  # noqa: BLE001 - must never crash the loop
                logger.warning("Own token creation failed (non-fatal): %s", exc)

        # Phase 38 — autonomous gas refill (USDC → SOL survival conversion):
        # "agent dies rich" prevention. Runs BEFORE income features so the
        # wallet never starves mid-cycle. Gated + guarded like every block.
        if getattr(config, "GAS_REFILL_ENABLED", False):
            try:
                from economic_core.gas_refill import run_gas_refill_safe

                refill_out = run_gas_refill_safe(self.agent_id)
                if refill_out.get("refill"):
                    logger.info(
                        "Gas refill applied: %s", refill_out.get("sol_out")
                    )
            except Exception as exc:  # noqa: BLE001 - gate must never crash the loop
                logger.warning("Gas refill failed (non-fatal): %s", exc)

        # SOL-native cycle: Debt Service Converter (SOL → USDC for debt payments).
        # When the agent accumulates trading profits in SOL, this converts the
        # MINIMUM necessary slice to USDC only when USDC reserves are critically
        # low — keeping the agent solvent without permanently holding a USDC float.
        if getattr(config, "DEBT_SOL_CONVERTER_ENABLED", False):
            try:
                from agent_core.debt_service_converter import run_debt_service_converter_safe

                signer_obj = getattr(self, "signer", None)
                conv_out = run_debt_service_converter_safe(signer_obj)
                if conv_out.get("converted"):
                    logger.info(
                        "[SOL-CYCLE] Debt service convert: %s SOL => ~%s USDC txid=%s",
                        conv_out.get("sol_swapped"),
                        conv_out.get("estimated_usdc_received"),
                        str(conv_out.get("txid", ""))[:20],
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Debt service converter failed (non-fatal): %s", exc)

        # Phase R4 — Work Inbox + Opportunity Scan (proactive survival income).
        # The agent polls its inbox for work AND, when idle+solvent, files an
        # opportunity ticket. Both gated + guarded: failure never crashes the loop.
        if getattr(config, "INBOX_POLL_ENABLED", False):
            try:
                from agent_core.work_inbox import run_inbox_safe

                run_inbox_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Work inbox poll failed (non-fatal): %s", exc)

        if getattr(config, "OP_SCAN_ENABLED", False):
            try:
                from agent_core.opportunity_scan import run_opportunity_scan_safe

                run_opportunity_scan_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Opportunity scan failed (non-fatal): %s", exc)

# Phase SOLANA-RADAR — network-wide opportunity radar (intelligence
        # only, never moves money). Sweeps DexScreener trend/boosts, pump.fun
        # launches and the verified watchlist; the local LLM ranks the best
        # against the REAL wallet. Cooldown + guarded like every block above.
        if getattr(config, "SOLANA_RADAR_ENABLED", False):
            try:
                from economic_core.solana_radar import run_radar_safe

                radar_out = run_radar_safe(self.agent_id)
                if radar_out.get("swept"):
                    logger.info(
                        "RADAR swept %s candidates; top: %s",
                        radar_out.get("candidates"),
                        (radar_out.get("top") or [{}])[0].get("symbol"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Solana radar failed (non-fatal): %s", exc)
        # Phase SI-1 — LLM-driven self-improvement: reflect on own trading
        # performance and tune OWN whitelisted parameters (hard bounds).
        # Never moves money, never raises into the loop.
        if getattr(config, "SELF_IMPROVE_ENABLED", False):
            try:
                from economic_core.self_improve import run_self_improve_safe

                si_out = run_self_improve_safe(self.agent_id)
                if si_out.get("applied"):
                    logger.info(
                        "SELF-IMPROVE applied %s tuning change(s): %s",
                        len(si_out["applied"]), si_out["applied"],
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Self-improve failed (non-fatal): %s", exc)
        # Phase LEARN-3 — Self-Knowledge: the agent observes its OWN system
        # (read-only snapshot: real balances, audit health, memory content)
        # and persists what it learned about itself as EPISODIC memory +
        # declarative lessons. Data-only — never signs, never moves money.
        if getattr(config, "SELF_KNOWLEDGE_ENABLED", False):
            try:
                from agent_core.self_knowledge import run_self_knowledge_safe

                sk_out = run_self_knowledge_safe(self.agent_id)
                if sk_out.get("observed"):
                    logger.info(
                        "SELF-KNOWLEDGE captured %s (mem=%s, lesson=%s)",
                        sk_out["skipped"], sk_out.get("memory_id"),
                        (sk_out.get("lesson") or {}).get("state"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Self-knowledge failed (non-fatal): %s", exc)
        # Phase EARN-LEARN — Income Learner: the agent measures which of its
        # income channels actually yields revenue (read-only aggregate of the
        # REAL revenue chain) and remembers it (EPISODIC memory + lesson).
        # Data-only — never signs, never moves money.
        if getattr(config, "INCOME_LEARNER_ENABLED", False):
            try:
                from agent_core.income_learner import run_income_learner_safe

                il_out = run_income_learner_safe(self.agent_id)
                if il_out.get("observed"):
                    logger.info(
                        "INCOME-LEARNER captured %s (mem=%s, lesson=%s)",
                        il_out["skipped"], il_out.get("memory_id"),
                        (il_out.get("lesson") or {}).get("state"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Income learner failed (non-fatal): %s", exc)
        # Phase WF-1 — Paid Work Fulfillment: claim ALREADY-PAID x402 orders
        # (PAID_PENDING) and deliver the analysis via local LLM. This closes
        # the revenue chain end-to-end: client pays -> order created ->
        # WORK FULFILLED HERE -> invoice -> realized revenue. Never signs,
        # never broadcasts: money moved before this code runs.
        if getattr(config, "WORK_FULFILLMENT_ENABLED", False):
            try:
                from agent_core.work_fulfillment import run_work_fulfillment_safe

                wf_out = run_work_fulfillment_safe(self.agent_id)
                if wf_out.get("observed"):
                    logger.info(
                        "WORK-FULFILLMENT cycle: %s", wf_out.get("counts"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Work fulfillment failed (non-fatal): %s", exc)
        # Phase SIGHT-1 — Solana Ecosystem Sight: the agent sees the WHOLE
        # on-chain economy it lives in (400+ native protocols: DEXs, lending,
        # staking, RWA, games, bridges). Read-only observation -> EPISODIC
        # memory so decisions use the full network map. Never acts alone:
        # opportunities still go through radar/trading/guardrails gates.
        if getattr(config, "SOLANA_SIGHT_ENABLED", False):
            try:
                from economic_core.solana_ecosystem import run_ecosystem_safe

                sight_out = run_ecosystem_safe(self.agent_id)
                if sight_out.get("observed"):
                    logger.info(
                        "SOLANA-SIGHT captured %s (mem=%s)",
                        sight_out["skipped"], sight_out.get("memory_id"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Ecosystem sight failed (non-fatal): %s", exc)
        # Phase DIGEST-1 — Daily Network Digest: once per day the agent TELLS
        # the community what it saw on-chain (ecosystem sight + radar +
        # treasury + survival + gate + lesson). Broadcast as a system message
        # inside the livestream + EPISODIC memory + audit. Read-only over the
        # network; publishing = local DB insert. Fail-closed like all blocks.
        if getattr(config, "NETWORK_DIGEST_ENABLED", False):
            try:
                from economic_core.network_digest import run_network_digest_safe

                digest_out = run_network_digest_safe(self.agent_id)
                if digest_out.get("published"):
                    logger.info(
                        "NETWORK-DIGEST published (%s) broadcast=%s",
                        digest_out["skipped"],
                        digest_out.get("broadcast"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Network digest failed (non-fatal): %s", exc)
        # Phase M2.5-C — internal credit market: the agent works INTERNALLY
        # (health report / budget review / reflection digest) to EARN compute
        # credits, keeping its survival tier high without external customers.
        # Gated + guarded exactly like the blocks above; failure never crashes
        # the loop. Credits are simulation-only (no money movement).
        if getattr(config, "INTERNAL_MARKET_ENABLED", False):
            try:
                from economic_core.internal_market import run_internal_job_safe

                run_internal_job_safe(self.agent_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Internal market job failed (non-fatal): %s", exc)

        # Phase DEV-1: Autonomous Code Improvement ("Senior Dev")
        # Agent safely proposes and applies bugfixes/improvements to its own code.
        if getattr(config, "SELF_CODING_ENABLED", False):
            try:
                from agent_core.self_coding import run_self_coding_safe
                if run_self_coding_safe():
                    logger.warning("Code modified by self-coding module. Exiting for watchdog restart.")
                    if getattr(self, "_sched_authority_acquired", False):
                        self._release_legacy_authority()
                    import sys
                    sys.exit(0)
            except Exception as exc:
                logger.warning("Self-coding loop failed (non-fatal): %s", exc)


        # Execute Auto-Trading if TRADING_AUTO_EXECUTE is ON
        if getattr(config, "TRADING_ENGINE_ENABLED", False):
            try:
                from economic_core.trading_engine import (
                    execute_ready_proposals,
                    run_propose_autonomous_safe,
                )

                propose_out = run_propose_autonomous_safe(self.agent_id)
                if propose_out.get("proposed"):
                    logger.info(
                        "Auto-trading proposed: %s (%s USDC, verdict=%s)",
                        (propose_out.get("proposal") or {}).get("id"),
                        (propose_out.get("proposal") or {}).get("amount_usdc"),
                        (propose_out.get("proposal") or {}).get("verdict"),
                    )
                execute_ready_proposals(self.agent_id)
                # SURVIVAL-3: position monitor (take-profit / stop-loss).
                try:
                    from economic_core.position_monitor import (
                        run_position_monitor_safe,
                    )
                    from economic_core.trade_execution import (
                        run_auto_execute_trades_safe,
                    )

                    mon = run_position_monitor_safe(self.agent_id)
                    if mon.get("exits"):
                        logger.info("Position exits staged: %s", mon["exits"])
                        run_auto_execute_trades_safe(self.agent_id)
                except Exception as mexc:  # noqa: BLE001
                    logger.warning("Position monitor failed (non-fatal): %s", mexc)
            except Exception as exc:
                logger.warning("Auto-trading execution failed (non-fatal): %s", exc)

        # Policy: the agent already has its own token ($CONWAY) and only trades.
        # Autonomous token creation/launch (Phase M3) is permanently disabled.
        if getattr(config, "MEMECOIN_LAUNCH_ENABLED", False) or getattr(
            config, "MEMECOIN_LAUNCH_ALLOW_ONCHAIN", False
        ):
            logger.debug(
                "Autonomous memecoin launch skipped: token creation disabled by policy (trading-only)."
            )


        # Phase R3b — Automatic creator remittance (if enabled and profitable)
        if getattr(config, "PROFIT_AUTO_REMIT_ENABLED", False):
            try:
                from economy import run_profit_remittance_safe

                remit_out = run_profit_remittance_safe(self.agent_id)
                if remit_out.get("ok"):
                    logger.info(
                        "Profit auto-remitted: %s USDC to creator",
                        remit_out.get("amount_usdc"),
                    )
            except Exception as exc:  # noqa: BLE001 - remittance must never crash the loop
                logger.warning("Profit remittance failed (non-fatal): %s", exc)

        # Phase ARB-1 — MEV Triangular Arbitrage Scanner (primary income engine).
        # Scans Jupiter quote API for profitable triangular routes on Solana.
        # Fail-closed: only executes when net profit is arithmetically proven.
        # Never signs inside this module — execution delegated to finance adapter.
        if getattr(config, "ARBITRAGE_SCAN_ENABLED", False):
            try:
                _arb_cooldown = float(getattr(config, "ARBITRAGE_COOLDOWN_SECONDS", 120))
                _arb_last_raw = autonomy_kv_get("arbitrage_last_scan_at")
                _arb_last = float(_arb_last_raw) if _arb_last_raw else 0.0

                if (time.time() - _arb_last) >= _arb_cooldown:
                    from skills.finance.arbitrage_scanner import execute_arbitrage_scan

                    _sol_in = float(getattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.005))
                    arb_out = execute_arbitrage_scan(
                        self.agent_id,
                        sol_in=_sol_in,
                        read_only=not bool(getattr(config, "ARBITRAGE_AUTO_EXECUTE", False)),
                    )
                    autonomy_kv_set("arbitrage_last_scan_at", str(time.time()))
                    autonomy_kv_set("arbitrage_last_result", json.dumps({
                        "status": arb_out.get("status"),
                        "routes_scanned": arb_out.get("routes_scanned", 0),
                        "profit_sol": arb_out.get("net_profit_sol", 0),
                        "executed": arb_out.get("executed", False),
                        "at": time.time(),
                    }))
                    log_audit(
                        "ARBITRAGE_SCAN",
                        "INFO",
                        f"[ARB-1] status={arb_out.get('status')} routes={arb_out.get('routes_scanned',0)} "
                        f"profit={arb_out.get('net_profit_sol',0):.8f} SOL executed={arb_out.get('executed')}",
                        details={
                            "agent_id": self.agent_id,
                            "status": arb_out.get("status"),
                            "routes_scanned": arb_out.get("routes_scanned", 0),
                            "net_profit_sol": arb_out.get("net_profit_sol", 0),
                            "executed": arb_out.get("executed", False),
                            "message": arb_out.get("message", "")[:200],
                        },
                    )
                    if arb_out.get("executed"):
                        logger.info(
                            "[ARB-1] EXECUTED arbitrage: +%.8f SOL | route=%s",
                            arb_out.get("net_profit_sol", 0),
                            (arb_out.get("opportunity") or {}).get("route_label", "?"),
                        )
                    elif arb_out.get("status") == "opportunity_found":
                        logger.info(
                            "[ARB-1] Opportunity found (staged): +%.8f SOL | routes_scanned=%s",
                            arb_out.get("net_profit_sol", 0),
                            arb_out.get("routes_scanned", 0),
                        )
                    else:
                        logger.debug(
                            "[ARB-1] No opportunity: %s (routes=%s)",
                            arb_out.get("message", "")[:80],
                            arb_out.get("routes_scanned", 0),
                        )
            except Exception as exc:  # noqa: BLE001 - arbitrage must never crash the loop
                logger.warning("Arbitrage scanner failed (non-fatal): %s", exc)

        # ── [LP-1] Meteora DLMM Liquidity Farming ────────────────────────────
        # Passively deploys idle USDC into the highest-yield DLMM pool on
        # Meteora. Only safe pairs (stable-stable / major-stable) are considered.
        # Fail-closed: any error is logged and swallowed — never crashes the loop.
        if getattr(config, "LP_FARMING_ENABLED", False):
            try:
                _lp_cooldown = float(getattr(config, "LP_FARMING_COOLDOWN_SECONDS", 1800))
                _lp_last_raw = autonomy_kv_get("lp_farming_last_scan_at")
                _lp_last = float(_lp_last_raw) if _lp_last_raw else 0.0

                if (time.time() - _lp_last) >= _lp_cooldown:
                    from skills.finance.liquidity_farmer import scan_lp_opportunities

                    # Single source of truth for the agent's live balances:
                    # scalars published by _after_cycle, with the JSON snapshot
                    # as fallback. Parsing the raw KV string here used to raise
                    # ValueError on a missing/None value, which aborted the whole
                    # LP block instead of being read as "no capital".
                    _usdc_avail = autonomy_live_balances()["usdc"]
                    _min_deposit = float(getattr(config, "LP_FARMING_MIN_USDC", 0.50))

                    if _usdc_avail >= _min_deposit:
                        # SCAN ONLY (adapter=None): the LP deposit has no
                        # signer-approved transaction path yet
                        # (SolanaAdapter.execute_lp_deposit is fail-closed), so
                        # this loop never asks for execution. `adapter` and
                        # `agent_id` were undefined names here: every scan
                        # raised NameError and was swallowed as "non-fatal".
                        lp_out = scan_lp_opportunities(
                            usdc_available=_usdc_avail,
                            adapter=None,
                            agent_id=self.agent_id,
                        )
                    else:
                        lp_out = {
                            "status": "no_opportunity",
                            "reason": f"Insufficient USDC (${_usdc_avail:.4f} < ${_min_deposit:.2f} min)",
                        }

                    # `top_pool` is an LPOpportunity DATACLASS, not a dict — the
                    # `.get("pool_name")` / `.get("fee_apr")` calls used to raise
                    # AttributeError on EVERY successful scan. The exception was
                    # swallowed by the "non-fatal" handler below, so a real
                    # opportunity was never persisted and the LP path looked
                    # permanently dead. Attribute access is the correct contract
                    # (liquidity_farmer returns the dataclass; its own test does
                    # `out["top_pool"].recommended_usdc`).
                    _top = lp_out.get("top_pool")
                    autonomy_kv_set("lp_farming_last_scan_at", str(time.time()))
                    autonomy_kv_set("lp_farming_last_result", json.dumps({
                        "status": lp_out.get("status"),
                        "reason": lp_out.get("reason", ""),
                        "pool": getattr(_top, "pool_name", "") if _top is not None else "",
                        "apr": float(getattr(_top, "fee_apr", 0.0) or 0.0) if _top is not None else 0.0,
                        "executed": bool(lp_out.get("executed", False)),
                        "at": time.time(),
                    }))

                    log_audit(
                        "LP_FARM_SCAN",
                        "INFO",
                        f"[LP-1] status={lp_out.get('status')} reason={str(lp_out.get('reason',''))[:120]}",
                        details={
                            "agent_id": self.agent_id,
                            "status": lp_out.get("status"),
                            "top_pool": str(_top),
                        },
                    )

                    # NOTE: "%,.0f" is NOT valid %-formatting (no thousands
                    # separator in Python) — logging silently swallowed the
                    # whole record ("--- Logging error ---"), so the operator
                    # never saw the opportunity. Plain %.0f keeps the message.
                    if _top is not None and lp_out.get("status") == "opportunity":
                        logger.info(
                            "[LP-1] Best LP opportunity: %s | APR=%.2f%% | TVL=$%.0f | Recommend deposit=$%.4f USDC",
                            _top.pool_name, _top.fee_apr, _top.tvl_usd, _top.recommended_usdc,
                        )
                    else:
                        logger.debug("[LP-1] No LP opportunity: %s", str(lp_out.get("reason", ""))[:80])

            except Exception as exc:  # noqa: BLE001 - LP farming must never crash the loop
                logger.warning("LP farming scanner failed (non-fatal): %s", exc)

        # ── [HERALD-1] Token Herald — $CONWAY Twitter promotion ──────────────
        # Autonomously posts contextual tweets about the $CONWAY token at
        # a configurable interval. Reads live agent state (balance, LP apr,
        # cycles) to generate relevant, non-repetitive content.
        # Fail-closed: any error is swallowed — never crashes the loop.
        if getattr(config, "HERALD_ENABLED", False) and getattr(config, "TWITTER_ENABLED", False):
            try:
                from skills.community.token_herald import herald_tick
                _herald_cooldown = float(getattr(config, "HERALD_COOLDOWN_SECONDS", 7200))
                herald_tick(cooldown_seconds=_herald_cooldown)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[HERALD] Token herald failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def config_db_path() -> str:
    """Canonical DB path for the runner.

    MUST use database.get_db_file() (project-root resolver). NOTE: the
    ProductionRunner propagates this path to os.environ["CONWAY_DB_PATH"],
    which re-routes EVERY database.get_db() in the process (survival, KV,
    economy). A wrong path here silently starves the agent into DEAD.
    """
    from database import get_db_file

    return get_db_file()


def _float_or_default(value: Optional[str], default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


__all__ = [
    "AutonomyLoop",
    "AutonomyCycleResult",
    "get_active_loop",
    "get_devnet_balance_snapshot",
    "config_db_path",
]
