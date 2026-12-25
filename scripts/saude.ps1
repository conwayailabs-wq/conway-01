#Requires -Version 5.1
<#
.SYNOPSIS
  Painel de saude somente leitura do Conway Autonomous Agent.
  Coleta sinais do sistema, delega a decisao pura para scripts/saude_logic.py
  e imprime tabela: ID | OK/ALERTA/NAO_VERIFICADO | detalhe.
  Imprime "PRONTO" na linha final somente se zero ALERTA e zero NAO_VERIFICADO.
  Exit code != 0 se houver qualquer ALERTA.
#>
[CmdletBinding()]
param(
    [string]$OutFile = "",
    [string]$PublicBase = "https://conwayagent.net",
    [string]$LocalBase = "http://127.0.0.1:8000",
    [string]$VpsIp = "138.124.86.95"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "SilentlyContinue"

$REPO = Split-Path -Parent $PSScriptRoot
$_venvPy = Join-Path $REPO "venv\Scripts\python.exe"
if (Test-Path $_venvPy) {
    $PYTHON = $_venvPy
} else {
    $_pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($_pyCmd) { $PYTHON = $_pyCmd.Source } else { $PYTHON = "python" }
}

$snapshot = @{}

# 1. GIT_CLEAN
try {
    $diffOut = @(git -C $REPO -c core.safecrlf=false diff --name-only 2>$null)
    $stagedOut = @(git -C $REPO -c core.safecrlf=false diff --cached --name-only 2>$null)
    $dirty = @($diffOut + $stagedOut | Where-Object { $_ -is [string] -and $_.Trim() } | Select-Object -Unique)
    $snapshot.git_clean = @{ dirty_tracked = $dirty }
} catch {
    $snapshot.git_clean = @{ error = "git falhou: $($_.Exception.Message -replace '`r|`n',' ')" }
}

# 2. PORTS (8000, 8788, 8443, 3333)
$netConns = $null
$netErr = $null
try {
    $netConns = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | ForEach-Object {
        @{ LocalAddress = $_.LocalAddress; LocalPort = [int]$_.LocalPort; OwningProcess = [int]$_.OwningProcess }
    })
} catch {
    # Fallback to netstat if CIM is unavailable
    try {
        $nsLines = & netstat -ano -p TCP 2>$null
        if ($LASTEXITCODE -eq 0 -and $nsLines) {
            $parsed = @()
            foreach ($line in $nsLines) {
                if ($line -match '^\s*TCP\s+(\S+):(\d+)\s+\S+\s+LISTENING\s+(\d+)\s*$') {
                    $addr = $Matches[1].Trim('[',']')
                    $parsed += @{ LocalAddress = $addr; LocalPort = [int]$Matches[2]; OwningProcess = [int]$Matches[3] }
                }
            }
            $netConns = $parsed
        } else {
            $netErr = $_.Exception.Message -replace "`r|`n"," "
        }
    } catch {
        $netErr = $_.Exception.Message -replace "`r|`n"," "
    }
}

$portsMap = @{}
foreach ($p in @(8000, 8788, 8443, 3333)) {
    if ($null -ne $netErr) {
        $portsMap["$p"] = @{ error = "Get-NetTCPConnection indisponivel: $netErr" }
    } else {
        $addrs = @($netConns | Where-Object { $_.LocalPort -eq $p } | ForEach-Object { $_.LocalAddress } | Select-Object -Unique)
        $portsMap["$p"] = @{ addresses = $addrs }
    }
}
$snapshot.ports = $portsMap

# 3. BACKEND_FRESH (processo na 8000 vs ultimo commit)
try {
    $commitTsStr = (git -C $REPO log -1 --format=%ct 2>$null | Out-String).Trim()
    if (-not ($commitTsStr -match '^\d+$')) {
        $snapshot.backend_fresh = @{ error = "nao foi possivel obter timestamp do ultimo commit" }
    } elseif ($null -ne $netErr) {
        $snapshot.backend_fresh = @{ error = "portas inacessiveis para localizar PID 8000" }
    } else {
        $p8000 = $netConns | Where-Object { $_.LocalPort -eq 8000 } | Select-Object -First 1
        if (-not $p8000) {
            $snapshot.backend_fresh = @{ error = "nenhum processo escutando em 8000" }
        } else {
            $proc = Get-Process -Id $p8000.OwningProcess -ErrorAction SilentlyContinue
            if ($proc -and $proc.StartTime) {
                $procTs = [DateTimeOffset]::new($proc.StartTime.ToUniversalTime()).ToUnixTimeSeconds()
                $snapshot.backend_fresh = @{
                    process_start_ts = [double]$procTs
                    last_commit_ts   = [double]$commitTsStr
                }
            } else {
                $snapshot.backend_fresh = @{ error = "StartTime indisponivel para PID $($p8000.OwningProcess)" }
            }
        }
    }
} catch {
    $snapshot.backend_fresh = @{ error = "erro ao checar backend: $($_.Exception.Message -replace '`r|`n',' ')" }
}

# 4. SCHEDULED TASKS (Supervisor, Watchdog)
$tasksMap = @{}
try {
    $allTasks = @(Get-ScheduledTask -ErrorAction Stop)
    foreach ($pair in @(@{ key = "supervisor"; pat = "Supervisor" }, @{ key = "watchdog"; pat = "Watchdog" })) {
        $t = $allTasks | Where-Object { $_.TaskName -match "Conway" -and $_.TaskName -match $pair.pat } | Select-Object -First 1
        if (-not $t) {
            $t = $allTasks | Where-Object { $_.TaskName -match $pair.pat } | Select-Object -First 1
        }
        if ($t) {
            $tasksMap[$pair.key] = @{ state = [string]$t.State }
        } else {
            $tasksMap[$pair.key] = @{ error = "tarefa $($pair.pat) nao visivel/encontrada" }
        }
    }
} catch {
    $errMsg = $_.Exception.Message -replace "`r|`n"," "
    $tasksMap.supervisor = @{ error = "Get-ScheduledTask falhou: $errMsg" }
    $tasksMap.watchdog   = @{ error = "Get-ScheduledTask falhou: $errMsg" }
}
$snapshot.tasks = $tasksMap

# 5. DISK_FREE (>= 10%)
try {
    $driveRoot = Split-Path -Qualifier $REPO
    $di = [System.IO.DriveInfo]::new($driveRoot)
    if ($di.TotalSize -gt 0) {
        $pct = [math]::Round(($di.AvailableFreeSpace / $di.TotalSize) * 100.0, 2)
        $freeGb = [math]::Round($di.AvailableFreeSpace / 1GB, 2)
        $snapshot.disk = @{ free_pct = $pct; free_gb = $freeGb }
    } else {
        $snapshot.disk = @{ error = "tamanho total do disco zerado" }
    }
} catch {
    try {
        $driveName = (Split-Path -Qualifier $REPO).TrimEnd(":")
        $drive = Get-PSDrive -Name $driveName -ErrorAction Stop
        $total = $drive.Used + $drive.Free
        if ($total -gt 0) {
            $pct = [math]::Round(($drive.Free / $total) * 100.0, 2)
            $freeGb = [math]::Round($drive.Free / 1GB, 2)
            $snapshot.disk = @{ free_pct = $pct; free_gb = $freeGb }
        } else {
            $snapshot.disk = @{ error = "tamanho total do disco zerado" }
        }
    } catch {
        $snapshot.disk = @{ error = "erro ao ler disco: $($_.Exception.Message -replace '`r|`n',' ')" }
    }
}

# 6. RAM_FREE (>= 1.5 GB)
try {
    $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
    $freeGb = [math]::Round(($os.FreePhysicalMemory * 1024.0) / 1GB, 3)
    $snapshot.ram = @{ free_gb = $freeGb }
} catch {
    # Fallback via kernel32 GlobalMemoryStatusEx when CIM is unavailable
    try {
        $ramPy = "import ctypes, json; m=type('M',(ctypes.Structure,),{'_fields_':[('l',ctypes.c_uint32),('ml',ctypes.c_uint32),('tp',ctypes.c_uint64),('ap',ctypes.c_uint64),('tpf',ctypes.c_uint64),('apf',ctypes.c_uint64),('tv',ctypes.c_uint64),('av',ctypes.c_uint64),('aev',ctypes.c_uint64)]})(); m.l=ctypes.sizeof(m); ok=ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); print(round(m.ap/(1024**3),3) if ok else 'ERR')"
        $ramOut = (& $PYTHON -c $ramPy 2>$null | Out-String).Trim()
        if ($ramOut -match '^\d+(\.\d+)?$') {
            $snapshot.ram = @{ free_gb = [double]$ramOut }
        } else {
            $snapshot.ram = @{ error = "erro ao ler RAM via kernel32 e CIM" }
        }
    } catch {
        $snapshot.ram = @{ error = "erro ao ler RAM: $($_.Exception.Message -replace '`r|`n',' ')" }
    }
}

# Helper HTTP probe (3 measurements per endpoint)
function Invoke-EndpointProbes {
    param([string]$BaseUrl, [string[]]$Endpoints)
    $probes = @()
    $bodies = @{}
    $netBlocked = 0
    foreach ($ep in $Endpoints) {
        for ($i = 0; $i -lt 3; $i++) {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            try {
                $r = Invoke-WebRequest -Uri "$BaseUrl$ep" -UseBasicParsing -TimeoutSec 7 -ErrorAction Stop
                $sw.Stop()
                $ms = [math]::Round($sw.Elapsed.TotalMilliseconds, 1)
                $probes += @{ endpoint = $ep; code = [int]$r.StatusCode; ms = $ms }
                if ($r.StatusCode -eq 200 -and -not $bodies.ContainsKey($ep)) {
                    $bodies[$ep] = $r.Content
                }
            } catch {
                $sw.Stop()
                $ms = [math]::Round($sw.Elapsed.TotalMilliseconds, 1)
                $msg = $_.Exception.Message -replace "`r|`n"," "
                $exStatus = ""
                if ($_.Exception -and $_.Exception.PSObject.Properties["Status"]) {
                    $exStatus = [string]$_.Exception.Status
                }
                $innerMsg = ""
                if ($_.Exception.InnerException) {
                    $innerMsg = $_.Exception.InnerException.Message -replace "`r|`n"," "
                }
                $combinedErr = "$exStatus $msg $innerMsg"
                if ($combinedErr -match "NameResolutionFailure|Proxy|forbidden|blocked|Access is denied|Acesso negado|10013|resolver o nome remoto") {
                    $netBlocked++
                }
                $code = 0
                if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
                    $code = [int]$_.Exception.Response.StatusCode
                }
                $probes += @{ endpoint = $ep; code = $code; ms = $ms; err = $msg }
            }
        }
    }
    return @{ probes = $probes; bodies = $bodies; all_blocked = ($netBlocked -eq ($Endpoints.Count * 3)) }
}

# 7. LATENCY_LOCAL & LATENCY_PUBLIC (3x /api/health, /api/stats, /api/x402/survival)
$eps = @("/api/health", "/api/stats", "/api/x402/survival")
$localRes = Invoke-EndpointProbes -BaseUrl $LocalBase -Endpoints $eps
if ($localRes.all_blocked) {
    $snapshot.latency_local = @{ error = "rede/socket local indisponivel (sandbox ou servico parado)" }
} else {
    $snapshot.latency_local = @{ probes = $localRes.probes }
}

$pubRes = Invoke-EndpointProbes -BaseUrl $PublicBase -Endpoints $eps
if ($pubRes.all_blocked) {
    $snapshot.latency_public = @{ error = "rede publica indisponivel" }
} else {
    $snapshot.latency_public = @{ probes = $pubRes.probes }
}

# 8. SURVIVAL_SANE (prefers public, falls back to local)
$survJsonStr = $null
if ($pubRes.bodies.ContainsKey("/api/x402/survival")) { $survJsonStr = $pubRes.bodies["/api/x402/survival"] }
elseif ($localRes.bodies.ContainsKey("/api/x402/survival")) { $survJsonStr = $localRes.bodies["/api/x402/survival"] }

if ($survJsonStr) {
    try {
        $survObj = $survJsonStr | ConvertFrom-Json
        $snapshot.survival = @{
            payload = @{
                emancipated         = [bool]$survObj.emancipated
                total_available_usd = [double]$survObj.total_available_usd
                liquidity_source    = [string]$survObj.liquidity_source
            }
        }
    } catch {
        $snapshot.survival = @{ error = "erro ao parsear survival JSON" }
    }
} else {
    $snapshot.survival = @{ error = "endpoint /api/x402/survival inacessivel" }
}

# 9. STOREFRONT_CLEAN (public root page)
try {
    $pubPage = Invoke-WebRequest -Uri "$PublicBase/" -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
    if ($pubPage.StatusCode -eq 200) {
        $snapshot.storefront = @{ html = [string]$pubPage.Content }
    } else {
        $snapshot.storefront = @{ error = "pagina publica retornou HTTP $($pubPage.StatusCode)" }
    }
} catch {
    $snapshot.storefront = @{ error = "pagina publica inacessivel ($($_.Exception.Message -replace '`r|`n',' '))" }
}

# 10. TELEGRAM_HEARTBEAT (from /api/health)
$healthJsonStr = $null
if ($localRes.bodies.ContainsKey("/api/health")) { $healthJsonStr = $localRes.bodies["/api/health"] }
elseif ($pubRes.bodies.ContainsKey("/api/health")) { $healthJsonStr = $pubRes.bodies["/api/health"] }

if ($healthJsonStr) {
    try {
        $hObj = $healthJsonStr | ConvertFrom-Json
        $hHash = @{}
        if ($hObj.PSObject.Properties["telegram_bot_health"]) {
            $tg = $hObj.telegram_bot_health
            $hHash.telegram_bot_health = @{
                state = [string]$tg.state
                age_s = $tg.age_s
            }
        }
        $snapshot.telegram_health = @{ health = $hHash }
    } catch {
        $snapshot.telegram_health = @{ error = "erro ao parsear /api/health" }
    }
} else {
    $snapshot.telegram_health = @{ error = "/api/health inacessivel" }
}

# 11. GITLEAKS_CLEAN (with baseline)
$glBin = Get-Command gitleaks -ErrorAction SilentlyContinue
$glBaseline = Join-Path $REPO "reports\gitleaks-baseline.json"
if (-not $glBin) {
    $snapshot.gitleaks = @{ error = "gitleaks nao encontrado no PATH" }
} elseif (-not (Test-Path $glBaseline)) {
    $snapshot.gitleaks = @{ error = "baseline reports/gitleaks-baseline.json ausente" }
} else {
    try {
        $null = & $glBin.Source detect --source $REPO --baseline-path $glBaseline --no-banner --redact 2>$null
        $glRc = $LASTEXITCODE
        $snapshot.gitleaks = @{ exit_code = [int]$glRc }
    } catch {
        $snapshot.gitleaks = @{ error = "falha ao rodar gitleaks" }
    }
}

# 12. BACKUP_FRESH (< 26h)
try {
    $bkpDir = Join-Path $REPO "backups"
    $latest = Get-ChildItem -Path $bkpDir -Filter "conway_agent_*.db" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latest) {
        $ageH = [math]::Round(((Get-Date) - $latest.LastWriteTime).TotalHours, 2)
        $snapshot.backup = @{
            exists      = $true
            age_hours   = $ageH
            latest_name = $latest.Name
        }
    } else {
        $snapshot.backup = @{ exists = $false }
    }
} catch {
    $snapshot.backup = @{ error = "erro ao listar backups/" }
}

# 13. VPS_NO_AGENT (SSH BatchMode)
try {
    $sshCmd = Get-Command ssh -ErrorAction SilentlyContinue
    if (-not $sshCmd) {
        $snapshot.vps = @{ error = "ssh nao encontrado" }
    } else {
        $sshOut = & $sshCmd.Source -o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=no $VpsIp "systemctl is-active conway-agent conway-web conway-gateway cloudflared" 2>$null
        $sshRc = $LASTEXITCODE
        if ($sshRc -eq 255 -or $null -eq $sshOut) {
            $snapshot.vps = @{ error = "SSH BatchMode inacessivel (RC=$sshRc)" }
        } else {
            $svcNames = @("conway-agent", "conway-web", "conway-gateway", "cloudflared")
            $linesOut = @(($sshOut | Out-String) -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne "" })
            if ($linesOut.Count -ge $svcNames.Count) {
                $svcMap = @{}
                for ($i = 0; $i -lt $svcNames.Count; $i++) {
                    $svcMap[$svcNames[$i]] = $linesOut[$i]
                }
                $snapshot.vps = @{
                    conway_agent_state = $svcMap["conway-agent"]
                    vps_services       = $svcMap
                }
            } else {
                $st = if ($linesOut.Count -gt 0) { $linesOut[0] } else { "" }
                $snapshot.vps = @{ conway_agent_state = $st }
            }
        }
    }
} catch {
    $snapshot.vps = @{ error = "SSH erro: $($_.Exception.Message -replace '`r|`n',' ')" }
}

# Evaluate via pure Python logic
$logicScript = Join-Path $PSScriptRoot "saude_logic.py"
$jsonIn = $snapshot | ConvertTo-Json -Depth 6 -Compress
$evalRaw = $jsonIn | & $PYTHON $logicScript
$evalRc = $LASTEXITCODE

if (-not $evalRaw) {
    Write-Error "saude_logic.py nao retornou saida (exit=$evalRc)"
    exit 2
}

$result = $evalRaw | ConvertFrom-Json
$lines = @()
$lines += "ID | STATUS | detalhe"
foreach ($row in $result.rows) {
    $lines += "$($row.id) | $($row.status) | $($row.detail)"
}
if ($result.pronto -eq $true) {
    $lines += "PRONTO"
} else {
    $s = $result.summary
    $lines += "NAO_PRONTO: $($s.ok) OK | $($s.alerta) ALERTA | $($s.nao_verificado) NAO_VERIFICADO"
}

$outputText = $lines -join "`n"
Write-Output $outputText

if ($OutFile) {
    $outDir = Split-Path -Parent $OutFile
    if ($outDir -and -not (Test-Path $outDir)) {
        New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    }
    $outputText | Out-File -FilePath $OutFile -Encoding utf8
}

exit ([int]$result.exit_code)

