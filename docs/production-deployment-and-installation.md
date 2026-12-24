# Production Deployment & Windows Installation Guide (Phase 14)

Complete guide for building, installing, configuring, and deploying **Agent One** and the **Student Website** with **no student login**, **no payment gateway**, and **no Supabase service-role key** on clients.

---

## 1. Environment Separation

| Environment | Agent One Config | Student Website Env | Virtual Test Printer |
|---|---|---|---|
| `development` | `agent-one/configs/agent_config.development.example.json` | `.env.local` | Allowed (`true`) |
| `testing` | `agent-one/configs/agent_config.testing.example.json` | Preview env vars | Allowed (`true`) |
| `production` | `agent-one/configs/agent_config.production.example.json` | `.env.production.example` (Vercel / Netlify) | **Blocked** (`false` enforced by `load_config()`) |

> **Security Rule:** Production refuses to start if `allow_virtual_test_printer` is `true`, ensuring simulated PDFs can never be mistaken for real Xerox prints in the shop.

---

## 2. Build the Windows Installer (Developer PC)

Produces a **standalone executable** (Python 3.13 + all libraries bundled — zero Python installation required on the shop PC) and an **Inno Setup 6 installer**:

```powershell
powershell -ExecutionPolicy Bypass -File 'agent-one\scripts\build_installer.ps1'
```

Outputs:
- Standalone app bundle: `agent-one\dist\AgentOne\AgentOne.exe`
- Windows installer: **`agent-one\dist_installer\AgentOneSetup-1.0.0.exe`**

The build script automatically blocks bundling `agent_config.json`, `.env`, `.env.local`, `backup_history.jsonl`, or `agent_events.jsonl`.

---

## 3. Installing Agent One on the Stationery Shop PC (Step-by-Step)

1. **Install SumatraPDF** (required only for physical USB/LAN/Wi-Fi/Bluetooth printers): download the 64-bit Windows installer from https://www.sumatrapdfreader.org/ and note the path (`C:\Program Files\SumatraPDF\SumatraPDF.exe`).
2. **Copy and run `AgentOneSetup-1.0.0.exe`** on the shop Windows PC.
   - Leave **"Start Agent One automatically when Windows starts"** checked.
   - Check **"Create a desktop shortcut"** for easy access to the Status UI.
   - Runtime files install to `{autopf}\AgentOne` (or per-user `Programs\AgentOne`).
   - User config, logs, temp PDFs, and daily backups are stored safely in **`%LOCALAPPDATA%\AgentOne\`**.
3. **Verify the physical Xerox printer is installed in Windows** and prints a Windows test page.
4. Open **Start Menu → Agent One → Agent One CLI Prompt** (no Python or Antigravity IDE needed!) and run:
   ```cmd
   AgentOne.exe list-printers
   AgentOne.exe select-printer --name "<EXACT-XEROX-PRINTER-NAME>"
   ```
5. Edit `%LOCALAPPDATA%\AgentOne\agent_config.json`:
   - Set `"agent_gateway_url"` to your production `https://<PROJECT-REF>.supabase.co/functions/v1/agent-gateway`.
   - Confirm `"environment": "production"` and `"allow_virtual_test_printer": false`.
   - Confirm `"sumatra_pdf_path"` matches the installed SumatraPDF executable.
6. **Store the scoped per-device token** in Windows Credential Manager (never plaintext):
   ```cmd
   AgentOne.exe set-token
   ```
7. **Verify connectivity & printer health:**
   ```cmd
   AgentOne.exe test-connection
   AgentOne.exe check-printer
   AgentOne.exe compatibility-report
   ```
8. **Start Agent One** (or reboot Windows to verify automatic logon startup):
   - Open **Agent One Status** shortcut (`http://127.0.0.1:8787/`).
   - Confirm **Running**, **Supabase: Connected**, and your Xerox printer shows **Ready**.
9. **Verify one real physical test print** from the production student website before opening to students.
10. *(Optional)* Register the daily 02:00 Free-Plan local backup task (`backup-full --keep 7`).

---

## 4. Background Controls & Uninstall

- **Start / Stop / Restart / Logs:** Open **`http://127.0.0.1:8787/`** (Desktop/Start Menu shortcut: **Agent One Status UI**).
- **Duplicate protection:** Exclusive PID lockfile (`%LOCALAPPDATA%\AgentOne\logs\agent_one.lock`) prevents multiple Agent One instances from running simultaneously.
- **Uninstall:** Use **Windows Settings → Apps → Installed apps → Agent One Print Agent → Uninstall** (or **Start Menu → Agent One → Uninstall**). Stops any running `AgentOne.exe`, deletes binaries, removes Start Menu/Desktop shortcuts, and deletes the HKCU auto-start Registry entry cleanly.

---

## 5. Student Website Production Deployment

Deploy the built React/Vite frontend (`dist/`) to **Vercel** or **Netlify** (free tier supported):

1. Push this repository to GitHub (confirm `.env.local`, `agent-one/agent_config.json`, `agent-one/backups/`, and `agent-one/dist*` are gitignored).
2. Import the repository into **Vercel** (`vercel.json` included) or **Netlify** (`netlify.toml` included).
3. Set **only** these two public environment variables (see `.env.production.example`):
   - `VITE_SUPABASE_URL` = `https://<PROJECT-REF>.supabase.co`
   - `VITE_SUPABASE_PUBLISHABLE_KEY` = `sb_publishable_...`
   - **Never** add `SUPABASE_SERVICE_ROLE_KEY` or `sb_secret_...` to frontend hosting!
4. Verify after deployment:
   - Students submit PDFs directly at `/#upload` with **no login**.
   - Submission returns a unique unguessable `TRK-XXXXX-XXXXX-XXXXX-XXXXX` Tracking ID.
   - `/#track` shows live status for that Tracking ID only (invalid IDs return generic 404).
   - Uploaded PDFs remain inside private bucket `print-documents` and are auto-deleted only after confirmed completion.
   - Test on a real mobile phone screen (upload, configuration, review, tracking).

---

## 6. Known Production Limitations

- **Physical Xerox hardware** has not been tested on this development PC (only virtual `Microsoft Print to PDF` simulation exists locally).
- **No payment gateway** or **shopkeeper dashboard** is included (per scope).
- **Code signing:** `AgentOneSetup-1.0.0.exe` is unsigned (requires a commercial EV/OV certificate to suppress Windows SmartScreen warnings on other PCs).
- **Free-plan local backups** reside on the shop PC and do not protect against physical damage or theft.
- **Auto-start scope:** `HKCU\...\Run` starts Agent One when the shop Windows user logs in (does not run before Windows logon without running as a Windows Service via NSSM/WinSW).
