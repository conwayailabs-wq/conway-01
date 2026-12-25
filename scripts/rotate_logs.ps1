<#
.SYNOPSIS
  rotate_logs.ps1 — Safe log rotation for conway-autonomous-agent.
  Compresses log files older than MaxAgeDays and backups snapshots beyond KeepLatest.

.DESCRIPTION
  Read-only by default (DryRun). Pass -Execute to actually rotate.
  NEVER touches data/, .env, .secrets, keys, or the live DB.

.PARAMETER DryRun
  Preview only — print what would be rotated without changing anything. (Default)

.PARAMETER Execute
  Actually perform rotation. Requires explicit flag.

.PARAMETER MaxAgeDays
  Rotate log files older than this many days. Default: 30.

.PARAMETER KeepLatest
  Number of DB snapshots to keep in backups/local_snapshots/. Default: 3.

.PARAMETER LogDir
  Path to the logs directory. Default: <repo>\logs

.PARAMETER SnapshotsDir
  Path to the snapshots directory. Default: <repo>\backups\local_snapshots

.EXAMPLE
  .\scripts\rotate_logs.ps1 -DryRun
  .\scripts\rotate_logs.ps1 -Execute -MaxAgeDays 14 -KeepLatest 5

.NOTES
  DO NOT execute this script without reading disk_plan.md first.
  Run with -DryRun to preview all changes before committing.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [switch]$DryRun    = $true,
    [switch]$Execute   = $false,
    [int]$MaxAgeDays   = 30,
    [int]$KeepLatest   = 3,
    [string]$LogDir,
    [string]$SnapshotsDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot  = Split-Path -Parent $ScriptDir

if (-not $LogDir)       { $LogDir       = Join-Path $RepoRoot "logs" }
if (-not $SnapshotsDir) { $SnapshotsDir = Join-Path $RepoRoot "backups\local_snapshots" }

$ActuallyExecute = $Execute.IsPresent -and (-not ($PSBoundParameters.ContainsKey("DryRun") -and $DryRun.IsPresent))
$Mode = if ($ActuallyExecute) { "EXECUTE" } else { "DRY-RUN" }

Write-Host "=== rotate_logs.ps1 [$Mode] ===" -ForegroundColor Cyan
Write-Host "LogDir:       $LogDir"
Write-Host "SnapshotsDir: $SnapshotsDir"
Write-Host "MaxAgeDays:   $MaxAgeDays"
Write-Host "KeepLatest:   $KeepLatest snapshots"
Write-Host ""

$cutoff = (Get-Date).AddDays(-$MaxAgeDays)
$totalFreed = 0

# ── 1. Rotate old log files ───────────────────────────────────────────────────
if (Test-Path $LogDir) {
    Write-Host "--- Log files in: $LogDir ---" -ForegroundColor Yellow

    $logFiles = @(Get-ChildItem -Path $LogDir -File |
                  Where-Object { $_.LastWriteTime -lt $cutoff -and $_.Extension -ne ".gz" })

    if ($logFiles.Count -eq 0) {
        Write-Host "  No log files older than $MaxAgeDays days found."
    } else {
        foreach ($file in $logFiles) {
            $sizeMB = [math]::Round($file.Length / 1MB, 2)
            $archiveName = "$($file.FullName).old.gz"
            $totalFreed += $file.Length

            if ($ActuallyExecute) {
                # Compress to .gz using GZipStream
                try {
                    $inStream  = [System.IO.File]::OpenRead($file.FullName)
                    $outStream = [System.IO.File]::Create($archiveName)
                    $gzip      = [System.IO.Compression.GZipStream]::new(
                                     $outStream,
                                     [System.IO.Compression.CompressionMode]::Compress)
                    $inStream.CopyTo($gzip)
                    $gzip.Close()
                    $outStream.Close()
                    $inStream.Close()
                    Remove-Item $file.FullName -Force
                    Write-Host "  [ROTATED] $($file.Name) ($sizeMB MB) -> $(Split-Path $archiveName -Leaf)" -ForegroundColor Green
                } catch {
                    Write-Host "  [ERROR] Failed to rotate $($file.Name): $($_.Exception.Message)" -ForegroundColor Red
                }
            } else {
                Write-Host "  [DRY-RUN] Would rotate: $($file.Name) ($sizeMB MB) -> $(Split-Path $archiveName -Leaf)"
            }
        }
    }
} else {
    Write-Host "  [SKIP] LogDir not found: $LogDir"
}

# ── 2. Trim old DB snapshots ──────────────────────────────────────────────────
Write-Host ""
if (Test-Path $SnapshotsDir) {
    Write-Host "--- DB snapshots in: $SnapshotsDir (keep latest $KeepLatest) ---" -ForegroundColor Yellow

    $snapshots = @(Get-ChildItem -Path $SnapshotsDir -File |
                   Sort-Object LastWriteTime -Descending)

    $toDelete = @($snapshots | Select-Object -Skip $KeepLatest)

    if ($toDelete.Count -eq 0) {
        Write-Host "  No excess snapshots (found $($snapshots.Count), keeping $KeepLatest)."
    } else {
        foreach ($snap in $toDelete) {
            $sizeMB = [math]::Round($snap.Length / 1MB, 2)
            $totalFreed += $snap.Length
            if ($ActuallyExecute) {
                Remove-Item $snap.FullName -Force
                Write-Host "  [DELETED] $($snap.Name) ($sizeMB MB)" -ForegroundColor Green
            } else {
                Write-Host "  [DRY-RUN] Would delete: $($snap.Name) ($sizeMB MB)"
            }
        }
    }
} else {
    Write-Host "  [SKIP] SnapshotsDir not found: $SnapshotsDir"
}

# ── Summary ───────────────────────────────────────────────────────────────────
$freedMB = [math]::Round($totalFreed / 1MB, 1)
Write-Host ""
Write-Host "=== Summary [$Mode] ===" -ForegroundColor Cyan
if ($ActuallyExecute) {
    Write-Host "Space freed: $freedMB MB"
} else {
    Write-Host "Space that would be freed: $freedMB MB"
    Write-Host ""
    Write-Host "[DRY-RUN] No files were changed. Rerun with -Execute to apply." -ForegroundColor Yellow
}

