<#
.SYNOPSIS
    Runs the complete pytest suite using an isolated temporary SQLite database.
.DESCRIPTION
    Sets CONWAY_DB_PATH to a temporary file in $env:TEMP so data/conway_agent.db
    is never touched, executes the ENTIRE test suite without hiding tests
    (zero -k "not ..." filters), and saves full output to reports/evidence/pytest_full_owner.txt.
#>
[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [string]$OutFile = "reports\evidence\pytest_full_owner.txt"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$TempDb = Join-Path $env:TEMP "conway_full_pytest_$Timestamp.db"
$OutPath = Join-Path $RepoRoot $OutFile
$OutDir = Split-Path -Parent $OutPath
if (-not (Test-Path $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}

Write-Host "=== Conway Full Pytest Suite ===" -ForegroundColor Cyan
Write-Host "CONWAY_DB_PATH : $TempDb"
Write-Host "Output         : $OutPath"
Write-Host "Filter (-k)    : NENHUM (bateria completa)"

$prevDb = $env:CONWAY_DB_PATH
try {
    $env:CONWAY_DB_PATH = $TempDb
    $rawOut = & $PythonExe -m pytest -q --tb=short 2>&1
    $exitCode = $LASTEXITCODE
} finally {
    if ($null -eq $prevDb) {
        Remove-Item Env:CONWAY_DB_PATH -ErrorAction SilentlyContinue
    } else {
        $env:CONWAY_DB_PATH = $prevDb
    }
    Remove-Item -Path $TempDb -ErrorAction SilentlyContinue
}

@(
    "=== Conway Full Pytest Suite ($Timestamp) ===",
    "CONWAY_DB_PATH=$TempDb",
    "EXIT_CODE=$exitCode",
    "",
    $rawOut
) | Out-File -FilePath $OutPath -Encoding utf8

Write-Host "`nFinalizado com EXIT_CODE=$exitCode. Saida salva em: $OutPath" -ForegroundColor $(if ($exitCode -eq 0) { "Green" } else { "Yellow" })
$rawOut | Select-Object -Last 20 | ForEach-Object { Write-Host $_ }
exit $exitCode

