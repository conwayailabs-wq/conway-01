# RUNBOOK — Operação, Verificação e Deploy Seguro (Conway Autonomous Agent)

Este runbook consolida o procedimento operacional padrão para verificação, backup, deploy seguro e rollback no ambiente Windows do Conway Autonomous Agent. Ele complementa o guia de publicação em [docs/GO_PUBLIC_RUNBOOK.md](GO_PUBLIC_RUNBOOK.md).

---

## 1. Regras de Segurança Operacional

- **Nunca** execute `Copy-Item` em `data/conway_agent.db` com o servidor ativo — use sempre `scripts/backup_restore.py` (API online `sqlite3.Connection.backup`).
- **Nunca** leia, copie ou imprima `.env`, `llm.env`, `.secrets/*`, chaves privadas ou carteiras em logs/relatórios.
- **Nunca** rode `pytest` apontando para `data/conway_agent.db`; use `CONWAY_DB_PATH` temporário (ou `.\scripts\run_full_tests.ps1`).
- **Nunca** use `git reset --hard`, `git clean`, `git checkout -- .`, `git stash` ou `force push`.

---

## 2. Ferramentas Principais

| Script | Uso | Requer Rede? | Requer Admin? |
| --- | --- | --- | --- |
| `scripts/prove_working.py --compare-golden` | Prova P1–P7 + comparação de golden snapshots em DB temporário | Não | Não |
| `scripts/verify_onchain.py` | Consulta 6 escrows Jupiter Lock + supply do mint via RPC público e compara com `docs/public_claims.json` e `/api/stats` | Sim | Não |
| `scripts/run_full_tests.ps1` | Executa bateria completa de `pytest` sem filtros `-k "not"` em DB temporário | Não | Não |
| `scripts/backup_restore.py` | Backup online (`backup --label ...`), verificação (`verify`) e restauração (`restore` dry-run / `--apply`) | Não | Não |
| `scripts/deploy_safe.ps1` | Deploy seguro em 8 passos (working tree limpo, tag `pre-deploy-*`, backup, `prove_working`, restart `ConwayAgent_Supervisor`, `/api/health`, `readiness_check`) | Sim (`/api/health` + `readiness_check`) | **Sim** |
| `scripts/readiness_check.py` | Checagem C1–C13 contra `https://conwayagent.net` e gravação em `reports/readiness_<data>.json` | Sim | Não |

---

## 3. Fluxo Padrão de Deploy Seguro

1. Confirmar que não há arquivos rastreados modificados (`git status --short`).
2. Executar verificação on-chain no PC do proprietário:
   ```powershell
   python scripts/verify_onchain.py
   ```
3. Executar a bateria completa de testes:
   ```powershell
   .\scripts\run_full_tests.ps1
   ```
4. Em **PowerShell como Administrador**, executar o deploy seguro:
   ```powershell
   .\scripts\deploy_safe.ps1
   ```
   O script automaticamente:
   - bloqueia se houver arquivos rastreados modificados;
   - cria a tag `pre-deploy-<yyyyMMdd-HHmmss>`;
   - faz backup online via `scripts/backup_restore.py backup --label pre-deploy-<timestamp>`;
   - roda `scripts/prove_working.py --compare-golden`;
   - reinicia a tarefa agendada `ConwayAgent_Supervisor`;
   - verifica `http://127.0.0.1:8000/api/health` por até `120s`;
   - roda `scripts/readiness_check.py`.
5. Validar o relatório `reports/readiness_<data>.json`.

---

## 4. Procedimento de Rollback

Se `/api/health` não responder HTTP `200` em `120s` (ou se houver regressão crítica pós-deploy):

1. Reverter o código para a tag criada antes do deploy:
   ```powershell
   git checkout pre-deploy-<TIMESTAMP>
   ```
2. (Somente se houver corrupção ou incompatibilidade de esquema no banco) Conferir o backup em modo dry-run e depois aplicar com token de operador:
   ```powershell
   python scripts/backup_restore.py verify backups\conway_agent_<TIMESTAMP>.db
   python scripts/backup_restore.py restore backups\conway_agent_<TIMESTAMP>.db
   python scripts/backup_restore.py restore backups\conway_agent_<TIMESTAMP>.db --token <OPERATOR_TOKEN> --apply
   ```
3. Reiniciar a tarefa agendada como Administrador:
   ```powershell
   Stop-ScheduledTask -TaskName "ConwayAgent_Supervisor" -ErrorAction SilentlyContinue
   Start-Sleep -Seconds 3
   Start-ScheduledTask -TaskName "ConwayAgent_Supervisor"
   ```
4. Revalidar `http://127.0.0.1:8000/api/health` e rodar `python scripts/readiness_check.py`.

> **Nota sobre `-AutoRollback`:** `scripts/deploy_safe.ps1` **não** faz rollback automático por padrão; ele apenas imprime os comandos acima. Passe `-AutoRollback` explicitamente se desejar rollback automático do código + restart da tarefa em caso de falha de `/api/health` (o banco nunca é sobrescrito automaticamente).

---

## 5. Diagnóstico Rápido Pós-Deploy

- **C4/C5 (Mineração):** Validam consistência entre `/api/stats`, `/api/pool/stats` e o HTML público. Se `monerod`/`p2pool` estiverem offline/standby e o HTML exibir `0.0 H/s`, C4/C5 passam. Se o HTML exibir hashrate ativo com API offline, C4 falha.
- **C9 (`/api/cartorio/ledger`):** Se retornar `records=[]` enquanto `data/conway_agent.db` (`?mode=ro`) tiver linhas em `sovereign_agent_passports`, C9 agora falha explicitamente (evitando falso positivo por lock/erro silenciado no SQLite).
- **C13 (`SHA-256` do DB):** Status `INFO` (não falha o script), registrando `sha256(data/conway_agent.db)` no início e fim da execução.

