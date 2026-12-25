#Requires -Version 5.1
<#
.SYNOPSIS
  MODO SOMENTE LEITURA — Diagnóstico completo do sistema Conway.
  Não encerra processos, não reinicia, não faz deploy, não lê segredos.
  SSH apenas com BatchMode=yes, ConnectTimeout=8, 1 tentativa.
  v2 (J1): corrige duplicados, VPS11 condicional, probe 8443, top dirs.

.USAGE
  .\scripts\status_all.ps1
  Saída gravada em reports\status_<yyyyMMdd_HHmmss>.txt
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "SilentlyContinue"

$REPO_ROOT = Split-Path $PSScriptRoot -Parent
$DATE_TAG  = Get-Date -Format "yyyyMMdd_HHmmss"
$OUT_FILE  = Join-Path $REPO_ROOT "reports\status_$DATE_TAG.txt"
$NOW       = Get-Date

$rows = [System.Collections.Generic.List[PSCustomObject]]::new()
$CRITICAL_SIGNER_OPEN = $false
$SSH_SUCCEEDED = $false
$VPS_AGENT_ACTIVE = $false

function Row {
    param([string]$ID, [string]$STATUS, [string]$VALOR, [string]$ACAO = "")
    $rows.Add([PSCustomObject]@{ ID=$ID; STATUS=$STATUS; VALOR=$VALOR; ACAO=$ACAO })
}

function Measure-HttpLocal {
    param([string]$Url, [int]$Repeats=3)
    $results = @()
    for ($i=0;$i -lt $Repeats;$i++) {
        try {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $r  = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 8 -ErrorAction Stop
            $sw.Stop()
            $results += [PSCustomObject]@{ ms=$([math]::Round($sw.Elapsed.TotalMilliseconds)); code=$r.StatusCode; body=$r.Content }
        } catch {
            $results += [PSCustomObject]@{ ms=9999; code=0; body="" }
        }
    }
    return $results
}

function Measure-HttpPublic {
    param([string]$Url)
    try {
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $r  = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
        $sw.Stop()
        return [PSCustomObject]@{ ms=$([math]::Round($sw.Elapsed.TotalMilliseconds)); code=$r.StatusCode; body=$r.Content }
    } catch {
        return [PSCustomObject]@{ ms=9999; code=0; body=($_.Exception.Message -replace "`r|`n"," ") }
    }
}

Write-Host "Conway status_all.ps1 v2 — $NOW" -ForegroundColor Cyan
Write-Host "Saída: $OUT_FILE" -ForegroundColor Cyan

# ══════════════════════════════════════════════════════════════════════
# J1(c): PROBE SIGNER 8443 SEM TOKEN — DEVE retornar 401/403/404
# ══════════════════════════════════════════════════════════════════════
Write-Host "`n[J1c] Probe signer 8443 sem token..." -ForegroundColor Yellow
try {
    $signerProbe = Invoke-WebRequest -Uri "http://127.0.0.1:8443/" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
    $sc = $signerProbe.StatusCode
    if ($sc -eq 200) {
        $CRITICAL_SIGNER_OPEN = $true
        Row "J1C_SIGNER_AUTH" "ALERTA_CRITICO" "HTTP $sc SEM TOKEN em 8443" "ALERTA CRITICO SIGNER SEM AUTENTICACAO — PARE TODO TRABALHO"
        Write-Host "ALERTA CRITICO SIGNER SEM AUTENTICACAO" -ForegroundColor Red -BackgroundColor Black
    } elseif ($sc -in 401,403,404) {
        Row "J1C_SIGNER_AUTH" "OK" "HTTP $sc (autenticação exigida) em 8443" ""
    } else {
        Row "J1C_SIGNER_AUTH" "ALERTA" "HTTP $sc inesperado em 8443" "Verificar se o signer está configurado corretamente"
    }
} catch {
    $msg = $_.Exception.Message -replace "`r|`n"," "
    Row "J1C_SIGNER_AUTH" "OK" "Conexão recusada/erro em 8443: $msg" "Signer não aceita conexão sem token (esperado)"
}

if ($CRITICAL_SIGNER_OPEN) {
    # Render e gravar imediatamente, depois sair
    $lines = @("ALERTA CRITICO SIGNER SEM AUTENTICACAO — SAINDO IMEDIATAMENTE")
    $lines += ""; $lines += ($rows | Format-Table -AutoSize | Out-String)
    $lines | Out-File -FilePath $OUT_FILE -Encoding utf8
    Write-Host "SAINDO por alerta crítico." -ForegroundColor Red
    exit 2
}

# ══════════════════════════════════════════════════════════════════════
# PC ── 1. Tarefas agendadas Conway*
# ══════════════════════════════════════════════════════════════════════
Write-Host "[1] Tarefas Conway*..." -ForegroundColor Yellow
try {
    $tasks = Get-ScheduledTask -TaskName "Conway*" -ErrorAction Stop
    $guards = $tasks | Where-Object { $_.TaskName -match "Supervisor|Watchdog" }
    $runningGuards = $guards | Where-Object { $_.State -eq "Running" }
    $guardCount = ($runningGuards | Measure-Object).Count
    foreach ($t in $tasks) {
        $status = if ($t.State -eq "Disabled") { "ALERTA" } elseif ($t.State -eq "Running") { "OK" } else { "OK" }
        $acao = if ($t.State -eq "Disabled") { "Tarefa desabilitada — verificar se é intencional" } else { "" }
        Row "PC1_TASK_$($t.TaskName)" $status "State=$($t.State)" $acao
    }
    if ($guardCount -gt 1) {
        Row "PC1_GUARD_MULTI" "ALERTA" "$guardCount guardas: $($runningGuards.TaskName -join ', ')" "Confirmar se Supervisor+Watchdog simultâneos é esperado"
    } elseif ($guardCount -eq 1) {
        Row "PC1_GUARD_COUNT" "OK" "1 guarda ativa: $($runningGuards.TaskName)" ""
    } else {
        Row "PC1_GUARD_COUNT" "ALERTA" "0 guardas rodando" "Nenhuma guarda ativa — sem auto-restart"
    }
} catch { Row "PC1_TASKS" "NAO_VERIFICADO" "Erro: $($_.Exception.Message -replace '`r|`n',' ')" "" }

# ══════════════════════════════════════════════════════════════════════
# PC ── 2. Portas
# ══════════════════════════════════════════════════════════════════════
Write-Host "[2] Portas..." -ForegroundColor Yellow
$portsToCheck = @(8000, 8788, 8443, 3333, 18081)
$netConns = @()
try { $netConns = Get-NetTCPConnection -State Listen -ErrorAction Stop } catch {}

$signerPids = @()
foreach ($port in $portsToCheck) {
    $listeners = $netConns | Where-Object { $_.LocalPort -eq $port }
    if (-not $listeners) {
        Row "PC2_PORT_$port" "ALERTA" "Nada escuta na porta $port" "Serviço pode estar inativo"
    } else {
        foreach ($l in $listeners) {
            $addr = $l.LocalAddress
            $pid2 = $l.OwningProcess
            $proc = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
            $procName = if ($proc) { $proc.ProcessName } else { "PID:$pid2" }
            $isAlert = $addr -eq "0.0.0.0" -or $addr -eq "::"
            $status = if ($isAlert) { "ALERTA" } else { "OK" }
            $acao   = if ($isAlert) { "Porta exposta em 0.0.0.0/:: — confirmar firewall" } else { "" }
            Row "PC2_PORT_$port" $status "$procName (PID $pid2) em $addr`:$port" $acao
            if ($port -eq 8443) { $signerPids += $pid2 }
        }
    }
}
$signerPids = @($signerPids | Select-Object -Unique)
if ($signerPids.Count -gt 1) {
    Row "PC2_MULTI_SIGNER" "ALERTA" "$($signerPids.Count) processos em 8443: PIDs $($signerPids -join ',')" "Múltiplos signers — risco de conflito"
} elseif ($signerPids.Count -eq 1) {
    Row "PC2_MULTI_SIGNER" "OK" "1 signer ativo (PID $($signerPids[0]))" ""
}

# ══════════════════════════════════════════════════════════════════════
# PC ── 3. Processos do projeto (J1b: ignorar pylint/lsp e pseudo-dupl)
# ══════════════════════════════════════════════════════════════════════
Write-Host "[3] Processos do projeto..." -ForegroundColor Yellow
try {
    $allPy = Get-Process -Name "python*" -ErrorAction Stop
    # Build pid→commandline map via Get-WmiObject
    $wmiProcs = Get-WmiObject Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
        Select-Object ProcessId, ParentProcessId, CommandLine

    # Filter to project processes (exclude lsp_server / pylint)
    $conwayProcs = $wmiProcs | Where-Object {
        $_.CommandLine -match "conway-autonomous-agent" -and
        $_.CommandLine -notmatch "lsp_server|pylint"
    }

    # Build set of all pids for parent-check
    $allConwayPids = @($conwayProcs | ForEach-Object { [int]$_.ProcessId })

    $seenCmds = @{}
    $botLogMtime = $null
    try { $botLogMtime = (Get-Item "$REPO_ROOT\logs\community_bot_err.log" -ErrorAction SilentlyContinue).LastWriteTime } catch {}

    foreach ($wp in $conwayProcs) {
        $pid2  = [int]$wp.ProcessId
        $ppid  = [int]$wp.ParentProcessId
        $cmd   = $wp.CommandLine
        $proc  = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
        $ageH  = if ($proc) { [math]::Round(($NOW - $proc.StartTime).TotalHours, 1) } else { 0 }
        $shortCmd = ($cmd -replace '.+conway-autonomous-agent\\','') -replace '"',''
        $status = "OK"
        $acao   = ""

        # J1b: skip duplicate if ParentProcessId is itself a conway python process (venv launcher)
        $parentIsConway = $allConwayPids -contains $ppid
        $isDuplicate = $false
        if ($seenCmds.ContainsKey($shortCmd) -and -not $parentIsConway) {
            $isDuplicate = $true
            $status = "ALERTA"
            $acao   = "DUPLICADO de PID $($seenCmds[$shortCmd]) (parent=$ppid nao e launcher)"
        } else {
            $seenCmds[$shortCmd] = $pid2
        }

        # Age check (overrides dup only if not already alerted)
        if (-not $isDuplicate -and $ageH -gt 48) {
            if ($cmd -match "community_bot" -and $botLogMtime) {
                $logAgeH = [math]::Round(($NOW - $botLogMtime).TotalHours, 1)
                if ($logAgeH -gt 48) { $status = "ALERTA"; $acao = "Bot sem log novo há ${logAgeH}h — pode estar travado" }
            } else {
                $status = "ALERTA"; $acao = "Processo com ${ageH}h — verificar se necessário"
            }
        }

        Row "PC3_PID_$pid2" $status "PID=$pid2 ppid=$ppid idade=${ageH}h cmd=$shortCmd" $acao
    }

    if (($conwayProcs | Measure-Object).Count -eq 0) {
        Row "PC3_PROCS" "ALERTA" "Nenhum processo python do projeto (exceto lsp)" "Servidor pode estar inativo"
    }
} catch { Row "PC3_PROCS" "NAO_VERIFICADO" "Erro: $($_.Exception.Message -replace '`r|`n',' ')" "" }

# ══════════════════════════════════════════════════════════════════════
# PC ── 4. Latência local
# ══════════════════════════════════════════════════════════════════════
Write-Host "[4] Latência local..." -ForegroundColor Yellow
$localBase = "http://127.0.0.1:8000"
foreach ($ep in @("/api/stats", "/api/x402/survival")) {
    $results = Measure-HttpLocal -Url "$localBase$ep" -Repeats 3
    $ok   = @($results | Where-Object { $_.code -eq 200 })
    $avgMs = if ($ok.Count) { [math]::Round(($ok.ms | Measure-Object -Average).Average) } else { 9999 }
    $maxMs = ($results.ms | Measure-Object -Maximum).Maximum
    $codes = ($results | ForEach-Object { $_.code }) -join "/"
    $status = if ($maxMs -gt 5000 -or $ok.Count -eq 0) { "ALERTA" } else { "OK" }
    $acao   = if ($status -eq "ALERTA") { "Resposta lenta ou falha — verificar servidor" } else { "" }
    Row "PC4_LOCAL_$(($ep -replace '/','_').Trim('_'))" $status "HTTP $codes avg=${avgMs}ms max=${maxMs}ms" $acao
}
# Stale check via parsing
try {
    $sb = (Invoke-WebRequest -Uri "$localBase/api/stats" -UseBasicParsing -TimeoutSec 8 -ErrorAction Stop).Content | ConvertFrom-Json
    $burnSrc = $sb.treasury.burn_source
    $st = if ($burnSrc -match "baseline_fallback") { "ALERTA" } else { "OK" }
    $ac = if ($burnSrc -match "baseline_fallback") { "RPC offline — treasury vem do fallback, não da chain" } else { "" }
    Row "PC4_STATS_STALE" $st "treasury.burn_source=$burnSrc" $ac
} catch { Row "PC4_STATS_STALE" "NAO_VERIFICADO" "Não foi possível parsear /api/stats" "" }

# ══════════════════════════════════════════════════════════════════════
# PC ── 5. Disco, RAM, DB
# ══════════════════════════════════════════════════════════════════════
Write-Host "[5] Disco/RAM/DB..." -ForegroundColor Yellow
try {
    $drive   = Get-PSDrive C -ErrorAction Stop
    $freeGB  = [math]::Round($drive.Free / 1GB, 2)
    $totalGB = [math]::Round(($drive.Used + $drive.Free) / 1GB, 2)
    $freePct = [math]::Round($drive.Free / ($drive.Used + $drive.Free) * 100, 1)
    $st = if ($freePct -lt 15) { "ALERTA" } else { "OK" }
    Row "PC5_DISCO" $st "${freeGB}GB livres de ${totalGB}GB (${freePct}%)" $(if ($freePct -lt 15) { "Disco crítico (<15%) — liberar espaço urgente" } else { "" })
} catch { Row "PC5_DISCO" "NAO_VERIFICADO" "" "" }

try {
    $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
    $freeRam = [math]::Round($os.FreePhysicalMemory/1024,0)
    $totRam  = [math]::Round($os.TotalVisibleMemorySize/1024,0)
    Row "PC5_RAM" (if($freeRam -lt 512){"ALERTA"}else{"OK"}) "${freeRam}MB livres de ${totRam}MB" ""
} catch { Row "PC5_RAM" "NAO_VERIFICADO" "" "" }

$dbPath = if ($env:CONWAY_DB_PATH) { $env:CONWAY_DB_PATH } else { Join-Path $REPO_ROOT "data\conway_agent.db" }
try {
    $dbItem = Get-Item $dbPath -ErrorAction Stop
    $dbMB   = [math]::Round($dbItem.Length/1MB,2)
    $dbAgeH = [math]::Round(($NOW - $dbItem.LastWriteTime).TotalHours,1)
    Row "PC5_DB" (if($dbMB -gt 500){"ALERTA"}else{"OK"}) "${dbMB}MB, última escrita ${dbAgeH}h atrás" ""
} catch { Row "PC5_DB" "NAO_VERIFICADO" "Banco não encontrado em $dbPath" "" }

# ══════════════════════════════════════════════════════════════════════
# PC ── 6. Git
# ══════════════════════════════════════════════════════════════════════
Write-Host "[6] Git..." -ForegroundColor Yellow
Push-Location $REPO_ROOT
try {
    $branch   = git rev-parse --abbrev-ref HEAD 2>&1
    $headHash = git rev-parse --short HEAD 2>&1
    $headDateStr = git log -1 --format="%ci" 2>&1
    $dirty    = (git status --short 2>&1 | Where-Object { $_ -match "^\s*[MADR]" } | Measure-Object).Count
    $untrack  = (git status --short 2>&1 | Where-Object { $_ -match "^\?\?" } | Measure-Object).Count
    Row "PC6_BRANCH" "OK" "Branch: $branch | HEAD: $headHash | $headDateStr" ""
    $st = if ($dirty -gt 0) { "ALERTA" } else { "OK" }
    Row "PC6_DIRTY" $st "$dirty modificados, $untrack não rastreados" $(if($dirty -gt 0){"Arquivos sujos — decidir antes do deploy"} else {""})

    # Compare server start vs HEAD commit
    $port8000 = $netConns | Where-Object { $_.LocalPort -eq 8000 } | Select-Object -First 1
    if ($port8000) {
        $srvProc = Get-Process -Id $port8000.OwningProcess -ErrorAction SilentlyContinue
        if ($srvProc) {
            try {
                $headDt = [datetime]::Parse($headDateStr.Trim())
                $diffMin = [math]::Round(($headDt - $srvProc.StartTime).TotalMinutes,0)
                if ($diffMin -gt 5) {
                    Row "PC6_CODE_AGE" "ALERTA" "Servidor PID=$($srvProc.Id) início=$($srvProc.StartTime); HEAD commit $headDateStr (HEAD ~${diffMin}min mais novo)" "Reiniciar após deploy"
                } else {
                    Row "PC6_CODE_AGE" "OK" "Servidor alinhado com HEAD (diff: ${diffMin}min)" ""
                }
            } catch {
                Row "PC6_CODE_AGE" "NAO_VERIFICADO" "Erro ao comparar datas: $($_.Exception.Message -replace '`r|`n',' ')" ""
            }
        } else {
            Row "PC6_CODE_AGE" "NAO_VERIFICADO" "Não foi possível obter processo da porta 8000" ""
        }
    } else {
        Row "PC6_CODE_AGE" "NAO_VERIFICADO" "Nada escuta na porta 8000" ""
    }
} catch { Row "PC6_GIT" "NAO_VERIFICADO" "Erro git: $($_.Exception.Message -replace '`r|`n',' ')" "" }
Pop-Location

# ══════════════════════════════════════════════════════════════════════
# SITE PÚBLICO ── 7. health, survival, stats
# ══════════════════════════════════════════════════════════════════════
Write-Host "[7] Site público..." -ForegroundColor Yellow
$publicBase = "https://conwayagent.net"
$pubBodies  = @{}
foreach ($ep in @("/api/health","/api/x402/survival","/api/stats")) {
    $r = Measure-HttpPublic -Url "$publicBase$ep"
    $st = "OK"; $ac = ""
    if ($r.code -eq 502 -or $r.code -eq 0) { $st="ALERTA"; $ac="HTTP $($r.code) — verificar VPS/proxy/cloudflared" }
    elseif ($r.ms -gt 5000)                 { $st="ALERTA"; $ac="Resposta > 5s ($($r.ms)ms)" }
    Row "PUB7_$(($ep -replace '/','_').Trim('_'))" $st "HTTP $($r.code) em $($r.ms)ms" $ac
    if ($r.code -eq 200) { $pubBodies[$ep] = $r.body }
}

# ══════════════════════════════════════════════════════════════════════
# SITE PÚBLICO ── 8. Saldo survival
# ══════════════════════════════════════════════════════════════════════
Write-Host "[8] Saldo survival público..." -ForegroundColor Yellow
try {
    if ($pubBodies.ContainsKey("/api/x402/survival") -and $pubBodies.ContainsKey("/api/stats")) {
        $surv = $pubBodies["/api/x402/survival"] | ConvertFrom-Json
        $stats = $pubBodies["/api/stats"] | ConvertFrom-Json
        $survBal = [double]($surv.total_available_usd)
        $emancipated = [bool]($surv.emancipated)
        $liqSrc = $surv.liquidity_source
        Row "PUB8_SURVIVAL_BAL" "OK" "total_available_usd=$survBal emancipated=$emancipated liq=$liqSrc" ""
        if ($survBal -eq 0 -and $emancipated) {
            Row "PUB8_BAL_EMANCIPATED" "ALERTA" "Saldo=0 e emancipated=true" "Sem liquidez mas emancipated — verificar"
        } else {
            Row "PUB8_BAL_EMANCIPATED" "OK" "Sem conflito saldo/emancipated" ""
        }
        $statsBal = $null
        try { $statsBal = [double]($stats.survival.total_available_usd) } catch {}
        if ($null -ne $statsBal) {
            $diff = [math]::Abs($survBal - $statsBal)
            $st = if ($diff -gt 1.0) {"ALERTA"} else {"OK"}
            Row "PUB8_BAL_DIVERGE" $st "survival=`$$survBal vs stats.survival=`$$statsBal (diff=`$$([math]::Round($diff,2)))" $(if($diff -gt 1){"Divergência — verificar"}else{""})
        } else { Row "PUB8_BAL_DIVERGE" "NAO_VERIFICADO" "stats.survival.total_available_usd ausente" "" }
    } else { Row "PUB8_SURVIVAL" "NAO_VERIFICADO" "Respostas públicas falharam — ver item 7" "" }
} catch { Row "PUB8_SURVIVAL" "NAO_VERIFICADO" "Erro ao parsear: $($_.Exception.Message -replace '`r|`n',' ')" "" }

# ══════════════════════════════════════════════════════════════════════
# VPS ── 9. Test-NetConnection porta 22
# ══════════════════════════════════════════════════════════════════════
Write-Host "[9] VPS porta 22..." -ForegroundColor Yellow
$VPS_IP = "138.124.86.95"
try {
    $nc = Test-NetConnection -ComputerName $VPS_IP -Port 22 -WarningAction SilentlyContinue -ErrorAction Stop
    $st = if ($nc.TcpTestSucceeded) { "OK" } else { "ALERTA" }
    Row "VPS9_PORT22" $st "TcpTestSucceeded=$($nc.TcpTestSucceeded)" $(if (-not $nc.TcpTestSucceeded){"Porta 22 fechada — VPS inacessível"}else{""})
} catch { Row "VPS9_PORT22" "NAO_VERIFICADO" "Test-NetConnection falhou: $($_.Exception.Message -replace '`r|`n',' ')" "" }

# ══════════════════════════════════════════════════════════════════════
# VPS ── 10. SSH BatchMode
# ══════════════════════════════════════════════════════════════════════
Write-Host "[10] VPS SSH BatchMode..." -ForegroundColor Yellow
$sshCmd = "systemctl is-active conway-web conway-gateway conway-agent ollama cloudflared"
$sshArgs = @("-o","BatchMode=yes","-o","ConnectTimeout=8","-o","StrictHostKeyChecking=no",$VPS_IP,$sshCmd)
try {
    $sshOut = & ssh @sshArgs 2>&1
    $rc = $LASTEXITCODE
    if ($rc -eq 255 -or ($null -eq $sshOut)) {
        Row "VPS10_SSH" "NAO_VERIFICADO" "SSH BatchMode falhou RC=$rc (sem chave)" "ssh-copy-id para configurar autenticação por chave"
        $SSH_SUCCEEDED = $false
    } else {
        $SSH_SUCCEEDED = $true
        $services = @("conway-web","conway-gateway","conway-agent","ollama","cloudflared")
        $lines = ($sshOut | Out-String) -split "`n" | Where-Object { $_ -match "\S" }
        for ($i=0;$i -lt $services.Count;$i++) {
            $svc   = $services[$i]
            $state = if ($i -lt $lines.Count) { $lines[$i].Trim() } else { "unknown" }
            $st = switch ($state) { "active"{"OK"} "inactive"{"ALERTA"} "failed"{"ALERTA"} default{"NAO_VERIFICADO"} }
            $ac = switch ($state) { "inactive"{"$svc inativo na VPS"} "failed"{"$svc com falha"} default{""} }
            Row "VPS10_$svc" $st "$svc=$state" $ac
            if ($svc -eq "conway-agent" -and $state -eq "active") { $VPS_AGENT_ACTIVE = $true }
        }
    }
} catch {
    Row "VPS10_SSH" "NAO_VERIFICADO" "ssh não disponível: $($_.Exception.Message -replace '`r|`n',' ')" "Instalar OpenSSH client"
    $SSH_SUCCEEDED = $false
}

# ══════════════════════════════════════════════════════════════════════
# VPS ── 11. Conflito agente PC vs VPS (J1a: só vale se SSH funcionou)
# ══════════════════════════════════════════════════════════════════════
Write-Host "[11] Conflito agente PC vs VPS..." -ForegroundColor Yellow
if (-not $SSH_SUCCEEDED) {
    Row "VPS11_DUAL_AGENT" "NAO_VERIFICADO" "SSH não funcionou — estado da VPS desconhecido" "Configurar chave SSH e re-executar"
} else {
    $pcAgentRunning = $false
    try {
        $agentTask = Get-ScheduledTask -TaskName "ConwayAgent*" -ErrorAction SilentlyContinue | Where-Object { $_.State -eq "Running" }
        if ($agentTask) { $pcAgentRunning = $true }
    } catch {}
    if ($pcAgentRunning -and $VPS_AGENT_ACTIVE) {
        Row "VPS11_DUAL_AGENT" "ALERTA" "Agente ativo NO PC e NA VPS ao mesmo tempo" "Risco de conflito — desativar um dos dois"
    } elseif ($pcAgentRunning) {
        Row "VPS11_DUAL_AGENT" "OK" "Agente apenas no PC (VPS: inativo)" ""
    } elseif ($VPS_AGENT_ACTIVE) {
        Row "VPS11_DUAL_AGENT" "OK" "Agente apenas na VPS (PC: inativo)" ""
    } else {
        Row "VPS11_DUAL_AGENT" "ALERTA" "Agente inativo em ambos" "Verificar se deveria estar rodando"
    }
}

# ══════════════════════════════════════════════════════════════════════
# J1(d) TOP DIRS
# ══════════════════════════════════════════════════════════════════════
Write-Host "[J1d] Top dirs C:\ e projeto..." -ForegroundColor Yellow

$topCLines  = @("── TOP 8 DIRS C:\\ (MB) ──────────────────────────────")
$topPrLines = @("── TOP 5 DIRS PROJETO (MB) ───────────────────────────")

# Top 8 C:\ dirs (1 level, estimate)
try {
    Get-ChildItem -Path "C:\" -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notmatch "^(\`$Recycle|System Volume|Windows$)" } |
        ForEach-Object {
            $sz = try { (Get-ChildItem $_.FullName -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum } catch { 0 }
            [PSCustomObject]@{ Dir=$_.FullName; SizeGB=[math]::Round($sz/1GB,2) }
        } |
        Sort-Object SizeGB -Descending | Select-Object -First 8 |
        ForEach-Object { $topCLines += "  $($_.SizeGB) GB  $($_.Dir)" }
} catch { $topCLines += "  Erro ao listar C:\ dirs" }

# Top 5 project dirs
try {
    Get-ChildItem -Path $REPO_ROOT -Directory -ErrorAction SilentlyContinue |
        ForEach-Object {
            $sz = try { (Get-ChildItem $_.FullName -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum } catch { 0 }
            [PSCustomObject]@{ Dir=$_.FullName; SizeMB=[math]::Round($sz/1MB,1) }
        } |
        Sort-Object SizeMB -Descending | Select-Object -First 5 |
        ForEach-Object { $topPrLines += "  $($_.SizeMB) MB  $($_.Dir)" }
} catch { $topPrLines += "  Erro ao listar dirs do projeto" }

# ══════════════════════════════════════════════════════════════════════
# RENDER
# ══════════════════════════════════════════════════════════════════════
$sep = "-" * 120
$hdr = "{0,-42} {1,-16} {2,-36} {3}" -f "ID","STATUS","VALOR","ACAO"

$alertCount = 0; $naovCount = 0; $okCount = 0
foreach ($r in $rows) {
    switch ($r.STATUS) { "OK"{$okCount++} "ALERTA"{$alertCount++} "ALERTA_CRITICO"{$alertCount++} "NAO_VERIFICADO"{$naovCount++} }
}

$outLines = @()
$outLines += "Conway System Status v2 — $NOW"
$outLines += "Branch: $(git -C $REPO_ROOT rev-parse --abbrev-ref HEAD 2>&1) | HEAD: $(git -C $REPO_ROOT rev-parse --short HEAD 2>&1)"
$outLines += $sep; $outLines += $hdr; $outLines += $sep

foreach ($r in $rows) {
    $tv = if ($r.VALOR.Length -gt 36) { $r.VALOR.Substring(0,33)+"..." } else { $r.VALOR }
    $ta = if ($r.ACAO.Length  -gt 55) { $r.ACAO.Substring(0,52)+"..."  } else { $r.ACAO  }
    $outLines += "{0,-42} {1,-16} {2,-36} {3}" -f $r.ID,$r.STATUS,$tv,$ta
}

$outLines += $sep
$outLines += "RESUMO: $okCount OK | $alertCount ALERTA | $naovCount NAO_VERIFICADO"
$outLines += ""
$outLines += ($topCLines  -join "`n")
$outLines += ""
$outLines += ($topPrLines -join "`n")
$outLines += ""
$outLines += "── DETALHES COMPLETOS ────────────────────────────────────────────────"
foreach ($r in $rows) {
    $outLines += "[$($r.STATUS)] $($r.ID)"
    $outLines += "  VALOR: $($r.VALOR)"
    if ($r.ACAO) { $outLines += "  ACAO:  $($r.ACAO)" }
    $outLines += ""
}

# Console color print
Write-Host ""
Write-Host $hdr
Write-Host $sep
foreach ($r in $rows) {
    $col = switch ($r.STATUS) { "OK"{"Green"} "ALERTA"{"Red"} "ALERTA_CRITICO"{"Red"} "NAO_VERIFICADO"{"DarkYellow"} default{"White"} }
    $tv = if ($r.VALOR.Length -gt 36) { $r.VALOR.Substring(0,33)+"..." } else { $r.VALOR }
    Write-Host ("{0,-42} {1,-16} {2,-36} {3}" -f $r.ID,$r.STATUS,$tv,$r.ACAO) -ForegroundColor $col
}
Write-Host $sep
Write-Host "RESUMO: $okCount OK | $alertCount ALERTA | $naovCount NAO_VERIFICADO" -ForegroundColor Cyan
Write-Host ""
$topCLines  | ForEach-Object { Write-Host $_ -ForegroundColor DarkCyan }
Write-Host ""
$topPrLines | ForEach-Object { Write-Host $_ -ForegroundColor DarkCyan }

$outLines | Out-File -FilePath $OUT_FILE -Encoding utf8
Write-Host "`nSalvo em: $OUT_FILE" -ForegroundColor Cyan
