# Reproducible build script for Agent One standalone Windows Installer (Phase 14)
# Produces:
#   1. agent-one\dist\AgentOne\AgentOne.exe  (standalone Python-free bundle)
#   2. agent-one\dist_installer\AgentOneSetup-1.0.0.exe  (Inno Setup 6 installer)

$ErrorActionPreference = 'Stop'
$AgentRoot = Split-Path -Parent $PSScriptRoot
Push-Location $AgentRoot

try {
  $PyInstaller = Join-Path $AgentRoot '.venv\Scripts\pyinstaller.exe'
  if (-not (Test-Path $PyInstaller)) {
    throw "PyInstaller not found at $PyInstaller. Install with: .\.venv\Scripts\python.exe -m pip install 'pyinstaller==6.13.0'"
  }

  # Clean prior build artifacts (never deletes backups or user AppData!)
  foreach ($dir in @('build', 'dist', 'dist_installer')) {
    $full = Join-Path $AgentRoot $dir
    if (Test-Path $full) { Remove-Item -Recurse -Force $full }
  }

  Write-Host "=== Step 1: Building standalone AgentOne.exe with PyInstaller ==="
  & $PyInstaller --noconfirm --clean AgentOne.spec
  if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

  # Security check: ensure NO secrets or local config entered dist\AgentOne
  $Forbidden = @('agent_config.json', '.env', '.env.local', 'backup_history.jsonl', 'agent_events.jsonl')
  foreach ($name in $Forbidden) {
    $hits = Get-ChildItem -Path (Join-Path $AgentRoot 'dist\AgentOne') -Recurse -Filter $name -ErrorAction SilentlyContinue
    if ($hits) {
      throw "SECURITY BLOCK: Forbidden file '$name' found in dist bundle!"
    }
  }

  Write-Host "=== Step 2: Building Windows installer with Inno Setup 6 ==="
  $IsccCandidates = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
    'C:\Program Files\Inno Setup 6\ISCC.exe'
  )
  $Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $Iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found. Install via: winget install --id JRSoftware.InnoSetup --scope user"
  }

  & $Iscc 'installer\AgentOne.iss'
  if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed with exit code $LASTEXITCODE" }

  $InstallerExe = Join-Path $AgentRoot 'dist_installer\AgentOneSetup-1.0.0.exe'
  if (-not (Test-Path $InstallerExe)) {
    throw "Expected installer not produced: $InstallerExe"
  }

  $SizeMB = [math]::Round((Get-Item $InstallerExe).Length / 1MB, 2)
  Write-Host "=== SUCCESS: $InstallerExe ($SizeMB MB) ==="
} finally {
  Pop-Location
}
