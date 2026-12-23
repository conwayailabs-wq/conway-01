"""Phase 3/4 status endpoints — health, version, autonomy telemetry, wallet capability.

Lazy imports (import-outside-toplevel) are intentional throughout this module
to avoid pulling heavy dependencies (solana-py, solders, spl) at module load
time and to prevent circular imports with agent_core.
"""
# pylint: disable=import-outside-toplevel

import logging
import os
import time

_log = logging.getLogger("routes_status")
_LAST_WARN_TS: dict[str, float] = {}


def _warn_rl(key: str, msg: str, exc: Exception, interval_s: float = 60.0) -> None:
    now = time.time()
    if now - _LAST_WARN_TS.get(key, 0.0) >= interval_s:
        _LAST_WARN_TS[key] = now
        _log.warning("%s (%s)", msg, type(exc).__name__)

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse
from chain.readiness import build_devnet_readiness
from chain.rpc import check_rpc_health
from config import config
from database import get_agent_state, log_audit
from security.network import redact_rpc_url
from models import AgentStatusResponse
from wallet import agent_wallet

router = APIRouter()


def autonomy_stale_after_s() -> float:
    """Dynamic autonomy staleness window accounting for local LLM inference time.

    The window covers interval + warmup + max_steps * step_timeout, floored at 180.0s.
    Can be overridden explicitly by AUTONOMY_STALE_AFTER_SEC.
    """
    import math

    override = os.environ.get("AUTONOMY_STALE_AFTER_SEC", "").strip()
    if override:
        try:
            val = float(override)
            if not math.isnan(val) and not math.isinf(val) and val > 0:
                return val
        except (ValueError, TypeError) as exc:
            _log.debug("status: invalid AUTONOMY_STALE_AFTER_SEC %r: %s", override, exc)

    try:
        interval = float(getattr(config, "AUTONOMY_INTERVAL_SECONDS", 60.0))
    except (ValueError, TypeError):
        interval = 60.0

    def _safe_float(env_var: str, default: float) -> float:
        val_str = os.environ.get(env_var, "").strip()
        if not val_str:
            return default
        try:
            v = float(val_str)
            if not math.isnan(v) and not math.isinf(v) and v > 0:
                return v
        except (ValueError, TypeError) as exc:
            _log.debug("status: invalid env float %s=%r: %s", env_var, val_str, exc)
        return default

    warmup = _safe_float("OLLAMA_WARMUP_TIMEOUT_SEC", 120.0)
    step_timeout = _safe_float("AGENT_STEP_TIMEOUT_SEC", 30.0)
    window = interval + warmup + 5.0 * step_timeout
    return max(180.0, window)


@router.api_route("/api/health", methods=["GET", "HEAD"])
def healthcheck():
    state: Dict[str, Any] = {"status": "BUSY"}
    try:
        import os as _os_st, sqlite3 as _sq_st
        if not _os_st.getenv("DATABASE_URL"):
            from database import get_db_file as _get_db_file_st
            _rc_st = _sq_st.connect(f"file:{_get_db_file_st()}?mode=ro", uri=True, timeout=2.0)
            _rc_st.row_factory = _sq_st.Row
            try:
                _rc_st.execute("PRAGMA busy_timeout=1500")
                _srow = None
                try:
                    _srow = _rc_st.execute("SELECT status FROM agents WHERE is_default = 1 LIMIT 1").fetchone()
                except _sq_st.OperationalError as exc:
                    _log.debug("healthcheck default agent query skipped: %s", exc)
                if _srow is None:
                    try:
                        _srow = _rc_st.execute("SELECT status FROM agent_state ORDER BY id DESC LIMIT 1").fetchone()
                    except _sq_st.OperationalError as exc:
                        _log.debug("healthcheck agent_state query skipped: %s", exc)
                if _srow is not None:
                    state = {"status": _srow["status"] or "UNKNOWN"}
                else:
                    state = get_agent_state()
            finally:
                _rc_st.close()
        else:
            state = get_agent_state()
    except Exception:
        state = {"status": "BUSY"}

    # ── Scheduler liveness (fail-open: never crashes the health endpoint) ──
    scheduler_health = {"state": "UNKNOWN", "last_ping_at": None, "age_s": None, "expected_active": False}
    try:
        from agent_core.scheduler_liveness import read_liveness_ping
        scheduler_health = read_liveness_ping()
        scheduler_health["expected_active"] = getattr(config, "DURABLE_SCHEDULER_ENABLED", False)
    except Exception as exc:
        _warn_rl("scheduler_liveness", "Scheduler liveness probe failed", exc)

    # ── AutonomyLoop liveness — read last_cycle_at from autonomy_kv ──
    autonomy_health = {"state": "UNKNOWN", "last_cycle_at": None, "age_s": None, "expected_active": False}
    try:
        from agent_core.autonomy_loop import _autonomy_gate_enabled
        autonomy_expected = _autonomy_gate_enabled()
        
        import os as _os, sqlite3 as _sqlite3
        _db_url = _os.getenv("DATABASE_URL")
        if _db_url:
            from database import get_db as _get_db
            with _get_db() as _conn:
                _row = _conn.execute(
                    "SELECT value FROM autonomy_kv WHERE key = 'last_cycle'",
                ).fetchone()
        else:
            # Fast fail-open read-only probe (2s timeout) so /api/health never stalls
            # behind a 30s SQLite busy_timeout during heavy writer contention.
            from database import get_db_file as _get_db_file
            _rc = _sqlite3.connect(f"file:{_get_db_file()}?mode=ro", uri=True, timeout=2.0)
            _rc.row_factory = _sqlite3.Row
            try:
                _rc.execute("PRAGMA busy_timeout=1500")
                _row = _rc.execute(
                    "SELECT value FROM autonomy_kv WHERE key = 'last_cycle'",
                ).fetchone()
            finally:
                _rc.close()
        if _row:
            import json
            import math as _math
            _data = json.loads(_row["value"])
            _last = float(_data.get("at", 0.0))
            if _math.isfinite(_last) and _last > 0:
                _age = time.time() - _last
                _stale_limit = autonomy_stale_after_s()
                if bool(_data.get("idle")):
                    # Idle-by-gate (e.g. mainnet gate blocked by config) is an
                    # intentional, persisted state — not a hung loop. Report it
                    # as IDLE so the watchdog does not restart the HTTP server
                    # in a loop (a restart cannot open a config gate).
                    autonomy_health = {
                        "state": "IDLE",
                        "idle_reason": str(_data.get("reason") or "")[:240],
                        "last_cycle_at": _last,
                        "age_s": round(_age, 2),
                        "expected_active": autonomy_expected,
                    }
                else:
                    autonomy_health = {
                        "state": "FRESH" if _age <= _stale_limit else "STALE",
                        "last_cycle_at": _last,
                        "age_s": round(_age, 2),
                        "expected_active": autonomy_expected
                    }
        else:
            autonomy_health = {"state": "NOT_STARTED", "last_cycle_at": None, "age_s": None, "expected_active": autonomy_expected}
    except Exception as exc:
        _warn_rl("scheduler_liveness", "Scheduler liveness probe failed", exc)

    # ── Telegram bot heartbeat — read telegram_bot_heartbeat from autonomy_kv ──
    telegram_bot_health = {"state": "UNKNOWN", "last_heartbeat_at": None, "age_s": None}
    try:
        import json as _tg_json, math as _tg_math, os as _tg_os, sqlite3 as _tg_sqlite3
        _tg_row = None
        if _tg_os.getenv("DATABASE_URL"):
            from database import get_db as _get_db_tg
            with _get_db_tg() as _conn_tg:
                _tg_row = _conn_tg.execute(
                    "SELECT value FROM autonomy_kv WHERE key = 'telegram_bot_heartbeat'"
                ).fetchone()
        else:
            from database import get_db_file as _get_db_file_tg
            _rc_tg = _tg_sqlite3.connect(f"file:{_get_db_file_tg()}?mode=ro", uri=True, timeout=2.0)
            _rc_tg.row_factory = _tg_sqlite3.Row
            try:
                _rc_tg.execute("PRAGMA busy_timeout=1500")
                _tg_row = _rc_tg.execute(
                    "SELECT value FROM autonomy_kv WHERE key = 'telegram_bot_heartbeat'"
                ).fetchone()
            finally:
                _rc_tg.close()
        if _tg_row:
            _tg_data = _tg_json.loads(_tg_row["value"])
            _tg_last = float(_tg_data.get("at", 0.0))
            if _tg_math.isfinite(_tg_last) and _tg_last > 0:
                _tg_age = time.time() - _tg_last
                telegram_bot_health = {
                    "state": "FRESH" if _tg_age <= 120.0 else "STALE",
                    "status": str(_tg_data.get("status") or "OK"),
                    "last_heartbeat_at": _tg_last,
                    "age_s": round(_tg_age, 2),
                }
        else:
            telegram_bot_health = {"state": "NOT_STARTED", "last_heartbeat_at": None, "age_s": None}
    except Exception as exc:
        _warn_rl("telegram_bot_health", "Telegram bot heartbeat probe failed", exc)

    return {
        "ok": True,
        "service": "conway-solana-agent",
        "version": config.APP_VERSION,
        "mode": "mainnet-autonomous" if getattr(config, "MAINNET_AUTOMATON_MODE", False) else ("mock-devnet-sim" if config.SIMULATION_MODE else "devnet-real"),
        "network": config.NETWORK,
        "agent_status": state.get("status", "UNKNOWN"),
        "human_approval_required": config.REQUIRE_HUMAN_APPROVAL,
        "auth_required": config.REQUIRE_OPERATOR_AUTH,
        "mainnet_blocked": not getattr(config, "MAINNET_AUTOMATON_MODE", False),
        "broadcast_enabled": config.ALLOW_ONCHAIN_BROADCAST,
        "phase": "mainnet-autonomous" if getattr(config, "MAINNET_AUTOMATON_MODE", False) else "devnet-prep",
        # Sub-system liveness — three independent dimensions:
        # scheduler_health.state: NOT_STARTED | FRESH | STALE | UNKNOWN
        #   NOT_STARTED is NOT a failure: scheduler not yet enabled.
        # autonomy_health.state: NOT_STARTED | FRESH | STALE | UNKNOWN
        "scheduler_health": scheduler_health,
        "autonomy_health": autonomy_health,
        "telegram_bot_health": telegram_bot_health,
    }


@router.get("/api/health/db")
def db_healthcheck():
    """Verifica integridade e locks do banco de dados."""
    try:
        from database import get_db

        with get_db() as conn:
            try:
                conn.execute("PRAGMA busy_timeout=1500")
            except Exception as pragma_exc:
                _log.debug("db_healthcheck pragma skipped: %s", pragma_exc)
            result = conn.execute("PRAGMA integrity_check").fetchone()
        if result and result[0] == "ok":
            return {"status": "ok", "backend": "sqlite"}
        return JSONResponse(status_code=503, content={"status": "error", "details": "integrity check failed"})
    except Exception as e:
        # M4: the exception text (paths, driver detail) stays in the server log.
        _log.warning("db health check failed: %s", e)
        return JSONResponse(status_code=503, content={"status": "error", "details": "database unavailable"})


@router.get("/api/version")
def version_info():
    git_commit = "unknown"
    try:
        # HOTFIX: gate de processo MOCK — bloqueia subprocess em MOCK mode.
        # O watchdog chama /api/version para verify_deployed_version() a cada
        # restart, e essa chamada spawnava git (PowerShell visível) mesmo em
        # MOCK. Com o gate, MOCK retorna "unknown" sem spawnar nenhum processo.
        from agent_core.process_gate import assert_process_allowed
        _blocked = assert_process_allowed(
            tool_name="git_rev_parse",
            caller="api.routes_status.version_info",
            command_class="subprocess",
        )
        if _blocked is None:
            import subprocess
            git_commit = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).strip()
        # else: MOCK_BLOCKED — git_commit stays "unknown", no process spawned
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    deployed_commit = git_commit
    try:
        from pathlib import Path
        commit_file = Path("data/deployed_commit.txt")
        if commit_file.exists():
            deployed_commit = commit_file.read_text(encoding="utf-8").strip()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    return {
        "name": "Conway Solana Agent",
        "version": config.APP_VERSION,
        "git_commit": git_commit,
        "deployed_commit": deployed_commit,
        "solana_first": True,
        "independent_project": True,
        "simulation_mode": config.SIMULATION_MODE,
        "network": config.NETWORK,
        "capabilities": [
            "task_planning",
            "mock_solana_wallet",
            "human_approval_queue",
            "spend_guardrails",
            "hash_chained_audit_logs",
            "audit_chain_verification",
            "standard_demo_runner",
            "operator_auth",
            "mainnet_blocked",
            "devnet_rpc_probe",
            "devnet_readiness_checklist",
            "economy_mock_loop",
            "owner_profit_withdrawal",
        ],
    }


@router.get("/api/rpc/health")
def rpc_health():
    """Read-only probe of configured Solana RPC with latency and 429 histogram. Never broadcasts."""
    import time as _time
    from agent_core.onchain_telemetry import get_rpc_telemetry_histogram

    t0 = _time.perf_counter()
    report = check_rpc_health(config.SOLANA_RPC_URL)
    probe_latency_ms = round((_time.perf_counter() - t0) * 1000.0, 2)
    log_audit(
        "DEVNET_RPC_PROBE",
        "INFO" if report.get("reachable") else "WARN",
        f"RPC probe: reachable={report.get('reachable')}, rpc={redact_rpc_url(config.SOLANA_RPC_URL)}",
        details={
            "reachable": report.get("reachable"),
            "rpc_url": redact_rpc_url(config.SOLANA_RPC_URL),
            "mode": report.get("mode"),
            "probe_latency_ms": probe_latency_ms,
        },
    )
    return {
        **report,
        "rpc_url": redact_rpc_url(report.get("rpc_url") or ""),
        "probe_latency_ms": probe_latency_ms,
        "multi_rpc_histogram": get_rpc_telemetry_histogram(),
    }


@router.get("/api/devnet/readiness")
def devnet_readiness():
    """CEO gate: shows what is ready before any real Devnet broadcast."""
    report = build_devnet_readiness(probe_rpc=True)
    log_audit(
        "DEVNET_READINESS_CHECK",
        "INFO",
        f"Devnet readiness check: blocking_failures={report.get('blocking_failures', [])}",
        details={
            "ready_for_local_mock": report.get("ready_for_local_mock"),
            "go_for_devnet_broadcast": report.get("go_for_devnet_broadcast"),
            "go_for_mainnet": report.get("go_for_mainnet"),
            "blocking_failures": report.get("blocking_failures"),
            "optional_failures": report.get("optional_failures"),
        },
    )
    return report


@router.get("/api/status", response_model=AgentStatusResponse)
def get_status():
    state = get_agent_state()
    pubkey = agent_wallet.get_public_address()
    sol_bal, usdc_bal = agent_wallet.get_balances()

    return AgentStatusResponse(
        agent_name=config.AGENT_NAME,
        status=state.get("status", "ALIVE"),
        energy=state.get("energy", 100.0),
        sol_balance=sol_bal,
        usdc_balance=usdc_bal,
        total_spent=state.get("total_spent", 0.0),
        compute_spent=state.get("compute_spent", 0.0),
        transfer_spent=state.get("transfer_spent", 0.0),
        gas_spent=state.get("gas_spent", 0.0),
        total_revenue=state.get("total_revenue", 0.0),
        total_margin=float(state.get("total_margin") or 0.0),
        bucket_operational=float(state.get("bucket_operational") or 0.0),
        bucket_reserve=float(state.get("bucket_reserve") or 0.0),
        bucket_owner_profit=float(state.get("bucket_owner_profit") or 0.0),
        total_owner_withdrawn=float(state.get("total_owner_withdrawn") or 0.0),
        public_key=pubkey,
        is_paused=bool(state.get("is_paused", 0)),
        is_killed=bool(state.get("is_killed", 0)),
        simulation_mode=config.SIMULATION_MODE,
        daily_limit_usd=config.DAILY_LIMIT_USD,
        hourly_limit_usd=config.HOURLY_LIMIT_USD,
        per_tx_limit_usd=config.PER_TX_LIMIT_USD,
    )


@router.get("/api/network/status")
def get_network_status():
    net = (config.NETWORK or "").lower()
    rpc = (config.SOLANA_RPC_URL or "").lower()
    if "mainnet" in net or "mainnet" in rpc:
        cluster = "mainnet"
    elif "devnet" in net or "devnet" in rpc:
        cluster = "devnet"
    else:
        cluster = "unknown"
    return {
        "cluster": cluster,
        "rpc": redact_rpc_url(config.SOLANA_RPC_URL),
        "network": config.NETWORK,
        "mainnet_mode": bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)),
        "last_successful_poll": time.time(),
        "data_age_seconds": 0
    }


try:
    from solana.rpc.async_api import AsyncClient
    from solana.rpc.commitment import Confirmed
    from solana.rpc.models import TokenAccountOpts
    from solders.pubkey import Pubkey
except ImportError:
    AsyncClient = None
    Confirmed = None
    Pubkey = None
    TokenAccountOpts = None

@router.get("/api/autonomy/status")
def autonomy_status():
    """Phase 35 telemetry: continuous autonomy loop state (read-only, no secrets)."""
    import json

    from agent_core.autonomy_loop import get_active_loop
    from database import (
        autonomy_kv_get,
        count_unconsumed_wake_events,
        get_last_wake_event,
    )

    loop = get_active_loop()
    runtime = loop.status_snapshot() if loop is not None else {
        "initialized": False,
        "running": False,
    }

    live_balance = None
    raw = autonomy_kv_get("live_balance")
    if raw:
        try:
            live_balance = json.loads(raw)
        except Exception:
            live_balance = None

    last_cycle_kv = None
    raw = autonomy_kv_get("last_cycle")
    if raw:
        try:
            last_cycle_kv = json.loads(raw)
        except Exception:
            last_cycle_kv = None

    return {
        "enabled": bool(config.AUTONOMY_ENABLED),
        "kill_switch": bool(config.DEVNET_AUTONOMY_ENABLED),
        "network": config.NETWORK,
        "simulation_mode": config.SIMULATION_MODE,
        "broadcast_enabled": bool(config.ALLOW_ONCHAIN_BROADCAST),
        "human_approval_required": config.REQUIRE_HUMAN_APPROVAL,
        "config": {
            "interval_seconds": config.AUTONOMY_INTERVAL_SECONDS,
            "max_turns_per_wake": config.AUTONOMY_MAX_TURNS_PER_WAKE,
            "max_consecutive_errors": config.AUTONOMY_MAX_CONSECUTIVE_ERRORS,
            "task_type": config.AUTONOMY_TASK_TYPE,
            "tick_budget_usd": config.AUTONOMY_TICK_BUDGET_USD,
        },
        "runtime": runtime,
        "live_balance": live_balance,
        "last_cycle_kv": last_cycle_kv,
        "wake": {
            "pending": count_unconsumed_wake_events(),
            "last_event": get_last_wake_event(),
        },
    }
@router.get("/api/wallet/capability")
async def get_wallet_capability():
    if AsyncClient is None:
        raise HTTPException(status_code=503, detail="solana-py/solders packages missing")

    # 1. Get public address from the real finance adapter (works on both devnet and mainnet)
    try:
        from finance import get_finance_adapter
        adapter = get_finance_adapter()
        km = getattr(adapter, "key_manager", None)
        if km is None:
            # Mock-ledger backend has no on-chain signer attached; fall back
            # to the devnet ephemeral KMS so the capability probe can still
            # resolve the agent address and real on-chain balances instead of
            # returning a spurious 503 (mock_ledger + real RPC is the
            # documented devnet capability posture).
            from security.kms import DevnetEphemeralKeyManager
            km = DevnetEphemeralKeyManager()
        pubkey_str = km.get_public_key()
    except Exception as e:
        # M4: the exception text (key paths, KMS detail) stays in the server log.
        import logging; logging.getLogger("conway_api").warning("wallet capability key manager error: %s", e)
        raise HTTPException(status_code=503, detail="Key manager error") from None

    # Network posture resolved by the SINGLE source of truth (config.IS_MAINNET →
    # security.network.is_mainnet). Audit fix 2026-09-14: this block used to
    # re-implement the check and hardcode both mints, which is exactly how the
    # devnet mint leaked into a Mainnet deployment.
    is_mainnet = config.IS_MAINNET

    # Use the USDC mint that actually exists on the configured network
    usdc_mint_addr = config.USDC_MINT

    pubkey = Pubkey.from_string(pubkey_str)
    mint = Pubkey.from_string(usdc_mint_addr)

    # Real asynchronous queries
    async with AsyncClient(config.SOLANA_RPC_URL, commitment=Confirmed) as client:
        try:
            # SOL Balance
            sol_info = await client.get_account_info(pubkey)
            sol_bal = 0.0
            if sol_info and sol_info.value:
                sol_bal = sol_info.value.lamports / 1e9

            # USDC Balance
            token_accounts_resp = await client.get_token_accounts_by_owner(pubkey, TokenAccountOpts(mint=mint))
            usdc_bal = 0.0
            if token_accounts_resp and token_accounts_resp.value:
                for ta in token_accounts_resp.value:
                    bal_resp = await client.get_token_account_balance(ta.pubkey)
                    if bal_resp and bal_resp.value and bal_resp.value.ui_amount:
                        usdc_bal += bal_resp.value.ui_amount

        except Exception as e:
            # M4: httpx errors carry the RPC URL (provider api-key); log redacted only.
            import logging; logging.getLogger("conway_api").warning(
                "wallet capability RPC error (%s): %s", redact_rpc_url(config.SOLANA_RPC_URL), type(e).__name__)
            raise HTTPException(
                status_code=503,
                detail=f"{'Mainnet' if is_mainnet else 'Devnet'} RPC Error",
            ) from None

    # Autonomous spending status
    is_automaton = bool(getattr(config, "MAINNET_AUTOMATON_MODE", False))
    _auto_exec = config.DEVNET_AUTONOMOUS_EXECUTION or is_automaton
    _human = config.REQUIRE_HUMAN_APPROVAL
    if _auto_exec and _human:
        autonomous_status = "QUARANTINE"
    elif _auto_exec and not _human:
        autonomous_status = "ACTIVE"
    else:
        autonomous_status = "BLOCKED"

    _remote_signer = bool(getattr(config, "REMOTE_SIGNER_ENABLED", False) and getattr(config, "REMOTE_SIGNER_URL", ""))

    return {
        "network": config.NETWORK,
        "address": pubkey_str,
        "sol_balance_real": round(sol_bal, 6),
        "usdc_balance_real": round(usdc_bal, 4),
        "simulation_mode": config.SIMULATION_MODE,
        "broadcast": "ACTIVE" if config.ALLOW_ONCHAIN_BROADCAST else "BLOCKED",
        "mainnet": "ACTIVE" if is_mainnet else "BLOCKED",
        "autonomous_spending": autonomous_status,
        "human_approval_required": config.REQUIRE_HUMAN_APPROVAL,
        "signing_mode": "Remote Signer" if _remote_signer else "Local / Guarded",
        "quarantine_usdc": config.AUTONOMOUS_QUARANTINE_USDC,
        "turn_transfer_limit": config.AUTONOMOUS_TURN_TRANSFER_LIMIT,
        "autonomous_mode": "QUARANTINE" if (_auto_exec and _human) else ("ACTIVE" if _auto_exec else "OFF"),
        "mock_ledger": "ACTIVE" if config.FINANCE_BACKEND == "mock_ledger" else "DISABLED"
    }


@router.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    """Prometheus text exposition endpoint (loopback :8000 only; blocked on public gateway)."""
    from monitoring.prometheus import export_prometheus_metrics

    payload, media_type = export_prometheus_metrics()
    return Response(content=payload, media_type=media_type)

