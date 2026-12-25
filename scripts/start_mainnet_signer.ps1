# Start the Conway mainnet remote signer (loopback hot-signer) on :8443.
# The key NEVER leaves C:\conway-secrets\signer.key; the agent only talks
# to this server via HTTP on localhost.
#
# P0-1 (audit 2026-09-14): the signer REQUIRES a Bearer token. This script
# generates (once) a cryptographically random token, persists it at
# C:\conway-secrets\signer_auth_token and passes it to the server. It does NOT
# print the token (hardening step 1); copy it into .secrets\.env with an editor.
#
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\start_mainnet_signer.ps1 [-RequirePQTransport]
# Check:  POST http://127.0.0.1:8443/ WITHOUT the token -> HTTP 401 = UP + auth ON.
#         (An unauthenticated 400 response would mean auth is OFF — do not use.)

param(
    [switch]$RequirePQTransport
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $Root 'venv\Scripts\python.exe'
$Server = Join-Path $Root 'scripts\remote_signer_server.py'
$KeyFile = 'C:\conway-secrets\signer.key'
$TokenFile = 'C:\conway-secrets\signer_auth_token'
$PqIdentityFile = 'C:\conway-secrets\signer_pq_transport.json'
$PqPubFile = 'C:\conway-secrets\signer_pq_transport_pub.json'

if (-not (Test-Path $KeyFile)) { throw "Key file missing: $KeyFile" }

# --- Auth token: generate once, reuse forever (rotation = delete the file). ---
if (Test-Path $TokenFile) {
    $AuthToken = (Get-Content $TokenFile -Raw).Trim()
    if (-not $AuthToken) { throw "Token file exists but is empty: $TokenFile" }
}
else {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $AuthToken = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    [System.IO.File]::WriteAllText($TokenFile, $AuthToken)
    Write-Host "Generated NEW auth token -> $TokenFile"
}

$secretsEnv = Join-Path $Root '.secrets\.env'
$envRequiresPq = $false
if (Test-Path $secretsEnv) {
    $envRequiresPq = [bool](Select-String -Path $secretsEnv -Pattern '^\s*MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED\s*=\s*true\b' -Quiet)
}
$requirePq = $RequirePQTransport.IsPresent -or (($env:SIGNER_PQ_TRANSPORT_REQUIRED -as [string]) -eq 'true') -or ($envRequiresPq -and (Test-Path $PqIdentityFile))
if ($requirePq -and -not (Test-Path $PqIdentityFile)) {
    throw "PQ transport required, but identity file missing: $PqIdentityFile (run signer_control_plane.py init-pq-transport)"
}

$existing = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
Where-Object { $_.CommandLine -like '*remote_signer_server.py*' }
if ($existing) {
    $gateOpen = $false
    if (Test-Path $PqPubFile) {
        try {
            $env:CONWAY_SIGNER_HEALTH_TOKEN = $AuthToken
            $env:CONWAY_SIGNER_HEALTH_PUB = $PqPubFile
            $pqGate = & $VenvPython -c "import json, os, urllib.request; from pathlib import Path; from security import pq_transport as pqt; tok=os.environ['CONWAY_SIGNER_HEALTH_TOKEN']; b=json.loads(Path(os.environ['CONWAY_SIGNER_HEALTH_PUB']).read_text(encoding='utf-8')); payload=json.dumps({'jsonrpc':'2.0','id':1,'method':'health','params':[]}).encode('utf-8'); outer,s=pqt.encrypt_rpc_request(b, payload, auth_token=tok, request_id='hc1'); req=urllib.request.Request('http://127.0.0.1:8443/', data=json.dumps(outer).encode(), headers={'Content-Type':'application/json','Authorization':f'Bearer {tok}'}, method='POST'); resp=json.loads(urllib.request.urlopen(req, timeout=4).read()); st,raw=pqt.decrypt_rpc_response(s, resp); print(json.loads(raw).get('result',{}).get('gate',''))" 2>$null
            Remove-Item Env:CONWAY_SIGNER_HEALTH_TOKEN -ErrorAction SilentlyContinue
            Remove-Item Env:CONWAY_SIGNER_HEALTH_PUB -ErrorAction SilentlyContinue
            if (($pqGate | Out-String).Trim() -eq 'OPEN') { $gateOpen = $true }
        }
        catch {
            Remove-Item Env:CONWAY_SIGNER_HEALTH_TOKEN -ErrorAction SilentlyContinue
            Remove-Item Env:CONWAY_SIGNER_HEALTH_PUB -ErrorAction SilentlyContinue
        }
    }
    if (-not $gateOpen -and -not $requirePq) {
        try {
            $hc = Invoke-RestMethod -Uri 'http://127.0.0.1:8443/' -Method POST `
                -Headers @{ Authorization = "Bearer $AuthToken" } `
                -Body '{"jsonrpc":"2.0","id":1,"method":"health","params":[]}' `
                -ContentType 'application/json' -TimeoutSec 4 -ErrorAction Stop
            if ($hc.result.gate -eq 'OPEN') { $gateOpen = $true }
        }
        catch {}
    }
    if ($gateOpen) {
        Write-Host "Signer already running and gate OPEN (PID $($existing.ProcessId)). Nothing to do."
        exit 0
    }
    Write-Host "Existing signer PID $($existing.ProcessId) has gate CLOSED (missing policy/replay/PQ env); restarting cleanly..."
    $existing | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
}

$env:SIGNER_KEY_FILE = $KeyFile
$env:SIGNER_AUTH_TOKEN = $AuthToken
$env:SIGNER_POLICY_FILE = 'C:\conway-secrets\signer_policy.json'
$env:SIGNER_REPLAY_DB = 'C:\conway-secrets\replay.db'
$env:SIGNER_DEV_ALLOW_ADMIN_ACL = 'true'
if (Test-Path $PqIdentityFile) {
    $env:SIGNER_PQ_TRANSPORT_KEY_FILE = $PqIdentityFile
}
if ($requirePq) {
    $env:SIGNER_PQ_TRANSPORT_REQUIRED = 'true'
}
$p = Start-Process -PassThru -WindowStyle Hidden -FilePath $VenvPython `
    -ArgumentList "`"$Server`"" -WorkingDirectory $Root
Start-Sleep -Seconds 3
if ($p.HasExited) { throw "Signer exited immediately (code $($p.ExitCode)). Check SIGNER_KEY_FILE / SIGNER_AUTH_TOKEN." }
Write-Host "Signer started (PID $($p.Id)) on http://127.0.0.1:8443 (auth: REQUIRED, pq_transport_loaded=$(Test-Path $PqIdentityFile), pq_required=$requirePq)"
Write-Host ""
# Hardening step 1: NEVER print the token (it ended up in terminal/IDE
# transcripts). Copy it with a text editor from the token file into
# .secrets\.env as MAINNET_SIGNER_TOKEN (same value on both sides).
Write-Host "Token file: $TokenFile  (copy its content with an editor into .secrets\.env as MAINNET_SIGNER_TOKEN; do not paste it into any chat or command line)"
