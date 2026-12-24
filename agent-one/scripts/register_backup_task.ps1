# Registers a daily Free-Plan local backup task in Windows Task Scheduler.
# Stores non-secret DB snapshots + Agent One config + pricing snapshot locally,
# keeping the latest 7 daily copies.

param(
  [string]$TaskName = 'AgentOneDailyLocalBackup',
  [string]$Time = '02:00',
  [int]$KeepDays = 7
)

$ErrorActionPreference = 'Stop'
$AgentRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $AgentRoot '.venv\Scripts\pythonw.exe'
$ConfigPath = Join-Path $AgentRoot 'agent_config.json'

if (-not (Test-Path $PythonExe)) {
  throw "Virtual environment pythonw.exe not found at $PythonExe."
}
if (-not (Test-Path $ConfigPath)) {
  throw "agent_config.json not found at $ConfigPath."
}

$Action = New-ScheduledTaskAction `
  -Execute $PythonExe `
  -Argument "-m agent_one.cli --config `"$ConfigPath`" backup-full --keep $KeepDays" `
  -WorkingDirectory $AgentRoot

$Trigger = New-ScheduledTaskTrigger -Daily -At $Time

$Settings = New-ScheduledTaskSettingsSet `
  -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries `
  -StartWhenAvailable `
  -MultipleInstances IgnoreNew

Register-ScheduledTask `
  -TaskName $TaskName `
  -Action $Action `
  -Trigger $Trigger `
  -Settings $Settings `
  -Description 'Daily Free-Plan local backup for Agent One (keeps latest 7 copies, no secrets).' `
  -Force

Write-Host "Registered daily local backup task '$TaskName' at $Time (keeping latest $KeepDays copies)."
Write-Host "Run once now to verify: Start-ScheduledTask -TaskName '$TaskName'"
