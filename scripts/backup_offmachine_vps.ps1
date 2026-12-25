# scripts/backup_offmachine_vps.ps1
# ====================================
# Encrypts the latest verified SQLite backup locally (gzip + AES-256-GCM via Scrypt)
# and uploads only the ciphertext + SHA-256 manifest to the VPS over SSH/SCP.
# Zero secrets or plaintext DB bytes ever leave PC 1.

param (
    [string]$AgentRepo = "C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent",
    [string]$PassphraseFile = "C:\conway-secrets\offmachine_backup.pass",
    [string]$PqPubFile = "",
    [string]$VpsHost = "",
    [string]$RemoteDir = "/var/backups/conway-db",
    [int]$KeepRemoteSnapshots = 7,
    [int]$MaxSnapshotAgeHours = 12,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Resolve-VpsHost {
    param([string]$ExplicitHost, [string]$RepoPath)

    if (-not [string]::IsNullOrWhiteSpace($ExplicitHost)) {
        return $ExplicitHost.Trim()
    }
    if (-not [string]::IsNullOrWhiteSpace($env:CONWAY_OFFMACHINE_VPS_HOST)) {
        return $env:CONWAY_OFFMACHINE_VPS_HOST.Trim()
    }
    if (-not [string]::IsNullOrWhiteSpace($env:CONWAY_VPS_P2POOL_HOST)) {
        return $env:CONWAY_VPS_P2POOL_HOST.Trim()
    }

    $envFile = Join-Path $RepoPath ".env"
    if (Test-Path -LiteralPath $envFile) {
        $match = Select-String -Path $envFile -Pattern '^\s*CONWAY_VPS_P2POOL_HOST\s*=\s*(.+?)\s*$' | Select-Object -First 1
        if ($match -and $match.Matches.Count -gt 0) {
            $val = $match.Matches[0].Groups[1].Value.Trim()
            $val = $val.Trim("'`"")
            if (-not [string]::IsNullOrWhiteSpace($val)) {
                return $val
            }
        }
    }
    return ""
}

if (-not (Test-Path -LiteralPath $PassphraseFile)) {
    Write-Host "[ERRO] Arquivo de passphrase nao encontrado: $PassphraseFile" -ForegroundColor Red
    Write-Host "Gere a chave uma unica vez fora do repositorio com:" -ForegroundColor Yellow
    Write-Host "  .\venv\Scripts\python.exe .\scripts\offmachine_backup_crypto.py keygen --out `"$PassphraseFile`""
    exit 1
}

if ($KeepRemoteSnapshots -lt 1) {
    throw "KeepRemoteSnapshots deve ser >= 1."
}

if ($RemoteDir -notmatch '^/[A-Za-z0-9._/-]+$') {
    throw "RemoteDir invalido (esperado caminho POSIX absoluto seguro): $RemoteDir"
}

$PythonExe = Join-Path $AgentRepo "venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python da venv nao encontrado em: $PythonExe"
}

$CryptoScript = Join-Path $AgentRepo "scripts\offmachine_backup_crypto.py"
if (-not (Test-Path -LiteralPath $CryptoScript)) {
    throw "Script criptografico nao encontrado em: $CryptoScript"
}

$BackupDir = Join-Path $AgentRepo "backups"
$Cutoff = (Get-Date).AddHours(-$MaxSnapshotAgeHours)

$LatestDb = $null
if (Test-Path -LiteralPath $BackupDir) {
    $LatestDb = Get-ChildItem -Path $BackupDir -Filter "conway_agent_*.db" -File |
        Where-Object { $_.LastWriteTime -ge $Cutoff } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
}

if (-not $LatestDb) {
    Write-Host "[INFO] Nenhum snapshot recente (< ${MaxSnapshotAgeHours}h). Gerando backup online atomico..." -ForegroundColor Cyan
    $OnlineBackupScript = Join-Path $AgentRepo "scripts\backup_sqlite_online.ps1"
    if (-not (Test-Path -LiteralPath $OnlineBackupScript)) {
        throw "Script de backup online nao encontrado: $OnlineBackupScript"
    }
    & $OnlineBackupScript -AgentRepo $AgentRepo
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao executar backup_sqlite_online.ps1 (exit=$LASTEXITCODE)."
    }

    $LatestDb = Get-ChildItem -Path $BackupDir -Filter "conway_agent_*.db" -File |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
}

if (-not $LatestDb) {
    throw "Nenhum snapshot conway_agent_*.db disponivel em $BackupDir."
}

$StagingDir = Join-Path $env:TEMP "conway_offmachine_staging"
if (-not (Test-Path -LiteralPath $StagingDir)) {
    New-Item -ItemType Directory -Path $StagingDir -Force | Out-Null
}

$EncName = "$($LatestDb.Name).gz.enc"
$ShaName = "$EncName.sha256"
$EncPath = Join-Path $StagingDir $EncName
$ShaPath = Join-Path $StagingDir $ShaName

try {
    $ResolvedPqPub = if (-not [string]::IsNullOrWhiteSpace($PqPubFile)) {
        $PqPubFile.Trim()
    } elseif (-not [string]::IsNullOrWhiteSpace($env:CONWAY_OFFMACHINE_PQ_PUB_FILE)) {
        $env:CONWAY_OFFMACHINE_PQ_PUB_FILE.Trim()
    } else {
        ""
    }

    if (-not [string]::IsNullOrWhiteSpace($ResolvedPqPub)) {
        if (-not (Test-Path -LiteralPath $ResolvedPqPub)) {
            throw "Bundle publico PQ nao encontrado em: $ResolvedPqPub"
        }
        Write-Host "[1/4] Compactando e criptografando (CNWYBK02 PQ Hybrid X25519+ML-KEM-768+AES-256-GCM): $($LatestDb.Name)" -ForegroundColor Cyan
        $encJson = & $PythonExe $CryptoScript encrypt-pq `
            --src $LatestDb.FullName `
            --dst $EncPath `
            --pub-file $ResolvedPqPub `
            --sha256-out $ShaPath
    } else {
        Write-Host "[1/4] Compactando e criptografando (AES-256-GCM): $($LatestDb.Name)" -ForegroundColor Cyan
        $encJson = & $PythonExe $CryptoScript encrypt `
            --src $LatestDb.FullName `
            --dst $EncPath `
            --passphrase-file $PassphraseFile `
            --sha256-out $ShaPath
    }

    if ($LASTEXITCODE -ne 0) {
        throw "Falha na criptografia local do backup (exit=$LASTEXITCODE)."
    }

    $encInfo = $encJson | ConvertFrom-Json
    $LocalSha256 = ([string]$encInfo.sha256).Trim().ToLowerInvariant()
    if ([string]::IsNullOrWhiteSpace($LocalSha256)) {
        throw "SHA-256 local nao retornado pelo helper criptografico."
    }

    Write-Host ("      Original: {0:N1} MB | Gzip: {1:N1} MB | Cifrado: {2:N1} MB | SHA256: {3}" -f `
        ($encInfo.src_bytes / 1MB), ($encInfo.gz_bytes / 1MB), ($encInfo.enc_bytes / 1MB), $LocalSha256)

    if ($DryRun) {
        Write-Host "[DRY-RUN] Criptografia e manifesto validados com sucesso. Nenhum upload SSH realizado." -ForegroundColor Green
        exit 0
    }

    $ResolvedHost = Resolve-VpsHost -ExplicitHost $VpsHost -RepoPath $AgentRepo
    if ([string]::IsNullOrWhiteSpace($ResolvedHost)) {
        throw "VpsHost nao configurado (defina -VpsHost, CONWAY_OFFMACHINE_VPS_HOST ou CONWAY_VPS_P2POOL_HOST)."
    }

    Write-Host "[2/4] Garantindo diretorio remoto protegido (chmod 700): $RemoteDir" -ForegroundColor Cyan
    & ssh -o BatchMode=yes -o ConnectTimeout=10 $ResolvedHost "mkdir -p '$RemoteDir' && chmod 700 '$RemoteDir'"
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao preparar diretorio remoto na VPS (exit=$LASTEXITCODE)."
    }

    Write-Host "[3/4] Enviando artefatos cifrados via SCP..." -ForegroundColor Cyan
    & scp -o BatchMode=yes -o ConnectTimeout=15 $EncPath $ShaPath "${ResolvedHost}:${RemoteDir}/"
    if ($LASTEXITCODE -ne 0) {
        throw "Falha no upload SCP para a VPS (exit=$LASTEXITCODE)."
    }

    Write-Host "[4/4] Verificando integridade remota (sha256sum) e aplicando retencao ($KeepRemoteSnapshots)..." -ForegroundColor Cyan
    $RemoteShaOut = & ssh -o BatchMode=yes -o ConnectTimeout=10 $ResolvedHost "sha256sum '$RemoteDir/$EncName'"
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($RemoteShaOut)) {
        throw "Falha ao calcular sha256sum remoto na VPS."
    }
    $RemoteSha256 = (($RemoteShaOut -split '\s+')[0]).Trim().ToLowerInvariant()
    if ($RemoteSha256 -ne $LocalSha256) {
        throw "ALERTA DE INTEGRIDADE: SHA-256 remoto ($RemoteSha256) != local ($LocalSha256)!"
    }

    $RotateCmd = "cd '$RemoteDir' && ls -1t conway_agent_*.db.gz.enc 2>/dev/null | tail -n +$($KeepRemoteSnapshots + 1) | while read -r old; do rm -f -- `"`$old`" `"`${old}.sha256`"; done"
    & ssh -o BatchMode=yes -o ConnectTimeout=10 $ResolvedHost $RotateCmd
    if ($LASTEXITCODE -ne 0) {
        throw "Falha na rotacao remota de snapshots antigos (exit=$LASTEXITCODE)."
    }

    Write-Host "[OK] Backup off-machine concluido e autenticado na VPS: $RemoteDir/$EncName" -ForegroundColor Green
} finally {
    if (Test-Path -LiteralPath $EncPath) {
        Remove-Item -LiteralPath $EncPath -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $ShaPath) {
        Remove-Item -LiteralPath $ShaPath -Force -ErrorAction SilentlyContinue
    }
}
