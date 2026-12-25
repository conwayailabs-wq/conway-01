# scripts/backup_sqlite_online.ps1
# ================================
# Atomic online backup script for Conway SQLite Database (conway_agent.db)
# Uses Python's native sqlite3.backup() API to ensure 100% WAL safety,
# preventing locking or database corruption during runtime.

param (
    [string]$AgentRepo = "c:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent",
    [int]$KeepSnapshots = 30
)

$ErrorActionPreference = "Stop"

$BackupDir = Join-Path $AgentRepo "backups"
if (-not (Test-Path $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
}

$Timestamp = (Get-Date).ToString("yyyyMMdd_HHmmss")
$BackupFile = Join-Path $BackupDir "conway_agent_$Timestamp.db"
$DbFile = Join-Path $AgentRepo "data\conway_agent.db"

Write-Host "Iniciando backup online atômico: $DbFile -> $BackupFile"

$backupScript = @"
import sqlite3
import sys

src_path = r"$DbFile"
dst_path = r"$BackupFile"

src = sqlite3.connect(src_path)
dst = sqlite3.connect(dst_path)

with dst:
    src.backup(dst, pages=5000)

dst.close()
src.close()

# Verify integrity of backup
dst_check = sqlite3.connect(dst_path)
cur = dst_check.cursor()
res = cur.execute("PRAGMA integrity_check").fetchone()
dst_check.close()

if res and res[0] == "ok":
    print("BACKUP_SUCCESS")
else:
    print(f"INTEGRITY_CHECK_FAILED: {res}")
    sys.exit(1)
"@

$tempPy = Join-Path $BackupDir "_run_backup.py"
Set-Content -Path $tempPy -Value $backupScript -Encoding UTF8

try {
    $PythonExe = Join-Path $AgentRepo "venv\Scripts\python.exe"
    if (-not (Test-Path $PythonExe)) { $PythonExe = "C:\Python314\python.exe" }
    $out = & $PythonExe $tempPy
    if ($out -match "BACKUP_SUCCESS") {
        Write-Host "Backup concluído com sucesso e integridade verificada!" -ForegroundColor Green
    } else {
        Write-Error "Falha na verificação de integridade do backup: $out"
    }
} finally {
    if (Test-Path $tempPy) {
        Remove-Item $tempPy -Force
    }
}

# Rotate old backups
$backups = Get-ChildItem -Path $BackupDir -Filter "conway_agent_*.db" | Sort-Object CreationTime -Descending
if ($backups.Count -gt $KeepSnapshots) {
    $toDelete = $backups | Select-Object -Skip $KeepSnapshots
    foreach ($old in $toDelete) {
        Write-Host "Rotacionando backup antigo: $($old.Name)"
        Remove-Item $old.FullName -Force
    }
}
