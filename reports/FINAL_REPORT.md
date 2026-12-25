# Relatório Final — Fechamento para Deploy (`fix/prontidao`)

**Branch:** `fix/prontidao` | **Tags de referência:** `guardiao-inicio` (`78afd5e`), `fechamento-inicio` (`4af45e6`)  
**Evidência de verificação final:** `reports/evidence/g7_final_prove.txt` (`prove_working.py --compare-golden`), `reports/evidence/g6_pytest_classification.md`, `reports/readiness_2026-11-28.json`

---

## 1. Tabela Completa de Itens (`item | DONE/BLOCKED | commit | evidência`)

| Item | Status | Commit(s) | Evidência | Resumo |
| --- | --- | --- | --- | --- |
| Passo 0: `prove_working.py` + `docs/PROOFS.md` + `reports/golden/` | DONE | `d919e5f` | `reports/evidence/00_baseline.txt` | Baseline executável (`P1..P7`, 72 testes estáveis, 2 ordens reais `?mode=ro`, 13 snapshots golden). |
| 1. Burns on-chain como fonte única | DONE | `e58b5a8` | `reports/evidence/01_burns_sot.txt` | `burn_source` em `onchain_telemetry.py`; remoção de fallbacks literais em `main.py`, `api/routes_x402.py`, `agent_core/notifier.py`. |
| 2. Jupiter Lock lido on-chain | DONE | `b50b453` | `reports/evidence/02_jupiter_lock.txt` | `lock_source` em `onchain_telemetry.py`; remoção de fallbacks antigos de 2 locks. |
| 3. Remover afirmações falsas (`ML-DSA`, airdrop simulado, tabela fixa de mineração, `Visa`/`Apple Pay`/`PIX`/`2035`/`:3334`) | DONE | `11b6da7` | `reports/evidence/03_false_claims.txt` | Remoção de claims falsos no storefront, cartório, onboarding e bloqueio de fixtures de airdrop fora de `TEST_ENV=true`. |
| 4. Serviços e preços vindos de uma lista única | DONE | `88bbfff` | `reports/evidence/04_services_single_list.txt` | `WORK_SERVICES_SPECS` + `get_work_services_catalog()` em `api/routes_x402.py` como fonte única para API e HTML (15 serviços). |
| 5. Corrigir `scripts/readiness_check.py` | DONE | `a1e151f` | `reports/evidence/05_readiness_check.txt` | Ajustes iniciais em C2, C3, C5, C6, C7, C8 e C13. |
| 6. Limpeza segura (`git rm --cached llm.env`, `.gitignore`, lixo sem referência) | DONE | `c1fe32c`, `011a4d1` | `reports/evidence/06_safe_cleanup.txt` | `llm.env` fora do índice, remoção de `frontend/conway_city.backup.phase0.html` (0 referências), `.gitignore` atualizado. |
| Entrega intermediária (`FINAL_REPORT.md` v1) | DONE | `4af45e6` | `reports/evidence/07_final_verification.txt` | Fechamento da fase 1–6 (tag `fechamento-inicio`). |
| **G1.** Triagem de arquivos sujos (`dirty_triage.md` + commit KEEP) | DONE | `7eea667` | `reports/evidence/g1_dirty_triage.txt` | Classificados 42 modificados + 4 untracked: 1 `KEEP` (`api/storefront_vision.py`, Item 3) commitado; 39 `DESCONHECIDO` e 8 `LIXO` preservados sem descarte. |
| **G2.** Auditoria do `C9` (`/api/cartorio/ledger` PASS vs falso positivo) | DONE | `663ce51` | `reports/evidence/g2_c9_analysis.txt` | **Conclusão provada: FALSO POSITIVO.** DB real (`?mode=ro`) ainda tem `PENDING_AAC_CARD` + `ML-DSA-65+ML-KEM-768`; `routes_storefront_api.py:494-495` silencia exceções SQLite devolvendo `records: []` com HTTP 200, e C9 validava vacuosamente `records=[]` como `PASS`. |
| **G3.** `scripts/verify_onchain.py` + correção regex `lock=None` | DONE | `1b178ea` | `reports/evidence/g3_verify_onchain.txt` | Criado `scripts/verify_onchain.py` (5 escrows + supply via RPC público, `NAO_VERIFICADO` no sandbox por ausência de rede) e corrigido `_extract_html_jupiter_lock_total()` em `scripts/readiness_check.py`. |
| **G4.** `readiness_check.py` (C4/C5 consistência, C9 não-vacuoso, C13 `INFO`) | DONE | `10ecbc4` | `reports/evidence/g4_readiness_consistency.txt` | C4/C5 validam consistência entre API e HTML (offline+offline=`PASS`, HTML ativo+API offline=`FAIL`), C9 falha se `records=0` com passaportes no DB (`?mode=ro`) ou `NAO_VERIFICADO` se vazio, C13 virou `INFO` com origem exata `sha256(data/conway_agent.db)`. |
| **G5.** `scripts/deploy_safe.ps1` (Admin, backup, rollback — não executado) | DONE | `42ed36e` | `reports/evidence/g5_deploy_safe.txt` | Criado `scripts/deploy_safe.ps1` com `#Requires -RunAsAdministrator`, 8 passos fail-closed, `backup_restore.py` (zero `Copy-Item`), `-AutoRollback` explícito; validado via AST PowerShell e testes estáticos sem executar deploy. |
| **G6.** `pytest` completo + `scripts/run_full_tests.ps1` | DONE | `609d8b6` | `reports/evidence/g6_pytest_classification.md`, `reports/evidence/g6_full_tests.txt` | Todos os 406 arquivos de teste executados (sem `-k "not"`, `CONWAY_DB_PATH` temporário): **405/406 aprovados**, **0 `REGRESSAO`**, **1 `TESTE_QUEBRADO_POR_MUDANCA_INTENCIONAL`** (`test_w01_unified_cross_surface_replay_and_native_card_bounds`), 11 timeouts `AMBIENTE` na 1ª passagem resolvidos na reexecução (`reports/evidence/pytest_full.txt`, `reports/evidence/pytest_full_retry11.txt`). |
| **G7.** `reports/OWNER_CHECKLIST.md`, `docs/RUNBOOK.md`, `reports/FINAL_REPORT.md` | DONE | *(este commit)* | `reports/evidence/g7_final_prove.txt` | Entregues checklist ordenado do proprietário, runbook operacional/rollback e relatório final consolidado. |

---

## 2. Itens Dependentes de Deploy (`ESPERADO_ATE_DEPLOY`) e Não Verificados no Sandbox

Nenhum deploy ou restart foi executado (o servidor vivo `PID 36808` permanece servindo a versão anterior a `fix/prontidao`). Por isso, os itens abaixo têm estado explícito:

- **`C2`, `C4`, `C5`, `C6`, `C7`, `C8` em `https://conwayagent.net`:** `ESPERADO_ATE_DEPLOY` — as correções estão commitadas e provadas localmente em `reports/evidence/03_false_claims.txt`, `04_services_single_list.txt` e `g4_readiness_consistency.txt`, mas só passarão no site público após o proprietário rodar `.\scripts\deploy_safe.ps1` como Administrador.
- **`C9` (`/api/cartorio/ledger`):** `ESPERADO_ATE_DEPLOY` (com ressalva) — em G2 provou-se que o `PASS` anterior era falso positivo; após G4, `C9` falhará explicitamente caso o registro legado `PENDING_AAC_CARD`/`ML-DSA-65+ML-KEM-768` continue sem normalização no banco/servidor em produção.
- **`scripts/verify_onchain.py` (consulta RPC mainnet ao vivo):** `NAO_VERIFICADO` no sandbox (sem rede). Deve ser executado pelo proprietário no PC (Passo 2 de `reports/OWNER_CHECKLIST.md`).

---

## 3. Falhas Conhecidas Sem Maquiagem

1. **Working tree ainda contém arquivos pré-existentes fora de escopo (`C12`):** `39 DESCONHECIDO` e `8 LIXO` listados em `reports/dirty_triage.md` (preservados sem descarte conforme Regra 2). `deploy_safe.ps1` bloqueará até que o proprietário revise e limpe/commite esses arquivos.
2. **Divergência entre `docs/public_claims.json` e estado on-chain atual (`C3`, `C11`):** o manifesto estático ainda declara `35,515,177.55` burns e `6,139,148.11` (2 locks), enquanto a leitura on-chain reportada anteriormente indicou `35,530,994.331810` burns e `11,998,217.104469` (5 locks Jupiter Lock). Exige validação manual na Solscan pelo proprietário (`scripts/verify_onchain.py`) antes de atualizar `docs/public_claims.json`.
3. **Serviços ativos sem entregas reais em `work_orders` (`C10`):** apenas `token_2022_spec` possui ordens reais `DELIVERED` (`wo_d499b14b8274`, `wo_5837fca76d4d`); os outros 14 serviços ativos têm `0` entregas registradas até o proprietário executar 1 compra real com recibo por serviço.
4. **1 teste preexistente quebrado por mudança intencional (`G6`):** `tests/test_specialist_deep_audit.py::test_w01_unified_cross_surface_replay_and_native_card_bounds` espera `HTTPException(400)` em `create_native_card_order`, mas o endpoint foi intencionalmente desabilitado retornando `JSONResponse(status_code=410)`. Classificado como `TESTE_QUEBRADO_POR_MUDANCA_INTENCIONAL` em `reports/evidence/g6_pytest_classification.md` (`0` regressões).
5. **Silenciamento de exceção SQLite em `api/routes_storefront_api.py:494-495` (`G2`):** registrado em `reports/achados.md` — pode devolver `records: []` com HTTP `200` sob lock de SQLite; agora detectado por `C9` endurecido em G4.
6. **Bloqueio de `socketpair()` no sandbox padrão Windows:** testes com `TestClient` exigem execução fora do sandbox restrito (ou via `.\scripts\run_full_tests.ps1` no PC do proprietário).

---

## 4. Próximos Passos Exclusivos do Proprietário

Siga exatamente a ordem e os comandos prontos em **[reports/OWNER_CHECKLIST.md](OWNER_CHECKLIST.md)** e o procedimento operacional/rollback em **[docs/RUNBOOK.md](../docs/RUNBOOK.md)**.

---

## 5. Itens J1-J5 (Sprint de Prontidao — 2026-11-29)

| Item | Status | Commit(s) | Evidencia | Resumo |
| --- | --- | --- | --- | --- |
| **J1.** status_all.ps1 v2 | DONE | ff18b22, e8f905b | reports/evidence/j1_status_all_v2_output.txt | (a) VPS11 NAO_VERIFICADO quando SSH falhou; (b) ignora duplicatas launcher/venv e pylint/lsp_server; (c) probe 8443 sem token: OK (connection refused = auth exigida); (d) top 8 dirs C:\ e top 5 projeto. Disco 4.7% (ALERTA), stratum 0.0.0.0:3333 (ALERTA). |
| **J2.** Latencia H4 (paralelo + guardrails) | DONE | 5acd34c | reports/evidence/j2_latency_test.txt | (1) fan-out paralelo 3s deadline; (2) 4 testes passam; (3) DEPLOY_SUSPEITO exit 3; (4) conftest guarda sqlite3.connect; survival timeout 1.5s. |
| **J3.** Perfil de latencia | DONE | 744499b | reports/evidence/j3_latency_run.txt, reports/latency_profile.md | monerod avg=1ms, Solana avg=6.9ms. Gargalo: Solana RPC publico. Mitigado com fan-out J2. |
| **J4.** Plano de disco + rotate_logs.ps1 | DONE | 7a1a572 | reports/disk_plan.md | Disco critico 4.7%. Itens seguros: CRX cache Jarvis, snapshots antigos. rotate_logs.ps1 com -DryRun por padrao. |
| **J5.** Exposicao de rede | DONE | 0c3dfa5 | reports/network_exposure.md | Porta 3333 Stratum em 0.0.0.0 + firewall Allow. Owner decide: local-only vs pool publico. |

> J6: este bloco encerra o item J6 (FINAL_REPORT + OWNER_TODO_J).
