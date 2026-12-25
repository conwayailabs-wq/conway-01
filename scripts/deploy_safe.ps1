#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Safe, fail-closed deploy and restart script for Conway Autonomous Agent (Windows).
.DESCRIPTION
    Executes the 8-step safe deployment workflow:
      1. Verifies zero modified tracked files in git (working tree + index).
      2. Creates git tag pre-deploy-<timestamp>.
      3. Runs online SQLite backup via scripts/backup_restore.py (never Copy-Item on live DB).
      4. Runs scripts/prove_working.py --compare-golden (aborts on failure).
      5. Restarts Windows Scheduled Task ConwayAgent_Supervisor.
      6. Polls /api/health up to HealthTimeoutSec (default 120s) until HTTP 200.
      7. Runs scripts/readiness_check.py.
      8. If /api/health fails after timeout, prints exact rollback commands and ONLY
         executes rollback when -AutoRollback is explicitly passed.
.NOTES
    DO NOT run this script without reviewing reports/OWNER_CHECKLIST.md first.
    Never reads or prints .env, llm.env, .secrets, keys, or wallets.
#>
[CmdletBinding()]
param(
    [switch]$AutoRollback,
    [string]$TaskName = "ConwayAgent_Supervisor",
    [string]$HealthUrl = "http://127.0.0.1:8000/api/health",
    [int]$HealthTimeoutSec = 120,
    [int]$PollIntervalSec = 5,
    [string]$PythonExe = "python"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Explicit Administrator privilege check (belt-and-suspenders alongside #Requires -RunAsAdministrator)
$currentIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($currentIdentity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Error "FATAL: scripts/deploy_safe.ps1 exige execucao como Administrador."
    exit 1
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$PreDeployTag = "pre-deploy-$Timestamp"
$BackupLabel = "pre-deploy-$Timestamp"

Write-Host "=== Conway Safe Deploy ($Timestamp) ===" -ForegroundColor Cyan
Write-Host "RepoRoot : $RepoRoot"
Write-Host "TaskName : $TaskName"
Write-Host "HealthUrl: $HealthUrl (timeout=${HealthTimeoutSec}s)"
Write-Host "AutoRollback: $($AutoRollback.IsPresent)"

# Step 1: Verify zero modified tracked files (staged or unstaged)
Write-Host "`n[1/8] Verificando zero arquivos rastreados modificados..." -ForegroundColor Yellow
$dirtyUnstaged = @(git diff --name-only)
$dirtyStaged = @(git diff --cached --name-only)
if (($dirtyUnstaged.Count -gt 0) -or ($dirtyStaged.Count -gt 0)) {
    Write-Host "FALHA: existem arquivos rastreados modificados no working tree ou index:" -ForegroundColor Red
    $dirtyUnstaged | ForEach-Object { Write-Host "  M  $_" -ForegroundColor Red }
    $dirtyStaged | ForEach-Object { Write-Host "  A  $_" -ForegroundColor Red }
    Write-Host "Abortando deploy. Resolva/commite os arquivos antes de rodar deploy_safe.ps1." -ForegroundColor Red
    exit 1
}
Write-Host "  [OK] Zero arquivos rastreados modificados." -ForegroundColor Green

# Step 2: Create pre-deploy tag
Write-Host "`n[2/8] Criando tag git $PreDeployTag..." -ForegroundColor Yellow
git tag $PreDeployTag
if ($LASTEXITCODE -ne 0) {
    Write-Error "FATAL: falha ao criar tag git $PreDeployTag."
    exit 1
}
Write-Host "  [OK] Tag criada: $PreDeployTag" -ForegroundColor Green

# Step 3: Safe online SQLite backup via backup_restore.py (never Copy-Item on live DB)
Write-Host "`n[3/8] Criando backup online seguro do banco via scripts/backup_restore.py..." -ForegroundColor Yellow
$backupOut = & $PythonExe "scripts\backup_restore.py" backup --label $BackupLabel 2>&1
$backupExit = $LASTEXITCODE
$backupOut | ForEach-Object { Write-Host "  $_" }
if ($backupExit -ne 0) {
    Write-Error "FATAL: backup_restore.py falhou (exit=$backupExit). Deploy abortado."
    exit 1
}
$LatestBackup = Get-ChildItem -Path (Join-Path $RepoRoot "backups") -Filter "*$BackupLabel*.db" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
$BackupPathDisplay = if ($LatestBackup) { $LatestBackup.FullName } else { "backups\<arquivo_criado_por_backup_restore>.db" }
Write-Host "  [OK] Backup concluido: $BackupPathDisplay" -ForegroundColor Green

# Step 4: Run prove_working.py --compare-golden
Write-Host "`n[4/8] Executando scripts/prove_working.py --compare-golden..." -ForegroundColor Yellow
$prevDbEnv = $env:CONWAY_DB_PATH
try {
    $env:CONWAY_DB_PATH = Join-Path $env:TEMP "conway_deploy_prove_$Timestamp.db"
    & $PythonExe "scripts\prove_working.py" --compare-golden
    $proveExit = $LASTEXITCODE
} finally {
    if ($null -eq $prevDbEnv) {
        Remove-Item Env:CONWAY_DB_PATH -ErrorAction SilentlyContinue
    } else {
        $env:CONWAY_DB_PATH = $prevDbEnv
    }
}
if ($proveExit -ne 0) {
    Write-Error "FATAL: prove_working.py --compare-golden falhou (exit=$proveExit). Deploy abortado antes do restart."
    exit 1
}
Write-Host "  [OK] prove_working.py --compare-golden passou (exit=0)." -ForegroundColor Green

# Step 5: Restart Scheduled Task ConwayAgent_Supervisor
Write-Host "`n[5/8] Reiniciando tarefa agendada '$TaskName'..." -ForegroundColor Yellow
$taskObj = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $taskObj) {
    Write-Error "FATAL: Tarefa agendada '$TaskName' nao encontrada."
    exit 1
}
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
Start-ScheduledTask -TaskName $TaskName
Write-Host "  [OK] Start-ScheduledTask disparado para '$TaskName'." -ForegroundColor Green

# Step 6: Poll /api/health up to HealthTimeoutSec (default 120s)
Write-Host "`n[6/8] Verificando saude em $HealthUrl (limite ${HealthTimeoutSec}s)..." -ForegroundColor Yellow
$deadline = (Get-Date).AddSeconds($HealthTimeoutSec)
$healthy = $false
$lastErr = ""
while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
        if ($resp.StatusCode -eq 200) {
            $healthy = $true
            Write-Host "  [OK] HTTP 200 recebido de $HealthUrl." -ForegroundColor Green
            break
        }
        $lastErr = "HTTP $($resp.StatusCode)"
    } catch {
        $lastErr = $_.Exception.Message
    }
    Start-Sleep -Seconds $PollIntervalSec
}

# Step 8 (Failure branch): Healthcheck failed -> print rollback commands; only execute if -AutoRollback
if (-not $healthy) {
    Write-Host "`n[FALHA] $HealthUrl nao respondeu HTTP 200 em ${HealthTimeoutSec}s. Ultimo erro: $lastErr" -ForegroundColor Red
    Write-Host "`n=== COMANDOS EXATOS DE ROLLBACK MANUAL ===" -ForegroundColor Yellow
    Write-Host "1) Voltar codigo para a tag pre-deploy:"
    Write-Host "   git checkout $PreDeployTag"
    Write-Host "2) (Se necessario) Restaurar banco (dry-run primeiro, depois --apply com token):"
    Write-Host "   $PythonExe scripts\backup_restore.py restore `"$BackupPathDisplay`""
    Write-Host "   $PythonExe scripts\backup_restore.py restore `"$BackupPathDisplay`" --token <OPERATOR_TOKEN> --apply"
    Write-Host "3) Reiniciar a tarefa agendada:"
    Write-Host "   Stop-ScheduledTask -TaskName `"$TaskName`"; Start-Sleep -Seconds 3; Start-ScheduledTask -TaskName `"$TaskName`""

    if ($AutoRollback.IsPresent) {
        Write-Host "`n[AUTO-ROLLBACK] Flag -AutoRollback ativa: revertendo codigo para $PreDeployTag e reiniciando '$TaskName'..." -ForegroundColor Magenta
        git checkout $PreDeployTag
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 3
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "[AUTO-ROLLBACK] Concluido. O banco NAO foi sobrescrito automaticamente; use backup_restore.py se necessario." -ForegroundColor Yellow
    } else {
        Write-Host "`nRollback automatico NAO executado (passe -AutoRollback para habilitar)." -ForegroundColor Cyan
    }
    exit 1
}

# Step 6b: Verify /api/stats responds within 5 seconds (J2-3: hard failure = DEPLOY_SUSPEITO)
$StatsUrl = $HealthUrl -replace "/api/health", "/api/stats"
Write-Host "`n[6b/8] Verificando /api/stats responde em < 5s ($StatsUrl)..." -ForegroundColor Yellow
$statsOk = $false
try {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $statsResp = Invoke-WebRequest -Uri $StatsUrl -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
    $sw.Stop()
    if ($statsResp.StatusCode -eq 200 -and $sw.Elapsed.TotalSeconds -lt 5.0) {
        $statsOk = $true
        Write-Host "  [OK] /api/stats respondeu em $([math]::Round($sw.Elapsed.TotalSeconds, 2))s." -ForegroundColor Green
    } else {
        Write-Host "  [DEPLOY_SUSPEITO] /api/stats respondeu HTTP $($statsResp.StatusCode) em $([math]::Round($sw.Elapsed.TotalSeconds, 2))s (limite 5s)." -ForegroundColor Red
    }
} catch {
    Write-Host "  [DEPLOY_SUSPEITO] /api/stats nao respondeu em 5s: $($_.Exception.Message)" -ForegroundColor Red
}
if (-not $statsOk) {
    Write-Host "`n[DEPLOY_SUSPEITO] /api/stats lento ou indisponivel — DEPLOY ABORTADO." -ForegroundColor Red
    Write-Host "`n=== COMANDOS EXATOS DE ROLLBACK MANUAL ===" -ForegroundColor Yellow
    Write-Host "1) Voltar codigo para a tag pre-deploy:"
    Write-Host "   git checkout $PreDeployTag"
    Write-Host "2) (Se necessario) Restaurar banco (dry-run primeiro, depois --apply com token):"
    Write-Host "   $PythonExe scripts\backup_restore.py restore `"$BackupPathDisplay`""
    Write-Host "   $PythonExe scripts\backup_restore.py restore `"$BackupPathDisplay`" --token <OPERATOR_TOKEN> --apply"
    Write-Host "3) Reiniciar a tarefa agendada:"
    Write-Host "   Stop-ScheduledTask -TaskName `"$TaskName`"; Start-Sleep -Seconds 3; Start-ScheduledTask -TaskName `"$TaskName`""
    if ($AutoRollback.IsPresent) {
        Write-Host "`n[AUTO-ROLLBACK] Flag -AutoRollback ativa: revertendo codigo para $PreDeployTag e reiniciando '$TaskName'..." -ForegroundColor Magenta
        git checkout $PreDeployTag
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 3
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "[AUTO-ROLLBACK] Concluido." -ForegroundColor Yellow
    }
    exit 3
}

# Step 7: Run readiness_check.py
Write-Host "`n[7/8] Executando scripts/readiness_check.py..." -ForegroundColor Yellow
& $PythonExe "scripts\readiness_check.py"
$readinessExit = $LASTEXITCODE
if ($readinessExit -ne 0) {
    Write-Host "[AVISO] readiness_check.py retornou exit=$readinessExit. Revise reports/readiness_*.json." -ForegroundColor Yellow
    Write-Host "Tag de rollback disponivel: $PreDeployTag | Backup: $BackupPathDisplay" -ForegroundColor Yellow
    exit $readinessExit
}

Write-Host "`n[8/8] Deploy concluido com sucesso! Tag: $PreDeployTag | Backup: $BackupPathDisplay" -ForegroundColor Green
exit 0

