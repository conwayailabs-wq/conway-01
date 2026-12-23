import enum
import html
import json
import logging
import time
import uuid
from typing import Dict, Any, Callable, Optional

from config import config
from database import get_db

logger = logging.getLogger(__name__)

# --- Recurring job intervals (seconds) ---
_RECURRING_INTERVALS: Dict[str, float] = {
    "DAILY_SYSTEM_REPORT":  24 * 3600,   # 24h
    "STRESS_TEST_SUITE":    7 * 24 * 3600,  # weekly
    "AGENT_SELF_SYNC":      3600,         # 1h
    "AUTO_LEARN_CYCLE":     6 * 3600,     # 6h
    "CITY_HEALTH_MONITOR":  5 * 60,       # 5 min — read-only city state diff
    "TELEGRAM_DAILY_BOLETIM": 24 * 3600,  # 24h — boletim da cidade soberana
    "DB_ONLINE_BACKUP":     24 * 3600,    # 24h — backup online SQLite com integrity_check
}
_ALLOWED_STRESS_TEST_IDS = frozenset({"all", "1", "2", "3", "4", "5"})


def _schedule_next_run(job_type: str, payload: Dict[str, Any]) -> None:
    """
    Re-queue a recurring job for its next interval using a time-based idempotency key.
    Safe to call multiple times — the idempotency key ensures only one job is created.
    Silently skips if job_type has no configured interval.
    """
    interval_s = _RECURRING_INTERVALS.get(job_type)
    if not interval_s:
        return
    next_run_at = time.time() + interval_s
    # Bucket-key: rounds to nearest interval slot → survives retries
    slot = int(next_run_at // interval_s)
    idempotency_key = f"{job_type.lower().replace('_', '-')}-slot-{slot}"
    try:
        from agent_core.scheduler_repo import create_job
        job_id = create_job(
            agent_id="conway-01",
            job_type=job_type,
            payload=payload,
            next_run_at=next_run_at,
            idempotency_key=idempotency_key,
            max_attempts=3,
        )
        if job_id:
            logger.info("Recurring job scheduled: %s → %s (in %.0fs)", job_type, job_id, interval_s)
        # None = already queued for this slot (idempotent)
    except Exception as exc:
        logger.warning("_schedule_next_run failed for %s: %s", job_type, exc)

class JobResultStatus(enum.Enum):
    SUCCESS = "SUCCESS"
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    TERMINAL_FAILURE = "TERMINAL_FAILURE"
    UNKNOWN_RECOVERY = "UNKNOWN_RECOVERY"
    REPLAY_PREVENTED = "REPLAY_PREVENTED"

class JobResult:
    def __init__(self, status: JobResultStatus, message: str = "", details: Optional[Dict[str, Any]] = None):
        self.status = status
        self.message = message
        self.details = details or {}

_HANDLERS: Dict[str, Callable[[Dict[str, Any]], JobResult]] = {}

def register_handler(job_type: str):
    """
    Decorator to explicitly allowlist and register a deterministic job handler.
    Payload dynamic execution is not allowed.
    """
    def decorator(func: Callable[[Dict[str, Any]], JobResult]):
        _HANDLERS[job_type] = func
        return func
    return decorator

def execute_job(job_type: str, payload: Dict[str, Any]) -> JobResult:
    """
    Finds the registered handler for the job type and executes it.
    Version validation ensures payloads match the handler schema.
    """
    if job_type not in _HANDLERS:
        return JobResult(JobResultStatus.TERMINAL_FAILURE, f"Unknown job_type: {job_type}")
    if not isinstance(payload, dict):
        return JobResult(JobResultStatus.TERMINAL_FAILURE, "Invalid job payload: expected dict")
    
    version = payload.get("payload_version", 1)
    if version != 1:
        return JobResult(JobResultStatus.TERMINAL_FAILURE, f"Unsupported payload version: {version}")
        
    try:
        return _HANDLERS[job_type](payload)
    except Exception as exc:
        logger.exception("Unhandled exception executing job_type %s: %s", job_type, exc)
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, str(exc))

# ---- REAL domain handlers ----

_PRODUCTION_RUNNERS: Dict[tuple, Any] = {}


@register_handler("CYCLE_AUTONOMOUS_EXECUTION")
def handle_cycle_autonomous_execution(payload: Dict[str, Any]) -> JobResult:
    """
    Adapter for the autonomous cognitive production cycle.
    Executes ProductionRunner.run_cycle under governed survival and budget invariants.
    Does NOT call signer or broadcast directly.
    """
    agent_id = str(payload.get("agent_id") or "conway-01")
    try:
        from agent_core.production_runner import ProductionRunner
        from agent_core.production_config import ProductionConfig
        from agent_core.autonomy_loop import config_db_path
        from agent_core.context import TurnFinalStatus

        db_p = config_db_path()
        key = (agent_id, db_p)
        runner = _PRODUCTION_RUNNERS.get(key)
        if runner is None:
            runner = ProductionRunner(
                config=ProductionConfig(db_path=db_p),
                agent_id=agent_id,
            )
            _PRODUCTION_RUNNERS[key] = runner
        prod = runner.run_cycle()

        try:
            from database import autonomy_kv_set
            autonomy_kv_set(
                "last_cycle",
                json.dumps({
                    "cycle": prod.cycle_number,
                    "triggered_by": "durable_scheduler",
                    "task_id": prod.task_id,
                    "tier": prod.tier,
                    "skipped": bool(prod.skipped),
                    "final_status": prod.report.final_status.value if prod.report else ("SKIPPED" if prod.skipped else "OK"),
                    "at": time.time(),
                }),
            )
        except Exception:
            pass

        if prod.skipped:
            return JobResult(
                JobResultStatus.SUCCESS,
                f"Cycle skipped: {prod.skip_reason}",
                details={"skipped": True, "skip_reason": prod.skip_reason, "cycle_number": prod.cycle_number},
            )

        if prod.report:
            status_val = prod.report.final_status.value
            if prod.report.final_status in (TurnFinalStatus.FAILED, TurnFinalStatus.CIRCUIT_BROKEN):
                term_reason = getattr(prod.report, "termination_reason", "") or status_val
                return JobResult(
                    JobResultStatus.RETRYABLE_FAILURE,
                    f"Cycle execution finished with error: {term_reason}",
                    details={"final_status": status_val, "cycle_number": prod.cycle_number},
                )


        return JobResult(
            JobResultStatus.SUCCESS,
            f"Cycle {prod.cycle_number} completed successfully",
            details={"cycle_number": prod.cycle_number, "task_id": prod.task_id},
        )
    except Exception as exc:
        logger.exception("Cycle execution failed: %s", exc)
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Cycle execution error: {exc}")

@register_handler("PROCESS_PROPOSAL")
def handle_process_proposal(payload: Dict[str, Any]) -> JobResult:
    """
    Adapter for individual trade proposal execution.
    Inspects proposal in trade_proposals table and dispatches execution if READY.
    """
    proposal_id = payload.get("proposal_id")
    if not proposal_id:
        return JobResult(JobResultStatus.TERMINAL_FAILURE, "Missing proposal_id")

    proposal_id_str = str(proposal_id)
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM trade_proposals WHERE id = ?",
            (proposal_id_str,)
        ).fetchone()

    if not row:
        return JobResult(JobResultStatus.TERMINAL_FAILURE, f"Proposal not found: {proposal_id_str}")

    proposal = dict(row)
    status = proposal.get("status")

    if status in ("EXECUTED", "SUBMITTED"):
        return JobResult(JobResultStatus.REPLAY_PREVENTED, f"Proposal {proposal_id_str} already in state {status}")

    if status in ("REJECTED", "FAILED", "QUARANTINED", "DEAD_TOKEN_WRITEOFF"):
        return JobResult(JobResultStatus.TERMINAL_FAILURE, f"Proposal {proposal_id_str} is in terminal status {status}")

    if status != "READY":
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Proposal {proposal_id_str} is not READY (status={status})")

    if not bool(getattr(config, "TRADING_AUTO_EXECUTE", False)):
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, "TRADING_AUTO_EXECUTE is disabled")

    from finance import get_finance_adapter
    adapter = get_finance_adapter()

    if not getattr(adapter, "is_real_money", False):
        from economic_core.trading_engine import _transition_proposal
        from database import log_audit
        try:
            updated = _transition_proposal(proposal_id_str, "EXECUTED")
            log_audit(
                "TRADE_SIMULATED",
                "INFO",
                f"[M2>5-B] Auto-executed simulated trade {proposal_id_str}",
                details={"proposal_id": proposal_id_str, "mint": proposal.get("mint"), "amount_usdc": proposal.get("amount_usdc")},
            )
            return JobResult(JobResultStatus.SUCCESS, f"Simulated trade {proposal_id_str} executed")
        except Exception as exc:
            return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Simulated trade execution failed: {exc}")

    signer = getattr(adapter, "key_manager", None)
    if signer is None:
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, "No signer available on finance adapter")

    try:
        from economic_core.trading_engine import dispatch_proposal_execution
        out = dispatch_proposal_execution(proposal, signer)
        if out.get("ok"):
            return JobResult(JobResultStatus.SUCCESS, f"Trade {proposal_id_str} executed: txid {out.get('txid')}", details=out)

        reason = str(out.get("reason") or "unknown")
        if out.get("terminal"):
            return JobResult(JobResultStatus.TERMINAL_FAILURE, f"Trade {proposal_id_str} failed terminally: {reason}")
        if out.get("outcome") == "UNKNOWN_ONCHAIN":
            return JobResult(JobResultStatus.UNKNOWN_RECOVERY, f"Trade {proposal_id_str} outcome unknown: {reason}")
        if reason == "replay_prevented":
            return JobResult(JobResultStatus.REPLAY_PREVENTED, f"Trade {proposal_id_str} replay prevented")

        return _classify_by_persisted_state(proposal_id_str, f"execution failed: {reason}")
    except Exception as exc:  # noqa: BLE001 - classified from the persisted state, never blindly retried
        logger.exception("Trade execution raised for %s", proposal_id_str)
        return _classify_by_persisted_state(proposal_id_str, f"execution exception: {exc}")


def _classify_by_persisted_state(proposal_id: str, what: str) -> JobResult:
    """Decide retry vs. unknown from the proposal's PERSISTED state, not from the
    exception text: the economic_core trade executor (behind
    dispatch_proposal_execution) claims READY -> SUBMITTED atomically before any
    quote/signer call and returns the row to READY only for failures proven to
    happen before anything was sent. So:
      READY      -> nothing was sent: RETRYABLE (the existing quarantine applies);
      SUBMITTED  -> the transaction may be on-chain: UNKNOWN_RECOVERY (never retried,
                    needs on-chain reconciliation);
      EXECUTED   -> it went through: REPLAY_PREVENTED;
      terminal   -> TERMINAL_FAILURE;
      unreadable -> UNKNOWN_RECOVERY (fail-closed: a retry could duplicate the trade)."""
    try:
        with get_db() as conn:
            row = conn.execute("SELECT status FROM trade_proposals WHERE id = ?", (proposal_id,)).fetchone()
        state = row[0] if row else None
    except Exception:  # noqa: BLE001 - unknown state is never retried
        state = None
    msg = f"Trade {proposal_id} {what} (state={state})"
    if state == "READY":
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, msg)
    if state == "EXECUTED":
        return JobResult(JobResultStatus.REPLAY_PREVENTED, msg)
    if state in ("REJECTED", "FAILED", "QUARANTINED", "DEAD_TOKEN_WRITEOFF"):
        return JobResult(JobResultStatus.TERMINAL_FAILURE, msg)
    return JobResult(JobResultStatus.UNKNOWN_RECOVERY, msg)

@register_handler("DAILY_SYSTEM_REPORT")
def handle_daily_system_report(payload: Dict[str, Any]) -> JobResult:
    """
    Autonomous daily system diagnostic & improvements briefing.
    Runs the full diagnostic, writes a Markdown report to data/reports/,
    logs the event to audit_logs, and sends a summary to the operator via Telegram.
    Safe: read-only except for the report file and the audit log entry.
    """
    try:
        import sys, os
        # Ensure project root is on path
        _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if _root not in sys.path:
            sys.path.insert(0, _root)

        from scripts.daily_system_report_and_improvements import run_diagnostic
        report_file = run_diagnostic()
        _schedule_next_run("DAILY_SYSTEM_REPORT", {"payload_version": 1})
        return JobResult(
            JobResultStatus.SUCCESS,
            f"Daily system report written: {report_file}",
            details={"report_file": report_file, "payload_version": 1},
        )
    except Exception as exc:
        logger.exception("DAILY_SYSTEM_REPORT failed: %s", exc)
        _schedule_next_run("DAILY_SYSTEM_REPORT", {"payload_version": 1})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Daily report error: {exc}")


@register_handler("STRESS_TEST_SUITE")
def handle_stress_test_suite(payload: Dict[str, Any]) -> JobResult:
    """
    Runs the 5-stage institutional stress test suite (non-destructive, offline mocks).
    test_id: 'all' | '1' | '2' | '3' | '4' | '5'
    Sends a pass/fail notification to the operator via Telegram.
    """
    test_id = str(payload.get("test_id", "all")).strip()
    if test_id not in _ALLOWED_STRESS_TEST_IDS:
        return JobResult(
            JobResultStatus.TERMINAL_FAILURE,
            f"Invalid stress test_id: {test_id[:40]}",
        )
    try:
        import subprocess, sys, os, time
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "scripts", "stress_test_suite.py")
        start = time.time()
        child_env = dict(os.environ)
        child_env["PYTHONIOENCODING"] = "utf-8"
        child_env["PYTHONUTF8"] = "1"
        result = subprocess.run(
            [sys.executable, script, "--test", test_id],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=child_env,
            timeout=120,
        )
        elapsed = round(time.time() - start, 1)
        passed = result.returncode == 0
        summary = (result.stdout or "")[-800:]  # last 800 chars

        try:
            from agent_core.notifier import send_telegram_alert
            icon = "✅" if passed else "❌"
            safe_summary = html.escape(summary[-400:])
            msg = (
                f"{icon} <b>STRESS TEST SUITE</b> — test={html.escape(test_id)}\n"
                f"⏱ {elapsed}s | RC={result.returncode}\n"
                f"<pre>{safe_summary}</pre>"
            )
            send_telegram_alert(msg, category="stress_test")
        except Exception as notify_exc:
            logger.warning("Stress test Telegram notify failed: %s", notify_exc)

        if passed:
            _schedule_next_run("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": test_id})
            return JobResult(
                JobResultStatus.SUCCESS,
                f"Stress test suite (test={test_id}) passed in {elapsed}s",
                details={"test_id": test_id, "elapsed_s": elapsed, "summary": summary},
            )
        _schedule_next_run("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": test_id})
        return JobResult(
            JobResultStatus.RETRYABLE_FAILURE,
            f"Stress test suite (test={test_id}) FAILED — RC={result.returncode}",
            details={"test_id": test_id, "elapsed_s": elapsed, "stderr": result.stderr[-400:]},
        )
    except Exception as exc:
        logger.exception("STRESS_TEST_SUITE handler failed: %s", exc)
        _schedule_next_run("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "all"})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Stress test runner error: {exc}")


@register_handler("AGENT_SELF_SYNC")
def handle_agent_self_sync(payload: Dict[str, Any]) -> JobResult:
    """
    Sincronização completa do estado do agente com o sistema.
    Detecta divergências, alertas críticos e persiste snapshot no KV.
    Notifica operador via Telegram apenas se houver alertas.
    """
    notify = bool(payload.get("notify", True))
    try:
        from agent_core.self_sync import run_self_sync
        snap = run_self_sync(notify=notify)
        try:
            from agent_core.db_maintenance import run_full_maintenance
            snap["db_maintenance"] = run_full_maintenance()
        except Exception as maint_exc:
            logger.debug("AGENT_SELF_SYNC db_maintenance note: %s", maint_exc)
        ok = snap.get("ok", False)
        alerts = snap.get("alerts", [])

        if ok:
            _schedule_next_run("AGENT_SELF_SYNC", {"payload_version": 1, "notify": notify})
            return JobResult(
                JobResultStatus.SUCCESS,
                f"Self-sync OK — {snap.get('lessons_local', {}).get('total', 0)} lições, "
                f"{len(snap.get('scheduled_jobs', {}))} job types ativos",
                details={"alerts": alerts, "elapsed_s": snap.get("elapsed_s")},
            )
        _schedule_next_run("AGENT_SELF_SYNC", {"payload_version": 1, "notify": notify})
        return JobResult(
            JobResultStatus.RETRYABLE_FAILURE,
            f"Self-sync detectou {len(alerts)} alerta(s): {alerts[0] if alerts else '?'}",
            details={"alerts": alerts},
        )
    except Exception as exc:
        logger.exception("AGENT_SELF_SYNC failed: %s", exc)
        _schedule_next_run("AGENT_SELF_SYNC", {"payload_version": 1})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Self-sync error: {exc}")


@register_handler("AUTO_LEARN_CYCLE")
def handle_auto_learn_cycle(payload: Dict[str, Any]) -> JobResult:
    """
    Ciclo de auto-aprendizado autônomo.
    Extrai lições de audit_logs e da tabela lessons do banco.
    Nunca faz rede. Nunca assina. 100% read-only do banco.
    """
    notify = bool(payload.get("notify", True))
    try:
        from agent_core.auto_learner import run_auto_learn_cycle
        report = run_auto_learn_cycle(notify=notify)
        try:
            from agent_core.cognitive.brain import cognitive_brain
            sleep_rep = cognitive_brain.consolidate_memory(max_episodes=500)
            sim_rep = cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
            report["ucbe_sleep_rules"] = sleep_rep.semantic_rules_distilled
            report["ucbe_skills_promoted"] = sleep_rep.procedural_skills_updated
            report["city_sim_agents"] = sim_rep.get("agents_simulated", 0)
        except Exception as ucbe_exc:
            logger.warning("AUTO_LEARN_CYCLE UCBE consolidation note: %s", ucbe_exc)
        committed = report.get("committed", 0)
        total = report.get("total_lessons_after", 0)
        errors = report.get("errors", [])

        if errors and committed == 0:
            _schedule_next_run("AUTO_LEARN_CYCLE", {"payload_version": 1, "notify": notify})
            return JobResult(
                JobResultStatus.RETRYABLE_FAILURE,
                f"Auto-learn cycle falhou: {errors[0]}",
                details=report,
            )
        _schedule_next_run("AUTO_LEARN_CYCLE", {"payload_version": 1, "notify": notify})
        return JobResult(
            JobResultStatus.SUCCESS,
            f"Auto-learn: +{committed} lições novas | total={total}",
            details=report,
        )
    except Exception as exc:
        logger.exception("AUTO_LEARN_CYCLE failed: %s", exc)
        _schedule_next_run("AUTO_LEARN_CYCLE", {"payload_version": 1})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"Auto-learn error: {exc}")


@register_handler("CITY_HEALTH_MONITOR")
def handle_city_health_monitor(payload: Dict[str, Any]) -> JobResult:
    """
    Sprint H — City Health Monitor (read-only audit).
    Calls build_city_state() + compute_city_state_hash() to detect when city
    state changes between runs. Writes a CITY_STATE_CHANGED audit_log entry
    when the hash differs from the last known hash stored in autonomy_kv.
    Never touches the financial system. Never modifies city data.
    Runs every 5 minutes via _RECURRING_INTERVALS.
    """
    try:
        import sys, os
        _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if _root not in sys.path:
            sys.path.insert(0, _root)

        from api.routes_city import build_city_state, compute_city_state_hash, quantize_city_state
        from database import log_audit, autonomy_kv_get, autonomy_kv_set

        state = build_city_state()
        current_hash = compute_city_state_hash(state)
        quantized = quantize_city_state(state)
        occupancy_bitmask = quantized.get("occupancy_bitmask", 0)
        metrics_q = quantized.get("metrics_quantized", {})

        last_hash = autonomy_kv_get("city_state_hash_last") or ""

        changed = current_hash != last_hash

        if changed:
            log_audit(
                "CITY_STATE_CHANGED",
                "INFO",
                f"[CITY-MONITOR] City state hash changed: {last_hash or 'none'} → {current_hash}",
                details={
                    "hash_prev": last_hash or None,
                    "hash_curr": current_hash,
                    "occupancy_bitmask": occupancy_bitmask,
                    "occupancy_bitmask_prev": autonomy_kv_get("city_occupancy_bitmask_last") or None,
                    "passports": metrics_q.get("passports"),
                    "x402_orders": metrics_q.get("x402_orders"),
                    "plots_sold": metrics_q.get("plots_sold"),
                },
            )
            autonomy_kv_set("city_state_hash_last", current_hash)
            autonomy_kv_set("city_occupancy_bitmask_last", str(occupancy_bitmask))

        _schedule_next_run("CITY_HEALTH_MONITOR", {"payload_version": 1})

        status_msg = (
            f"City state CHANGED: {last_hash or 'init'} → {current_hash} "
            f"(occ=0b{occupancy_bitmask:012b})"
            if changed
            else f"City state unchanged: hash={current_hash}"
        )
        return JobResult(
            JobResultStatus.SUCCESS,
            status_msg,
            details={
                "hash": current_hash,
                "changed": changed,
                "occupancy_bitmask": occupancy_bitmask,
                "passports": metrics_q.get("passports"),
                "x402_orders": metrics_q.get("x402_orders"),
            },
        )
    except Exception as exc:
        logger.exception("CITY_HEALTH_MONITOR failed: %s", exc)
        _schedule_next_run("CITY_HEALTH_MONITOR", {"payload_version": 1})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, f"City health monitor error: {exc}")


@register_handler("TEST_CONTROL_PLANE")
def handle_test_control_plane(payload: Dict[str, Any]) -> JobResult:
    """
    Non-financial job for testing   runtime integration.
    """
    if payload.get("crash"):
        raise RuntimeError("simulated crash")
    if payload.get("fail"):
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, "simulated fail")
    if payload.get("dead"):
        return JobResult(JobResultStatus.TERMINAL_FAILURE, "simulated dead")
    if payload.get("unknown"):
        return JobResult(JobResultStatus.UNKNOWN_RECOVERY, "simulated unknown")
        
    return JobResult(JobResultStatus.SUCCESS, payload.get("echo", "ok"))


# ─────────────────────────────────────────────────────────────────
# TELEGRAM_DAILY_BOLETIM — envia boletim diário da cidade soberana
# Intervalo: 24h (configurado em _RECURRING_INTERVALS acima)
# ─────────────────────────────────────────────────────────────────
@register_handler("TELEGRAM_DAILY_BOLETIM")
def handle_telegram_daily_boletim(payload: Dict[str, Any]) -> JobResult:
    """Gera e envia o boletim diário da Conway Sovereign City para o grupo Telegram."""
    try:
        from skills.community.telegram_bot import broadcast_daily_boletim
        ok = broadcast_daily_boletim()
        _schedule_next_run("TELEGRAM_DAILY_BOLETIM", {"payload_version": 1})
        if ok:
            return JobResult(JobResultStatus.SUCCESS, "Boletim diário enviado ao Telegram")
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, "Telegram disabled ou credenciais ausentes")
    except Exception as exc:
        logger.exception("TELEGRAM_DAILY_BOLETIM failed: %s", exc)
        _schedule_next_run("TELEGRAM_DAILY_BOLETIM", {"payload_version": 1})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, str(exc))


@register_handler("DB_ONLINE_BACKUP")
def handle_db_online_backup(payload: Dict[str, Any]) -> JobResult:
    """Run verified SQLite online backup with integrity check and 14-snapshot retention."""
    try:
        from pathlib import Path
        from config import config as _cfg
        from scripts.backup_restore import backup_db

        db_path = Path(str(getattr(_cfg, "DB_PATH", "") or "data/conway_agent.db"))
        backup_dir = db_path.parent.parent / "backups"
        report = backup_db(db_path=str(db_path), out_dir=str(backup_dir), label="scheduled_daily")
        if not report.get("ok"):
            raise RuntimeError(report.get("error") or "backup failed verification")
        dest = Path(report["backup"])

        snaps = sorted(backup_dir.glob("conway_agent_*scheduled_daily*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in snaps[14:]:
            for suffix in ("", ".manifest.json", "-wal", "-shm"):
                Path(str(stale) + suffix).unlink(missing_ok=True)
            stale.with_suffix(".manifest.json").unlink(missing_ok=True)

        _schedule_next_run("DB_ONLINE_BACKUP", {"payload_version": 1})
        return JobResult(JobResultStatus.SUCCESS, f"Verified SQLite backup: {dest.name}", {"backup_path": str(dest)})
    except Exception as exc:
        logger.exception("DB_ONLINE_BACKUP failed: %s", exc)
        _schedule_next_run("DB_ONLINE_BACKUP", {"payload_version": 1})
        return JobResult(JobResultStatus.RETRYABLE_FAILURE, str(exc))
