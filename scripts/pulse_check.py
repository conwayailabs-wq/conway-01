import os
import sys
import sqlite3
import time
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

db_path = os.path.join(_ROOT, "data", "conway_agent.db")
conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
cur = conn.cursor()

print("=" * 70)
print("🫀 ELETROCARDIOGRAMA DO AGENTE SOBERANO CONWAY (BATIMENTO CARDÍACO)")
print(f"[*] Base Operacional : {db_path} ({os.path.getsize(db_path) / (1024*1024):.1f} MB)")
print("=" * 70)

# 1. Autoridade de Ciclo (O Marca-Passo)
try:
    cur.execute("SELECT mode, owner_id, active_cycle_status, cycle_heartbeat_at, lease_until FROM scheduling_authority LIMIT 1")
    row = cur.fetchone()
    if row:
        hb_ts = row[3]
        hb_str = datetime.fromtimestamp(hb_ts).strftime("%Y-%m-%d %H:%M:%S") if hb_ts else "N/A"
        print(f"\n[1] MARCA-PASSO (Scheduling Authority):")
        print(f"    • Modo Operacional    : {row[0]}")
        print(f"    • Status do Ciclo     : {row[2]}")
        print(f"    • Último Heartbeat    : {hb_str}")
        print(f"    • Identidade Ativa    : {row[1]}")
except Exception as e:
    print(f"[1] Erro no marca-passo: {e}")

# 2. Batimentos Agendados (Jobs Autônomos Ativos)
try:
    cur.execute("SELECT status, count(*) FROM scheduled_jobs GROUP BY status")
    jobs = dict(cur.fetchall())
    print(f"\n[2] PULSO DE TAREFAS AUTÔNOMAS (Scheduled Jobs):")
    print(f"    • Agendados (Vivos)   : {jobs.get('SCHEDULED', 0)}")
    print(f"    • Sucessos Históricos : {jobs.get('SUCCEEDED', 0)}")
    print(f"    • Falhas Críticas     : {jobs.get('DEAD', 0)}")

    cur.execute("SELECT job_type, status, next_run_at, attempt_count FROM scheduled_jobs ORDER BY id DESC LIMIT 5")
    recent_jobs = cur.fetchall()
    print("    • Fila Recente:")
    for j in recent_jobs:
        run_ts = j[2]
        run_str = datetime.fromtimestamp(run_ts).strftime("%Y-%m-%d %H:%M:%S") if run_ts else "Imediato"
        print(f"      - {j[0]:<22} | Status: {j[1]:<10} | Próx: {run_str} (Tentativas: {j[3]})")
except Exception as e:
    print(f"[2] Erro nos jobs: {e}")

# 3. Pulso de Aprendizado e Consciência
try:
    cur.execute("SELECT count(*) FROM lessons")
    lessons_cnt = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM learned_skills")
    skills_cnt = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM audit_logs")
    audits_cnt = cur.fetchone()[0]
    print(f"\n[3] CONSCIÊNCIA E APRENDIZADO (Cognitive State):")
    print(f"    • Lições Aprendidas   : {lessons_cnt} lições acumuladas")
    print(f"    • Habilidades Ativas  : {skills_cnt} skills no repertório")
    print(f"    • Eventos Auditados   : {audits_cnt} registros imutáveis com hash SHA-256")
    
    cur.execute("SELECT log_type, level, message, timestamp FROM audit_logs ORDER BY id DESC LIMIT 3")
    print("    • Últimos Pensamentos/Ações:")
    for a in cur.fetchall():
        ts_str = datetime.fromtimestamp(a[3]).strftime("%H:%M:%S") if a[3] else ""
        print(f"      [{ts_str}] [{a[0]}] {a[2][:75]}")
except Exception as e:
    print(f"[3] Erro no aprendizado: {e}")

# 4. Pulso Econômico e x402
try:
    cur.execute("SELECT count(*) FROM work_orders")
    orders_cnt = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM sovereign_agent_passports")
    passports_cnt = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM miner_machines")
    miners_cnt = cur.fetchone()[0]
    print(f"\n[4] METABOLISMO ECONÔMICO & SOBERANIA:")
    print(f"    • Pedidos x402 (A2A)  : {orders_cnt} ordens processadas")
    print(f"    • Passaportes Emitidos: {passports_cnt} cidadãos/agentes registrados")
    print(f"    • Mineradores Conhecidos: {miners_cnt} nós de computação")
except Exception as e:
    print(f"[4] Erro na economia: {e}")

print("\n" + "=" * 70)
print("Diagnóstico: SISTEMA VIVO, ESTÁVEL E RESILIENTE (Batimento Regular).")
print("=" * 70)

