# scripts/instalar_autostart_windows.ps1
# ============================================================
# Registra uma Tarefa Agendada no Windows (Task Scheduler) para que
# o Servidor FastAPI (:8000), Public Gateway (:8788), Bot do Telegram
# e o Agente Autonomo Conway-01 (UCBE v2.6 + 100 Especialistas)
# iniciem AUTOMATICAMENTE sempre que o Windows ligar / fizer logon.
# ============================================================

$TaskName = "ConwayAutonomousAgent_AutoStart"
$RepoRoot = "C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent"
$ScriptPath = Join-Path $RepoRoot "reiniciar_servidor.ps1"

Write-Host "=== [CONWAY] Configurando Auto-Start 24/7 no Windows ===" -ForegroundColor Cyan

$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ScriptPath`"" -WorkingDirectory $RepoRoot
$TriggerLogon = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

try {
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $TriggerLogon -Settings $Settings -Description "Auto-Start Conway Sovereign City (:8000, :8788, UCBE v2.6 Brain & 100 Specialists)" -Force | Out-Null
    Write-Host "[OK] Tarefa '$TaskName' registrada com sucesso no Agendador do Windows!" -ForegroundColor Green
    Write-Host "Sempre que o PC reiniciar, os servidores e os 100 especialistas subirao automaticamente." -ForegroundColor Green
} catch {
    Write-Host "[AVISO] Falha ao registrar no Task Scheduler, criando atalho na pasta Startup do usuario..." -ForegroundColor Yellow
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $BatPath = Join-Path $StartupDir "conway_autostart.bat"
    "@echo off`r`ncd /d `"$RepoRoot`"`r`npowershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ScriptPath`"`r`n" | Set-Content -Path $BatPath -Encoding ASCII
    Write-Host "[OK] Atalho de inicializacao automatica criado em: $BatPath" -ForegroundColor Green
}

