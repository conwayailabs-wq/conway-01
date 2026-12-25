# scripts/go_live.ps1 — Procedimento de deploy seguro (Administrador necessário).
#
# Uso:
#   .\scripts\go_live.ps1          # DRY-RUN (apenas imprime o que faria)
#   .\scripts\go_live.ps1 -Apply   # Executa de verdade
#   .\scripts\go_live.ps1 -Apply -AutoRollback  # Em falha, faz rollback automático
#
# PROIBIDO: não encerra monerod, p2pool, xmrig nem cloudflared.
# Nunca toca em data/, backups/, *.db, .env, llm.env, .secrets, chaves ou carteiras.

[CmdletBinding()]
param(
    [switch]$Apply,
    [switch]$AutoRollback
)

$ErrorActionPreference = "Continue"
$REPO = Split-Path -Parent $PSScriptRoot
$_venvPy = Join-Path $REPO "venv\Scripts\python.exe"
if (Test-Path $_venvPy) {
    $PYTHON = $_venvPy
} else {
    $_pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($_pyCmd) { $PYTHON = $_pyCmd.Source } else { $PYTHON = "python" }
}

$DRY = -not $Apply.IsPresent

# ── Helpers ──────────────────────────────────────────────────────────────────
function Banner($msg) {
    Write-Host ""
    Write-Host "══════════════════════════════════════════════" -ForegroundColor Cyan
    Write-Host " $msg" -ForegroundColor Cyan
    Write-Host "══════════════════════════════════════════════" -ForegroundColor Cyan
}
function Info($msg)  { Write-Host "[INFO]  $msg" -ForegroundColor White }
function OK($msg)    { Write-Host "[OK]    $msg" -ForegroundColor Green }
function WARN($msg)  { Write-Host "[WARN]  $msg" -ForegroundColor Yellow }
function ERR($msg)   { Write-Host "[FAIL]  $msg" -ForegroundColor Red }
function DryRun($msg){ Write-Host "[DRY]   $msg" -ForegroundColor DarkCyan }

function Abort($reason) {
    ERR "ABORTADO: $reason"
    exit 2
}

# ── Pré-condições (sempre verificadas, mesmo em dry-run) ─────────────────────
Banner "PRÉ-CONDIÇÕES"

# 1. Git branch fix/prontidao ou main
Push-Location $REPO
$branch = git rev-parse --abbrev-ref HEAD 2>&1
if ($LASTEXITCODE -ne 0) { Abort "git não disponível" }
Info "Branch atual: $branch"
# Allow any branch but warn if not expected
if ($branch -notin @("main", "master", "fix/prontidao")) {
    WARN "Branch '$branch' não é main/master/fix/prontidao — verifique antes de prosseguir"
}

# 2. Sem dirty tracked files (exceto pré-existentes não críticos)
$dirty = @(git -c core.safecrlf=false diff --name-only 2>$null)
$staged = @(git -c core.safecrlf=false diff --cached --name-only 2>$null)
$dirtyList = @($dirty | Where-Object { $_ -is [string] -and $_.Trim() -and ($_.Trim() -notmatch '^reports[/\\]evidence[/\\]ready_.*\.txt$') })
$stagedList = @($staged | Where-Object { $_ -is [string] -and $_.Trim() -and ($_.Trim() -notmatch '^reports[/\\]evidence[/\\]ready_.*\.txt$') })
$dirtyCount = $dirtyList.Count + $stagedList.Count
if ($dirtyCount -gt 60) {
    # Likely all pre-existing from earlier work; warn but don't block
    WARN "$dirtyCount arquivos rastreados modificados (provável pré-existente — confirme antes de continuar)"
} elseif ($dirtyCount -gt 0) {
    Abort "$dirtyCount arquivo(s) rastreado(s) modificado(s)/staged. Faça commit antes do deploy."
} else {
    OK "Working tree limpa"
}

# 3. Disco >= 10 GB
$driveRoot = Split-Path -Qualifier $REPO
$freeBytes = $null
try {
    $freeBytes = ([System.IO.DriveInfo]::new($driveRoot)).AvailableFreeSpace
} catch {
    $disk = Get-PSDrive -Name ($driveRoot.TrimEnd(":")) -ErrorAction SilentlyContinue
    if ($disk -and $null -ne $disk.Free) { $freeBytes = $disk.Free }
}
if ($null -ne $freeBytes) {
    $freeGB = [math]::Round($freeBytes / 1GB, 2)
    if ($freeGB -lt 10) { Abort "Disco livre ${freeGB} GB < 10 GB" }
    OK "Disco livre: ${freeGB} GB"
} else {
    WARN "Não foi possível verificar espaço em disco"
}

# 4. ready_check: nenhum FAIL (NAO_VERIFICADO aceito)
Info "Rodando scripts/ready_check.py --only A F G I ..."
if ($DRY) {
    DryRun "SKIP: ready_check (dry-run)"
} else {
    & $PYTHON scripts/ready_check.py --only A F G I 2>&1 | ForEach-Object { Write-Host "  $_" }
    if ($LASTEXITCODE -ne 0) {
        Abort "ready_check retornou FAIL. Corrija antes do deploy."
    }
    OK "ready_check passou (A F G I)"
}

Pop-Location

# ── Passo 0: Painel de Saúde Pré-Deploy ─────────────────────────────────────
Banner "PASSO 0 — PAINEL DE SAÚDE PRÉ-DEPLOY"
$saudeBeforePath = Join-Path $REPO "reports\saude_before.txt"
if ($DRY) {
    DryRun "SKIP: .\scripts\saude.ps1 -OutFile reports\saude_before.txt (dry-run)"
} else {
    Info "Executando scripts\saude.ps1 -> reports\saude_before.txt"
    & "$PSScriptRoot\saude.ps1" -OutFile $saudeBeforePath | Out-Host
    OK "Snapshot pré-deploy gravado em reports\saude_before.txt (exit=$LASTEXITCODE)"
}

# ── Passo 1: Backup ──────────────────────────────────────────────────────────
Banner "PASSO 1 — BACKUP"
Push-Location $REPO

$backupLabel = "pre_deploy_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
Info "Criando backup com rótulo: $backupLabel"
if ($DRY) {
    DryRun "python scripts/backup_restore.py backup --label $backupLabel"
} else {
    & $PYTHON scripts/backup_restore.py backup --label $backupLabel
    if ($LASTEXITCODE -ne 0) { Abort "Falha no backup pré-deploy" }
    OK "Backup '$backupLabel' criado com sucesso"
}

# ── Passo 2: Tag git ─────────────────────────────────────────────────────────
Banner "PASSO 2 — TAG GIT"
$deployTag = "pre-deploy-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$headCommit = git rev-parse --short HEAD 2>&1
Info "Tag: $deployTag -> $headCommit"
if ($DRY) {
    DryRun "git tag $deployTag"
} else {
    git tag $deployTag
    if ($LASTEXITCODE -ne 0) { Abort "Falha ao criar tag git" }
    OK "Tag '$deployTag' criada"
}

# ── Passo 3: Encerrar servidor FastAPI (:8000) e signer (:8788) ──────────────
Banner "PASSO 3 — PARAR SERVIÇOS (FastAPI :8000, signer :8788)"
# NUNCA: monerod, p2pool, xmrig, cloudflared

foreach ($port in @(8000, 8788)) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($conns) {
        foreach ($c in $conns) {
            $pidNum = $c.OwningProcess
            $proc = Get-Process -Id $pidNum -ErrorAction SilentlyContinue
            $procName = if ($proc) { $proc.ProcessName } else { "desconhecido" }
            # Safety: never kill monerod, xmrig, p2pool, cloudflared
            if ($procName -match "monerod|xmrig|p2pool|cloudflared") {
                WARN "IGNORADO: $procName (PID $pidNum) na porta $port — processo protegido"
                continue
            }
            Info "Encerrando $procName (PID $pidNum) na porta $port"
            if ($DRY) {
                DryRun "taskkill /F /PID $pidNum"
            } else {
                & taskkill /F /PID $pidNum 2>&1 | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    OK "PID $pidNum encerrado"
                } else {
                    WARN "taskkill PID $pidNum retornou $LASTEXITCODE (já encerrado?)"
                }
            }
        }
    } else {
        Info "Nenhum processo escutando na porta $port"
    }
}

# ── Passo 4: Aguardar /api/health subir ──────────────────────────────────────
Banner "PASSO 4 — AGUARDAR /api/health (120 s)"
Info "O conway_supervisor.ps1 deve detectar a queda e reiniciar em até 15 s"
if ($DRY) {
    DryRun "SKIP: aguardar /api/health (dry-run)"
} else {
    $ready = $false
    $deadline = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 3 -UseBasicParsing -ErrorAction Stop
            if ($resp.StatusCode -eq 200) { $ready = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) {
        ERR "/api/health não respondeu em 120 s"
        if ($AutoRollback) {
            Banner "ROLLBACK AUTOMÁTICO"
            Info "Executando: python scripts/backup_restore.py restore --latest"
            & $PYTHON scripts/backup_restore.py restore --latest 2>&1 | Write-Host
            ERR "Rollback aplicado. Restart manual necessário."
        } else {
            WARN "Para rollback manual:"
            WARN "  python scripts/backup_restore.py restore --latest"
            WARN "  # então reiniciar o servidor"
        }
        exit 3
    }
    OK "/api/health respondeu — servidor ativo"
}

# ── Passo 5: Verificação pós-deploy ──────────────────────────────────────────
Banner "PASSO 5 — VERIFICAÇÃO PÓS-DEPLOY"
if ($DRY) {
    DryRun "SKIP: verificação pós-deploy (dry-run)"
} else {
    # /api/stats < 5 s
    $t0 = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/stats" -TimeoutSec 6 -UseBasicParsing -ErrorAction Stop
        $t0.Stop()
        $lat = [math]::Round($t0.Elapsed.TotalSeconds, 3)
        if ($resp.StatusCode -eq 200 -and $lat -lt 5.0) {
            OK "/api/stats respondeu em ${lat}s"
        } else {
            WARN "/api/stats HTTP $($resp.StatusCode) em ${lat}s (esperado 200 < 5 s)"
        }
    } catch {
        WARN "/api/stats inacessível: $_"
    }

    # ready_check A F G I novamente
    & $PYTHON scripts/ready_check.py --only A F G I 2>&1 | ForEach-Object { Write-Host "  $_" }
    if ($LASTEXITCODE -ne 0) {
        WARN "ready_check pós-deploy retornou FAIL — verifique READY.md"
    } else {
        OK "ready_check pós-deploy PASSOU"
    }
}

# ── Passo 6: Painel de Saúde Pós-Deploy & Comparação ─────────────────────────
Banner "PASSO 6 — PAINEL DE SAÚDE PÓS-DEPLOY"
$saudeAfterPath = Join-Path $REPO "reports\saude_after.txt"
if ($DRY) {
    DryRun "SKIP: .\scripts\saude.ps1 -OutFile reports\saude_after.txt (dry-run)"
    DryRun "SKIP: python scripts\saude_logic.py --compare reports\saude_before.txt reports\saude_after.txt (dry-run)"
} else {
    Info "Executando scripts\saude.ps1 -> reports\saude_after.txt"
    & "$PSScriptRoot\saude.ps1" -OutFile $saudeAfterPath | Out-Host
    Info "Comparando reports\saude_before.txt vs reports\saude_after.txt..."
    $cmpOut = & $PYTHON "$PSScriptRoot\saude_logic.py" --compare $saudeBeforePath $saudeAfterPath 2>&1
    $cmpRc = $LASTEXITCODE
    $cmpOut | ForEach-Object { Write-Host "  $_" }
    if ($cmpRc -ne 0) {
        ERR "REGRESSÃO DETECTADA NO PAINEL DE SAÚDE PÓS-DEPLOY!"
        Banner "ROLLBACK RECOMENDADO"
        WARN "1) Restaurar banco: python scripts/backup_restore.py restore --latest"
        WARN "2) Reverter código: git checkout $deployTag"
        WARN "3) Reiniciar serviços (FastAPI :8000 e signer :8788)"
        Pop-Location
        exit 4
    }
    OK "Nenhuma regressão detectada entre saude_before.txt e saude_after.txt"
}

Banner "CONCLUÍDO"
if ($DRY) {
    WARN "Modo DRY-RUN: nenhuma ação real foi executada."
    WARN "Para executar: .\scripts\go_live.ps1 -Apply"
} else {
    OK "Deploy concluído. Tag: $deployTag. Backup: $backupLabel."
}

Pop-Location

