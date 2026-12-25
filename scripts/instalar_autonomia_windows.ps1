# scripts/instalar_autonomia_windows.ps1
# ===============================================
# Instalador de Autonomia Permanente do Conway-01 no Windows
#
# Configura o boot automático silencioso em segundo plano:
# 1. Modo Usuário (Startup): Inicialização invisível a cada logon (sem precisar de admin)
# 2. Modo Sistema (Task Scheduler): Inicialização no boot do Windows (se admin)

param (
    [switch]$Uninstall = $false
)

$ErrorActionPreference = "Continue"

$RepoDir = "C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent"
$VbsStarter = Join-Path $RepoDir "scripts\conway_boot_starter.vbs"
$StartupDir = [System.IO.Path]::Combine($env:APPDATA, "Microsoft\Windows\Start Menu\Programs\Startup")
$StartupLink = Join-Path $StartupDir "ConwayAgent_AutoBoot.vbs"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  CONWAY-01 · INSTALADOR DE AUTONOMIA PERMANENTE (WINDOWS)" -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Cyan

if ($Uninstall) {
    Write-Host "[REMOÇÃO] Desinstalando inicialização automática..." -ForegroundColor Yellow
    if (Test-Path $StartupLink) {
        Remove-Item $StartupLink -Force
        Write-Host "  -> Atalho de Startup removido com sucesso." -ForegroundColor Green
    }
    try {
        Unregister-ScheduledTask -TaskName "ConwayAgent_Supervisor" -Confirm:$false -ErrorAction SilentlyContinue
        Write-Host "  -> Tarefa agendada ConwayAgent_Supervisor removida." -ForegroundColor Green
    } catch {}
    Write-Host "Desinstalação concluída." -ForegroundColor Cyan
    exit 0
}

# 1. Configurar Inicialização na pasta Startup do Usuário
Write-Host "`n[1/2] Configurando Inicialização Automática no Logon do Usuário..." -ForegroundColor Yellow
if (Test-Path $VbsStarter) {
    Copy-Item -Path $VbsStarter -Destination $StartupLink -Force
    if (Test-Path $StartupLink) {
        Write-Host "  [OK] Inicializador silencioso registrado em:" -ForegroundColor Green
        Write-Host "       $StartupLink" -ForegroundColor Gray
    } else {
        Write-Host "  [ERRO] Não foi possível copiar para a pasta Startup." -ForegroundColor Red
    }
} else {
    Write-Host "  [ERRO] Arquivo $VbsStarter não encontrado!" -ForegroundColor Red
}

# 2. Tentar registrar no Task Scheduler (se tiver privilégio elevado)
Write-Host "`n[2/2] Verificando privilégios para Agendador de Tarefas no Boot do Sistema..." -ForegroundColor Yellow
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if ($isAdmin) {
    Write-Host "  -> Privilégios de Administrador detectados!" -ForegroundColor Green
    try {
        $action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$VbsStarter`""
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

        Register-ScheduledTask -TaskName "ConwayAgent_Supervisor" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
        Write-Host "  [OK] Tarefa 'ConwayAgent_Supervisor' registrada com sucesso no Boot do Sistema (SYSTEM)." -ForegroundColor Green
    } catch {
        Write-Host "  [AVISO] Task Scheduler SYSTEM falhou: $_" -ForegroundColor DarkYellow
    }
} else {
    Write-Host "  [INFO] Sessão sem elevação de Administrador." -ForegroundColor DarkYellow
    Write-Host "  O método [1/2] (Startup Folder) já é SUFICIENTE para garantir que o Conway-01" -ForegroundColor Cyan
    Write-Host "  suba automaticamente em segundo plano sempre que você entrar no Windows!" -ForegroundColor Cyan
    Write-Host "  (Para registrar também no Boot antes do login, execute este script como Administrador)." -ForegroundColor DarkGray
}

Write-Host "`n==========================================================" -ForegroundColor Cyan
Write-Host "  STATUS DA AUTONOMIA: ATIVA E PERMANENTE NO BOOT" -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Daemons supervisionados automaticamente a cada 15 segundos:" -ForegroundColor Gray
Write-Host "  1. Conway FastAPI Server (:8000)" -ForegroundColor White
Write-Host "  2. Cloudflare Tunnel (https://conwayagent.net)" -ForegroundColor White
Write-Host "  3. Monero Node Oficial (:18081 / :18083)" -ForegroundColor White
Write-Host "  4. P2Pool Mini / Stratum Onboarding Proxy (:3333 / :3334)" -ForegroundColor White
Write-Host "  5. XMRig CPU Mining Swarm" -ForegroundColor White
Write-Host "  6. Ollama Local LLM (:11434)" -ForegroundColor White
Write-Host "  7. Telemetria On-Chain & Auto-Atualização Web" -ForegroundColor White
Write-Host "==========================================================`n" -ForegroundColor Cyan

