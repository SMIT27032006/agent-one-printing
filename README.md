# Agent One — Automated Xerox Printing Platform

Agent One is an automated college Xerox printing platform connecting a login-free student web app, a Supabase centralized FIFO queue and private storage backend, and a standalone Windows Print Agent (`AgentOne.exe`) that converts and submits print jobs to a connected Windows printer.

## Download (`v1.0.0`)

- **Direct Windows Installer (EXE):** [AgentOneSetup-1.0.0.exe](https://github.com/SMIT27032006/agent-one-printing/releases/download/v1.0.0/AgentOneSetup-1.0.0.exe) (`31.7 MB`, Windows 10/11 64-bit)
- **GitHub Releases Page:** [Releases](https://github.com/SMIT27032006/agent-one-printing/releases)
- **Source Code (ZIP):** [agent-one-printing v1.0.0 Source ZIP](https://github.com/SMIT27032006/agent-one-printing/archive/refs/tags/v1.0.0.zip)
- **Installer SHA-256:** `50D7E1E4D46EEA95BBD2020BE4AE495BAA123E7D89BF30580541CBF767589E67`
- **Printable Customer Setup Guide (PDF):** [docs/AgentOne_Customer_Installation_Guide.pdf](docs/AgentOne_Customer_Installation_Guide.pdf)

> **No Python required on the shop PC:** `AgentOneSetup-1.0.0.exe` bundles the standalone `AgentOne.exe` runtime and unmodified portable `SumatraPDF` binaries (GPLv3; see [`agent-one/deps/SumatraPDF/THIRD_PARTY_NOTICES.txt`](agent-one/deps/SumatraPDF/THIRD_PARTY_NOTICES.txt)).

---

## Architecture

```text
Student Website (React + Vite)
        │  (login-free upload + secure tracking ID)
        ▼
Supabase (Postgres FIFO Queue + Private Storage + Edge Functions)
        │  (per-device token via agent-gateway)
        ▼
Agent One Windows Service (Python / PyInstaller standalone EXE)
        │  (validation → format conversion → SumatraPDF)
        ▼
Windows Print Spooler → Installed Printer Driver → Xerox Printer
```

## Supported File Formats (11)

| Category | Formats | Conversion / Engine |
| --- | --- | --- |
| Direct PDF | `.pdf` | Validated directly, printed via SumatraPDF |
| Images | `.jpg`, `.jpeg`, `.png` | Converted to A4 PDF preserving aspect ratio (Pillow) |
| Plain Text | `.txt` | Formatted to A4 PDF (ReportLab) |
| Office Documents | `.doc`, `.docx`, `.ppt`, `.pptx`, `.xls`, `.xlsx` | Converted locally via headless LibreOffice |

---

## Windows Installation & First-Time Setup

1. **Download and run** [`AgentOneSetup-1.0.0.exe`](https://github.com/SMIT27032006/agent-one-printing/releases/download/v1.0.0/AgentOneSetup-1.0.0.exe).
   - No Python installation is required.
   - Choose optional tasks: **Start Agent One automatically when Windows starts** (default checked), **Desktop icon**, and **Check or install LibreOffice** (needed for Word, PowerPoint, and Excel).
2. **Verify Office conversion support (if printing DOC/DOCX/PPT/PPTX/XLS/XLSX):**
   - Run **Start Menu → Agent One → Install Office Support (LibreOffice)** (`scripts/setup_office_support.ps1`).
   - It detects an existing LibreOffice installation first, then checks for an offline `LibreOffice*_Win_x86-64.msi` in `deps\`, and otherwise installs via WinGet.
   - LibreOffice (~700 MB installed) is intentionally **not** bundled inside the 31.7 MB installer.
3. **Connect and configure your printer:**
   - Install the official **Xerox Windows printer driver** (USB recommended; Wi-Fi, Ethernet/LAN, and driver-supported Bluetooth also use the Windows Print Spooler).
   - Open **Printer Properties / Printing Preferences** in Windows and set **A4** as the default Paper Size (confirm Colour/B&W and Duplex are not locked by driver defaults).
4. **Run First-Time Setup:**
   - Open **Start Menu → Agent One → Agent One First-Time Setup** (`AgentOne.exe first-time-setup`).
   - When exactly one suitable physical printer is installed, Agent One auto-selects it and remembers it in `%LOCALAPPDATA%\AgentOne\agent_config.json`.
   - Virtual printers (`Microsoft Print to PDF`, `OneNote`, `XPS`, `Fax`) are **never** auto-selected in production mode.
   - If multiple physical printers exist, choose one with `AgentOne.exe select-printer`.
5. **Configure backend connection & device token securely:**
   - Set your `agent_gateway_url` in `%LOCALAPPDATA%\AgentOne\agent_config.json`.
   - Store your per-device token in Windows Credential Manager using `AgentOne.exe set-token` (never stored in plaintext config or shipped inside the installer).
6. **Monitor status locally:**
   - Open **Start Menu → Agent One → Agent One Status UI** (serves local status interface on `http://127.0.0.1:8787`).

---

## Important Hardware Verification Limitations

- **Physical Xerox printing has NOT yet been verified on real printer hardware** (development verification used virtual `Microsoft Print to PDF` simulation and live Supabase cloud E2E tests across all 11 formats).
- Before live shop operation, complete the physical checklist in [`docs/phase15-physical-xerox-test-checklist.md`](docs/phase15-physical-xerox-test-checklist.md) and review [`AGENT_ONE_FINAL_RELIABILITY_AUDIT.md`](AGENT_ONE_FINAL_RELIABILITY_AUDIT.md):
  - Print real paper tests for `PDF`, `JPG/PNG`, `TXT`, `DOCX`, `PPTX`, and `XLSX`.
  - Verify **3 pages × 2 copies collated** (no duplicate-copy bug).
  - Verify **landscape double-sided (`duplexshort`)** and **portrait double-sided (`duplex`)**.
  - Verify **USB/LAN disconnect and reconnect** and **Windows reboot auto-start**.
- Unstyled synthetic Excel spreadsheets may clip header text if default column width (~8.4 chars) is narrow.
- Clean-OS (blank Windows VM with neither SumatraPDF nor LibreOffice pre-installed) installation via WinGet/offline MSI should be verified on the target PC during deployment.

---

## Project Structure

```text
.
├── src/                                  # Student website (React, TypeScript, Vite, design system)
├── tests/phase10_tracking.test.mjs       # Frontend tracking & security tests
├── supabase/
│   ├── migrations/                       # SQL migrations (queue, RLS, leases, cleanup, multi-format)
│   └── functions/                        # Edge Functions (agent-gateway, submit-test-order, track-order)
├── agent-one/
│   ├── agent_one/                        # Windows Print Agent Python package
│   ├── configs/                          # Safe example configs (zero secrets)
│   ├── deps/SumatraPDF/                  # GPLv3 third-party notices (binaries excluded from Git)
│   ├── installer/                        # Inno Setup 6 script (AgentOne.iss)
│   ├── scripts/                          # build_installer.ps1, setup_office_support.ps1, startup/backup
│   └── tests/                            # 94 Python unit & regression tests
├── docs/                                 # Architecture, PDF setup guide, checklists
├── scripts/sync_github.ps1               # Secret-scanning safe GitHub sync script
├── AGENT_ONE_FINAL_RELIABILITY_AUDIT.md  # Latest connection & printing reliability audit
├── .env.example                          # Safe frontend env template (no real credentials)
└── .gitignore                            # Excludes secrets, configs, logs, backups, build outputs
```

---

## Developer Setup & Tests

### Frontend (Student Website)
1. Copy `.env.example` to `.env.local` and set `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` (never put `SUPABASE_SERVICE_ROLE_KEY` in frontend env vars).
2. Install dependencies and run:
   ```powershell
   npm install
   npm run dev
   ```
3. Build and run frontend tracking/security tests:
   ```powershell
   npm run build
   node --test tests/phase10_tracking.test.mjs
   ```

### Windows Print Agent (Python)
1. Create a virtual environment in `agent-one\.venv` and install dependencies from `agent-one/requirements.txt`.
2. Run all 94 Python unit tests:
   ```powershell
   Set-Location agent-one
   .\.venv\Scripts\python.exe -m unittest discover -s tests -q
   ```
3. Build the standalone Windows installer (requires PyInstaller & Inno Setup 6):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File agent-one\scripts\build_installer.ps1
   ```

---

## Security & Safe GitHub Synchronization

- **Never commit secrets:** `.env`, `.env.local`, `agent_config.json`, `dispatched_jobs.json`, `logs/`, `backups/`, `temp_jobs/`, `test_output/`, and private keys (`*.pem`, `*.key`, `*.pfx`, `*.p12`) are excluded by `.gitignore`.
- **Safe one-click sync:** Run [`scripts/sync_github.ps1`](scripts/sync_github.ps1) (or the `Sync Agent One to GitHub` Desktop shortcut). It checks for active Git locks, blocks forbidden files and files >25 MB, scans staged additions for secrets without printing values, commits with a timestamp, and pushes without `--force`.

---

## Key Documentation

- [Reliability Audit Report](AGENT_ONE_FINAL_RELIABILITY_AUDIT.md)
- [Customer Installation Guide (PDF)](docs/AgentOne_Customer_Installation_Guide.pdf)
- [Print Queue Architecture](docs/print-queue-architecture.md)
- [Multi-Format Printing Guide](docs/multi-format-printing-guide.md)
- [Backup & Disaster Recovery](docs/backup-and-disaster-recovery.md)
- [Production Deployment & Installation](docs/production-deployment-and-installation.md)
- [Physical Xerox Test Checklist](docs/phase15-physical-xerox-test-checklist.md)
- [Printer Compatibility Notes](agent-one/PRINTER_COMPATIBILITY.md)
- [Local Testing Guide](agent-one/LOCAL_TESTING_GUIDE.md)
