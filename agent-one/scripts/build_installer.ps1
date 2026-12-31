# Reproducible build script for Agent One standalone Windows Installer (Phase 14)
# Produces:
#   1. agent-one\dist\AgentOne\AgentOne.exe  (standalone Python-free bundle)
#   2. agent-one\dist_installer\AgentOneSetup-1.0.1.exe  (Inno Setup 6 installer)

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

  # Optional non-secret public backend locator defaults (NEVER embeds secret keys!)
  $RepoRoot = Split-Path -Parent $AgentRoot
  $SupaUrl = "$env:AGENT_ONE_PUBLIC_SUPABASE_URL".Trim()
  $PubKey = "$env:AGENT_ONE_PUBLIC_PUBLISHABLE_KEY".Trim()
  $EnvLocal = Join-Path $RepoRoot '.env.local'
  if ((-not $SupaUrl -or -not $PubKey) -and (Test-Path $EnvLocal)) {
    foreach ($line in (Get-Content $EnvLocal)) {
      if (-not $SupaUrl -and $line -match '^\s*VITE_SUPABASE_URL\s*=\s*(.+?)\s*$') {
        $SupaUrl = $Matches[1].Trim().Trim('"').Trim("'")
      }
      if (-not $PubKey -and $line -match '^\s*VITE_SUPABASE_PUBLISHABLE_KEY\s*=\s*(.+?)\s*$') {
        $PubKey = $Matches[1].Trim().Trim('"').Trim("'")
      }
    }
  }
  if ($SupaUrl -and ($SupaUrl -notmatch '^https://')) {
    throw "SECURITY BLOCK: Public Supabase URL must start with https://"
  }
  if ($PubKey -and ($PubKey -match '^sb_secret_' -or $PubKey -match '^eyJ')) {
    throw "SECURITY BLOCK: Refusing to embed a secret or JWT key in public_backend.json!"
  }
  if ($SupaUrl) {
    $CleanSupaUrl = $SupaUrl.TrimEnd('/')
    $CleanSupaUrl = $CleanSupaUrl -replace '/rest/v1$', ''
    $PublicCfgDir = Join-Path $AgentRoot 'dist\AgentOne\_internal\configs'
    New-Item -ItemType Directory -Path $PublicCfgDir -Force | Out-Null
    $PublicCfg = @{
      supabase_url = $CleanSupaUrl
      agent_gateway_url = "$CleanSupaUrl/functions/v1/agent-gateway"
      pair_device_url = "$CleanSupaUrl/functions/v1/pair-device"
      supabase_publishable_key = $PubKey
    } | ConvertTo-Json
    $PublicJsonFile = Join-Path $PublicCfgDir 'public_backend.json'
    [System.IO.File]::WriteAllText($PublicJsonFile, $PublicCfg, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[OK] Embedded non-secret public_backend.json (URL configured, publishable_key_set=$([bool]$PubKey))"
  } else {
    Write-Host "[INFO] No public Supabase URL supplied; installer will ask for server URL during First-Time Setup."
  }

  # Security check: ensure NO secrets or local config entered dist\AgentOne
  $Forbidden = @('agent_config.json', '.env', '.env.local', 'backup_history.jsonl', 'agent_events.jsonl', 'dispatched_jobs.json')
  foreach ($name in $Forbidden) {
    $hits = Get-ChildItem -Path (Join-Path $AgentRoot 'dist\AgentOne') -Recurse -Filter $name -ErrorAction SilentlyContinue
    if ($hits) {
      throw "SECURITY BLOCK: Forbidden file '$name' found in dist bundle!"
    }
  }
  $PubJsonPath = Join-Path $AgentRoot 'dist\AgentOne\_internal\configs\public_backend.json'
  if (Test-Path $PubJsonPath) {
    $rawPub = Get-Content $PubJsonPath -Raw
    if ($rawPub -match 'sb_secret_|SERVICE_ROLE|eyJ[A-Za-z0-9_\-]{20,}') {
      throw "SECURITY BLOCK: Secret pattern detected in public_backend.json!"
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

  $InstallerExe = Join-Path $AgentRoot 'dist_installer\AgentOneSetup-1.0.1.exe'
  if (-not (Test-Path $InstallerExe)) {
    throw "Expected installer not produced: $InstallerExe"
  }

  $SizeMB = [math]::Round((Get-Item $InstallerExe).Length / 1MB, 2)
  Write-Host "=== SUCCESS: $InstallerExe ($SizeMB MB) ==="
} finally {
  Pop-Location
}
