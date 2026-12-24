# Free-Plan Local Backup & Disaster Recovery Runbook (Phase 13)

This system does **not** require a Supabase Pro plan or `pg_dump`. It uses a free, automated, checksummed local backup stored on the Windows shop PC.

> **Important Limitation:** Local backups **cannot** protect against physical damage, fire, theft, or ransomware on the shop PC. They provide **local recovery & audit protection**, **not** full cloud disaster recovery.

---

## 1. Backup Format & Contents

- **Format:** Single canonical JSON archive with a **SHA-256 checksum** (`backup_version: 2`, `backup_type: "daily_local_free_plan"`).
- **Contents:**
  1. **Database snapshot** (exported server-side via authenticated `agent-gateway` `action: "export_backup"`, up to 1,000 most recent rows per table):
     - `print_orders` (order IDs, filenames, page counts, settings, statuses, cleanup status, timestamps)
     - `print_queue` (queue tickets, statuses, attempts, Windows job IDs, `outcome_uncertain`, timestamps)
     - `printer_devices` (printer names, driver names, capabilities, status, timestamps)
  2. **Agent One configuration & printer preferences** (allowlisted non-secret keys only).
  3. **Pricing configuration snapshot** (extracted from `src/config/pricingConfig.ts` with SHA-256).
  4. **Recovery metadata** (`credential_service`, `credential_account`, configured printer, restore command).
- **Excluded (NEVER stored in backups):**
  - `SUPABASE_SERVICE_ROLE_KEY`, device bearer tokens, `agent_token_hash`, `claim_token`, `tracking_token_hash`
  - Passwords, API keys, JWTs, signed Storage URLs
  - Uploaded PDF binary files

---

## 2. Storage Location, Schedule & Retention

- **Storage folder (Windows shop PC):** `agent-one\backups\daily\` (gitignored).
  - Latest pointer: `agent-one\backups\latest_full_backup.json`
  - Backup ledger (date, time, result, counts, SHA-256): `agent-one\backups\backup_history.jsonl`
  - Restore audit log: `agent-one\backups\recovery_log.jsonl`
- **Schedule (configurable in `agent_config.json`):**
  - `backup_interval_hours`: default `24.0` (runs on Agent One startup and every 24 hours while running).
  - `backup_retention_days`: default `7` (keeps the latest **7 daily backup copies** and automatically removes older `xerox_local_backup_*.json` files without touching unrelated files).
  - Optional standalone Windows Task Scheduler daily backup (default `02:00`):
    ```powershell
    powershell -ExecutionPolicy Bypass -File 'agent-one\scripts\register_backup_task.ps1'
    ```
- **Folder protection (recommended on shop PC):** Restrict NTFS permissions on `agent-one\backups\` to the shop administrator/agent Windows user only using Windows Security properties or `icacls`.

---

## 3. CLI Commands

Run from `agent-one\`:

```powershell
# Create a Free-Plan local backup right now (DB + config + pricing)
.\.venv\Scripts\python.exe -m agent_one.cli --config agent_config.json backup-full --keep 7

# View backup dates, times, and results
.\.venv\Scripts\python.exe -m agent_one.cli --config agent_config.json backup-history

# Verify checksum and secret-free integrity of a backup file
.\.venv\Scripts\python.exe -m agent_one.cli --config agent_config.json verify-backup backups\latest_full_backup.json

# Administrator-only restore (prompts "Type RESTORE" before overwriting; saves *.pre_restore.bak)
.\.venv\Scripts\python.exe -m agent_one.cli --config agent_config.json restore-full backups\latest_full_backup.json

# Re-enter device token securely into Windows Credential Manager (never stored in backup)
.\.venv\Scripts\python.exe -m agent_one.cli --config agent_config.json set-token
```

---

## 4. Print Job Recovery Rules

- **Pending (`queued`) orders** stay safe in Supabase Postgres and resume automatically in FIFO order after an agent crash or Windows restart.
- **Abandoned `processing` / `downloading` claims** requeue safely (up to 3 attempts) via `recover_stale_print_claims`.
- **Abandoned `printing` claims** **never** auto-retry — they transition to `failed` with `outcome_uncertain = true` to prevent duplicate physical printing.
- **Administrator restore (`restore-full`)** restores `agent_config.json` safely (after saving `.pre_restore.bak`) and outputs a **non-destructive summary** of backed-up DB rows (including count of uncertain jobs). It **never** blindly overwrites live Supabase orders or triggers automatic reprints.

---

## 5. What CAN vs CANNOT Be Restored

| Can be restored locally | Cannot be restored from local backups |
|---|---|
| Agent One settings & printer preferences | Physical damage, fire, or theft of the shop PC |
| Pricing configuration snapshot (`pricingConfig.ts`) | Uploaded PDF binary files (retained in Storage only until completion) |
| Order/queue/printer metadata snapshot (for audit/manual SQL recovery) | Plaintext device tokens, passwords, or Supabase service-role keys |
| Backup & recovery logs (`backup_history.jsonl`, `recovery_log.jsonl`) | Plaintext student tracking IDs (only SHA-256 hashes ever exist) |
| Safe `*.pre_restore.bak` rollback copy of overwritten config | Automated point-in-time recovery (PITR) on Supabase Free plan |

---

## 6. Security Notes

- Frontend website **never** receives `SUPABASE_SERVICE_ROLE_KEY`, backup files, or DB export access.
- `agent-gateway` `action: "export_backup"` requires the SHA-256-hashed per-device bearer token and selects only explicit non-secret columns.
- Backup files are validated by SHA-256 checksum and secret-pattern scanning on both creation and restoration.
