# scripts/install_watchdog_task.ps1
# Registers (or updates) a Windows Scheduled Task that keeps the Conway
# server alive: runs scripts/watchdog.py every 5 minutes. The watchdog's
# lock port makes overlapping runs harmless.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pyw  = Join-Path $root "venv\Scripts\pythonw.exe"
$wd   = Join-Path $root "scripts\watchdog.py"

if (-not (Test-Path $pyw)) { $pyw = (Get-Command pythonw.exe).Source }
if (-not (Test-Path $pyw)) { $pyw = (Get-Command python.exe).Source }

$action    = New-ScheduledTaskAction -Execute $pyw -Argument "`"$wd`"" -WorkingDirectory $root
$trigger   = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName "ConwayAgentWatchdog" -Action $action -Trigger $trigger -Settings $settings -Force
Write-Host "Task 'ConwayAgentWatchdog' registered: runs $pyw $wd every 5 minutes."
Write-Host "Start it now with:  Start-ScheduledTask -TaskName 'ConwayAgentWatchdog'"