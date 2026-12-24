# Agent One — Windows Installation Script
# Creates a dedicated virtual environment and installs pinned dependencies.

$ErrorActionPreference = 'Stop'
$AgentRoot = Split-Path -Parent $PSScriptRoot
Set-Location $AgentRoot

if (-not (Test-Path '.venv')) {
  Write-Host 'Creating Python virtual environment (.venv)...'
  python -m venv .venv
}

Write-Host 'Installing pinned Agent One dependencies...'
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

if (-not (Test-Path 'agent_config.json')) {
  Copy-Item 'agent_config.example.json' 'agent_config.json'
  Write-Host 'Created agent_config.json from template. Please update agent_gateway_url and printer_name.'
}

Write-Host ''
Write-Host 'Installation complete. Next steps:'
Write-Host '  1. List Windows printers: .\.venv\Scripts\python.exe -m agent_one.cli list-printers'
Write-Host '  2. Update printer_name and agent_gateway_url in agent_config.json'
Write-Host '  3. Store device token:    .\.venv\Scripts\python.exe -m agent_one.cli set-token'
Write-Host '  4. Test connection:       .\.venv\Scripts\python.exe -m agent_one.cli test-connection'
Write-Host '  5. Register auto-start:   powershell -ExecutionPolicy Bypass -File scripts\register_startup.ps1'

