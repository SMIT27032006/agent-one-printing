# Registers Agent One to start automatically in the background via Windows Task Scheduler
# Includes automatic restart on unexpected failure.

param(
  [string]$TaskName = 'AgentOneXeroxPrintAgent'
)

$ErrorActionPreference = 'Stop'
$AgentRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $AgentRoot '.venv\Scripts\pythonw.exe'
$ConfigPath = Join-Path $AgentRoot 'agent_config.json'

if (-not (Test-Path $PythonExe)) {
  throw "Virtual environment pythonw.exe not found at $PythonExe. Run scripts\install_agent.ps1 first."
}
if (-not (Test-Path $ConfigPath)) {
  throw "agent_config.json not found at $ConfigPath."
}

$Action = New-ScheduledTaskAction `
  -Execute $PythonExe `
  -Argument "-m agent_one.cli --config `"$ConfigPath`" run" `
  -WorkingDirectory $AgentRoot

$Trigger = New-ScheduledTaskTrigger -AtLogOn

$Settings = New-ScheduledTaskSettingsSet `
  -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries `
  -StartWhenAvailable `
  -RestartCount 999 `
  -RestartInterval (New-TimeSpan -Minutes 1) `
  -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
  -TaskName $TaskName `
  -Action $Action `
  -Trigger $Trigger `
  -Settings $Settings `
  -Description 'Agent One background Windows print agent for automated Xerox printing.' `
  -Force

Write-Host "Registered scheduled task '$TaskName'. Agent One will start automatically at logon."
Write-Host "Start immediately with: Start-ScheduledTask -TaskName '$TaskName'"

