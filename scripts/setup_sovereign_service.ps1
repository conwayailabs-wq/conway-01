# scripts/setup_sovereign_service.ps1
# ==================================
# Instala e inicializa o Conway Sovereign Agent como Serviço Permanente do Windows (Desconectado do Antigravity)
# Execute este script no seu PowerShell como Administrador.

$ErrorActionPreference = "Stop"
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " [CONWAY] Configurando Serviços Permanentes no Windows    " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

$AgentRepo = "c:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent"
$SupervisorScript = Join-Path $AgentRepo "scripts\conway_supervisor.ps1"
$CloudflaredExe = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
$TunnelToken = $env:CLOUDFLARE_TUNNEL_TOKEN
$SecretsEnvFile = Join-Path $AgentRepo ".secrets\.env"
if (-not $TunnelToken -and (Test-Path $SecretsEnvFile)) {
    Get-Content $SecretsEnvFile | ForEach-Object {
        if ($_ -match "^\s*CLOUDFLARE_TUNNEL_TOKEN\s*=\s*(.+)\s*$") {
            $TunnelToken = $Matches[1].Trim().Trim('"').Trim("'")
            $env:CLOUDFLARE_TUNNEL_TOKEN = $TunnelToken
        }
    }
}

# 1. Instalar o Cloudflared como Serviço Nativo do Windows
Write-Host "[1/3] Configurando Cloudflare Tunnel como Serviço do Windows..." -ForegroundColor Yellow
if (Test-Path $CloudflaredExe) {
    if (-not $TunnelToken) {
        Write-Host " -> AVISO: CLOUDFLARE_TUNNEL_TOKEN ausente em .secrets\.env; pulando instalacao do servico Cloudflared." -ForegroundColor Yellow
    } else {
        try {
            & $CloudflaredExe service install $TunnelToken 2>$null
            Write-Host " -> Serviço Cloudflared registrado no Windows!" -ForegroundColor Green
        } catch {
            Write-Host " -> Cloudflared já registrado ou gerenciado via supervisor." -ForegroundColor Gray
        }
    }
} else {
    Write-Host " -> cloudflared.exe não encontrado em $CloudflaredExe" -ForegroundColor Red
}

# 2. Registrar o Supervisor no Agendador de Tarefas do Windows (SYSTEM - Boot Permanente)
Write-Host "[2/3] Registrando ConwayAgent_Supervisor no Agendador de Tarefas..." -ForegroundColor Yellow
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$SupervisorScript`""
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Days 0) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName "ConwayAgent_Supervisor" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Host " -> Tarefa 'ConwayAgent_Supervisor' registrada com privilégios SYSTEM (Inicia no Boot, sem limite de 72h)!" -ForegroundColor Green

# 3. Reiniciar o Supervisor em background desacoplado imediatamente
Write-Host "[3/3] Reiniciando o Supervisor em segundo plano agora..." -ForegroundColor Yellow
Stop-ScheduledTask -TaskName "ConwayAgent_Supervisor" -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*conway_supervisor.ps1*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
Start-ScheduledTask -TaskName "ConwayAgent_Supervisor"
Start-Sleep -Seconds 3

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host " [SUCESSO] Conway Agent agora é INDEPENDENTE do Antigravity!" -ForegroundColor Green
Write-Host " Pode fechar o Antigravity, terminais e editores." -ForegroundColor Green
Write-Host " O servidor continuará 100% no ar em https://conwayagent.net" -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green

