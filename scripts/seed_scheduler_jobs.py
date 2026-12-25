"""
scripts/seed_scheduler_jobs.py
===============================
Registra os jobs autônomos recorrentes no banco de produção.

Idempotente: usa idempotency_key para nunca duplicar.
Deve ser executado:
  - Uma vez após a primeira instalação
  - Automaticamente pelo conway_supervisor.ps1 no boot

Jobs registrados:
  DAILY_SYSTEM_REPORT    — relatório diário + melhorias (a cada 24h)
  STRESS_TEST_SUITE      — 5 provas institucionais (a cada 7 dias)
  AGENT_SELF_SYNC        — sincronização do estado do agente (a cada 1h)
  AUTO_LEARN_CYCLE       — extração autônoma de lições (a cada 6h)
"""
from __future__ import annotations

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Permitir que config/.secrets/.env defina CONWAY_DB_PATH antes do fallback padrão
if os.getenv("TEST_ENV") != "true" and "CONWAY_DB_PATH" not in os.environ:
    try:
        import config  # noqa: F401
    except Exception:
        pass

# Se CONWAY_DB_PATH não foi especificado e não estamos em teste, usar o banco padrão
if "CONWAY_DB_PATH" not in os.environ and os.getenv("TEST_ENV") != "true":
    prod_db = os.path.join(ROOT, "data", "conway_agent.db")
    if os.path.exists(prod_db):
        os.environ["CONWAY_DB_PATH"] = prod_db

from agent_core.scheduler_repo import create_job

NOW = time.time()

JOBS = [
    {
        "agent_id": "conway-01",
        "job_type": "DAILY_SYSTEM_REPORT",
        "payload": {"payload_version": 1},
        "next_run_at": NOW + 3600,          # 1h após seed para não sobrecarregar o boot
        "idempotency_key": "daily-report-v1-singleton",
        "max_attempts": 3,
        "label": "Relatório Diário + Melhorias",
        "interval_hours": 24,
    },
    {
        "agent_id": "conway-01",
        "job_type": "STRESS_TEST_SUITE",
        "payload": {"payload_version": 1, "test_id": "all"},
        "next_run_at": NOW + 7 * 24 * 3600,  # 7 dias após seed
        "idempotency_key": "stress-test-weekly-v1-singleton",
        "max_attempts": 2,
        "label": "Stress Test Suite Semanal",
        "interval_hours": 168,
    },
    {
        "agent_id": "conway-01",
        "job_type": "AGENT_SELF_SYNC",
        "payload": {"payload_version": 1},
        "next_run_at": NOW + 60,             # 1min após seed
        "idempotency_key": "agent-self-sync-v1-singleton",
        "max_attempts": 5,
        "label": "Sincronização de Estado (1h)",
        "interval_hours": 1,
    },
    {
        "agent_id": "conway-01",
        "job_type": "AUTO_LEARN_CYCLE",
        "payload": {"payload_version": 1},
        "next_run_at": NOW + 300,            # 5min após seed
        "idempotency_key": "auto-learn-v1-singleton",
        "max_attempts": 3,
        "label": "Auto-Learner (6h)",
        "interval_hours": 6,
    },
    {
        "agent_id": "conway-01",
        "job_type": "DB_ONLINE_BACKUP",
        "payload": {"payload_version": 1},
        "next_run_at": NOW + 180,            # 3min após seed, depois a cada 24h
        "idempotency_key": "db-online-backup-v1-singleton",
        "max_attempts": 3,
        "label": "Backup Online SQLite (24h)",
        "interval_hours": 24,
    },
]


def seed_jobs() -> dict:
    results = {"created": [], "skipped": [], "errors": []}
    now = time.time()

    for job_def in JOBS:
        params = dict(job_def)
        label = params.pop("label")
        interval_h = params.pop("interval_hours")
        if float(params.get("next_run_at") or 0.0) < now:
            params["next_run_at"] = now + 60.0
        try:
            job_id = create_job(**params)
            if job_id:
                print(f"  ✅ Criado: {params['job_type']} — {label} (interval={interval_h}h) → {job_id}")
                results["created"].append(params["job_type"])
            else:
                print(f"  ⏭️  Já existe: {params['job_type']} — {label}")
                results["skipped"].append(params["job_type"])
        except Exception as exc:
            print(f"  ❌ Erro ao criar {params['job_type']}: {exc}")
            results["errors"].append({"job": params["job_type"], "error": str(exc)})

    return results


if __name__ == "__main__":
    print("=" * 60)
    print("Conway-01 :: Scheduler Job Seeder")
    print(f"DB: {os.getenv('CONWAY_DB_PATH', 'default')}")
    print("=" * 60)
    res = seed_jobs()
    print("-" * 60)
    print(f"✅ Criados:  {len(res['created'])} | ⏭️  Já existiam: {len(res['skipped'])} | ❌ Erros: {len(res['errors'])}")
    if res["errors"]:
        import sys as _sys
        _sys.exit(1)

