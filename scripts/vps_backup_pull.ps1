# scripts/vps_backup_pull.ps1
# =========================================================================
# Puxa o backup SQLite mais recente da VPS WeaselCloud para o seu PC Windows
# via SCP/SSH e valida a integridade local (PRAGMA integrity_check == 'ok').
# Protege contra perda definitiva em caso de incidente ou atraso na VPS.
# =========================================================================
param(
    [Parameter(Mandatory = $true)]
    [string]$VpsHost,
    [string]$VpsUser = "root",
    [string]$RemoteDir = "/opt/conway-autonomous-agent/backups",
    [int]$KeepLocal = 30,
    [switch]$CreateFresh
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LocalPullDir = Join-Path $RepoRoot "backups\vps_pulls"
New-Item -ItemType Directory -Path $LocalPullDir -Force | Out-Null

Write-Host "[->] Consultando ultimo snapshot em ${VpsUser}@${VpsHost}:${RemoteDir}..." -ForegroundColor Cyan
$RemoteProbeCmd = if ($CreateFresh) {
    "if [ -x /usr/local/bin/conway-sqlite-backup ]; then /usr/local/bin/conway-sqlite-backup; fi; ls -1t ${RemoteDir}/conway_agent_*.db 2>/dev/null | head -n 1"
} else {
    "LATEST=`$(ls -1t ${RemoteDir}/conway_agent_*.db 2>/dev/null | head -n 1); if [ -z `"`$LATEST`" ] && [ -x /usr/local/bin/conway-sqlite-backup ]; then /usr/local/bin/conway-sqlite-backup; LATEST=`$(ls -1t ${RemoteDir}/conway_agent_*.db 2>/dev/null | head -n 1); fi; echo `"`$LATEST`""
}
$RawRemote = & ssh "${VpsUser}@${VpsHost}" "$RemoteProbeCmd"
$LatestRemote = ([string]($RawRemote -join "`n")).Trim()
if ([string]::IsNullOrWhiteSpace($LatestRemote)) {
    Write-Error "Nenhum snapshot conway_agent_*.db encontrado em ${RemoteDir} na VPS."
    exit 1
}

$FileName = Split-Path -Leaf $LatestRemote
$LocalDst = Join-Path $LocalPullDir $FileName
Write-Host "[->] Baixando $FileName -> $LocalDst ..." -ForegroundColor Yellow
& scp "${VpsUser}@${VpsHost}:${LatestRemote}" "$LocalDst"

$PythonExe = Join-Path $RepoRoot "venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) { $PythonExe = "python" }
$CheckRes = & $PythonExe -c "import sqlite3; c=sqlite3.connect(r'$LocalDst'); print(c.execute('PRAGMA integrity_check').fetchone()[0]); c.close()"
if ($CheckRes.Trim() -ne "ok") {
    Write-Error "PRAGMA integrity_check falhou em $LocalDst : $CheckRes"
    exit 1
}

$AllPulls = Get-ChildItem -Path $LocalPullDir -Filter "conway_agent_*.db" | Sort-Object CreationTime -Descending
if ($AllPulls.Count -gt $KeepLocal) {
    $AllPulls | Select-Object -Skip $KeepLocal | Remove-Item -Force
}

Write-Host "[OK] Backup da VPS verificado e salvo com seguranca no PC: $LocalDst" -ForegroundColor Green

