# scripts/reiniciar_servidor.ps1
# ============================================================
# Reinicia o servidor FastAPI (run_server.py :8000) e o Public Gateway (run_gateway.py :8788)
# de forma sequencial com health-check e validação ponta-a-ponta dos módulos JS da Cidade 3D.
# ============================================================

$RepoRoot = "c:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent"
$PythonExe = Join-Path $RepoRoot "venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) { $PythonExe = "C:\Python314\python.exe" }
$env:PYTHONNOUSERSITE = "1"
$RestartLockFile = Join-Path $RepoRoot "data\.conway_restarting.lock"
$dataDirInit = Join-Path $RepoRoot "data"
if (-not (Test-Path $dataDirInit)) { New-Item -ItemType Directory -Path $dataDirInit -Force | Out-Null }
Set-Content -Path $RestartLockFile -Value "$PID" -Force -ErrorAction SilentlyContinue
Write-Host "=== [CONWAY] Reiniciando Servidor Web e Public Gateway ===" -ForegroundColor Cyan

try {

# 1. Encerra processos antigos e libera portas 8000 e 8788
$procs = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*run_server.py*" -or $_.CommandLine -like "*run_gateway.py*" -or $_.CommandLine -like "*run_community_bot.py*" -or $_.CommandLine -like "*production_runner*" }

if ($procs) {
    foreach ($p in $procs) {
        Write-Host "Finalizando processo antigo (PID: $($p.ProcessId))..." -ForegroundColor Yellow
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Write-Host "[OK] Processos antigos encerrados." -ForegroundColor Green
    Start-Sleep -Seconds 2
}

# Garante liberacao das portas 8000 e 8788
$ports = @(8000, 8788)
foreach ($port in $ports) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($conns) {
        foreach ($c in $conns) {
            Write-Host "Liberando porta $port (PID: $($c.OwningProcess))..." -ForegroundColor Yellow
            taskkill /F /PID $c.OwningProcess 2>$null | Out-Null
            Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
        }
    }
}
Start-Sleep -Seconds 2

# Verifica se algum PID elevado (Admin/SYSTEM) impediu a liberacao das portas
foreach ($port in $ports) {
    $still = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($still) {
        $heldPid = ($still | Select-Object -First 1 -ExpandProperty OwningProcess)
        Write-Host "[ERRO] Porta $port continua ocupada pelo PID $heldPid (sem permissao para encerrar). Abra o PowerShell como ADMINISTRADOR e rode novamente!" -ForegroundColor Red
        exit 1
    }
}

# 2. Atualiza data/deployed_commit.txt e inicia run_server.py (:8000)
try {
    $headCommit = (& git -C $RepoRoot rev-parse HEAD 2>$null | Out-String).Trim()
    if ($headCommit) {
        $dataDir = Join-Path $RepoRoot "data"
        if (-not (Test-Path $dataDir)) { New-Item -ItemType Directory -Path $dataDir -Force | Out-Null }
        Set-Content -Path (Join-Path $dataDir "deployed_commit.txt") -Value $headCommit -NoNewline
    }
} catch {}
if ([string]::IsNullOrWhiteSpace($env:CONWAY_VPS_P2POOL_HOST)) {
    foreach ($candidateEnv in @((Join-Path $RepoRoot ".secrets\.env"), (Join-Path $RepoRoot ".env"))) {
        if (Test-Path -LiteralPath $candidateEnv) {
            $vpsMatch = Select-String -Path $candidateEnv -Pattern '^\s*CONWAY_VPS_P2POOL_HOST\s*=\s*(.+?)\s*$' -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($vpsMatch -and $vpsMatch.Matches.Count -gt 0) {
                $vpsVal = $vpsMatch.Matches[0].Groups[1].Value.Trim().Trim("'`"")
                if (-not [string]::IsNullOrWhiteSpace($vpsVal)) {
                    $env:CONWAY_VPS_P2POOL_HOST = $vpsVal
                    break
                }
            }
        }
    }
}
$serverOutLog = Join-Path $RepoRoot "logs\server_supervisor.log"
$serverErrLog = Join-Path $RepoRoot "logs\server_supervisor_err.log"
Write-Host "Iniciando novo processo run_server.py (:8000)..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe -ArgumentList "run_server.py" -WorkingDirectory $RepoRoot -WindowStyle Hidden -RedirectStandardOutput $serverOutLog -RedirectStandardError $serverErrLog

# 3. Aguarda o servidor (:8000) estar totalmente online
Write-Host "Aguardando servidor responder em http://127.0.0.1:8000/health ..." -ForegroundColor Cyan
$serverOk = $false
for ($i = 1; $i -le 15; $i++) {
    Start-Sleep -Seconds 2
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        if ($r.StatusCode -eq 200) {
            $serverOk = $true
            break
        }
    } catch {
        Write-Host "  [$i/15] Inicializando modulos Solana / Monero / x402..." -ForegroundColor DarkGray
    }
}

if (-not $serverOk) {
    Write-Host "[ERRO] Servidor nao respondeu na porta 8000 dentro do tempo limite. Verifique logs\server_supervisor_err.log" -ForegroundColor Red
    exit 1
}
Write-Host "[OK] Servidor FastAPI online na porta 8000!" -ForegroundColor Green

# 4. Inicia run_gateway.py (:8788) apos o server ja estar pronto
$gwOutLog = Join-Path $RepoRoot "logs\gateway_supervisor.log"
$gwErrLog = Join-Path $RepoRoot "logs\gateway_supervisor_err.log"
Write-Host "Iniciando novo processo run_gateway.py (:8788)..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe -ArgumentList "scripts\run_gateway.py" -WorkingDirectory $RepoRoot -WindowStyle Hidden -RedirectStandardOutput $gwOutLog -RedirectStandardError $gwErrLog

# 5. Aguarda o gateway (:8788) responder
Write-Host "Aguardando Public Gateway responder em http://127.0.0.1:8788/.well-known/security.txt ..." -ForegroundColor Cyan
$gwOk = $false
for ($j = 1; $j -le 25; $j++) {
    Start-Sleep -Seconds 1
    try {
        $gwResp = Invoke-WebRequest -Uri "http://127.0.0.1:8788/.well-known/security.txt" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($gwResp.StatusCode -eq 200) {
            $gwOk = $true
            break
        }
    } catch {
        Write-Host "  [$j/25] Aguardando gateway sincronizar com upstream..." -ForegroundColor DarkGray
    }
}

if (-not $gwOk) {
    Write-Host "[ERRO] Gateway nao respondeu na porta 8788. Verifique logs\gateway_supervisor_err.log" -ForegroundColor Red
    exit 1
} else {
    Write-Host "[OK] Public Gateway online na porta 8788!" -ForegroundColor Green
}

# 6. Inicia o Bot da Comunidade do Telegram (scripts\run_community_bot.py --daemon)
$botOutLog = Join-Path $RepoRoot "logs\community_bot.log"
$botErrLog = Join-Path $RepoRoot "logs\community_bot_err.log"
Write-Host "Iniciando Conway Community Bot Daemon (Telegram)..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe -ArgumentList "scripts\run_community_bot.py --daemon" -WorkingDirectory $RepoRoot -WindowStyle Hidden -RedirectStandardOutput $botOutLog -RedirectStandardError $botErrLog
Write-Host "[OK] Bot do Telegram iniciado em background." -ForegroundColor Green

# 6b. Nota (A-06): AutonomyLoop e DurableScheduler ja rodam dentro de run_server.py (main.py).
# Removida chamada legada de `python -m agent_core.production_runner` (sem __main__).

# 7. Validacao ponta-a-ponta dos modulos da Cidade 3D
Write-Host "`n--- Validando Endpoints da Cidade 3D via Gateway (:8788) ---" -ForegroundColor Magenta
$testUrls = @(
    "http://127.0.0.1:8788/city/js/main.js",
    "http://127.0.0.1:8788/city/js/traffic.js",
    "http://127.0.0.1:8788/city/js/renderer.js",
    "http://127.0.0.1:8788/city/js/city_plots.js",
    "http://127.0.0.1:8788/city/js/districts.js",
    "http://127.0.0.1:8788/city/js/weather.js",
    "http://127.0.0.1:8788/city/js/ui_inspector.js",
    "http://127.0.0.1:8788/city/js/wallet.js",
    "http://127.0.0.1:8788/city/js/websocket.js",
    "http://127.0.0.1:8788/city/js/minimap.js",
    "http://127.0.0.1:8788/city/js/api.js",
    "http://127.0.0.1:8788/api/city/presence",
    "http://127.0.0.1:8788/api/city/level",
    "http://127.0.0.1:8788/api/city/billboards",
    "http://127.0.0.1:8788/api/city/state/quantized",
    "http://127.0.0.1:8788/founder",
    "http://127.0.0.1:8788/astryx/tokens.css",
    "http://127.0.0.1:8788/api/v1/services/catalog",
    "http://127.0.0.1:8788/api/health",
    "http://127.0.0.1:8788/api/cognitive/brain/metrics",
    "http://127.0.0.1:8788/api/city/learning-loop",
    "http://127.0.0.1:8788/api/city/specialists",
    "http://127.0.0.1:8788/llms.txt",
    "http://127.0.0.1:8788/whitepaper"
)

foreach ($u in $testUrls) {
    try {
        $res = Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
        $name = $u.Substring($u.LastIndexOf('/') + 1)
        Write-Host "  [OK 200] $name ($($res.RawContentLength) bytes)" -ForegroundColor Green
    } catch {
        $name = $u.Substring($u.LastIndexOf('/') + 1)
        Write-Host "  [FALHA]  $name : $($_.Exception.Message)" -ForegroundColor Red
    }
    Start-Sleep -Milliseconds 150
}

Write-Host "`n[SUCESSO] Reinicializacao concluida com sucesso!" -ForegroundColor Green
Write-Host "  -> Storefront: https://conwayagent.net" -ForegroundColor Cyan
Write-Host "  -> 3D City   : https://conwayagent.net/city" -ForegroundColor Cyan
Write-Host "  -> Founder   : https://conwayagent.net/founder" -ForegroundColor Cyan
Write-Host "  -> Services  : https://conwayagent.net/api/v1/services/catalog" -ForegroundColor Cyan
Write-Host "  -> x402 Work : https://conwayagent.net/api/x402/work" -ForegroundColor Cyan
} finally {
    Remove-Item -Path $RestartLockFile -Force -ErrorAction SilentlyContinue
}
