<#
.SYNOPSIS
    deploy_mainnet.ps1 - Deterministic, verifiable deployment script for Conway Solana Mainnet.
.DESCRIPTION
    1. Verifies git HEAD commit.
    2. Persists expected commit hash to data/deployed_commit.txt.
    3. Terminates stale servers cleanly and waits for port release.
    4. Launches server in background.
    5. Polls http://127.0.0.1:8000/api/version and asserts live commit == git HEAD.
#>

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "=== Conway Mainnet Autonomous Deployment ===" -ForegroundColor Cyan

# 1. Get HEAD commit
$Commit = (git rev-parse HEAD).Trim()
Write-Host "[1/5] Target Git Commit: $Commit" -ForegroundColor Yellow

# 2. Persist deployed commit
if (-not (Test-Path "data")) {
    New-Item -ItemType Directory -Path "data" -Force | Out-Null
}
Set-Content -Path "data/deployed_commit.txt" -Value $Commit -NoNewline
Write-Host "[2/5] Saved to data/deployed_commit.txt" -ForegroundColor Green

# 3. Kill stale processes holding 8000
Write-Host "[3/5] Terminating stale servers..." -ForegroundColor Yellow
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | 
    Where-Object { $_.CommandLine -like '*main.py*' -or $_.CommandLine -like '*main:app*' -or $_.CommandLine -like '*uvicorn*8000*' } | 
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | 
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }

# Wait for port 8000 to be free (no Listen sockets)
$PortFree = $false
for ($i = 0; $i -lt 10; $i++) {
    $conn = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if (-not $conn) {
        $PortFree = $true
        break
    }
    Start-Sleep -Milliseconds 500
}
if (-not $PortFree) {
    Write-Error "Port 8000 could not be freed."
}
Write-Host "Port 8000 released successfully." -ForegroundColor Green

# 4. Start fresh server
Write-Host "[4/5] Starting server process..." -ForegroundColor Yellow
$Python = "python"
if (Test-Path "venv/Scripts/python.exe") {
    $Python = (Resolve-Path "venv/Scripts/python.exe").Path
}

Start-Process -FilePath $Python -ArgumentList "main.py" -WorkingDirectory $Root -WindowStyle Hidden
Write-Host "Server launched. Awaiting startup..." -ForegroundColor Yellow

# 5. Verify /api/version
$Verified = $false
$Deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $Deadline) {
    Start-Sleep -Seconds 2
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/version" -TimeoutSec 3 -ErrorAction Stop
        if ($resp -and ($resp.git_commit -eq $Commit -or $resp.deployed_commit -eq $Commit)) {
            Write-Host "[5/5] DEPLOYMENT VERIFIED: Live server running commit $($resp.git_commit.Substring(0,8))" -ForegroundColor Green
            $Verified = $true
            break
        } elseif ($resp) {
            Write-Host "Live server returned commit $($resp.git_commit) (expected $Commit)" -ForegroundColor Yellow
        }
    } catch {
        # waiting for server to answer
    }
}

if (-not $Verified) {
    Write-Error "Deployment verification timed out or version mismatch."
}

Write-Host "=== Deployment Succeeded ===" -ForegroundColor Cyan
