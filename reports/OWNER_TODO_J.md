# OWNER TODO — Sprint J (Prontidão)

Generated: 2026-11-29. Requer ação humana — não automatizável sem risco de dados.

---

## Obrigatório (antes do próximo deploy)

### J1 — Disco crítico (4.7% livre ≈ 22 GB de 475 GB)

1. **Verificar se Jarvis está em uso:**
   ```powershell
   Get-Process -Name "jarvis*" -ErrorAction SilentlyContinue
   ```
   Se não estiver rodando, apagar o cache Chrome:
   ```powershell
   Remove-Item "data\jarvis_hud_profile\component_crx_cache" -Recurse -Force
   ```
   **Libera ≈ 188 MB**

2. **Rotacionar snapshots antigos (manter apenas os 3 mais recentes):**
   ```powershell
   # Preview:
   .\scripts\rotate_logs.ps1 -DryRun
   # Executar:
   .\scripts\rotate_logs.ps1 -Execute -KeepLatest 3
   ```
   **Libera ≈ 150–200 MB**

3. **Revisar `ts_executor/` (236 MB):**
   ```powershell
   git log --oneline -- ts_executor/ | Select-Object -First 5
   ```
   Se último commit for há mais de 30 dias, arquivar e remover.

4. **Longo prazo — Monero prune mode (~150 GB → ~40 GB):**
   - Requer parar monerod + `--prune-blockchain` na reinicialização.
   - Decisão do owner — impacto de 10–20 minutos de downtime do p2pool.

---

### J2 — Latência (deploy necessário para ativar paralelismo RPC)

5. **Deploy do branch `fix/prontidao` para ativar:**
   - Fan-out paralelo RPC com deadline 3s (`onchain_telemetry.py`)
   - Survival route timeout 1.5s (`routes_storefront_api.py`)
   - `data_quality="unavailable"` quando cache frio
   - `DEPLOY_SUSPEITO + exit 3` em `deploy_safe.ps1`

   ```powershell
   # Como Administrador:
   .\scripts\deploy_safe.ps1 -AutoRollback
   ```

6. **Validar após deploy** (rodar do terminal, não sandbox):
   ```powershell
   python scripts/profile_latency.py
   ```
   Esperado: `/api/stats` avg < 500 ms, `/api/x402/survival` avg < 200 ms.

---

### J5 — Rede: Porta 3333 Stratum exposta (decisão obrigatória)

7. **Escolha uma das duas opções:**

   **Opção A — Mineração local apenas (recomendada):**
   - Editar `scripts/conway_supervisor.ps1:208`: mudar `--stratum 0.0.0.0:3333` → `--stratum 127.0.0.1:3333`
   - Remover regra de firewall:
     ```powershell
     Remove-NetFirewallRule -DisplayName "Conway P2Pool Stratum LAN (3333-3334)"
     ```

   **Opção B — Manter pool aberto ao público:**
   - Documentar endereço do pool em `README.md` e no site.
   - Adicionar rate limiting no nível da rede se possível.

---

## Recomendado (não urgente)

### J3 — Solana RPC lento (avg 6.9 ms com endpoint público)

8. **Considerar RPC pago** (Helius, Triton, QuickNode):
   - Atualizar `SOLANA_RPC_URL` em `.secrets/.env`
   - P90 pode cair de > 500 ms para < 100 ms com endpoint dedicado

### J1 — Processos jarvis_founder_server.py (PIDs 20008 + 30044, 109h+)

9. **Verificar se estes processos são necessários:**
   ```powershell
   Get-Process -Id 20008, 30044 | Select-Object Id, CPU, StartTime, ProcessName
   ```
   Se não for usado ativamente, encerrar e remover do supervisor.

### J1 — VPS SSH não verificado

10. **Adicionar chave SSH para verificação automática:**
    ```bash
    ssh-copy-id -i ~/.ssh/id_rsa.pub conway@138.124.86.95
    ```
    Depois reexecutar `scripts/status_all.ps1` para obter VPS10/VPS11 OK.

### J4 — `backups/vps_pulls/` (230 MB)

11. **Confirmar estado do VPS antes de remover:**
    - Verificar que o VPS tem backup próprio atualizado.
    - Então: `Remove-Item backups\vps_pulls\* -Force`

---

## Status por item

| Item | Status | Owner Action | Prioridade |
|------|--------|-------------|-----------|
| J1 — Disco | ALERTA | Apagar CRX + rotacionar snapshots | 🔴 Alta |
| J1 — Stratum 3333 | ALERTA | Decisão local vs público | 🔴 Alta |
| J1 — jarvis_founder PIDs | ALERTA | Verificar uso e encerrar se obsoleto | 🟡 Média |
| J2 — Deploy paralelismo | ESPERADO_ATE_DEPLOY | `deploy_safe.ps1 -AutoRollback` | 🔴 Alta |
| J3 — RPC lento | INFO | Considerar endpoint pago | 🟢 Baixa |
| J4 — ts_executor | REVIEW | Verificar uso | 🟡 Média |
| J5 — Porta 3333 | ALERTA | Decisão Opção A ou B | 🔴 Alta |
| SSH VPS | NAO_VERIFICADO | Configurar chave SSH | 🟡 Média |

