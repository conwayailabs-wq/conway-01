# PROGRESS — Loop de Correções (Branch `fix/prontidao`)

| Item | Status | Commit | Evidência |
| --- | --- | --- | --- |
| Passo 0: `prove_working.py` + `PROOFS.md` + `golden/` | DONE | `d919e5f` | `reports/evidence/00_baseline.txt` |
| 1. Burns on-chain como fonte única | DONE | `e58b5a8` | `reports/evidence/01_burns_sot.txt` |
| 2. Jupiter Lock lido on-chain | DONE | `b50b453` | `reports/evidence/02_jupiter_lock.txt` |
| 3. Remover afirmações falsas (`ML-DSA`, airdrop simulado, tabela fixa de mineração, `Visa`/`Apple Pay`/`PIX`/`2035`/`:3334`) | DONE | `11b6da7` | `reports/evidence/03_false_claims.txt` |
| 4. Serviços e preços vindos de uma lista única | DONE | `88bbfff` | `reports/evidence/04_services_single_list.txt` |
| 5. Corrigir `scripts/readiness_check.py` | DONE | `a1e151f` | `reports/evidence/05_readiness_check.txt` |
| 6. Limpeza segura (`git rm --cached llm.env`, `.gitignore`, lixo sem referência) | DONE | `c1fe32c`, `011a4d1` | `reports/evidence/06_safe_cleanup.txt` |
| Entrega: `reports/FINAL_REPORT.md` + verificação final | DONE | `4af45e6` | `reports/evidence/07_final_verification.txt` |
| G1. Triagem de arquivos sujos (`dirty_triage.md` + commit KEEP) | DONE | `7eea667` | `reports/evidence/g1_dirty_triage.txt` |
| G2. Auditoria do `C9` (`/api/cartorio/ledger` PASS vs falso positivo) | DONE | `663ce51` | `reports/evidence/g2_c9_analysis.txt` |
| G3. `scripts/verify_onchain.py` + correção regex `lock=None` | DONE | `1b178ea` | `reports/evidence/g3_verify_onchain.txt` |
| G4. `readiness_check.py` (C4/C5 consistência + C13 INFO com origem) | DONE | `10ecbc4` | `reports/evidence/g4_readiness_consistency.txt` |
| G5. `scripts/deploy_safe.ps1` (Admin, backup, rollback) | DONE | `42ed36e` | `reports/evidence/g5_deploy_safe.txt` |
| G6. `pytest` completo + `scripts/run_full_tests.ps1` | DONE | `609d8b6` | `reports/evidence/g6_pytest_classification.md`, `reports/evidence/g6_full_tests.txt` |
| G7. `reports/OWNER_CHECKLIST.md`, `docs/RUNBOOK.md`, `FINAL_REPORT.md` | DONE | *(final)* | `reports/evidence/g7_final_prove.txt` |


| H1 | DONE | aa41dc2 | reports/evidence/h1_w01_fix.txt |
| H2 | DONE | aa41dc2 | reports/evidence/h2_latency.txt |
| H3 | DONE | aa41dc2 | reports/evidence/g5_h3_check.txt |

| J1 | DONE | ff18b22, e8f905b | reports/evidence/j1_status_all_v2_output.txt |
| J2 | DONE | 5acd34c | reports/evidence/j2_latency_test.txt |
| J3 | DONE | 744499b | reports/latency_profile.md, reports/evidence/j3_latency_run.txt |
| J4 | DONE | 7a1a572 | reports/disk_plan.md |
| J5 | DONE | 0c3dfa5 | reports/network_exposure.md |
| J6 | DONE | 6b7c662 | reports/FINAL_REPORT.md, reports/OWNER_TODO_J.md |
| S1 | DONE | f607277 | reports/evidence/saude_S1.txt, reports/evidence/saude_S1_prove.txt |
| S2 | DONE | 6946e76 | reports/evidence/saude_S2_pytest.txt, reports/evidence/saude_S2_prove.txt |
| S3 | DONE | 7f61866 | reports/evidence/saude_S3.txt, reports/evidence/saude_S3_prove.txt |
| S4 | DONE | 80c8dd0 | reports/evidence/saude_S4.txt, reports/evidence/saude_S4_prove.txt |
| S5 | DONE | *(este commit)* | reports/SAUDE.md, reports/evidence/saude_S5_prove.txt |
