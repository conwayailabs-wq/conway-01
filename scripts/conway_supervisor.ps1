# scripts/conway_supervisor.ps1
# ==================================
# High-Availability Process Supervisor for Conway Autonomous Sovereign Agent
# Monitors and auto-restarts the 8 core daemons:
#   1. Monero Full Node (monerod.exe -> 127.0.0.1:18081 / :18083)
#   2. P2Pool Mini Daemon (p2pool.exe -> 0.0.0.0:3333 / :37888)
#   3. Cloudflared Tunnel (conwayagent.net -> localhost:8788)
#   4. Conway FastAPI Server (run_server.py -> 127.0.0.1:8000)
#   5. Public Gateway (scripts/run_gateway.py -> localhost:8788)
#   6. XMRig CPU Miner (xmrig.exe)
#   7. Ollama LLM Daemon (ollama serve -> localhost:11434)
#   8. Stratum Onboarding Proxy (miner_onboarding.stratum_proxy -> :3334 -> :3333)
#   9. Conway Community Telegram Bot (scripts/run_community_bot.py)

param (
    [int]$CheckIntervalSeconds = 60,
    [string]$AgentRepo = "c:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent",
    [string]$MoneroDir = "C:\Users\jefra\.gemini\antigravity\scratch\monero-node",
    [string]$XmrigDir  = "c:\Users\jefra\.gemini\antigravity\scratch\btc-puzzle-solver\xmrig",
    [string]$CloudflaredExe = "C:\Program Files (x86)\cloudflared\cloudflared.exe",
    [string]$TunnelToken = $env:CLOUDFLARE_TUNNEL_TOKEN,
    [string]$XmrWallet = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm",
    [bool]$RunLocalMonerodWhenVpsActive = $false
)

$ErrorActionPreference = "Continue"
$LogFile = Join-Path $AgentRepo "logs\supervisor.log"
$SecretsEnvFile = Join-Path $AgentRepo ".secrets\.env"
$PythonExe = Join-Path $AgentRepo "venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) { $PythonExe = "C:\Python314\python.exe" }
$env:PYTHONNOUSERSITE = "1"
$env:PYTHONUNBUFFERED = "1"
$GatewayPort = 8788

function Read-SupervisorPid {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return 0 }
    $raw = (Get-Content $Path -ErrorAction SilentlyContinue | Select-Object -First 1)
    $parsed = 0
    if ($raw -and [int]::TryParse($raw.ToString().Trim(), [ref]$parsed)) {
        return $parsed
    }
    return 0
}

function Rotate-LogIfLarge {
    param(
        [string]$Path,
        [long]$MaxBytes = 10485760
    )
    if (-not $Path -or -not (Test-Path $Path)) { return }
    try {
        $info = Get-Item -Path $Path -ErrorAction SilentlyContinue
        if ($info -and $info.Length -ge $MaxBytes) {
            Move-Item -Path $Path -Destination "$Path.1" -Force -ErrorAction SilentlyContinue
        }
    } catch {}
}

# ── Singleton guard: apenas uma instância do supervisor por vez ──────────────
$PidFile = Join-Path $AgentRepo "logs\supervisor.pid"
$existingPid = Read-SupervisorPid -Path $PidFile
if ($existingPid) {
    $existingProc = Get-Process -Id $existingPid -ErrorAction SilentlyContinue
    if ($existingProc -and ($existingProc.ProcessName -match "pwsh|powershell")) {
        Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] SINGLETON: Supervisor já em execução (PID $existingPid). Saindo para evitar duplicação."
        exit 0
    }
}
$PID | Set-Content -Path $PidFile -Force
# ─────────────────────────────────────────────────────────────────────────────
if (Test-Path $SecretsEnvFile) {
    Get-Content $SecretsEnvFile | ForEach-Object {
        if ($_ -match "^\s*CLOUDFLARE_TUNNEL_TOKEN\s*=\s*(.+)\s*$") {
            $TunnelToken = $Matches[1].Trim().Trim('"').Trim("'")
        }
        if ($_ -match "^\s*GATEWAY_PORT\s*=\s*(\d+)\s*$") {
            $GatewayPort = [int]$Matches[1].Trim()
        }
    }
}

function Log-Message {
    param([string]$Text)
    Rotate-LogIfLarge -Path $LogFile
    $ts = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    $line = "[$ts] $Text"
    Write-Host $line
    Add-Content -Path $LogFile -Value $line -ErrorAction SilentlyContinue
}

$script:pythonProcsCache = $null
$script:OllamaUnresponsiveCount = 0
$script:MoneroRpcFailCount = 0
$script:LastXmrigStartAt = [datetime]::MinValue
$script:XmrigLowRamStreak = 0
$script:LastDbBackupAt = [datetime]::MinValue
$script:ApiUnhealthyStreak = 0
$script:GwUnhealthyStreak = 0
$script:CloudflaredUnreadyStreak = 0
$script:VpsEdgeProxyLogged = $false
function Test-WatchdogActive {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $ar = $client.BeginConnect("127.0.0.1", 8765, $null, $null)
        $ok = $ar.AsyncWaitHandle.WaitOne(250, $false)
        if ($ok -and $client.Connected) {
            $client.EndConnect($ar)
            $client.Close()
            return $true
        }
        $client.Close()
    } catch {}
    return $false
}
function Get-ConwayPythonProcs {
    if ($null -eq $script:pythonProcsCache) {
        $script:pythonProcsCache = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue)
    }
    return $script:pythonProcsCache
}

Log-Message "=== Iniciando Conway Process Supervisor (9 Daemons) ==="

# Sync deployed_commit.txt with HEAD so watchdog version check never false-warns
try {
    $headCommit = (& git -C $AgentRepo rev-parse HEAD 2>$null | Out-String).Trim()
    if ($headCommit) {
        $dataDir = Join-Path $AgentRepo "data"
        if (-not (Test-Path $dataDir)) { New-Item -ItemType Directory -Path $dataDir -Force | Out-Null }
        Set-Content -Path (Join-Path $dataDir "deployed_commit.txt") -Value $headCommit -NoNewline
    }
} catch {}

# Startup Hook: Seed recurring scheduler jobs
try {
    Log-Message "INFO: Executando seed de jobs autônomos no SQLite ($PythonExe)..."
    $seedScript = Join-Path $AgentRepo "scripts\seed_scheduler_jobs.py"
    & $PythonExe $seedScript
} catch {
    Log-Message "AVISO: Falha ao executar seed_scheduler_jobs.py: $_"
}

while ($true) {
    $script:pythonProcsCache = $null
    $lockPid = Read-SupervisorPid -Path $PidFile
    if ($lockPid -and ($lockPid -ne $PID)) {
        $lockProc = Get-Process -Id $lockPid -ErrorAction SilentlyContinue
        if ($lockProc -and ($lockProc.ProcessName -match "pwsh|powershell")) {
            Log-Message "SINGLETON: Lock pertence ao PID $lockPid. Encerrando instância duplicada ($PID)."
            exit 0
        }
    }
    $restartLock = Join-Path $AgentRepo "data\.conway_restarting.lock"
    if (Test-Path -LiteralPath $restartLock) {
        try {
            $lockAgeSec = ((Get-Date) - (Get-Item -LiteralPath $restartLock).LastWriteTime).TotalSeconds
            if ($lockAgeSec -lt 180) {
                Log-Message "INFO: Restart controlado em andamento (.conway_restarting.lock) — aguardando para evitar conflito de porta/bot."
                Start-Sleep -Seconds 5
                continue
            } else {
                Remove-Item -LiteralPath $restartLock -Force -ErrorAction SilentlyContinue
            }
        } catch {}
    }
    # 0. Detectar se VPS P2Pool esta ativo ANTES de iniciar monerod.exe local ocioso (M7)
    $useVpsP2Pool = $false
    $vpsHostVal = if (-not [string]::IsNullOrWhiteSpace($env:CONWAY_VPS_P2POOL_HOST)) { $env:CONWAY_VPS_P2POOL_HOST.Trim() } else { "" }
    if (-not $vpsHostVal) {
        foreach ($candidateEnv in @($SecretsEnvFile, (Join-Path $AgentRepo ".env"))) {
            if (Test-Path -LiteralPath $candidateEnv) {
                $vpsMatch = Select-String -Path $candidateEnv -Pattern '^\s*CONWAY_VPS_P2POOL_HOST\s*=\s*(.+?)\s*$' -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($vpsMatch -and $vpsMatch.Matches.Count -gt 0) {
                    $candidateVal = $vpsMatch.Matches[0].Groups[1].Value.Trim().Trim("'`"")
                    if (-not [string]::IsNullOrWhiteSpace($candidateVal)) {
                        $vpsHostVal = $candidateVal
                        break
                    }
                }
            }
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($vpsHostVal)) {
        $useVpsP2Pool = $true
    }

    # 1. Monero Full Node (monerod.exe) — pula reinicio local quando VPS P2Pool esta ativo (salvo -RunLocalMonerodWhenVpsActive)
    $moneroProc = Get-Process -Name "monerod" -ErrorAction SilentlyContinue
    if ($useVpsP2Pool -and -not $RunLocalMonerodWhenVpsActive) {
        if ($moneroProc) {
            Log-Message "[M7_RAM_OPT] VPS P2Pool ativo — encerrando monerod.exe local ocioso para liberar RAM/disco no PC1."
            Stop-Process -Name "monerod" -Force -ErrorAction SilentlyContinue
        }
        $isMoneroSynced = $false
    } else {
        if (-not $moneroProc) {
            Log-Message "ALERTA: monerod.exe não está em execução! Reiniciando nó com RPC restrito..."
            $moneroArgs = "--prune-blockchain --sync-pruned-blocks --data-dir `"$MoneroDir\data`" --zmq-pub tcp://127.0.0.1:18083 --out-peers 12 --in-peers 8 --enable-dns-blocklist --rpc-bind-ip 127.0.0.1"
            Start-Process -FilePath "$MoneroDir\monerod.exe" -ArgumentList $moneroArgs -WorkingDirectory $MoneroDir -WindowStyle Hidden
        } else {
            # Manter BelowNormal para que o sync LMDB nunca trave Conway (:8000) ou Ollama (:11434)
            $moneroProc | Where-Object { $_.PriorityClass -ne 'BelowNormal' } | ForEach-Object {
                try { $_.PriorityClass = 'BelowNormal' } catch {}
            }
        }

        $isMoneroSynced = $false
        $moneroRpcOk = $false
        for ($mTry = 0; $mTry -lt 2; $mTry++) {
            try {
                $monoStatus = Invoke-RestMethod -Uri "http://127.0.0.1:18081/json_rpc" -Method POST -Body '{"jsonrpc":"2.0","id":"0","method":"get_info"}' -ContentType "application/json" -TimeoutSec 10 -ErrorAction Stop
                $moneroRpcOk = $true
                $script:MoneroRpcFailCount = 0
                $hVal = [long]$monoStatus.result.height
                $tVal = [long]($monoStatus.result.target_height)
                if ($hVal -gt 3000000 -and ($monoStatus.result.synchronized -eq $true -or ($tVal -gt 0 -and ($tVal - $hVal) -le 100))) {
                    $isMoneroSynced = $true
                }
                break
            } catch {
                if ($mTry -eq 0) { Start-Sleep -Seconds 2 }
            }
        }
        if (-not $moneroRpcOk) {
            $script:MoneroRpcFailCount++
            if ($script:MoneroRpcFailCount -lt 10 -and (Get-Process -Name "p2pool" -ErrorAction SilentlyContinue)) {
                $isMoneroSynced = $true
            }
        }
    }

    # 2. P2Pool Mini Daemon (p2pool.exe) — apenas quando monerod local estiver 100% sincronizado e VPS desativado
    $freeRamMb = 0
    if ($isMoneroSynced) {
        try {
            $osMem = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
            if ($osMem -and $osMem.FreePhysicalMemory) {
                $freeRamMb = [int][math]::Round($osMem.FreePhysicalMemory / 1024.0, 0)
            }
        } catch {}
    }
    $p2poolProc = Get-Process -Name "p2pool" -ErrorAction SilentlyContinue
    if ($useVpsP2Pool) {
        if ($p2poolProc) {
            Log-Message "[VPS_P2POOL] Pool comunitaria na VPS ativa — encerrando p2pool.exe local para liberar ~1.1 GB RAM."
            Stop-Process -Name "p2pool" -Force -ErrorAction SilentlyContinue
        }
    } elseif (-not $isMoneroSynced) {
        if ($p2poolProc) {
            Log-Message "[OTIMIZACAO] Monerod sincronizando — pausando p2pool.exe para liberar RAM e acelerar sincronização..."
            Stop-Process -Name "p2pool" -Force -ErrorAction SilentlyContinue
        }
    } elseif (-not $p2poolProc) {
        if ($freeRamMb -gt 0 -and $freeRamMb -lt 2500) {
            Log-Message "[RAM_GUARD] RAM livre (${freeRamMb} MB) < 2500 MB — adiando inicio do p2pool.exe para preservar o agente."
        } else {
            Log-Message "ALERTA: monerod sincronizado e p2pool.exe parado! Iniciando P2Pool Mini (RAM livre: ${freeRamMb} MB)..."
            $p2poolDataDir = Join-Path $MoneroDir "p2pool-data"
            if (-not (Test-Path $p2poolDataDir)) { New-Item -ItemType Directory -Path $p2poolDataDir -Force | Out-Null }
            $p2poolArgs = "--host 127.0.0.1 --rpc-port 18081 --zmq-port 18083 --wallet $XmrWallet --mini --stratum 127.0.0.1:3333 --p2p 0.0.0.0:37888 --data-api `"$p2poolDataDir`" --local-api"
            Start-Process -FilePath "$MoneroDir\p2pool.exe" -ArgumentList $p2poolArgs -WorkingDirectory $MoneroDir -WindowStyle Hidden
        }
    }

    # 3. Cloudflared Tunnel (anchored 24/7 on VPS when CONWAY_VPS_EDGE_PROXY=true, else local)
    $useVpsEdgeProxy = $false
    $edgeProxyVal = if (-not [string]::IsNullOrWhiteSpace($env:CONWAY_VPS_EDGE_PROXY)) { $env:CONWAY_VPS_EDGE_PROXY.Trim() } else { "" }
    if (-not $edgeProxyVal) {
        foreach ($candidateEnv in @($SecretsEnvFile, (Join-Path $AgentRepo ".env"))) {
            if (Test-Path -LiteralPath $candidateEnv) {
                $epMatch = Select-String -Path $candidateEnv -Pattern '^\s*CONWAY_VPS_EDGE_PROXY\s*=\s*(.+?)\s*$' -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($epMatch -and $epMatch.Matches.Count -gt 0) {
                    $edgeProxyVal = $epMatch.Matches[0].Groups[1].Value.Trim().Trim("'`"")
                    break
                }
            }
        }
    }
    if ($edgeProxyVal.ToLower() -eq "true" -and $useVpsP2Pool) {
        $useVpsEdgeProxy = $true
    }

    $cfProc = Get-Process -Name "cloudflared" -ErrorAction SilentlyContinue
    if ($useVpsEdgeProxy) {
        if ($cfProc) {
            Log-Message "[VPS_EDGE_PROXY] Cloudflared 24/7 ativo na VPS — encerrando cloudflared.exe local para roteamento determinístico sem 1033."
            Stop-Process -Name "cloudflared" -Force -ErrorAction SilentlyContinue
        } elseif (-not $script:VpsEdgeProxyLogged) {
            $script:VpsEdgeProxyLogged = $true
            Log-Message "[VPS_EDGE_PROXY] Cloudflared ancorado na VPS ativo (tráfego entra pela VPS -> túnel reverso :18788 -> :$GatewayPort)."
        }
        $script:CloudflaredUnreadyStreak = 0
    } elseif (-not $cfProc) {
        $script:CloudflaredUnreadyStreak = 0
        if (-not $TunnelToken) {
            Log-Message "ERRO: CLOUDFLARE_TUNNEL_TOKEN ausente em .secrets/.env! Túnel não iniciado (fail-closed)."
        } else {
            $cfOutLog = Join-Path $AgentRepo "logs\cloudflared_supervisor.log"
            $cfErrLog = Join-Path $AgentRepo "logs\cloudflared_supervisor_err.log"
            Rotate-LogIfLarge -Path $cfOutLog
            Rotate-LogIfLarge -Path $cfErrLog
            Log-Message "ALERTA: cloudflared.exe não está em execução! Reiniciando túnel Cloudflare..."
            $cfArgs = "tunnel --no-autoupdate run"
            $env:TUNNEL_TOKEN = $TunnelToken
            try {
                Start-Process -FilePath $CloudflaredExe -ArgumentList $cfArgs -WorkingDirectory $AgentRepo -WindowStyle Hidden -RedirectStandardOutput $cfOutLog -RedirectStandardError $cfErrLog
            } finally {
                Remove-Item Env:TUNNEL_TOKEN -ErrorAction SilentlyContinue
            }
        }
    } else {
        # Detect half-open / disconnected tunnel (Error 1033) via localhost metrics :20241/ready
        $cfReadyOk = $false
        try {
            $cfReady = Invoke-RestMethod -Uri "http://127.0.0.1:20241/ready" -TimeoutSec 3 -ErrorAction Stop
            if ([int]($cfReady.readyConnections) -ge 1) {
                $cfReadyOk = $true
            }
        } catch {
            $cfReadyOk = $false
        }
        if ($cfReadyOk) {
            $script:CloudflaredUnreadyStreak = 0
        } else {
            $script:CloudflaredUnreadyStreak = [int]$script:CloudflaredUnreadyStreak + 1
            if ($script:CloudflaredUnreadyStreak -ge 3) {
                Log-Message "ALERTA: cloudflared sem conexões ativas por $($script:CloudflaredUnreadyStreak) ciclos (risco Error 1033) — reiniciando túnel..."
                $script:CloudflaredUnreadyStreak = 0
                Stop-Process -Name "cloudflared" -Force -ErrorAction SilentlyContinue
            }
        }
    }

    # 4 & 5. Conway FastAPI Server (:8000) + Public Gateway (:8788)
    # Yield supervision to watchdog.py (:8765 lock) when active so SYSTEM vs Limited
    # user supervisors never double-bind :8788 or fight over :8000 restarts.
    $watchdogOwnsWeb = Test-WatchdogActive
    if (-not $watchdogOwnsWeb) {
        $serverHealthy = $false
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) {
                $serverHealthy = $true
            }
        } catch {
            $serverHealthy = $false
        }

        if (-not $serverHealthy) {
            $script:ApiUnhealthyStreak += 1
            $pythonProcs = (Get-ConwayPythonProcs) | Where-Object { $_.CommandLine -like "*run_server.py*" -or $_.CommandLine -like "*main.py*" }
            if ($pythonProcs -and $script:ApiUnhealthyStreak -ge 5) {
                Log-Message "ALERTA: Conway Server travado por $($script:ApiUnhealthyStreak) ciclos — encerrando PID(s) para restart..."
                foreach ($sp in $pythonProcs) { Stop-Process -Id $sp.ProcessId -Force -ErrorAction SilentlyContinue }
                $pythonProcs = @()
                $script:ApiUnhealthyStreak = 0
            }
            if (-not $pythonProcs) {
                $env:CONWAY_REQUIRE_PPLNS_PROOF = "true"
                $env:P2POOL_DATA_API_DIR = Join-Path $MoneroDir "p2pool-data"
                if (-not [string]::IsNullOrWhiteSpace($vpsHostVal)) {
                    $env:CONWAY_VPS_P2POOL_HOST = $vpsHostVal
                }
                $srvOutLog = Join-Path $AgentRepo "logs\server_supervisor.log"
                $srvErrLog = Join-Path $AgentRepo "logs\server_supervisor_err.log"
                Rotate-LogIfLarge -Path $srvOutLog
                Rotate-LogIfLarge -Path $srvErrLog
                Log-Message "ALERTA: Conway Server não está respondendo em :8000! Iniciando run_server.py ($PythonExe)..."
                Start-Process -FilePath $PythonExe -ArgumentList "-u", "run_server.py" -WorkingDirectory $AgentRepo -WindowStyle Hidden -RedirectStandardOutput $srvOutLog -RedirectStandardError $srvErrLog
                for ($waitIdx = 0; $waitIdx -lt 6; $waitIdx++) {
                    Start-Sleep -Seconds 2
                    try {
                        $resp2 = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
                        if ($resp2.StatusCode -eq 200) {
                            $serverHealthy = $true
                            break
                        }
                    } catch {}
                }
            }
        }

        if ($serverHealthy) { $script:ApiUnhealthyStreak = 0 }

        $gwHealthy = $false
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$GatewayPort/.well-known/security.txt" -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) { $gwHealthy = $true }
        } catch {
            $gwHealthy = $false
        }
        if ($gwHealthy) { $script:GwUnhealthyStreak = 0 }
        if (-not $gwHealthy -and $serverHealthy) {
            $script:GwUnhealthyStreak += 1
            $gwProcs = (Get-ConwayPythonProcs) | Where-Object { $_.CommandLine -like "*run_gateway.py*" }
            if ($gwProcs -and $script:GwUnhealthyStreak -ge 3) {
                Log-Message "ALERTA: Public Gateway travado em :$GatewayPort por $($script:GwUnhealthyStreak) ciclos — encerrando PID(s) para restart..."
                foreach ($gp in $gwProcs) { Stop-Process -Id $gp.ProcessId -Force -ErrorAction SilentlyContinue }
                $gwProcs = @()
                $script:GwUnhealthyStreak = 0
            }
            if (-not $gwProcs) {
                $gwOutLog = Join-Path $AgentRepo "logs\gateway_supervisor.log"
                $gwErrLog = Join-Path $AgentRepo "logs\gateway_supervisor_err.log"
                Rotate-LogIfLarge -Path $gwOutLog
                Rotate-LogIfLarge -Path $gwErrLog
                Log-Message "ALERTA: Public Gateway não está respondendo em :$GatewayPort! Iniciando run_gateway.py ($PythonExe)..."
                Start-Process -FilePath $PythonExe -ArgumentList "scripts\run_gateway.py" -WorkingDirectory $AgentRepo -WindowStyle Hidden -RedirectStandardOutput $gwOutLog -RedirectStandardError $gwErrLog
            }
        }
    }

    # 6. XMRig CPU Miner — EXCLUSIVO na nossa P2Pool Soberana (VPS ou 127.0.0.1:3333); nunca usa pool externa
    # Perfil estavel 24/7: sempre --randomx-mode=light (~256 MB RAM) + prioridade Idle + histerese de 3 ciclos
    # Usa \Memory\Available MBytes (inclui standby cache reclaimable) com fallback para FreePhysicalMemory.
    $availRamMb = 0
    if ($isMoneroSynced -or $useVpsP2Pool) {
        try {
            $availCounter = Get-Counter '\Memory\Available MBytes' -ErrorAction Stop
            if ($availCounter -and $availCounter.CounterSamples.Count -gt 0) {
                $availRamMb = [int][math]::Round([double]$availCounter.CounterSamples[0].CookedValue, 0)
            }
        } catch {}
        if ($availRamMb -le 0) {
            try {
                $osMemXm = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
                if ($osMemXm -and $osMemXm.FreePhysicalMemory) {
                    $availRamMb = [int][math]::Round($osMemXm.FreePhysicalMemory / 1024.0, 0)
                }
            } catch {}
        }
        $freeRamMb = $availRamMb
    }
    $xmrigLogFile = Join-Path $AgentRepo "logs\xmrig_supervisor.log"
    # M3 Adaptive RAM-Guarded RandomX Policy (always --no-msr / zero WinRing0, 2 physical cores 0x05 for 4 MB L3):
    #   - >= 3200 MB free (3 cycles or startup) -> fast mode (2080 MiB dataset)
    #   - < 2600 MB free (3 cycles while in fast) -> step down to light mode (~256 MB)
    #   - < 200 MB free (3 cycles) -> pause xmrig to protect host & Conway Agent
    $xmrigFastStartMinMb = 3200
    $xmrigFastKeepMinMb = 2600
    $xmrigStartMinMb = 350
    $xmrigPauseMinMb = 200
    $xmrigProcs = @(Get-Process -Name "xmrig" -ErrorAction SilentlyContinue)
    if (-not ($useVpsP2Pool -or $isMoneroSynced)) {
        if ($xmrigProcs.Count -gt 0) {
            Log-Message "[FOCO PRINCIPAL] Pausando xmrig.exe até monerod + P2Pool (127.0.0.1:3333) sincronizarem (sem pool externa)..."
            Stop-Process -Name "xmrig" -Force -ErrorAction SilentlyContinue
        }
        $script:XmrigLowRamStreak = 0
        $script:XmrigFastLowRamStreak = 0
        $script:XmrigFastPromoteStreak = 0
    } else {
        $targetPool = if ($useVpsP2Pool) { "pool.conwayagent.net:3333" } else { "127.0.0.1:3333" }
        $workerTag = "conway_agent_01"
        $xmrigHttpExtra = "--http-host=127.0.0.1 --http-port=18088"
        if (-not [string]::IsNullOrWhiteSpace($env:XMRIG_HTTP_TOKEN)) {
            $xmrigHttpExtra = "$xmrigHttpExtra --http-access-token=$($env:XMRIG_HTTP_TOKEN.Trim())"
        }

        if ($xmrigProcs.Count -gt 0 -and $freeRamMb -gt 0 -and $freeRamMb -lt $xmrigPauseMinMb) {
            $script:XmrigLowRamStreak = [int]$script:XmrigLowRamStreak + 1
            if ($script:XmrigLowRamStreak -ge 3) {
                Log-Message "[RAM_GUARD] RAM disponivel (${freeRamMb} MB) < ${xmrigPauseMinMb} MB por $($script:XmrigLowRamStreak) ciclos consecutivos — pausando xmrig.exe para proteger Conway (:8000) e Signer."
                Stop-Process -Name "xmrig" -Force -ErrorAction SilentlyContinue
                $script:XmrigLowRamStreak = 0
            } else {
                Log-Message "[RAM_GUARD] Aviso de RAM disponivel (${freeRamMb} MB < ${xmrigPauseMinMb} MB, ciclo $($script:XmrigLowRamStreak)/3) — aguardando histerese."
            }
        } elseif ($xmrigProcs.Count -eq 0) {
            $script:XmrigLowRamStreak = 0
            $script:XmrigFastLowRamStreak = 0
            $script:XmrigFastPromoteStreak = 0
            if ($freeRamMb -gt 0 -and $freeRamMb -lt $xmrigStartMinMb) {
                Log-Message "[RAM_GUARD] RAM disponivel (${freeRamMb} MB) < ${xmrigStartMinMb} MB — adiando inicio do xmrig.exe para proteger o agente."
            } else {
                $desiredMode = if ($freeRamMb -ge $xmrigFastStartMinMb) { "fast" } else { "light" }
                $xmrigArgs = "-o $targetPool -u $workerTag -p x -a rx/0 -t 2 --cpu-affinity=0x05 --cpu-priority=0 --randomx-mode=$desiredMode --no-msr $xmrigHttpExtra --no-color --log-file=`"$xmrigLogFile`""
                Rotate-LogIfLarge -Path $xmrigLogFile -MaxBytes 10485760
                Log-Message "AVISO: xmrig.exe parado. Iniciando minerador M3 na NOSSA P2Pool [$targetPool] ($workerTag, RAM disponivel: ${freeRamMb} MB, mode=$desiredMode, --no-msr, priority=Idle)..."
                $script:LastXmrigStartAt = Get-Date
                Start-Process -FilePath "$XmrigDir\xmrig.exe" -ArgumentList $xmrigArgs -WorkingDirectory $XmrigDir -WindowStyle Hidden
            }
        } else {
            $script:XmrigLowRamStreak = 0
            # Garantir prioridade Idle para nunca competir com :8000, Signer ou desktop
            $xmrigProcs | Where-Object { $_.PriorityClass -ne 'Idle' } | ForEach-Object {
                try { $_.PriorityClass = 'Idle' } catch {}
            }
            $sinceStartSec = ((Get-Date) - $script:LastXmrigStartAt).TotalSeconds
            if ($sinceStartSec -ge 180) {
                $primaryXmrig = $xmrigProcs[0]
                $cmdLine = (Get-CimInstance Win32_Process -Filter "ProcessId = $($primaryXmrig.Id)" -ErrorAction SilentlyContinue).CommandLine
                $isCurrentlyFast = ($cmdLine -like "*--randomx-mode=fast*")
                $isCurrentlyLight = ($cmdLine -like "*--randomx-mode=light*")
                $targetMode = if ($isCurrentlyFast) { "fast" } else { "light" }
                $modeSwitchReason = ""

                if ($isCurrentlyFast -and $freeRamMb -gt 0 -and $freeRamMb -lt $xmrigFastKeepMinMb) {
                    $script:XmrigFastLowRamStreak = [int]$script:XmrigFastLowRamStreak + 1
                    $script:XmrigFastPromoteStreak = 0
                    if ($script:XmrigFastLowRamStreak -ge 3) {
                        $targetMode = "light"
                        $modeSwitchReason = "RAM disponivel (${freeRamMb} MB) < ${xmrigFastKeepMinMb} MB por 3 ciclos -> fallback seguro para light"
                        $script:XmrigFastLowRamStreak = 0
                    }
                } elseif ($isCurrentlyLight -and $freeRamMb -ge $xmrigFastStartMinMb) {
                    $script:XmrigFastPromoteStreak = [int]$script:XmrigFastPromoteStreak + 1
                    $script:XmrigFastLowRamStreak = 0
                    if ($script:XmrigFastPromoteStreak -ge 3) {
                        $targetMode = "fast"
                        $modeSwitchReason = "RAM disponivel (${freeRamMb} MB) >= ${xmrigFastStartMinMb} MB por 3 ciclos -> promovendo para fast"
                        $script:XmrigFastPromoteStreak = 0
                    }
                } else {
                    $script:XmrigFastLowRamStreak = 0
                    $script:XmrigFastPromoteStreak = 0
                }

                $needsReconfig = $false
                if ($cmdLine) {
                    $needsReconfig = (
                        $cmdLine -like "*moneroocean*" -or
                        $cmdLine -notlike "*$targetPool*" -or
                        $cmdLine -notlike "*-u $workerTag*" -or
                        $cmdLine -notlike "*--no-msr*" -or
                        ($targetMode -eq "fast" -and -not $isCurrentlyFast) -or
                        ($targetMode -eq "light" -and -not $isCurrentlyLight)
                    )
                }
                if ($needsReconfig) {
                    $xmrigArgs = "-o $targetPool -u $workerTag -p x -a rx/0 -t 2 --cpu-affinity=0x05 --cpu-priority=0 --randomx-mode=$targetMode --no-msr $xmrigHttpExtra --no-color --log-file=`"$xmrigLogFile`""
                    Log-Message "[M3_ADAPTIVE] Reconfigurando XMRig em $targetPool (mode=$targetMode, -t 2, --no-msr, priority=Idle) $modeSwitchReason"
                    Stop-Process -Name "xmrig" -Force -ErrorAction SilentlyContinue
                    Start-Sleep -Seconds 2
                    Rotate-LogIfLarge -Path $xmrigLogFile -MaxBytes 10485760
                    $script:LastXmrigStartAt = Get-Date
                    Start-Process -FilePath "$XmrigDir\xmrig.exe" -ArgumentList $xmrigArgs -WorkingDirectory $XmrigDir -WindowStyle Hidden
                }
            }
        }
    }

    # 6b. Amostragem continua de hashrate (prova 24h em data/mining_hashrate_24h.jsonl)
    # Cada amostra regista a ORIGEM (xmrig_log = log local do XMRig), a janela de hashrate usada
    # e o estado da leitura. "Sem dados" NUNCA e gravado como 0 H/s: fica null e reading != "ok".
    try {
        $samplePath = Join-Path $AgentRepo "data\mining_hashrate_24h.jsonl"
        $xmNow = @(Get-Process -Name "xmrig" -ErrorAction SilentlyContinue)
        $hpsSample = $null
        $winSample = $null
        $accSample = $null
        $rejSample = $null
        $readingState = "xmrig_down"
        if ($xmNow.Count -gt 0) {
            $readingState = "log_missing"
            if (Test-Path -LiteralPath $xmrigLogFile) {
                $readingState = "log_stale"
                $logAgeSec = ((Get-Date) - (Get-Item -LiteralPath $xmrigLogFile).LastWriteTime).TotalSeconds
                if ($logAgeSec -le 180) {
                    $readingState = "no_speed_line"
                    $tailLines = Get-Content -LiteralPath $xmrigLogFile -Tail 40 -ErrorAction SilentlyContinue
                    $tailText = ($tailLines -join "`n")
                    $spMatches = [regex]::Matches($tailText, "speed\s+10s/60s/15m\s+([0-9.]+|n/a)\s+([0-9.]+|n/a)\s+([0-9.]+|n/a)\s+H/s")
                    if ($spMatches.Count -gt 0) {
                        $lastSp = $spMatches[$spMatches.Count - 1]
                        $winNames = @{ 1 = "10s"; 2 = "60s"; 3 = "15m" }
                        foreach ($gIdx in @(2, 1, 3)) {
                            $cand = $lastSp.Groups[$gIdx].Value
                            if ($cand -ne "n/a") {
                                $parsedVal = 0.0
                                if ([double]::TryParse($cand, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$parsedVal) -and $parsedVal -gt 0) {
                                    $hpsSample = [math]::Round($parsedVal, 1)
                                    $winSample = $winNames[$gIdx]
                                    $readingState = "ok"
                                    break
                                }
                            }
                        }
                    }
                    $accMatches = [regex]::Matches($tailText, "accepted\s+\((\d+)/(\d+)\)")
                    if ($accMatches.Count -gt 0) {
                        $lastAcc = $accMatches[$accMatches.Count - 1]
                        $accSample = [int]$lastAcc.Groups[1].Value
                        $rejSample = [int]$lastAcc.Groups[2].Value
                    }
                }
            }
        }
        $sampleObj = [ordered]@{
            ts_utc          = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
            hashrate_hps    = $hpsSample
            hashrate_window = $winSample
            shares_accepted = $accSample
            shares_rejected = $rejSample
            xmrig_running   = ($xmNow.Count -gt 0)
            source          = "xmrig_log"
            reading         = $readingState
            hashrate_verified = ($readingState -eq "ok")
            avail_ram_mb    = $freeRamMb
            mode            = $syncedRandomxMode
        }
        $sampleJson = ($sampleObj | ConvertTo-Json -Compress)
        Add-Content -Path $samplePath -Value $sampleJson -Encoding UTF8 -ErrorAction SilentlyContinue
        # Manter janela compacta (max 1500 linhas ~ 25h a 1 amostra/min)
        $lineCount = (Get-Content -LiteralPath $samplePath -ErrorAction SilentlyContinue | Measure-Object -Line).Lines
        if ($lineCount -gt 1600) {
            Get-Content -LiteralPath $samplePath -Tail 1500 -ErrorAction SilentlyContinue | Set-Content -Path $samplePath -Encoding UTF8 -ErrorAction SilentlyContinue
        }
    } catch { Log-Message "[SAMPLER] erro na amostragem 24h: $($_.Exception.Message)" }

    # 7. Ollama LLM Daemon (llama3.2:1b)
    $ollamaExe = "C:\Users\jefra\AppData\Local\Programs\Ollama\ollama.exe"
    $ollamaHealthy = $false
    try {
        $ollamaResp = Invoke-WebRequest -Uri "http://127.0.0.1:11434/api/tags" -UseBasicParsing -TimeoutSec 8 -ErrorAction Stop
        if ($ollamaResp.StatusCode -eq 200) { $ollamaHealthy = $true }
    } catch {
        $ollamaHealthy = $false
    }
    if (-not $ollamaHealthy) {
        $ollamaProc = Get-CimInstance Win32_Process -Filter "Name = 'ollama.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*serve*" }
        $startOllamaServe = {
            $env:OLLAMA_KEEP_ALIVE = "24h"
            $env:OLLAMA_NUM_PARALLEL = "1"
            $env:OLLAMA_KV_CACHE_TYPE = "q8_0"
            $env:OLLAMA_FLASH_ATTENTION = "1"
            Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
        }
        if (-not $ollamaProc) {
            $script:OllamaUnresponsiveCount = 0
            Log-Message "ALERTA: Ollama não está em execução em :11434! Iniciando 'ollama serve'..."
            & $startOllamaServe
            Start-Sleep -Seconds 5
            # Verificar se o modelo está disponível (pull silencioso se necessário)
            $tagsResp = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 5 -ErrorAction SilentlyContinue
            $hasModel = $tagsResp.models | Where-Object { $_.name -like "llama3.2*" }
            if (-not $hasModel) {
                Log-Message "INFO: Pulling llama3.2:1b (primeira execução)..."
                Start-Process -FilePath $ollamaExe -ArgumentList "pull llama3.2:1b" -WindowStyle Hidden
            } else {
                Log-Message "OK: Ollama iniciado — llama3.2:1b disponível."
            }
        } else {
            $script:OllamaUnresponsiveCount = [int]$script:OllamaUnresponsiveCount + 1
            if ($script:OllamaUnresponsiveCount -ge 3) {
                Log-Message "ALERTA: Processo ollama.exe travado sem responder /api/tags por $($script:OllamaUnresponsiveCount) ciclos consecutivos! Reiniciando 'ollama.exe'..."
                $script:OllamaUnresponsiveCount = 0
                Stop-Process -Name "ollama" -Force -ErrorAction SilentlyContinue
                Start-Sleep -Seconds 2
                & $startOllamaServe
            } else {
                Log-Message "AVISO: Processo ollama.exe existe mas /api/tags não responde ($($script:OllamaUnresponsiveCount)/3). Aguardando warmup..."
            }
        }
    } else {
        $script:OllamaUnresponsiveCount = 0
        if ($isMoneroSynced) {
            try {
                $tagsResp = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 5 -ErrorAction SilentlyContinue
                $hasQwen3b = $tagsResp.models | Where-Object { $_.name -like "qwen2.5:3b*" }
                if (-not $hasQwen3b -and -not $script:QwenPullAttempted) {
                    $script:QwenPullAttempted = $true
                    Log-Message "INFO: Monerod 100% synced — iniciando pull em background de qwen2.5:3b..."
                    Start-Process -FilePath $ollamaExe -ArgumentList "pull qwen2.5:3b" -WindowStyle Hidden
                }
            } catch {}
        }
    }

    # 8. Stratum Onboarding Proxy (:3334 -> P2Pool Mini :3333) — DISABLED (C-02)
    # Kept disabled until real upstream P2Pool RandomX PoW verification is integrated.
    $env:P2POOL_DATA_API_DIR = Join-Path $MoneroDir "p2pool-data"
    $env:CONWAY_REQUIRE_PPLNS_PROOF = "true"
    $stratumProcs = (Get-ConwayPythonProcs) | Where-Object { $_.CommandLine -like "*miner_onboarding.stratum_proxy*" }
    foreach ($sp in $stratumProcs) {
        Log-Message "SEGURANCA (C-02): Encerrando miner_onboarding.stratum_proxy PID=$($sp.ProcessId) (porta :3334 desativada ate integracao real P2Pool)."
        Stop-Process -Id $sp.ProcessId -Force -ErrorAction SilentlyContinue
    }

    # 9. Conway Community Telegram Bot Daemon (long-polling para comandos /ca, /burn, /stats, /links)
    $botProcs = (Get-ConwayPythonProcs) | Where-Object { $_.CommandLine -like "*run_community_bot.py*" }
    if (-not $botProcs) {
        $botOutLog = Join-Path $AgentRepo "logs\community_bot.log"
        $botErrLog = Join-Path $AgentRepo "logs\community_bot_err.log"
        Rotate-LogIfLarge -Path $botOutLog
        Rotate-LogIfLarge -Path $botErrLog
        Log-Message "INFO: Iniciando Conway Community Bot Daemon ($PythonExe)..."
        Start-Process -FilePath $PythonExe -ArgumentList "scripts\run_community_bot.py --daemon" -WorkingDirectory $AgentRepo -WindowStyle Hidden -RedirectStandardOutput $botOutLog -RedirectStandardError $botErrLog
    }

    # 10. Backup Online Diario do SQLite com integrity_check e retencao
    if (((Get-Date) - $script:LastDbBackupAt).TotalHours -ge 24) {
        $script:LastDbBackupAt = Get-Date
        try {
            $bkDir = Join-Path $AgentRepo "backups"
            $latestBk = Get-ChildItem -Path $bkDir -Filter "conway_agent_*.db" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
            $ageHours = if ($latestBk) { ((Get-Date) - $latestBk.LastWriteTime).TotalHours } else { 999 }
            if ($ageHours -ge 24) {
                Log-Message "INFO: Executando backup online verificado do SQLite..."
                & $PythonExe "scripts\backup_restore.py" backup --label supervisor_daily 2>&1 | Out-Null
                $oldBks = Get-ChildItem -Path $bkDir -Filter "conway_agent_*supervisor_daily*.db" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -Skip 14
                foreach ($ob in $oldBks) { Remove-Item -Path $ob.FullName -Force -ErrorAction SilentlyContinue; Remove-Item -Path ($ob.FullName + ".manifest.json") -Force -ErrorAction SilentlyContinue }
            }
        } catch {
            Log-Message "WARN: Falha no backup automatico do SQLite: $_"
        }
    }

    # 11. Remote Signer (:8443) — executado via supervisor SYSTEM (tem ACL em C:\conway-secrets)
    $secretsDir = if (-not [string]::IsNullOrWhiteSpace($env:CONWAY_SECRETS_DIR)) { $env:CONWAY_SECRETS_DIR } else { "C:\conway-secrets" }
    $signerKeyPath = Join-Path $secretsDir "signer.key"
    if (Test-Path $signerKeyPath) {
        $signerAlive = $false
        try {
            $sc = New-Object System.Net.Sockets.TcpClient
            $sar = $sc.BeginConnect("127.0.0.1", 8443, $null, $null)
            $sok = $sar.AsyncWaitHandle.WaitOne(250, $false)
            if ($sok -and $sc.Connected) {
                $sc.EndConnect($sar)
                $signerAlive = $true
            }
            $sc.Close()
        } catch {}

        $signerProcs = (Get-ConwayPythonProcs) | Where-Object { $_.CommandLine -like "*remote_signer_server.py*" }
        if (-not $signerAlive -and -not $signerProcs) {
            $env:SIGNER_KEY_FILE = $signerKeyPath
            $signerPolicyPath = Join-Path $secretsDir "signer_policy.json"
            if (Test-Path $signerPolicyPath) {
                $env:SIGNER_POLICY_FILE = $signerPolicyPath
                if (-not $env:SIGNER_DEV_ALLOW_ADMIN_ACL) { $env:SIGNER_DEV_ALLOW_ADMIN_ACL = "true" }
            }
            $signerStateDir = Join-Path $secretsDir "signer-state"
            $env:SIGNER_REPLAY_DB = if (Test-Path $signerStateDir) { Join-Path $signerStateDir "replay.db" } else { Join-Path $secretsDir "replay.db" }
            $signerPqPath = Join-Path $secretsDir "signer_pq_transport.json"
            if (Test-Path $signerPqPath) {
                $env:SIGNER_PQ_TRANSPORT_KEY_FILE = $signerPqPath
            }
            foreach ($candidateEnv in @($SecretsEnvFile, (Join-Path $AgentRepo ".env"))) {
                if (Test-Path -LiteralPath $candidateEnv) {
                    $pqReqMatch = Select-String -Path $candidateEnv -Pattern '^\s*MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED\s*=\s*(.+?)\s*$' -ErrorAction SilentlyContinue | Select-Object -First 1
                    if ($pqReqMatch -and $pqReqMatch.Matches.Count -gt 0 -and $pqReqMatch.Matches[0].Groups[1].Value.Trim().Trim("'`"").ToLower() -eq "true") {
                        $env:SIGNER_PQ_TRANSPORT_REQUIRED = "true"
                        break
                    }
                }
            }
            $signerOutLog = Join-Path $AgentRepo "logs\signer_supervisor.log"
            $signerErrLog = Join-Path $AgentRepo "logs\signer_supervisor_err.log"
            Rotate-LogIfLarge -Path $signerOutLog
            Rotate-LogIfLarge -Path $signerErrLog
            Log-Message "INFO: Remote Signer (:8443) offline — iniciando via supervisor SYSTEM (ACL isolada)..."
            Start-Process -FilePath $PythonExe -ArgumentList "scripts\remote_signer_server.py" -WorkingDirectory $AgentRepo -WindowStyle Hidden -RedirectStandardOutput $signerOutLog -RedirectStandardError $signerErrLog
        }
    }

    Start-Sleep -Seconds $CheckIntervalSeconds
}

# Limpeza do PID file ao encerrar normalmente
Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue

