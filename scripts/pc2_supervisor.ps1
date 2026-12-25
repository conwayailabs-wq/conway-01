# scripts/pc2_supervisor.ps1
# ==========================
# Supervisor leve para o PC 2 (Intel Celeron N5100, 4 MB L3, 3.82 GB RAM)
# - Mantem xmrig.exe sempre ativo (-t 2, --randomx-mode=light, --cpu-priority=2)
# - Prioridade 1 (LAN): conecta no P2Pool Mini local do PC 1 (192.168.1.144:3333) se aberto
# - Prioridade 2 (VPS Soberana): conecta em pool.conwayagent.net:3333 (worker pc2_celeron_p2pool)
# - Fallback (emergencia): gulf.moneroocean.stream:10001 se ambas as P2Pool estiverem inacessiveis

param (
    [string]$XmrigDir = "C:\xmrig",
    [string]$Pc1Host = "192.168.1.144",
    [int]$Pc1P2PoolPort = 3333,
    [string]$VpsPoolHost = "pool.conwayagent.net",
    [int]$VpsPoolPort = 3333,
    [string]$FallbackPool = "gulf.moneroocean.stream:10001",
    [string]$XmrWallet = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm",
    [int]$CheckIntervalSeconds = 20
)

$ErrorActionPreference = "Continue"
$XmrigExe = Join-Path $XmrigDir "xmrig.exe"
$XmrigLog = Join-Path $XmrigDir "xmrig_pc2.log"
$SupLog = Join-Path $XmrigDir "pc2_supervisor.log"

function Write-SupLog {
    param([string]$Msg)
    $ts = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    $line = "[$ts] $Msg"
    Write-Host $line
    Add-Content -Path $SupLog -Value $line -ErrorAction SilentlyContinue
}

function Test-TcpPortFast {
    param([string]$TargetHost, [int]$Port, [int]$TimeoutMs = 2000)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
            return $false
        }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

Write-SupLog "=== Iniciando PC 2 Supervisor (Celeron N5100: -t 2, light, prio=2) ==="

while ($true) {
    if (-not (Test-Path $XmrigExe)) {
        Write-SupLog "ERRO: xmrig.exe nao encontrado em $XmrigExe. Aguardando..."
        Start-Sleep -Seconds $CheckIntervalSeconds
        continue
    }

    $localP2PoolReady = Test-TcpPortFast -TargetHost $Pc1Host -Port $Pc1P2PoolPort
    $vpsP2PoolReady = if (-not $localP2PoolReady) { Test-TcpPortFast -TargetHost $VpsPoolHost -Port $VpsPoolPort } else { $false }
    if ($localP2PoolReady) {
        $targetPool = "${Pc1Host}:${Pc1P2PoolPort}"
        $workerTag = "pc2_celeron_p2pool"
        $poolUser = $workerTag
        $poolPass = "x"
    } elseif ($vpsP2PoolReady) {
        $targetPool = "${VpsPoolHost}:${VpsPoolPort}"
        $workerTag = "pc2_celeron_p2pool"
        $poolUser = $workerTag
        $poolPass = "x"
    } else {
        $targetPool = $FallbackPool
        $workerTag = "PC2"
        $poolUser = $XmrWallet
        $poolPass = $workerTag
    }

    $xmrigArgs = "-o $targetPool -u $poolUser -p $poolPass -a rx/0 -t 2 --randomx-mode=light --cpu-priority=2 --no-color --log-file=`"$XmrigLog`""
    $procs = @(Get-Process -Name "xmrig" -ErrorAction SilentlyContinue)

    if ($procs.Count -eq 0) {
        Write-SupLog "Iniciando xmrig -> [$targetPool] ($workerTag)..."
        Start-Process -FilePath $XmrigExe -ArgumentList $xmrigArgs -WorkingDirectory $XmrigDir -WindowStyle Hidden
    } else {
        $cmdLine = (Get-CimInstance Win32_Process -Filter "ProcessId = $($procs[0].Id)" -ErrorAction SilentlyContinue).CommandLine
        if ($cmdLine -and ($cmdLine -notlike "*$targetPool*" -or $cmdLine -notlike "*-u $poolUser*" -or $cmdLine -notlike "*--randomx-mode=light*" -or $cmdLine -notlike "*-t 2*" -or $cmdLine -notlike "*xmrig_pc2.log*")) {
            Write-SupLog "Auto-switch: mudando xmrig para [$targetPool] ($workerTag)..."
            Stop-Process -Name "xmrig" -Force -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
            Start-Process -FilePath $XmrigExe -ArgumentList $xmrigArgs -WorkingDirectory $XmrigDir -WindowStyle Hidden
        }
    }

    Start-Sleep -Seconds $CheckIntervalSeconds
}
