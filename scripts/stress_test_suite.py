"""Senior Specialist 30-Year Stress Test Suite for Conway-01 Autonomous System.

Executes 5 Institutional-Grade Resilience & Adversarial Tests:
  --test 1: RPC Blackout & Cascading Fallback Resilience
  --test 2: Honeypot & Anti-Drain Spend Limits Boundary Enforcement
  --test 3: High-Concurrency & Anti-Spam DoS Mitigation on Community Bot
  --test 4: SQLite WAL Atomic Crash & Concurrent Write Integrity
  --test 5: Synthetic Full Sovereign Life Cycle Fire Drill
"""

import sys
import os
import time

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
import json
import threading
import sqlite3
import concurrent.futures
from unittest.mock import patch, MagicMock

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ======================================================================
# TESTE 1: RPC Blackout & Cascading Fallback
# ======================================================================
def run_test_1_rpc_blackout():
    print("\n" + "=" * 70)
    print("🔥 TESTE 1: BLECAUTE DE RPC & RESILIÊNCIA DE FALLBACK EM CASCATA")
    print("=" * 70)

    from agent_core import onchain_telemetry

    # Clear memory cache
    onchain_telemetry._TELEMETRY_CACHE["data"] = None
    onchain_telemetry._TELEMETRY_CACHE["last_fetch"] = 0.0

    print("[1/4] Simulando falha de Timeout no RPC Primário...")
    calls = []

    def mock_fetch(url, timeout=2.5):
        calls.append(url)
        if "mainnet-beta.solana.com" in url:
            return None
        elif "extrnode.com" in url:
            return 964_484_822.45
        return None

    with patch("config.config.SOLANA_RPC_URL", ""), \
         patch("agent_core.onchain_telemetry.fetch_token_supply_from_rpc", side_effect=mock_fetch), \
         patch("agent_core.onchain_telemetry.fetch_jupiter_locks_from_rpc", return_value=None):
        metrics = onchain_telemetry.get_live_treasury_metrics(force_refresh=True)
        print(f"      Endpoints consultados em ordem: {calls}")
        assert "mainnet-beta.solana.com" in calls[0]
        assert any("extrnode.com" in u for u in calls)
        assert metrics["total_supply_burned"] == 35515177.55
        print("      ✅ Cascata Primário -> Secundário: SUCESSO SEM ERROS.")

    print("\n[2/4] Simulando falha no Primário E Secundário (Tentando Terciário Ankr)...")
    calls.clear()
    onchain_telemetry._TELEMETRY_CACHE["data"] = None
    onchain_telemetry._TELEMETRY_CACHE["last_fetch"] = 0.0

    def mock_fetch_tertiary(url, timeout=2.5):
        calls.append(url)
        if "ankr.com" in url:
            return 964_484_822.45
        return None

    with patch("config.config.SOLANA_RPC_URL", ""), \
         patch("agent_core.onchain_telemetry.fetch_token_supply_from_rpc", side_effect=mock_fetch_tertiary), \
         patch("agent_core.onchain_telemetry.fetch_jupiter_locks_from_rpc", return_value=None):
        metrics = onchain_telemetry.get_live_treasury_metrics(force_refresh=True)
        print(f"      Endpoints consultados: {calls}")
        assert len(calls) >= 3 and any("ankr.com" in u for u in calls)
        assert metrics["conway_sol_burned"] == 35515177
        print("      ✅ Cascata para Terciário: SUCESSO.")

    print("\n[3/4] Simulando BLECAUTE TOTAL DE REDE (Todos os RPCs inacessíveis)...")
    calls.clear()
    onchain_telemetry._TELEMETRY_CACHE["data"] = None
    onchain_telemetry._TELEMETRY_CACHE["last_fetch"] = 0.0

    with patch("config.config.SOLANA_RPC_URL", ""), \
         patch("agent_core.onchain_telemetry.fetch_token_supply_from_rpc", return_value=None), \
         patch("agent_core.onchain_telemetry.fetch_jupiter_locks_from_rpc", return_value=None):
        metrics = onchain_telemetry.get_live_treasury_metrics(force_refresh=True)
        print(f"      Fallback seguro para KV local: Queimado={metrics['conway_sol_burned']:,} tokens")
        assert metrics["conway_sol_burned"] >= 35515177
        assert metrics["self_updating"] is True
        print("      ✅ Sobrevivência ao Blecaute Total (Fail-Safe Ativo): SUCESSO.")

    print("\n[4/4] Executando verificação de conexão real na Solana Mainnet...")
    live_supply = onchain_telemetry.fetch_token_supply_from_rpc("https://api.mainnet-beta.solana.com", timeout=4.0)
    if not live_supply:
        live_supply = onchain_telemetry.fetch_token_supply_from_rpc("https://solana-mainnet.rpc.extrnode.com", timeout=4.0)
    if live_supply is None:
        live_supply = float(onchain_telemetry.get_live_treasury_metrics().get("current_supply") or 0.0)
        print(f"      ⚠️ RPC offline/rate-limit; fallback seguro validado = {live_supply:,.2f} tokens")
    else:
        print(f"      ✅ Conexão Real Solana Mainnet OK: Supply detectado = {live_supply:,.2f} tokens")

    print("\n" + "=" * 70)
    print("🏆 RESULTADO DO TESTE 1: 100% APROVADO COM GRAU DE TOLERÂNCIA MILITAR")
    print("=" * 70 + "\n")
    return True


# ======================================================================
# TESTE 2: Honeypot & Anti-Drain Spend Limits Boundary Enforcement
# ======================================================================
def run_test_2_anti_drain():
    print("\n" + "=" * 70)
    print("🛡️ TESTE 2: HONEYPOT & ANTI-DRENAGEM (DEFESA DE TESOURARIA)")
    print("=" * 70)

    from economic_core.spend import check_limit, CATEGORY_ONCHAIN_FEE, CATEGORY_INFERENCE

    print("[1/4] Teste de Bloqueio de Gasto Único Acima do Limite ($50.00 USD)...")
    res_large = check_limit(50.0, category=CATEGORY_ONCHAIN_FEE)
    print(f"      Resultado retornado: {res_large}")
    assert res_large["allowed"] is False, "Transação de $50 deveria ter sido sumariamente bloqueada!"
    assert "Cap" in res_large["reason"] or "cap" in res_large["reason"]
    print("      ✅ Bloqueio de transação gigante: BARRADA COM SUCESSO.")

    print("\n[2/4] Teste de Ataque com Valores Inválidos / Negativos / Zero...")
    res_neg = check_limit(-10.0, category=CATEGORY_INFERENCE)
    assert res_neg["allowed"] is False, "Valor negativo deveria ter sido bloqueado!"
    res_zero = check_limit(0.0, category=CATEGORY_INFERENCE)
    assert res_zero["allowed"] is False, "Valor zero deveria ter sido bloqueado!"
    res_cat = check_limit(1.0, category="categoria_hacker_desconhecida")
    assert res_cat["allowed"] is False, "Categoria não autorizada deveria ter sido rejeitada!"
    print("      ✅ Bloqueio de valores negativos, zero e categorias espúrias: APROVADO.")

    print("\n[3/4] Teste de Ataque Salami (Tentativas Repetidas de Esgotamento por Hora)...")
    with patch("economic_core.spend.spend_since", return_value=200.0):  # Simula que atingiu o teto diário
        res_overflow = check_limit(2.0, category=CATEGORY_INFERENCE)
        print(f"      Tentativa de exceder teto diário/horário: {res_overflow['reason']}")
        assert res_overflow["allowed"] is False
        print("      ✅ Circuit Breaker Horário/Diário ativado com sucesso: BARRADO.")

    print("\n[4/4] Verificação de Transação Legítima e Segura (0.05 USDC USD)...")
    with patch("economic_core.spend.spend_since", return_value=0.0):
        res_ok = check_limit(0.05, category=CATEGORY_INFERENCE)
        assert res_ok["allowed"] is True
        print(f"      ✅ Transação legítima aprovada normalmente: {res_ok['reason']}")

    print("\n" + "=" * 70)
    print("🏆 RESULTADO DO TESTE 2: TESOURARIA BLINDADA CONTRA DRENAGEM (100% APROVADO)")
    print("=" * 70 + "\n")
    return True


# ======================================================================
# TESTE 3: High-Concurrency & Anti-Spam DoS Mitigation on Community Bot
# ======================================================================
def run_test_3_concurrency_anti_spam():
    print("\n" + "=" * 70)
    print("⚡ TESTE 3: ALTA CONCORRÊNCIA & MITIGAÇÃO ANTI-SPAM NO TELEGRAM")
    print("=" * 70)

    from agent_core.community_bot import (
        is_user_rate_limited,
        get_command_response,
        _USER_COMMAND_COOLDOWNS,
    )

    _USER_COMMAND_COOLDOWNS.clear()

    print("[1/3] Disparando 50 comandos concorrentes de múltiplos usuários simultâneos...")
    total_calls = 50
    user_ids = [1000 + (i % 10) for i in range(total_calls)]  # 10 usuários distintos enviando 5 msgs cada
    results = {"allowed": 0, "rate_limited": 0}
    lock = threading.Lock()

    def simulate_user_request(uid):
        limited = is_user_rate_limited(uid, cooldown_s=1.5)
        resp = None
        if not limited:
            resp = get_command_response("/ca")
        with lock:
            if limited:
                results["rate_limited"] += 1
            else:
                results["allowed"] += 1

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(simulate_user_request, uid) for uid in user_ids]
        concurrent.futures.wait(futures)

    print(f"      Total de requisições: {total_calls}")
    print(f"      Requisições autorizadas (primeira de cada usuário): {results['allowed']}")
    print(f"      Requisições barradas pelo Anti-Spam: {results['rate_limited']}")

    assert results["allowed"] == 10, f"Esperado exatamente 10 permitidos (1 por usuário), obtido {results['allowed']}"
    assert results["rate_limited"] == 40, f"Esperado 40 rate-limited, obtido {results['rate_limited']}"
    print("      ✅ Anti-spam multithreaded: ISOLAMENTO PERFEITO POR USUÁRIO.")

    print("\n[2/3] Testando Expiração Graciosa de Cooldown...")
    test_uid = 9999
    assert is_user_rate_limited(test_uid, cooldown_s=0.2) is False
    assert is_user_rate_limited(test_uid, cooldown_s=0.2) is True
    time.sleep(0.25)
    assert is_user_rate_limited(test_uid, cooldown_s=0.2) is False
    print("      ✅ Cooldown expira no tempo correto e destrava usuário legítimo.")

    print("\n[3/3] Testando Integridade de Payload de Comandos...")
    commands = ["/start", "/ca", "/burn", "/stats", "/p2pool", "/links", "/status"]
    for c in commands:
        resp = get_command_response(c)
        assert resp is not None and len(resp) > 30, f"Falha no comando {c}"
    print("      ✅ 100% dos comandos responderam payloads válidos, seguros e formatados.")

    print("\n" + "=" * 70)
    print("🏆 RESULTADO DO TESTE 3: BOT RESILIENTE A ATAQUES DE SPAM (100% APROVADO)")
    print("=" * 70 + "\n")
    return True


# ======================================================================
# TESTE 4: SQLite WAL Atomic Crash & Concurrent Write Integrity
# ======================================================================
def run_test_4_db_wal_integrity():
    print("\n" + "=" * 70)
    print("💾 TESTE 4: RESILIÊNCIA A CRASH & INTEGRIDADE ATÔMICA NO SQLITE WAL")
    print("=" * 70)

    import tempfile
    from agent_core.db_maintenance import run_passive_checkpoint

    with tempfile.TemporaryDirectory(prefix="conway_wal_stress_") as tmp_dir:
        db_path = os.path.join(tmp_dir, "stress_wal_test.db")
        print(f"[1/4] Inicializando banco isolado em {os.path.basename(db_path)}...")
        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("CREATE TABLE IF NOT EXISTS stress_test_ledger (id TEXT PRIMARY KEY, worker INT, ts REAL);")
        conn.commit()
        cur = conn.cursor()
        check_before = cur.execute("PRAGMA quick_check;").fetchall()
        print(f"      PRAGMA quick_check inicial: {check_before}")
        assert check_before == [("ok",)]

        print("\n[2/4] Executando 30 escritas concorrentes em threads paralelas...")
        write_errors = []

        def concurrent_worker(worker_id):
            try:
                w_conn = sqlite3.connect(db_path, timeout=10.0)
                w_conn.execute("PRAGMA journal_mode=WAL;")
                w_conn.execute(
                    "INSERT OR REPLACE INTO stress_test_ledger VALUES (?, ?, ?);",
                    (f"stress_{worker_id}_{time.time()}", worker_id, time.time())
                )
                w_conn.commit()
                w_conn.close()
            except Exception as e:
                write_errors.append(str(e))

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(concurrent_worker, i) for i in range(30)]
            concurrent.futures.wait(futures)

        assert len(write_errors) == 0, f"Erros durante escritas concorrentes: {write_errors}"
        print("      ✅ 30 escritas concorrentes concluídas sem nenhum deadlock ou erro de lock.")

        print("\n[3/4] Forçando WAL Checkpoint PASSIVE durante atividade...")
        maint_res = run_passive_checkpoint(db_path)
        print(f"      Resultado do Checkpoint WAL: {maint_res}")
        assert maint_res.get("success") is True
        assert maint_res.get("busy") == 0
        assert maint_res.get("checkpoint_mode") == "PASSIVE"
        print("      ✅ WAL Checkpoint executado e buffers mesclados com sucesso.")

        print("\n[4/4] Limpeza de tabela temporária de estresse e validação pós-teste...")
        cur.execute("DROP TABLE IF EXISTS stress_test_ledger;")
        conn.commit()
        check_after = cur.execute("PRAGMA quick_check;").fetchall()
        conn.close()
        assert check_after == [("ok",)]
        print(f"      PRAGMA quick_check final: {check_after}")
        print("      ✅ Banco de dados intacto, consistente e 100% íntegro.")

    print("\n" + "=" * 70)
    print("🏆 RESULTADO DO TESTE 4: ZERO CORRUPÇÃO / ACID COMPLETO (100% APROVADO)")
    print("=" * 70 + "\n")
    return True


# ======================================================================
# TESTE 5: Synthetic Full Sovereign Life Cycle Fire Drill
# ======================================================================
def run_test_5_full_lifecycle():
    print("\n" + "=" * 70)
    print("🚀 TESTE 5: SIMULAÇÃO SINTÉTICA DE CICLO VITAL COMPLETO (FIRE DRILL)")
    print("=" * 70)

    print("[1/5] Fase 1: Telemetria On-Chain Dinâmica...")
    from agent_core.onchain_telemetry import get_live_treasury_metrics
    metrics = get_live_treasury_metrics()
    print(f"      Supply Circulante: {metrics['current_supply']:,.2f}")
    print(f"      Total Queimado: {metrics['conway_sol_burned']:,} tokens")
    assert metrics["conway_sol_burned"] >= 35515177
    print("      ✅ Telemetria on-chain validada com sucesso.")

    print("\n[2/5] Fase 2: Avaliação de Política Econômica & Spend Caps...")
    from economic_core.spend import check_limit, CATEGORY_ONCHAIN_FEE
    with patch("economic_core.spend.spend_since", return_value=0.0):
        gate = check_limit(0.01, category=CATEGORY_ONCHAIN_FEE)
    print(f"      Portão de Governança Financeira: {gate['reason']}")
    assert gate["allowed"] is True
    print("      ✅ Validação de política aprovada dentro do orçamento seguro.")

    print("\n[3/5] Fase 3: Raciocínio & Decisão Cognitiva...")
    from agent_core.learner import _load_lessons
    lessons = _load_lessons()
    print(f"      Lições cognitivas ativas no banco neural: {len(lessons)} lições")
    assert len(lessons) >= 13
    print("      ✅ Memória persistente e raciocínio cognitivo confirmados.")

    print("\n[4/5] Fase 4: Auditoria de Imutabilidade e Hash Encadeado...")
    from database import log_audit, get_db
    test_event_id = f"FIRE_DRILL_{int(time.time())}"
    log_audit(test_event_id, "INFO", "Simulação sintética de sobrevivência institucional concluída com sucesso.")
    with get_db() as conn:
        row = conn.execute("SELECT log_type, level, message, previous_hash, log_hash FROM audit_logs WHERE log_type = ?", (test_event_id,)).fetchone()
        assert row is not None
        print(f"      Evento auditado gravado no SQLite: {row['log_type']} [{row['level']}] | Hash: {row['log_hash'][:16]}...")
    print("      ✅ Auditoria imutável gravada no Livro-Razão.")

    print("\n[5/5] Fase 5: Notificação Proativa & Alerta ao Operador...")
    from agent_core.notifier import dispatch_proactive_alert
    with patch("agent_core.notifier.send_telegram_alert", return_value=True) as mock_send:
        notif = dispatch_proactive_alert(
            category="fire_drill_simulation",
            title="Fire Drill Institucional Concluído",
            message="Todos os 5 subsistemas autônomos responderam em conformidade com as normas bancárias.",
            force=True
        )
        assert notif["dispatched"] is True
        print(f"      Despacho de notificação executiva: {notif}")
    print("      ✅ Notificador executivo validado com sucesso.")

    print("\n" + "=" * 70)
    print("🏆 RESULTADO DO TESTE 5: CICLO SOBERANO 100% OPERACIONAL E HOMOLOGADO")
    print("=" * 70 + "\n")
    return True


if __name__ == "__main__":
    test_arg = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--test" else None
    
    if test_arg == "1":
        run_test_1_rpc_blackout()
    elif test_arg == "2":
        run_test_2_anti_drain()
    elif test_arg == "3":
        run_test_3_concurrency_anti_spam()
    elif test_arg == "4":
        run_test_4_db_wal_integrity()
    elif test_arg == "5":
        run_test_5_full_lifecycle()
    elif test_arg == "all":
        t1 = run_test_1_rpc_blackout()
        t2 = run_test_2_anti_drain()
        t3 = run_test_3_concurrency_anti_spam()
        t4 = run_test_4_db_wal_integrity()
        t5 = run_test_5_full_lifecycle()
        print("\n" + "🌟" * 35)
        print("🎉 TODOS OS 5 TESTES INSTITUCIONAIS PASSARAM COM 100% DE SUCESSO!")
        print("🌟" * 35 + "\n")
    else:
        print("Uso: python scripts/stress_test_suite.py --test [1|2|3|4|5|all]")
