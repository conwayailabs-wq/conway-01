# Conway Agent · Guia de Alta Disponibilidade e Recuperação no Windows (P2.8)

Este documento descreve como configurar a execução automática e supervisão contínua dos 4 serviços do **Conway Autonomous Sovereign Agent** no Windows, garantindo recuperação automática após reboot ou queda de processos.

---

## 1. Processos Críticos Supervisionados

1. **Conway FastAPI Server** (`run_server.py` em `http://localhost:8000` via Cloudflare `https://conwayagent.net`)
2. **Cloudflare Tunnel Daemon** (`cloudflared.exe` túnel com token de produção)
3. **Monero Full Node** (`monerod.exe` com blockchain podada e ZMQ ativo em `:18083`)
4. **XMRig Mining Client** (`xmrig.exe` minerando na usina MoneroOcean / P2Pool)

---

## 2. Inicialização Automática via Agendador de Tarefas do Windows (Task Scheduler)

Para iniciar o supervisor automaticamente no boot da máquina (sem necessidade de logon de usuário):

### Passo a Passo via PowerShell (Administrador):

```powershell
# Registrar tarefa do Supervisor no Boot do Sistema
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File c:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent\scripts\conway_supervisor.ps1"
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName "ConwayAgent_Supervisor" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force
```

---

## 3. Backup Atômico e Automático do Banco SQLite (Diário)

Para executar o backup diário às 03:00 da manhã sem travar ou interromper as operações do agente:

```powershell
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File c:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent\scripts\backup_sqlite_online.ps1"
$trigger = New-ScheduledTaskTrigger -Daily -At "03:00AM"
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName "ConwayAgent_DailyBackup" -Action $action -Trigger $trigger -Principal $principal -Force
```

### Características do Backup:
- **Zero-Downtime**: Utiliza `sqlite3.backup()` nativo em páginas de 5000 buffers (~20MB/s).
- **WAL-Safe**: Lê direto das páginas compartilhadas sem gerar deadlock no servidor FastAPI.
- **Integridade Garantida**: Executa `PRAGMA integrity_check` antes de aprovar o snapshot.
- **Retenção Rotativa**: Mantém os últimos 30 backups diários, removendo os mais antigos automaticamente.

