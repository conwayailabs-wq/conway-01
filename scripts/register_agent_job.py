# register_agent_job.py — Registra a tarefa diária no banco de dados para o agente
import sqlite3
import time
import uuid
import os

TASK_ID = "task_daily_report_improvements_" + datetime_str if False else f"task_daily_report_{int(time.time())}"
TITLE = "Gerar Relatório Diário do Sistema e Propostas de Melhorias"

db_paths = ["data/conway_agent.db", "data/conway_agent_sandbox.db"]

for db_path in db_paths:
    if not os.path.exists(db_path):
        continue
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    
    # Inserir tarefa principal
    cur.execute("""
        INSERT OR REPLACE INTO tasks (id, title, status, total_estimated_cost, total_actual_cost, created_at)
        VALUES (?, ?, 'PENDING', 0.0, 0.0, ?)
    """, (TASK_ID, TITLE, time.time()))
    
    # Inserir passos da tarefa
    steps = [
        ("step_1", 1, "Auditar saldos on-chain e cotação de mercado ($Conway-Sol, SOL, USDC)", "solana_rpc"),
        ("step_2", 2, "Verificar integridade criptográfica do audit_logs e base SQLite", "db_hash_chain"),
        ("step_3", 3, "Avaliar serviços ativos, rotas e taxa de erros", "system_monitor"),
        ("step_4", 4, "Sintetizar relatório analítico e 5 melhorias prioritárias para o ecossistema", "llm_report_generator"),
        ("step_5", 5, "Gravar relatório em reports/DAILY_REPORT_AND_IMPROVEMENTS.md e registrar em audit_logs", "file_writer"),
    ]
    
    for s_id, order, desc, tool in steps:
        step_full_id = f"{TASK_ID}_{s_id}"
        cur.execute("""
            INSERT OR REPLACE INTO task_steps (id, task_id, step_order, description, status, tool_name, created_at)
            VALUES (?, ?, ?, ?, 'PENDING', ?, ?)
        """, (step_full_id, TASK_ID, order, desc, tool, time.time()))
        
    conn.commit()
    conn.close()
    print(f"✅ Tarefa [{TASK_ID}] registrada com sucesso em: {db_path}")

print(f"\nTarefa pronta para execução amanhã!")

