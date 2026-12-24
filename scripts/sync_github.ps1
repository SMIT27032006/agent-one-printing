# Safe One-Click GitHub Sync Script — "Sync Agent One to GitHub"
# Checks for active Git operations, runs a strict secret & size audit BEFORE
# committing, commits with a timestamped message, and pushes WITHOUT --force.

param(
  [switch]$NoPause
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Pause-IfInteractive {
  if (-not $NoPause) {
    Write-Host ""
    Read-Host "Press Enter to close this window" | Out-Null
  }
}

try {
  Write-Host "=== Agent One -> GitHub Safe Sync ==="
  Write-Host "Project root: $RepoRoot"

  if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is not installed or not in PATH."
  }

  if (-not (Test-Path (Join-Path $RepoRoot '.git'))) {
    throw "This folder is not initialized as a Git repository."
  }

  # 1. Never run while another Git operation is in progress
  $gitDir = Join-Path $RepoRoot '.git'
  foreach ($marker in @('index.lock', 'MERGE_HEAD', 'REBASE_HEAD', 'CHERRY_PICK_HEAD', 'rebase-merge', 'rebase-apply')) {
    if (Test-Path (Join-Path $gitDir $marker)) {
      throw "Another Git operation appears to be in progress (.git/$marker exists). Finish it first."
    }
  }

  # 2. Verify remote exists
  $remotes = git remote
  if (-not ($remotes -contains 'origin')) {
    throw "GitHub remote 'origin' is not configured yet. Run: git remote add origin <YOUR-PRIVATE-REPO-URL>"
  }

  $branch = (git branch --show-current).Trim()
  if (-not $branch) {
    throw "Detached HEAD detected. Switch to a branch (e.g. main) before syncing."
  }

  # 3. Stage respecting .gitignore
  git add -A

  $staged = git diff --cached --name-only
  if (-not $staged) {
    Write-Host "[OK] No local changes to upload. Checking remote sync..."
    git push origin $branch
    Write-Host "[OK] Repository is up to date on '$branch'."
    Pause-IfInteractive
    exit 0
  }

  # 4. Forbidden filename safety check (never commit secrets, local configs, or customer data)
  $forbiddenPatterns = @(
    '(^|/)\.env$',
    '(^|/)\.env\.local$',
    '(^|/)agent_config\.json$',
    '(^|/)dispatched_jobs\.json$',
    '(^|/)backups/',
    '(^|/)logs/',
    '(^|/)temp_jobs/',
    '(^|/)test_output/',
    '\.pre_restore\.bak$',
    '\.(pem|key|pfx|p12)$'
  )

  foreach ($file in $staged) {
    $norm = $file -replace '\\', '/'
    foreach ($pat in $forbiddenPatterns) {
      if ($norm -match $pat) {
        git reset HEAD -- $file | Out-Null
        throw "SECURITY BLOCK: Refusing to commit forbidden file '$file'. Add it to .gitignore and try again."
      }
    }
    $fullPath = Join-Path $RepoRoot $file
    if ((Test-Path $fullPath) -and ((Get-Item $fullPath).Length -gt 25MB)) {
      git reset HEAD -- $file | Out-Null
      throw "SIZE BLOCK: File '$file' exceeds 25 MB. Keep large binaries out of Git."
    }
  }

  # 5. Secret content scan on staged added lines ONLY (never prints secret values!)
  $diffAdded = git diff --cached -U0 | Where-Object { $_ -match '^\+[^+]' }
  $secretPatterns = @(
    @{ Name = 'Supabase secret key (sb_secret_*)'; Regex = 'sb_secret_[A-Za-z0-9_\-]{12,}' },
    @{ Name = 'JWT / potential service_role token'; Regex = 'eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}' },
    @{ Name = 'GitHub personal access token'; Regex = 'gh[pousr]_[A-Za-z0-9]{20,}' },
    @{ Name = 'Razorpay live key'; Regex = 'rzp_live_[A-Za-z0-9]{10,}' },
    @{ Name = 'Private key block'; Regex = '-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----' },
    @{ Name = 'AWS access key'; Regex = 'AKIA[0-9A-Z]{16}' }
  )

  foreach ($line in $diffAdded) {
    foreach ($sp in $secretPatterns) {
      if ($line -match $sp.Regex) {
        throw "SECURITY BLOCK: Detected potential $($sp.Name) in staged changes. Commit & push aborted (value not printed). Run 'git diff --cached --stat' and remove the secret."
      }
    }
  }

  # 6. Commit with meaningful timestamped message
  $fileCount = ($staged | Measure-Object).Count
  $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
  $msg = "chore: sync Agent One ($fileCount file(s)) - $stamp"
  Write-Host "[INFO] Committing $fileCount changed file(s)..."
  git commit -m $msg
  if ($LASTEXITCODE -ne 0) {
    throw "Git commit failed."
  }

  # 7. Safe push (NEVER --force)
  Write-Host "[INFO] Pushing to origin/$branch..."
  git push -u origin $branch
  if ($LASTEXITCODE -ne 0) {
    throw "Git push failed. Check your GitHub authentication or pull remote changes first (never force-pushing)."
  }

  Write-Host "[SUCCESS] Uploaded $fileCount file(s) to origin/$branch."
  Pause-IfInteractive
  exit 0
} catch {
  Write-Host ""
  Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
  Pause-IfInteractive
  exit 1
}
