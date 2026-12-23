import time
import threading
import uuid
import json
import logging
from typing import Dict, Any, Optional

from agent_core.scheduler_repo import (
    claim_job,
    complete_job,
    fail_job,
    reclaim_expired_jobs,
    mark_unknown_recovery,
)
from agent_core.scheduler_handlers import execute_job, JobResultStatus
from agent_core.scheduling_authority import (
    acquire_scheduling_authority,
    assert_scheduling_authority,
    begin_productive_cycle,
    end_productive_cycle,
    AuthorityRevokedException,
)
from agent_core.scheduling_mode import is_durable_mode
from database import get_db

logger = logging.getLogger(__name__)

CYCLE_JOB_TYPE = "CYCLE_AUTONOMOUS_EXECUTION"

class DurableSchedulerWorker:
    def __init__(self, interval_s: float = 5.0):
        import math
        self.worker_id = str(uuid.uuid4())
        val = float(interval_s)
        self.interval_s = max(0.2, min(val, 3600.0)) if math.isfinite(val) else 5.0
        self.stop_event = threading.Event()
        
        # Observability metrics
        self.worker_started_at = time.time()
        self.last_poll_at = 0.0
        self.last_claim_at = 0.0
        self.last_completion_at = 0.0
        self.last_error_at = 0.0
        self.current_job_id = None
        self.current_job_started_at = 0.0

        # Phase 2G Step 6 — Scheduling Authority
        self._sched_owner_id: str = f"durable-{self.worker_id}"
        self._sched_generation: Optional[int] = None
        self._sched_authority_acquired: bool = False
        
    def start(self):
        """Intended to run in a dedicated thread."""
        self.stop_event.clear()
        
        # Phase 2G Step 6/7: Attempt to acquire DURABLE scheduling authority.
        # If in LEGACY mode, skip acquisition (worker runs control-plane only).
        if is_durable_mode():
            acquired = acquire_scheduling_authority('DURABLE', self._sched_owner_id, lease_duration_s=120.0)
            if acquired:
                from agent_core.scheduling_authority import get_authority_state, reclaim_expired_active_cycle
                reclaim_expired_active_cycle()
                state = get_authority_state()
                self._sched_generation = state.get('generation')
                self._sched_authority_acquired = True
                logger.info("DurableScheduler acquired scheduling authority gen=%s", self._sched_generation)
                
                # Bootstrap singleton baton
                from agent_core.scheduler_repo import create_job
                create_job(
                    agent_id=self.worker_id,
                    job_type=CYCLE_JOB_TYPE,
                    payload={},
                    next_run_at=time.time(),
                    idempotency_key="singleton-cycle-baton"
                )
            else:
                logger.warning(
                    "DurableScheduler could NOT acquire scheduling authority. "
                    "Will retry on subsequent ticks until prior lease lapses."
                )
        else:
            logger.info("DurableScheduler starting in LEGACY mode (control-plane only).")

        
        # On startup, reclaim any stale jobs from crashed workers
        reclaim_expired_jobs()

        # Write an immediate liveness ping so /api/health returns FRESH
        # even before the first tick completes (avoids race with health checks
        # that arrive within the first interval_s window).
        self._ping_liveness()
        
        while not self.stop_event.is_set():
            try:
                # Acquire or renew authority lease on each tick (120s covers LLM jobs)
                if is_durable_mode():
                    if self._sched_authority_acquired:
                        acquire_scheduling_authority('DURABLE', self._sched_owner_id, lease_duration_s=120.0)
                    elif acquire_scheduling_authority('DURABLE', self._sched_owner_id, lease_duration_s=120.0):
                        from agent_core.scheduling_authority import get_authority_state, reclaim_expired_active_cycle
                        reclaim_expired_active_cycle()
                        state = get_authority_state()
                        self._sched_generation = state.get('generation')
                        self._sched_authority_acquired = True
                        logger.info("DurableScheduler acquired scheduling authority on tick retry gen=%s", self._sched_generation)
                self._tick()
            except Exception as _tick_err:
                logger.warning("DurableScheduler tick error (non-fatal, retrying next interval): %s", _tick_err)
            
            # Sleep loop that can be interrupted by stop_event
            sleep_time = 0.0
            while sleep_time < self.interval_s and not self.stop_event.is_set():
                time.sleep(min(1.0, self.interval_s - sleep_time))
                sleep_time += 1.0

    def stop(self):
        """Graceful shutdown signal."""
        self.stop_event.set()

    def _run_with_db_retry(self, fn, *args, **kwargs):
        """Retry transient SQLite 'database is locked' errors with short backoff."""
        import sqlite3
        delays = (0.15, 0.4, 0.8)
        for idx in range(len(delays) + 1):
            try:
                return fn(*args, **kwargs)
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or idx >= len(delays):
                    raise
                time.sleep(delays[idx])

    def _tick(self):
        """One iteration of the worker loop."""
        # 1. Update liveness ping
        self._run_with_db_retry(self._ping_liveness)
        self.last_poll_at = time.time()
        
        # 2. Phase 2G Step 6/7: Fence — only enforce authority in DURABLE mode.
        if is_durable_mode():
            if not self._sched_authority_acquired:
                return  # API-healthy; scheduling silently disabled.
            try:
                assert_scheduling_authority(self._sched_owner_id, self._sched_generation)
            except AuthorityRevokedException as _are:
                logger.warning("DurableScheduler authority revoked, halting scheduling: %s", _are)
                self._sched_authority_acquired = False
                return        
        # 3. Reclaim expired leases
        reclaimed = self._run_with_db_retry(reclaim_expired_jobs)
        
        # 3. Try to claim a due job
        job = self._run_with_db_retry(claim_job, self.worker_id, lease_duration_s=300.0)
        if not job:
            return
            
        self.last_claim_at = time.time()
        self.current_job_id = job["id"]
        self.current_job_started_at = time.time()
        is_cycle_job = job["job_type"] == CYCLE_JOB_TYPE
        _cycle_id: Optional[str] = None

        # 4. Mode checks for CYCLE jobs
        if is_cycle_job:
            if not is_durable_mode():
                logger.info("DurableScheduler: CYCLE job claimed but mode is LEGACY. Skipping.")
                fail_job(self.current_job_id, self.worker_id, "MODE_MISMATCH_LEGACY", backoff_s=60.0)
                self.current_job_id = None
                self.current_job_started_at = 0.0
                return
                
            if not self._sched_authority_acquired or self._sched_generation is None:
                logger.warning("DurableScheduler: CYCLE job claimed without authority.")
                fail_job(self.current_job_id, self.worker_id, "NO_AUTHORITY", backoff_s=10.0)
                self.current_job_id = None
                self.current_job_started_at = 0.0
                return
                
            # Atomically register active cycle.
            _cycle_id = begin_productive_cycle(self._sched_owner_id, self._sched_generation, lease_duration_s=300.0)
            if _cycle_id is None:
                logger.warning("DurableScheduler: begin_productive_cycle blocked — concurrent cycle active.")
                fail_job(self.current_job_id, self.worker_id, "CYCLE_BEGIN_BLOCKED", backoff_s=10.0)
                self.current_job_id = None
                self.current_job_started_at = 0.0
                return

        # 5. Execute Job (with mid-job heartbeat thread so long LLM turns don't expire leases or liveness)
        _hb_stop = threading.Event()

        def _mid_job_heartbeat() -> None:
            from agent_core.scheduler_repo import renew_job_lease
            from agent_core.scheduling_authority import renew_productive_cycle
            while not _hb_stop.wait(20.0):
                if self.stop_event.is_set():
                    break
                try:
                    self._run_with_db_retry(self._ping_liveness)
                    if is_durable_mode() and self._sched_authority_acquired:
                        acquire_scheduling_authority('DURABLE', self._sched_owner_id, lease_duration_s=120.0)
                    if self.current_job_id:
                        self._run_with_db_retry(renew_job_lease, self.current_job_id, self.worker_id, 300.0)
                    if _cycle_id is not None and self._sched_generation is not None:
                        renew_productive_cycle(_cycle_id, self._sched_owner_id, self._sched_generation, lease_duration_s=300.0)
                except Exception:  # noqa: BLE001 - best-effort heartbeat
                    pass

        _hb_thread = threading.Thread(target=_mid_job_heartbeat, name="durable-job-heartbeat", daemon=True)
        _hb_thread.start()
        try:
            raw_payload = job.get("payload")
            payload = json.loads(raw_payload) if raw_payload else {}
            if not isinstance(payload, dict):
                raise ValueError("Job payload must decode to a JSON object")
            result = execute_job(job["job_type"], payload)
            
            if result.status == JobResultStatus.SUCCESS:
                if is_cycle_job and is_durable_mode():
                    from config import config
                    from agent_core.scheduler_repo import complete_and_schedule_next
                    next_run_s = time.time() + config.AUTONOMY_INTERVAL_SECONDS
                    if not self._run_with_db_retry(
                        complete_and_schedule_next,
                        self.current_job_id,
                        self.worker_id,
                        self._sched_owner_id,
                        self._sched_generation,
                        next_run_s,
                    ):
                        logger.warning("Failed to complete and schedule next cycle baton.")
                else:
                    self._run_with_db_retry(complete_job, self.current_job_id, self.worker_id)
                self.last_completion_at = time.time()
            elif result.status == JobResultStatus.RETRYABLE_FAILURE:
                if is_cycle_job and is_durable_mode():
                    from agent_core.scheduler_repo import complete_and_schedule_next
                    next_run_s = time.time() + 60.0 # backoff
                    if not self._run_with_db_retry(
                        complete_and_schedule_next,
                        self.current_job_id,
                        self.worker_id,
                        self._sched_owner_id,
                        self._sched_generation,
                        next_run_s,
                    ):
                        logger.warning("Failed to complete and schedule next cycle baton on retryable failure.")
                else:
                    self._run_with_db_retry(
                        fail_job, self.current_job_id, self.worker_id, result.message, backoff_s=60.0
                    )
                self.last_error_at = time.time()
            elif result.status == JobResultStatus.TERMINAL_FAILURE:
                # TERMINAL_FAILURE always goes to DEAD regardless of attempt count.
                # This is a deliberate, final decision — no retry allowed.
                def _mark_terminal_dead():
                    now_t = time.time()
                    with get_db() as conn:
                        conn.execute(
                            """
                            UPDATE scheduled_jobs
                            SET status = 'DEAD', last_error = ?, updated_at = ?, locked_until = NULL, locked_by = NULL
                            WHERE id = ? AND status = 'RUNNING' AND locked_by = ?
                            """,
                            (str(result.message or "")[:1000], now_t, self.current_job_id, self.worker_id)
                        )
                        conn.commit()
                self._run_with_db_retry(_mark_terminal_dead)
                self.last_error_at = time.time()
            elif result.status in (JobResultStatus.UNKNOWN_RECOVERY, JobResultStatus.REPLAY_PREVENTED):
                # Ambiguous/financial boundary failure.
                self._run_with_db_retry(mark_unknown_recovery, self.current_job_id, result.message)
                self.last_error_at = time.time()
                
        except Exception as exc:
            # Unhandled exceptions within the worker wrapper itself (not the handler logic)
            self.last_error_at = time.time()
            if is_cycle_job and is_durable_mode():
                from agent_core.scheduler_repo import complete_and_schedule_next
                next_run_s = time.time() + 60.0
                self._run_with_db_retry(
                    complete_and_schedule_next,
                    self.current_job_id,
                    self.worker_id,
                    self._sched_owner_id,
                    self._sched_generation,
                    next_run_s,
                )
            else:
                self._run_with_db_retry(fail_job, self.current_job_id, self.worker_id, str(exc), backoff_s=60.0)
            
        finally:
            _hb_stop.set()
            _hb_thread.join(timeout=1.0)
            # Phase 2G Step 6: Release cycle lock for CYCLE jobs.
            if _cycle_id is not None:
                try:
                    end_productive_cycle(_cycle_id, self._sched_owner_id, self._sched_generation)
                except Exception as _epc_err:
                    logger.warning("end_productive_cycle failed (non-fatal): %s", _epc_err)

            self.current_job_id = None
            self.current_job_started_at = 0.0

    def _ping_liveness(self):
        """Update scheduler liveness ping in SQLite KV store equivalent."""
        now = time.time()
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO autonomy_kv (key, value, updated_at) VALUES ('scheduler_liveness_ping', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (str(now), now)
            )

    def get_observability_metrics(self) -> Dict[str, Any]:
        """Returns internal metrics of this worker."""
        return {
            "worker_started_at": self.worker_started_at,
            "last_poll_at": self.last_poll_at,
            "last_claim_at": self.last_claim_at,
            "last_completion_at": self.last_completion_at,
            "last_error_at": self.last_error_at,
            "current_job_id": self.current_job_id,
            "current_job_started_at": self.current_job_started_at
        }

_worker_instance = None
_worker_thread = None
_startup_lock = threading.Lock()

def start_scheduler():
    global _worker_instance, _worker_thread
    from config import config
    if not getattr(config, "DURABLE_SCHEDULER_ENABLED", False):
        return
        
    with _startup_lock:
        if _worker_instance is not None or _worker_thread is not None:
            return  # Already started
            
        _worker_instance = DurableSchedulerWorker(interval_s=2.0)
        # Write the initial liveness ping SYNCHRONOUSLY in the main thread so
        # /api/health immediately returns FRESH after startup, before any tick
        # of the daemon thread executes (eliminates the startup race condition).
        _worker_instance._ping_liveness()
        _worker_thread = threading.Thread(target=_worker_instance.start, daemon=True, name="durable-scheduler")
        _worker_thread.start()

def stop_scheduler(timeout_s: float = 5.0):
    global _worker_instance, _worker_thread
    with _startup_lock:
        if _worker_instance is not None:
            _worker_instance.stop()
            if _worker_thread and _worker_thread.is_alive():
                _worker_thread.join(timeout=timeout_s)
            _worker_instance = None
            _worker_thread = None
