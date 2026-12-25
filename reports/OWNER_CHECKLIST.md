# OWNER CHECKLIST — Ações Exclusivas do Proprietário (Ordem Exata)

> Este checklist contém tudo o que **apenas o proprietário** pode executar fora do sandbox (com rede, privilégios de Administrador, acesso a segredos/chaves e decisões de negócio/jurídicas). Execute na ordem abaixo.

---

## Passo 1 — Revisar arquivos `DESCONHECIDO` e `LIXO` no working tree

Antes de rodar `deploy_safe.ps1` (que bloqueia se houver arquivos rastreados modificados), abra [reports/dirty_triage.md](dirty_triage.md) e decida o destino dos arquivos pré-existentes (`39 DESCONHECIDO`, `8 LIXO`).

```powershell
git status --short
# Inspecione os diffs desejados:
git diff --stat
```

- Commite o que for intencional em commits separados e limpe/arquive o que for descartável.
- **Nunca** use `git reset --hard` ou `git clean -fd` sem conferir cada arquivo em `reports/dirty_triage.md`.

---

## Passo 2 — Verificar os 5 escrows Jupiter Lock e burns on-chain (RPC público)

Execute no seu PC (com acesso à internet):

```powershell
python scripts/verify_onchain.py
```

- Revise a tabela `endereco | saldo | total` impressa no terminal e o JSON salvo em `reports/verify_onchain_<YYYY-MM-DD>.json`.
- Confira manualmente os 5 escrows do programa `LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn` na Solscan para o mint `5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump` (~`11,998,217.104469` tokens).
- Se confirmar os números na Solscan e desejar alinhar o manifesto estático aos valores atuais on-chain, atualize `docs/public_claims.json` e valide com `python scripts/claims_check.py --strict`.

---

## Passo 3 — Rodar a bateria completa de testes no seu PC

Execute sem filtros `-k "not"` e usando banco SQLite temporário isolado:

```powershell
.\scripts\run_full_tests.ps1
```

- A saída completa será gravada em `reports/evidence/pytest_full_owner.txt`.
- Compare eventuais falhas com a classificação registrada em `reports/evidence/g6_pytest_classification.md`.

---

## Passo 4 — Confirmar revogação de chaves antigas pré-GitLab

Confirme que nenhuma chave ativa vaza no histórico e que todos os achados antigos de `reports/gitleaks-baseline.json` estão revogados:

```powershell
python scripts/secret_origin_check.py
```

- Verifique o relatório gerado em `reports/secret_origin_<YYYY-MM-DD>.txt`.
- Se qualquer chave ativa aparecer como `VAZADA`, rotacione imediatamente no provedor e atualize o `.env` local (nunca commite `.env`, `.env.*` ou `llm.env`).

---

## Passo 5 — Configurar e testar webhook real de alertas operacionais

- No `.env` de produção (local, nunca rastreado pelo Git), configure `DISCORD_WEBHOOK_URL` (ou canal de alerta equivalente suportado por `agent_core/notifier.py`).
- Dispare um teste controlado após o deploy para confirmar a entrega da notificação.

---

## Passo 6 — Executar Deploy Seguro como Administrador

Abra um **PowerShell como Administrador** na raiz do repositório (com `git status --short` sem arquivos rastreados modificados) e rode:

```powershell
.\scripts\deploy_safe.ps1
```

O script executará automaticamente:
1. Checagem de zero arquivos rastreados modificados;
2. Criação da tag `pre-deploy-<yyyyMMdd-HHmmss>`;
3. Backup online seguro via `scripts/backup_restore.py`;
4. `python scripts/prove_working.py --compare-golden`;
5. Restart da tarefa agendada `ConwayAgent_Supervisor`;
6. Verificação de `http://127.0.0.1:8000/api/health` por até `120s`;
7. Execução automática de `python scripts/readiness_check.py`.

> Se `/api/health` falhar após `120s`, o script imprime os comandos exatos de rollback (não reverte sozinho, a menos que você passe `-AutoRollback`). Consulte [docs/RUNBOOK.md](../docs/RUNBOOK.md).

---

## Passo 7 — Validar `readiness_check.py` pós-deploy

Se precisar reexecutar a checagem pública após ajustes ou sincronização do `monerod`:

```powershell
python scripts/readiness_check.py
```

- Confira `reports/readiness_<YYYY-MM-DD>.json`:
  - `C1`, `C2`, `C3`, `C4`, `C5`, `C6`, `C7`, `C8`, `C9`, `C11`, `C12` devem estar `PASS` (com `C13` em `INFO`).
  - Se `C9` retornar `FAIL`, inspecione `sovereign_agent_passports` no banco (registro legado `PENDING_AAC_CARD` / `ML-DSA-65+ML-KEM-768` documentado em G2).

---

## Passo 8 — Comprar 1 vez cada serviço ativo com recibo on-chain (`C10`)

Atualmente apenas `token_2022_spec` tem ordens reais `DELIVERED` (`wo_d499b14b8274` e `wo_5837fca76d4d`). Para zerar `C10`, faça 1 pedido real pago on-chain (`POST https://conwayagent.net/api/x402/work`) para cada serviço restante do catálogo ativo (14 serviços) e verifique que cada ordem foi gravada como `DELIVERED` com `payment_signature` válida na Solana.

---

## Passo 9 — Revisão jurídica dos textos de Cartório Digital / Notário

Antes de reabilitar qualquer serviço de certificação/notário (`cartorio_*`, hoje desabilitados retornando HTTP `410`), realize revisão jurídica formal das denominações ("Cartório Digital de Agentes", "notário", "passaporte soberano") e dos termos de serviço públicos para evitar confusão com fé pública cartorial regulada.

