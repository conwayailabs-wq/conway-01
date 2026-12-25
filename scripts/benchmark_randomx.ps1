<#
.SYNOPSIS
  M2 — Isolated, Reproducible RandomX CPU Benchmark Harness (2T / 3T / 4T Fast Mode + 2T Light Baseline).
.DESCRIPTION
  Runs controlled XMRig benchmark profiles WITHOUT modifying production config, wallets, or services,
  and strictly WITHOUT WinRing0 / MSR kernel modifications (--no-msr).
  Collects 10s, 60s, 15m, and 60m sustained hashrate via dedicated loopback HTTP API (127.0.0.1:18089),
  RAM WorkingSet, real Huge Pages allocation (dataset + scratchpads), CPU utilization, temperature
  (when accessible via WMI/ACPI), and local Conway API latency guard.
.EXAMPLE
  # Quick 30s dry-run validation (safe smoke test):
  .\scripts\benchmark_randomx.ps1 -DryRun
.EXAMPLE
  # Full controlled 60-minute sustained benchmark (P0 light 2T 15m + P1/P2/P3 fast 2T/3T/4T 60m each):
  .\scripts\benchmark_randomx.ps1 -Pool "pool.conwayagent.net:3333" -Worker "conway_bench_m2"
#>
param(
    [string]$XmrigExe = "",
    [string]$Pool = "pool.conwayagent.net:3333",
    [string]$Worker = "conway_bench_m2",
    [int]$HttpPort = 18089,
    [int]$BaselineSeconds = 900,      # 15 min for Light 2T baseline
    [int]$SustainedSeconds = 3600,    # 60 min sustained for Fast 2T/3T/4T
    [int]$CooldownSeconds = 300,      # 5 min thermal cooldown between runs
    [int]$SampleIntervalSec = 10,
    [int]$MinFreeRamMb = 1500,        # Abort guard: protect host & agent
    [double]$MaxTempC = 88.0,         # Thermal abort guard (when sensor available)
    [string]$HealthUrl = "http://127.0.0.1:8000/api/health",
    [string]$OutJson = "reports\randomx_benchmark_m2.json",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

if ($DryRun) {
    $BaselineSeconds = 30
    $SustainedSeconds = 30
    $CooldownSeconds = 5
    $SampleIntervalSec = 5
}

if (-not $XmrigExe) {
    $candidates = @(
        "C:\Users\jefra\.gemini\antigravity\scratch\btc-puzzle-solver\xmrig\xmrig.exe",
        "C:\Users\jefra\.gemini\antigravity\scratch\monero-node\xmrig\xmrig.exe"
    )
    try {
        $running = Get-Process -Name "xmrig" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($running -and $running.Path) { $candidates = @($running.Path) + $candidates }
    } catch {}
    foreach ($c in $candidates) {
        if ($c -and (Test-Path -LiteralPath $c)) {
            $XmrigExe = $c
            break
        }
    }
}

if (-not $XmrigExe -or -not (Test-Path -LiteralPath $XmrigExe)) {
    throw "XMRig binary not found. Pass -XmrigExe <full_path_to_xmrig.exe>"
}

# Explicit physical-core affinity masks for 4C/8T (SMT pairs: 0/1, 2/3, 4/5, 6/7)
$profiles = @(
    @{ id = "P0_light_2T"; mode = "light"; threads = 2; affinity = "0x05"; duration = $BaselineSeconds },
    @{ id = "P1_fast_2T";  mode = "fast";  threads = 2; affinity = "0x05"; duration = $SustainedSeconds },
    @{ id = "P2_fast_3T";  mode = "fast";  threads = 3; affinity = "0x15"; duration = $SustainedSeconds },
    @{ id = "P3_fast_4T";  mode = "fast";  threads = 4; affinity = "0x55"; duration = $SustainedSeconds }
)

function Get-AvailableRamMb {
    try {
        $c = Get-Counter '\Memory\Available MBytes' -ErrorAction Stop
        $v = [int][math]::Round([double]$c.CounterSamples[0].CookedValue, 0)
        if ($v -gt 0) { return $v }
    } catch {}
    try {
        $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
        if ($os -and $os.FreePhysicalMemory) {
            return [int][math]::Round($os.FreePhysicalMemory / 1024.0, 0)
        }
    } catch {}
    return -1
}

function Get-CpuTempC {
    try {
        $z = Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select-Object -First 1
        if ($z -and $z.CurrentTemperature) {
            return [math]::Round(($z.CurrentTemperature / 10.0) - 273.15, 1)
        }
    } catch {}
    return $null
}

function Get-CpuFreqMhz {
    try {
        $p = Get-CimInstance Win32_Processor -ErrorAction Stop | Select-Object -First 1
        if ($p -and $p.CurrentClockSpeed) {
            return [int]$p.CurrentClockSpeed
        }
    } catch {}
    return $null
}

function Get-HealthLatencyMs([string]$Url) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop | Out-Null
        $sw.Stop()
        return [int]$sw.ElapsedMilliseconds
    } catch {
        $sw.Stop()
        return $null
    }
}

$token = [guid]::NewGuid().ToString("N")
$headers = @{ Authorization = "Bearer $token"; Accept = "application/json" }
$allResults = @()

Write-Host "=== CONWAYAI M2 RANDOMX BENCHMARK (MSR/WinRing0 DISABLED) ===" -ForegroundColor Cyan
Write-Host "Host: $env:COMPUTERNAME | Pool: $Pool | DryRun: $DryRun"

foreach ($prof in $profiles) {
    $pidTag = $prof.id
    $logFile = Join-Path $env:TEMP "conway_m2_${pidTag}.log"
    if (Test-Path -LiteralPath $logFile) { Remove-Item -Force $logFile }

    $ramBefore = Get-AvailableRamMb
    Write-Host "`n[$pidTag] Starting mode=$($prof.mode) threads=$($prof.threads) affinity=$($prof.affinity) duration=$($prof.duration)s | FreeRAM=${ramBefore}MB" -ForegroundColor Yellow

    if ($prof.mode -eq "fast" -and $ramBefore -gt 0 -and $ramBefore -lt 2600) {
        Write-Host "[$pidTag] SKIPPED: Available RAM (${ramBefore} MB) < 2600 MB required to safely allocate 2080 MiB dataset." -ForegroundColor Red
        $allResults += [ordered]@{
            profile = $pidTag
            mode = $prof.mode
            threads = $prof.threads
            status = "SKIPPED_LOW_RAM"
            available_ram_mb_before = $ramBefore
        }
        continue
    }

    # Strictly loopback HTTP API, strictly --no-msr (no WinRing0), no wallet modification
    $xmArgs = @(
        "-o", $Pool,
        "-u", $Worker,
        "-p", "x",
        "-a", "rx/0",
        "-t", "$($prof.threads)",
        "--cpu-affinity=$($prof.affinity)",
        "--cpu-priority=1",
        "--randomx-mode=$($prof.mode)",
        "--no-msr",
        "--http-host=127.0.0.1",
        "--http-port=$HttpPort",
        "--http-access-token=$token",
        "--http-no-restricted",
        "--no-color",
        "--log-file=$logFile"
    )

    $proc = $null
    $samples = @()
    $abortReason = $null
    $lowRamStreak = 0
    $highTempStreak = 0

    try {
        $proc = Start-Process -FilePath $XmrigExe -ArgumentList $xmArgs -PassThru -WindowStyle Hidden
        $deadline = (Get-Date).AddSeconds($prof.duration)

        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds $SampleIntervalSec
            if ($proc.HasExited) {
                $abortReason = "xmrig_exited_early_code_$($proc.ExitCode)"
                break
            }

            $availRam = Get-AvailableRamMb
            $tempC = Get-CpuTempC
            $freqMhz = Get-CpuFreqMhz
            $healthMs = Get-HealthLatencyMs $HealthUrl
            $wsMb = [math]::Round(($proc.WorkingSet64 / 1MB), 1)

            if ($availRam -gt 0 -and $availRam -lt $MinFreeRamMb) {
                $lowRamStreak++
                if ($lowRamStreak -ge 3) {
                    $abortReason = "aborted_low_ram_${availRam}MB"
                    break
                }
            } else {
                $lowRamStreak = 0
            }

            if ($null -ne $tempC -and $tempC -gt $MaxTempC) {
                $highTempStreak++
                if ($highTempStreak -ge 6) {
                    $abortReason = "aborted_thermal_${tempC}C"
                    break
                }
            } else {
                $highTempStreak = 0
            }

            $s10 = $null; $s60 = $null; $s15m = $null; $hpAlloc = $null; $hpTot = $null
            try {
                $sum = Invoke-RestMethod -Uri "http://127.0.0.1:$HttpPort/2/summary" -Headers $headers -TimeoutSec 2
                if ($sum.hashrate -and $sum.hashrate.total) {
                    $s10  = $sum.hashrate.total[0]
                    $s60  = $sum.hashrate.total[1]
                    $s15m = $sum.hashrate.total[2]
                }
                if ($sum.hugepages) {
                    $hpAlloc = $sum.hugepages[0]
                    $hpTot   = $sum.hugepages[1]
                }
            } catch {}

            $samples += [ordered]@{
                ts_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
                h_10s = $s10
                h_60s = $s60
                h_15m = $s15m
                hugepages_alloc = $hpAlloc
                hugepages_total = $hpTot
                xmrig_ram_mb = $wsMb
                avail_ram_mb = $availRam
                temp_c = $tempC
                cpu_mhz = $freqMhz
                agent_health_ms = $healthMs
            }
        }
    } finally {
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }

    $valid10 = @($samples | Where-Object { $null -ne $_.h_10s -and $_.h_10s -gt 0 } | ForEach-Object { [double]$_.h_10s })
    $valid60 = @($samples | Where-Object { $null -ne $_.h_60s -and $_.h_60s -gt 0 } | ForEach-Object { [double]$_.h_60s })
    $valid15 = @($samples | Where-Object { $null -ne $_.h_15m -and $_.h_15m -gt 0 } | ForEach-Object { [double]$_.h_15m })
    $lastSample = if ($samples.Count -gt 0) { $samples[-1] } else { $null }

    $avg60 = if ($valid60.Count -gt 0) { [math]::Round(($valid60 | Measure-Object -Average).Average, 2) } else { $null }
    $sustained60m = if ($valid60.Count -ge 6) {
        $tailN = [math]::Max(1, [int][math]::Floor($valid60.Count * 0.25))
        [math]::Round(($valid60[-$tailN..-1] | Measure-Object -Average).Average, 2)
    } else { $avg60 }

    $datasetAllocated = $false
    if (Test-Path -LiteralPath $logFile) {
        $logTxt = Get-Content -LiteralPath $logFile -Raw -ErrorAction SilentlyContinue
        if ($logTxt -match "dataset ready" -and $logTxt -notmatch "switching to slow mode") {
            $datasetAllocated = $true
        }
    }

    $allResults += [ordered]@{
        profile = $pidTag
        mode = $prof.mode
        threads = $prof.threads
        affinity = $prof.affinity
        msr_enabled = $false
        status = if ($abortReason) { $abortReason } else { "COMPLETED" }
        dataset_2080mib_allocated = $datasetAllocated
        samples_count = $samples.Count
        hashrate_10s_last = if ($valid10.Count -gt 0) { $valid10[-1] } else { $null }
        hashrate_60s_avg = $avg60
        hashrate_15m_last = if ($valid15.Count -gt 0) { $valid15[-1] } else { $null }
        hashrate_60m_sustained = $sustained60m
        hugepages_alloc = if ($lastSample) { $lastSample.hugepages_alloc } else { $null }
        hugepages_total = if ($lastSample) { $lastSample.hugepages_total } else { $null }
        xmrig_ram_mb_peak = if ($samples.Count -gt 0) { ($samples | ForEach-Object { $_.xmrig_ram_mb } | Measure-Object -Maximum).Maximum } else { $null }
        temp_c_max = if (($samples | Where-Object { $null -ne $_.temp_c }).Count -gt 0) { ($samples | Where-Object { $null -ne $_.temp_c } | ForEach-Object { $_.temp_c } | Measure-Object -Maximum).Maximum } else { $null }
        hashes_per_watt = $null
        hashes_per_watt_note = "power_sensor_unavailable_on_host_without_external_meter"
    }

    if ($CooldownSeconds -gt 0) {
        Write-Host "[$pidTag] Cooldown ${CooldownSeconds}s..." -ForegroundColor DarkGray
        Start-Sleep -Seconds $CooldownSeconds
    }
}

$report = [ordered]@{
    schema_version = "m2.benchmark.v1"
    generated_at_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    dry_run = [bool]$DryRun
    msr_winring0_disabled = $true
    results = $allResults
}

$outDir = Split-Path -Parent $OutJson
if ($outDir -and -not (Test-Path -LiteralPath $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
$report | ConvertTo-Json -Depth 6 | Set-Content -Path $OutJson -Encoding UTF8
Write-Host "`nBenchmark report written to: $OutJson" -ForegroundColor Green

