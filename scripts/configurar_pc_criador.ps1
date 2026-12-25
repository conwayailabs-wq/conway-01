# scripts/configurar_pc_criador.ps1
# =========================================================================
# Configura tudo que fica no PC privado do Criador (zero comandos manuais):
#   - Atalho na Area de Trabalho: "Conway Jarvis (Criador).lnk"
#   - Sentinela de 2 Palmas na inicializacao do Windows (-EnableDesktopClapOnLogin)
#   - Backup SQLite atomico local imediato (-RunBackupNow)
#   - Modo Economia de Energia compativel com 2 Palmas (-ApplyPowerSaveForClaps)
#     -> Desliga apenas a tela apos 5 min; nao hiberna nem corta o microfone
#   - Opcional: inicia Ollama local (-StartOllama)
# =========================================================================
param(
    [switch]$CreateDesktopShortcut,
    [switch]$EnableDesktopClapOnLogin,
    [switch]$ApplyPowerSaveForClaps,
    [switch]$StartOllama,
    [switch]$RunBackupNow
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

if (-not ($CreateDesktopShortcut -or $EnableDesktopClapOnLogin -or $ApplyPowerSaveForClaps -or $StartOllama -or $RunBackupNow)) {
    $CreateDesktopShortcut = $true
    $RunBackupNow = $true
}

if ($CreateDesktopShortcut) {
    $Desktop = [Environment]::GetFolderPath("Desktop")
    if ([string]::IsNullOrWhiteSpace($Desktop) -and $env:USERPROFILE) {
        $Desktop = Join-Path $env:USERPROFILE "Desktop"
    }
    $ShortcutPath = Join-Path $Desktop "Conway Jarvis (Criador).lnk"
    $LauncherBat = Join-Path $RepoRoot "scripts\iniciar_jarvis_criador.bat"
    $Wsh = New-Object -ComObject WScript.Shell
    $Sc = $Wsh.CreateShortcut($ShortcutPath)
    $Sc.TargetPath = $LauncherBat
    $Sc.WorkingDirectory = $RepoRoot
    $Sc.WindowStyle = 7
    $Sc.Description = "Abrir Conway Jarvis Holograma em Tela Cheia (2 Palmas + Voz Suave PT-BR)"
    $Sc.Save()
    Write-Host "[OK] Atalho criado na Area de Trabalho: $ShortcutPath" -ForegroundColor Green
}

if ($EnableDesktopClapOnLogin) {
    $StartupDir = [Environment]::GetFolderPath("Startup")
    if ([string]::IsNullOrWhiteSpace($StartupDir) -and $env:APPDATA) {
        $StartupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
    }
    if ($StartupDir) {
        New-Item -ItemType Directory -Path $StartupDir -Force | Out-Null
        $BootCmd = "powershell -WindowStyle Hidden -NoProfile -Command `"Start-Process -WindowStyle Hidden python 'scripts\jarvis_founder_server.py'; Start-Process -WindowStyle Hidden python 'scripts\jarvis_desktop_sentinel.py'`""
        $StartScPath = Join-Path $StartupDir "Conway Jarvis Sentinela.lnk"
        $Wsh2 = New-Object -ComObject WScript.Shell
        $Sc2 = $Wsh2.CreateShortcut($StartScPath)
        $Sc2.TargetPath = "cmd.exe"
        $Sc2.Arguments = "/c $BootCmd"
        $Sc2.WorkingDirectory = $RepoRoot
        $Sc2.WindowStyle = 7
        $Sc2.Description = "Inicia Conway Jarvis Servidor + Sentinela de 2 Palmas em segundo plano ao ligar o PC"
        $Sc2.Save()
        Write-Host "[OK] Auto-start de 2 Palmas configurado em: $StartScPath" -ForegroundColor Green
    }
}

if ($ApplyPowerSaveForClaps) {
    Write-Host "[->] Aplicando plano de economia compativel com 2 palmas (monitor 5 min, suspensao Nunca)..." -ForegroundColor Cyan
    & powercfg /change monitor-timeout-ac 5
    & powercfg /change monitor-timeout-dc 5
    & powercfg /change standby-timeout-ac 0
    Write-Host "[OK] Tela desliga em 5 min mantendo microfone alerta na tomada (AC)." -ForegroundColor Green
}

if ($StartOllama) {
    $OllamaScript = Join-Path $RepoRoot "scripts\start_ollama_now.ps1"
    if (Test-Path $OllamaScript) {
        & $OllamaScript
    }
}

if ($RunBackupNow) {
    $BackupScript = Join-Path $RepoRoot "scripts\backup_sqlite_online.ps1"
    if (Test-Path $BackupScript) {
        & $BackupScript -AgentRepo $RepoRoot
    }
}
