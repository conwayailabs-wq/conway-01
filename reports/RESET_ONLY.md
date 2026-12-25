# RESET_ONLY.md — Guia de Reinicialização Pós-Reset

> **Para o dono do sistema.** Siga esta ordem exatamente. O agente de IA nunca executa esses passos (sandbox/SSH proibido).

---

## 0. Pré-requisitos (verificar uma vez)

| Item | Verificação |
|------|-------------|
| Python 3.11+ | `python --version` |
| Git configurado | `git config user.email` |
| Variáveis de ambiente | `.env` e `llm.env` presentes em `C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent\` |
| Disco ≥ 10 GB livres | `Get-PSDrive C` → Free |
| Porta 8000 livre | `Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue` |

---

## 1. Restaurar banco (se necessário)

Só faça isso se o banco `data/conway_agent.db` estiver corrompido ou ausente:

```powershell
cd C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent
python scripts/backup_restore.py restore --latest
```

> **Resultado esperado**: `Restore OK — integrity: OK — tables: N`

---

## 2. Verificar prontidão do código

```powershell
cd C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent
python scripts/ready_check.py --only A F G I
```

> **Resultado esperado**:
> ```
> [A] PASS | reports/evidence/ready_A_prove_working.txt | —
> [F] PASS | reports/evidence/ready_F_survival_emancipated.txt | —
> [G] PASS | reports/evidence/ready_G_telegram_health.txt | —
> [I] PASS | reports/evidence/ready_I_disk_latency.txt | —
> ```
>
> Se qualquer FAIL aparecer, **pare e corrija** antes de continuar.

---

## 3. Iniciar o supervisor (ponto de entrada único)

```powershell
# Em um terminal PowerShell com privilégios normais:
cd C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent
.\scripts\conway_supervisor.ps1
```

> **O supervisor cuida de tudo**:
> - Inicia o FastAPI (`main.py`) na porta 8000
> - Inicia o watchdog
> - Reinicia automaticamente se o servidor cair
> - **NÃO** gerencia monerod, p2pool, xmrig, cloudflared (esses são separados)

---

## 4. Aguardar servidor responder

```powershell
# Aguarde até 30 segundos; repita se necessário
Invoke-WebRequest -Uri http://127.0.0.1:8000/api/health -UseBasicParsing | Select-Object StatusCode, Content
```

> **Resultado esperado**: `StatusCode 200`, JSON com `"ok": true`

---

## 5. Verificar latência (opcional, confirmatório)

```powershell
Invoke-WebRequest -Uri http://127.0.0.1:8000/api/stats -UseBasicParsing | Select-Object StatusCode
Invoke-WebRequest -Uri http://127.0.0.1:8000/api/x402/survival -UseBasicParsing | Select-Object StatusCode
```

> **Resultado esperado**: ambos `200` (ou `503` para survival se onchain não estiver ativo)

---

## 6. Se precisar fazer deploy de nova versão do código

```powershell
# DRY-RUN primeiro (veja o que será feito):
.\scripts\go_live.ps1

# Executar de verdade (requer confirmação visual do dry-run):
.\scripts\go_live.ps1 -Apply

# Com rollback automático em caso de falha:
.\scripts\go_live.ps1 -Apply -AutoRollback
```

> **Pré-condições verificadas pelo script**:
> - Branch atual, disco ≥ 10 GB, ready_check passando
> - Cria backup e tag git antes de encerrar qualquer processo
> - Aguarda `/api/health` subir por 120 s
> - Em caso de falha com `-AutoRollback`: restaura o backup automaticamente

---

## 7. Iniciar serviços de mineração (separados, decisão do dono)

Esses serviços **NÃO** são iniciados pelo supervisor e requerem decisão manual:

| Serviço | Comando | Porta | Observação |
|---------|---------|-------|------------|
| monerod | `.\monerod.exe --config-file monerod.conf` | 18081 | Nó XMR |
| p2pool | `.\p2pool.exe ...` | 3333 | Pool de mineração |
| xmrig | `.\xmrig.exe -c config.json` | — | Minerador |
| cloudflared | `cloudflared tunnel run` | 8443 | Túnel externo |

> ⚠️ **Porta 3333 (p2pool stratum) escuta em 0.0.0.0** — confirme que o Firewall do Windows bloqueia acesso externo se não for intencional.

---

## 8. Verificação de segurança rápida (após qualquer deploy)

```powershell
# Apenas o dono pode decidir sobre firewall e chaves
python scripts/secret_origin_check.py

# Ver exposição de portas
Get-NetTCPConnection -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess | Sort-Object LocalPort
```

---

## Itens que SÓ o dono pode decidir

| Item | Por quê é decisão do dono |
|------|--------------------------|
| Regras de Firewall | Envolve exposição externa — risco de segurança |
| Variáveis em `.env`/`llm.env` | Contêm chaves/tokens reais |
| SSH para VPS | Acesso remoto — requer autenticação |
| Iniciar mineração | Decisão econômica/de negócio |
| Rotação de chaves | Envolve carteiras e fundos reais |
| `git push` para remoto | Envolve histórico público do código |
| Limpeza de `data/` ou `backups/` | Risco de perda irreversível de dados |

---

## Referência rápida de ports

| Porta | Serviço | Bind esperado |
|-------|---------|---------------|
| 8000 | FastAPI (main app) | 127.0.0.1 |
| 8788 | Remote signer server | 127.0.0.1 |
| 8443 | cloudflared tunnel | — |
| 3333 | p2pool stratum | ⚠️ 0.0.0.0 (requer Firewall) |
| 18081 | monerod RPC | 127.0.0.1 |

---

*Gerado em: 2026-11-29 | Branch: fix/prontidao | Repo: conway-autonomous-agent*

