# Agent One — Windows Print Agent (Phase 6)

Lightweight Python Windows background service that polls the central Supabase print queue via the restricted **`agent-gateway` Edge Function**, downloads private PDFs using short-lived signed URLs, validates each PDF and driver capability, prints via **SumatraPDF**, tracks the Windows spooler job ID, and reports exact lifecycle status back to Supabase.

## Why Python Windows Background Service (vs Electron)
- Direct native access to the Windows Print Spooler (`win32print` / `EnumPrinters` / `EnumJobs` / `DeviceCapabilities`).
- Encrypted per-device token storage via Windows Credential Manager (`keyring` / DPAPI).
- ~25–40 MB RAM footprint vs ~250–400 MB for Electron Chromium.
- Silent auto-start and crash recovery via Windows Task Scheduler (`pythonw.exe`).
- No unnecessary shopkeeper dashboard UI.

## Security Model
- **Zero `SUPABASE_SERVICE_ROLE_KEY` on the shop PC.**
- The service-role key lives ONLY inside the server-side Supabase Edge Function (`supabase/functions/agent-gateway/index.ts`).
- Agent One authenticates with a **per-device bearer token** stored in Windows Credential Manager; Postgres stores only its **SHA-256 hash** (`printer_devices.agent_token_hash`).
- Logs (`logs/agent_one.log`) automatically redact bearer tokens, keys, JWTs, and signed Storage URL query strings.
- Downloaded PDFs are validated before printing and deleted in `finally` right after processing.

## Prerequisites (Windows Shop PC)
1. **Python 3.11+** installed (`python --version`).
2. **Xerox printer driver** installed and visible in Windows Printers & Scanners.
3. **SumatraPDF** installed (`C:\Program Files\SumatraPDF\SumatraPDF.exe`) for silent PDF printing with explicit color/duplex/copies/page-range options.
4. Phase 6 database migration applied: `supabase/migrations/202612230003_agent_one_support.sql`.
5. `agent-gateway` Edge Function deployed to your Supabase project (`supabase functions deploy agent-gateway`).
6. A `printer_devices` row registered with the **SHA-256 hex digest** of the generated device token.

## Installation & Configuration

```powershell
cd agent-one
powershell -ExecutionPolicy Bypass -File scripts\install_agent.ps1
```

1. **Detect installed Windows printers (shows connection type & status, prioritizing Xerox & USB):**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli list-printers
   ```
2. **Select and persist your default printer (no rebuild required):**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli select-printer
   # Or non-interactively:
   .\.venv\Scripts\python.exe -m agent_one.cli select-printer --name "Exact Windows Printer Name"
   ```
3. **Run printer diagnostics if a device is missing, offline, paused, or errored:**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli diagnose-printer
   ```
4. **Update `agent_gateway_url` and `sumatra_pdf_path` in `agent_config.json`.**
5. **Store the per-device agent token securely (Windows Credential Manager):**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli set-token
   ```
6. **Verify connectivity:**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli test-connection
   ```
7. **Inspect configured printer & driver capabilities:**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli check-printer
   ```
8. **Validate a test PDF locally:**
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli validate-pdf path\to\test.pdf
   ```

## Universal Printer Connectivity Notes
- Agent One uses the **Windows Print Spooler** and installed Windows printer drivers — no brand-specific printing code paths.
- Supports printers installed via **USB** (`USB*` / `DOT4*`, prioritized for older Xerox & conventional USB printers), **Wi-Fi / Ethernet** (`WSD-*`, `IP_*`, IPP/TCP/IP ports — Windows does not reliably separate Wi-Fi from wired LAN by port name alone), **Shared Network** (`\\server\share`), and **Bluetooth** (wherever Windows exposes a standard print driver).
- No cloud connectivity is required on the physical printer.
- Basic PDF printing (B&W, single-sided, copies, page range) works on older drivers even without colour or duplex support. Unsupported colour/duplex requests are explicitly rejected instead of silently ignored.

## Background Auto-Start (Windows Task Scheduler)

Register Agent One to run silently at logon with automatic restart on failure:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_startup.ps1
Start-ScheduledTask -TaskName 'AgentOneXeroxPrintAgent'
```

Remove auto-start cleanly:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\unregister_startup.ps1
```

## Duplicate & Uncertain-Outcome Protection
- Postgres enforces **one active job** (`processing`, `downloading`, or `printing`) across the entire queue via a partial unique index + advisory lock.
- Agent One **never** marks an order `completed` just because SumatraPDF exited with code `0`; it tracks the Windows spooler Job ID until it clears after entering `printing`/`printed`.
- If spooler tracking fails or times out after submission, Agent One marks `failed` with `outcome_uncertain = true` so the job is **never blindly retried**.

## Running Unit Tests

```powershell
cd agent-one
python -m unittest discover -s tests -v
```

