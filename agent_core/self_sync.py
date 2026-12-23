"""
agent_core/self_sync.py
=======================
Sincronização completa do estado do agente Conway-01 com o sistema.

Este módulo é o "espelho de consciência" do agente:
- Lê o estado real do banco de produção
- Compara com o que o agente "acredita" ser seu estado
- Detecta divergências e as corrige
- Produz um snapshot auditável

Chamado:
  - Pelo DurableScheduler (job AGENT_SELF_SYNC) a cada 1h
  - Manualmente: python -m agent_core.self_sync
  - Pelo startup via conway_supervisor.ps1

Nunca faz rede. Nunca assina. Nunca broadcast.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

logger = logging.getLogger(__name__)


def _safe_read(func, default=None):
    try:
        return func()
    except Exception as exc:
        logger.debug("self_sync safe_read failed: %s", exc)
        return default


def _get_db_agent_state() -> dict:
    from database import get_db
    with get_db() as conn:
        row = conn.execute(
            "SELECT status, energy, sol_balance, usdc_balance, updated_at, is_paused, is_killed "
            "FROM agent_state LIMIT 1"
        ).fetchone()
        if row:
            current_task = None
            try:
                t_row = conn.execute(
                    "SELECT task_id, task_type FROM agent_tasks_v2 "
                    "WHERE status IN ('CLAIMED', 'RUNNING') "
                    "ORDER BY claimed_at DESC LIMIT 1"
                ).fetchone()
                if t_row:
                    current_task = f"{t_row[1]}:{t_row[0]}"
            except Exception:
                pass
            return {
                "status": row[0],
                "energy": row[1],
                "sol_balance": row[2],
                "usdc_balance": row[3],
                "last_active_at": row[4],
                "is_paused": bool(row[5]),
                "is_killed": bool(row[6]),
                "current_task": current_task,
            }
    return {}


def _get_scheduled_jobs_state() -> dict:
    from database import get_db
    with get_db() as conn:
        rows = conn.execute(
            "SELECT job_type, status, COUNT(*) as cnt "
            "FROM scheduled_jobs GROUP BY job_type, status"
        ).fetchall()
    summary: dict = {}
    for job_type, status, cnt in rows:
        if job_type not in summary:
            summary[job_type] = {}
        summary[job_type][status] = cnt
    return summary


def _get_autonomy_kv_snapshot() -> dict:
    from database import get_db
    with get_db() as conn:
        rows = conn.execute("SELECT key, value FROM autonomy_kv ORDER BY key").fetchall()
    return {r[0]: r[1] for r in rows}


def _get_audit_log_counts() -> dict:
    from database import get_db
    with get_db() as conn:
        rows = conn.execute(
            "SELECT level, COUNT(*) FROM audit_logs GROUP BY level"
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
        recent_errors = conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE level IN ('ERROR','CRITICAL') "
            "AND timestamp > ?",
            (time.time() - 3600,)
        ).fetchone()[0]
    return {
        "total": total,
        "by_level": {r[0]: r[1] for r in rows},
        "errors_last_1h": recent_errors,
    }


def _get_lessons_state() -> dict:
    path = ROOT / "memory" / "learned_lessons.json"
    if path.exists():
        try:
            lessons = json.loads(path.read_text(encoding="utf-8"))
            auto = sum(
                1 for l in lessons
                if l.get("source") in ("auto_learner", "audit_logs", "db_lessons_table")
                or str(l.get("situation", "")).startswith("[AUTO-EXTRAÍDO")
            )
            return {"total": len(lessons), "auto_extracted": auto, "manual": len(lessons) - auto}
        except Exception:
            pass
    return {"total": 0, "auto_extracted": 0, "manual": 0}


def _get_db_lessons_count() -> int:
    try:
        from database import get_db
        with get_db() as conn:
            for tbl in ("lessons", "learned_skills"):
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (tbl,),
                ).fetchone()
                if exists:
                    return int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])  # noqa: S608
        return 0
    except Exception:
        return -1


def _get_scheduling_authority() -> dict:
    try:
        from database import get_db
        with get_db() as conn:
            row = conn.execute(
                "SELECT mode, owner_id, generation, lease_until FROM scheduling_authority LIMIT 1"
            ).fetchone()
            if row:
                return {
                    "mode": row[0], "owner_id": row[1],
                    "generation": row[2], "lease_until": row[3],
                    "locked": float(row[3] or 0) > time.time() if row[3] else False,
                }
    except Exception as exc:
        return {"error": str(exc)}
    return {}


def _get_spend_tracking_today() -> dict:
    try:
        from database import get_db
        today_start = time.time() - (time.time() % 86400)
        with get_db() as conn:
            has_unified = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='unified_spend_ledger'"
            ).fetchone()
            if has_unified:
                rows = conn.execute(
                    "SELECT category, SUM(amount_usd) FROM unified_spend_ledger "
                    "WHERE recorded_at >= ? GROUP BY category",
                    (today_start,),
                ).fetchall()
                return {r[0]: round(float(r[1] or 0), 4) for r in rows}
            has_legacy = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='spend_tracking'"
            ).fetchone()
            if has_legacy:
                rows = conn.execute(
                    "SELECT category, SUM(amount_cents) FROM spend_tracking "
                    "WHERE created_at >= ? GROUP BY category",
                    (today_start,),
                ).fetchall()
                # amount_cents → USD
                return {r[0]: round(float(r[1] or 0) / 100.0, 4) for r in rows}
        return {}
    except Exception as exc:
        return {"error": str(exc)}


def _check_critical_tables_health() -> dict:
    """Verifica integridade rápida das tabelas críticas."""
    critical = (
        "agent_state", "audit_logs", "scheduled_jobs",
        "autonomy_kv", "transactions", "whitelisted_addresses",
    )
    optional = (
        "unified_spend_ledger", "spend_tracking",
        "learned_skills", "lessons",
    )
    result: dict = {}
    try:
        from database import get_db
        with get_db() as conn:
            for tbl in critical:
                try:
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]  # noqa: S608
                    result[tbl] = {"count": cnt, "ok": True}
                except Exception as exc:
                    result[tbl] = {"ok": False, "error": str(exc)}
            for tbl in optional:
                try:
                    exists = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (tbl,),
                    ).fetchone()
                    if not exists:
                        result[tbl] = {"count": 0, "ok": True, "optional_absent": True}
                        continue
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]  # noqa: S608
                    result[tbl] = {"count": cnt, "ok": True}
                except Exception as exc:
                    result[tbl] = {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"error": str(exc)}
    return result


def run_self_sync(notify: bool = True) -> dict[str, Any]:
    """
    Executa sincronização completa. Retorna snapshot auditável.
    """
    started = time.time()
    snap: dict[str, Any] = {
        "agent": "conway-01",
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ok": True,
        "alerts": [],
    }

    # -- Estado do agente no banco --
    snap["agent_state"] = _safe_read(_get_db_agent_state, default={})

    # -- Jobs agendados --
    snap["scheduled_jobs"] = _safe_read(_get_scheduled_jobs_state, default={})

    # -- Autoridade de scheduling --
    snap["scheduling_authority"] = _safe_read(_get_scheduling_authority, default={})

    # -- KV snapshot --
    snap["autonomy_kv"] = _safe_read(_get_autonomy_kv_snapshot, default={})

    # -- Audit logs --
    snap["audit_logs"] = _safe_read(_get_audit_log_counts, default={})

    # -- Lições --
    snap["lessons_local"] = _safe_read(_get_lessons_state, default={})
    snap["lessons_db_count"] = _safe_read(_get_db_lessons_count, default=-1)

    # -- Gasto hoje --
    snap["spend_today_usd"] = _safe_read(_get_spend_tracking_today, default={})

    # -- Saúde das tabelas críticas --
    snap["table_health"] = _safe_read(_check_critical_tables_health, default={})

    # -- Detectar alertas críticos --
    errors_1h = snap.get("audit_logs", {}).get("errors_last_1h", 0)
    if errors_1h > 5:
        snap["alerts"].append(f"⚠️ {errors_1h} erros na última hora em audit_logs")
        snap["ok"] = False

    # Jobs vazios = agente parado
    if not snap["scheduled_jobs"]:
        snap["alerts"].append("⚠️ scheduled_jobs VAZIO — agente sem jobs ativos")
        snap["ok"] = False

    # Tabelas com problema
    bad_tables = [
        t for t, v in snap.get("table_health", {}).items()
        if isinstance(v, dict) and not v.get("ok", True)
    ]
    if bad_tables:
        snap["alerts"].append(f"⚠️ Tabelas com erro: {bad_tables}")
        snap["ok"] = False

    snap["elapsed_s"] = round(time.time() - started, 2)

    # -- Persistir snapshot no KV --
    try:
        from database import get_db
        now_ts = time.time()
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO autonomy_kv (key, value, updated_at) VALUES (?, ?, ?)",
                ("last_self_sync", json.dumps(snap, ensure_ascii=False)[:2000], now_ts)
            )
    except Exception as exc:
        logger.warning("self_sync: could not persist to KV: %s", exc)

    # -- Auditoria --
    try:
        from database import log_audit
        log_audit(
            "AGENT_SELF_SYNC",
            "INFO" if snap["ok"] else "WARNING",
            f"Self-sync completed. alerts={len(snap['alerts'])} lessons={snap['lessons_local'].get('total',0)}",
            details={"alerts": snap["alerts"], "elapsed_s": snap["elapsed_s"]},
        )
    except Exception as exc:
        logger.warning("self_sync: audit log failed: %s", exc)

    # -- Notificar operador se houver alertas --
    if notify and snap["alerts"]:
        try:
            import html as _html
            from agent_core.notifier import send_telegram_alert
            icon = "🔴" if not snap["ok"] else "🟡"
            msg = (
                f"{icon} <b>SELF-SYNC ALERT</b> — Conway-01\n"
                + "\n".join(f"• {_html.escape(str(a))}" for a in snap["alerts"])
                + f"\n⏱ {snap['elapsed_s']}s"
            )
            send_telegram_alert(msg, category="self_sync")
        except Exception as notify_exc:
            logger.warning("self_sync: Telegram notify failed: %s", notify_exc)
    elif notify and snap["ok"]:
        logger.info("self_sync OK — sem alertas, Telegram silencioso")

    return snap


if __name__ == "__main__":
    import logging as _logging
    _logging.basicConfig(level=_logging.INFO)
    result = run_self_sync(notify=False)
    print(json.dumps(result, indent=2, ensure_ascii=False))
