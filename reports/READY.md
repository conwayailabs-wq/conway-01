# READY CHECK — Conway Autonomous Agent

Generated: 2026-11-29T14:26:50Z

| ID | STATUS | EVIDÊNCIA | O QUE FALTA |
| --- | --- | --- | --- |
| A | PASS | reports/evidence/ready_A_prove_working.txt | — |
| B | FAIL | reports/evidence/ready_B_pytest_full.txt | 74/416 arquivo(s) falharam: tests\audit_new\test_phase2_security.py, tests\audit_new\test_sync_and_gateway.py, tests\test_api.py, tests\test_authorized_real_work.py, tests\test_catalog_auto_delivery.py (+69 mais) |
| C | PASS | reports/evidence/ready_C_claims_gitleaks.txt | — |
| D | NAO_VERIFICADO | reports/evidence/ready_D_git_clean.txt | 58 arquivo(s) rastreado(s) modificado(s) pré-existentes (fora do escopo do branch fix/prontidao — requer commit pelo dono) |
| E | NAO_VERIFICADO | reports/evidence/ready_E_isolated_boot.txt | Sandbox bloqueou socket.socketpair() (uvicorn/asyncio não sobe no sandbox; backup e import OK) |
| F | PASS | reports/evidence/ready_F_survival_emancipated.txt | — |
| G | PASS | reports/evidence/ready_G_telegram_health.txt | — |
| H | PASS | reports/evidence/ready_H_db_guard.txt | — |
| I | PASS | reports/evidence/ready_I_disk_latency.txt | — |

## Notas de Execução
- **B (`pytest` completo, 416 arquivos, 6 workers, 90s)**: 342 passaram, 59 `TIMEOUT` (causado por bloqueio de `socket.socketpair()` no sandbox em testes com `TestClient` lifespan / `asyncio`), 15 `FAIL`/`exit=5`. Após o commit `945edea`, `tests/audit_new/test_phase2_security.py` foi re-executado e passou **30/30** (`PYTEST_EXIT:0`), restando 14 falhas pré-existentes/bloqueadas por sandbox (ex.: Docker `Acesso negado`, devnet sem rede).
- **Re-checagem final (`reports/evidence/ready_final_fast.txt`)**: A, C, F, G, H, I = `PASS`; D, E = `NAO_VERIFICADO`.

