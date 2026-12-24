# Agent One — LibreOffice Detection & Offline/Online Setup Helper
# Ensures Word (.doc/.docx), PowerPoint (.ppt/.pptx), and Excel (.xls/.xlsx)
# printing works on a customer Windows PC WITHOUT duplicate installations.
#
# Resolution order:
#   1. Detect already-installed LibreOffice (soffice.exe) -> exit 0 immediately.
#   2. Check for an offline MSI placed in .\deps\ or next to this script/installer
#      matching LibreOffice*_Win_x86-64.msi -> silent msiexec install.
#   3. Otherwise attempt WinGet install (requires internet).
#   4. Re-verify soffice.exe exists before reporting success.

param(
  [switch]$Quiet,
  [string]$OfflineMsiDir = ""
)

$ErrorActionPreference = 'Stop'

function Find-LibreOffice {
  $candidates = @(
    'C:\Program Files\LibreOffice\program\soffice.exe',
    'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
    (Join-Path $env:LOCALAPPDATA 'Programs\LibreOffice\program\soffice.exe')
  )
  $inPath = Get-Command soffice.exe -ErrorAction SilentlyContinue
  if ($inPath) { $candidates = @($inPath.Source) + $candidates }
  foreach ($c in $candidates) {
    if ($c -and (Test-Path $c)) { return $c }
  }
  return $null
}

$existing = Find-LibreOffice
if ($existing) {
  Write-Host "[OK] LibreOffice already installed: $existing"
  exit 0
}

Write-Host "[INFO] LibreOffice not found. Required for DOC, DOCX, PPT, PPTX, XLS, XLSX printing."

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$appRoot = Split-Path -Parent $scriptDir
$searchDirs = @()
if ($OfflineMsiDir) { $searchDirs += $OfflineMsiDir }
$searchDirs += (Join-Path $appRoot 'deps')
$searchDirs += (Join-Path $appRoot 'deps\LibreOffice')
$searchDirs += $appRoot

$offlineMsi = $null
foreach ($dir in $searchDirs) {
  if ($dir -and (Test-Path $dir)) {
    $hit = Get-ChildItem -Path $dir -Filter 'LibreOffice*_Win_x86-64.msi' -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($hit) { $offlineMsi = $hit.FullName; break }
  }
}

if ($offlineMsi) {
  Write-Host "[INFO] Installing LibreOffice offline from: $offlineMsi"
  $proc = Start-Process -FilePath 'msiexec.exe' -ArgumentList "/i `"$offlineMsi`" /qn /norestart" -Wait -PassThru
  if ($proc.ExitCode -ne 0 -and $proc.ExitCode -ne 3010) {
    Write-Error "LibreOffice offline installation failed (msiexec exit code $($proc.ExitCode))."
    exit 1
  }
} else {
  $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
  if (-not $winget) {
    Write-Error "No offline LibreOffice MSI found and WinGet is unavailable. Download LibreOffice from https://www.libreoffice.org/download/ and install it manually."
    exit 2
  }
  Write-Host "[INFO] No offline MSI found. Installing LibreOffice via WinGet (requires internet)..."
  & $winget.Source install --id TheDocumentFoundation.LibreOffice -e --silent --accept-package-agreements --accept-source-agreements
  if ($LASTEXITCODE -ne 0) {
    Write-Error "LibreOffice installation via WinGet failed (exit code $LASTEXITCODE). Install manually from https://www.libreoffice.org/download/."
    exit 3
  }
}

$verified = Find-LibreOffice
if (-not $verified) {
  Write-Error "Installation finished, but soffice.exe was still not found. Restart Windows and run 'AgentOne check-converters'."
  exit 4
}

Write-Host "[OK] LibreOffice verified at: $verified"
exit 0
