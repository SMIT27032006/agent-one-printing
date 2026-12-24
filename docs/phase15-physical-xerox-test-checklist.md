# Phase 15 — Physical Xerox Printer & Shop PC Validation Checklist

> **Launch Gate:** Do **NOT** open the student website publicly until every **Mandatory** row below is physically executed and signed off as **PASS** on the actual stationery shop PC and connected Xerox printer.

---

## Pre-Test Setup (Stationery Shop PC)

- [ ] Install **SumatraPDF** (64-bit) on the shop PC and confirm exact executable path.
- [ ] Run **`AgentOneSetup-1.0.0.exe`** (leave **Start Agent One automatically when Windows starts** checked).
- [ ] Verify the physical Xerox printer prints a standard **Windows Test Page** first.
- [ ] Configure `%LOCALAPPDATA%\AgentOne\agent_config.json`:
  - `"environment": "production"`
  - `"allow_virtual_test_printer": false`
  - `"agent_gateway_url"` pointing to the production Supabase `agent-gateway` URL
  - `"printer_name"` matching the exact Windows Xerox printer name
- [ ] Run `AgentOne.exe set-token` and store the scoped production device token in Windows Credential Manager.
- [ ] Replace temporary test rates in `src/config/pricingConfig.ts` (`isTestRates: false`) with final shop rates before launch.
- [ ] Confirm **Admin approval** before publishing the Vercel / Netlify production site publicly.

---

## 1. Physical Xerox Printer Matrix (Mandatory Hardware Tests)

| # | Test Case | Exact Action | Expected Result | Status |
|---|---|---|---|---|
| P1 | Xerox detection | `AgentOne.exe list-printers` | Exact Xerox printer detected with USB/LAN/Wi-Fi/BT label & `Ready` status | `[ ] PENDING` |
| P2 | Default printer selection | `AgentOne.exe select-printer --name "<XEROX>"` | Saved in `%LOCALAPPDATA%\AgentOne\agent_config.json` and survives restart | `[ ] PENDING` |
| P3 | Capability probe | `AgentOne.exe compatibility-report` | Driver `supports_color`, `supports_duplex`, `max_copies`, `supports_a4` recorded | `[ ] PENDING` |
| P4 | Basic B&W single-sided | Submit 2-page PDF, B&W, Single, 1 copy, All pages | Physical paper prints cleanly (2 sheets), spooler ID recorded, marked `completed`, PDF deleted from Storage | `[ ] PENDING` |
| P5 | Colour printing *(if supported)* | Submit 1-page colour PDF, Colour, Single, 1 copy | Physical page prints in colour (or driver clearly refuses if mono-only) | `[ ] PENDING` |
| P6 | Double-sided / Duplex *(if supported)* | Submit 3-page PDF, B&W, Double, 1 copy | Physical output uses 2 sheets (front/back + front), or refuses clearly if simplex-only | `[ ] PENDING` |
| P7 | Multiple copies | Submit 1-page PDF, B&W, Single, 3 copies | **3** physical sheets emerge (never silently truncated to 1) | `[ ] PENDING` |
| P8 | Custom page range | Submit 5-page PDF, range `2-3, 5`, 1 copy | Only pages **2, 3, and 5** print physically | `[ ] PENDING` |
| P9 | Offline & recovery | Power off Xerox printer → submit 1 order → wait 15s → power on | Agent pauses claiming (order stays `queued`); automatically prints once Xerox returns `Ready` | `[ ] PENDING` |
| P10 | Duplicate prevention | Launch a 2nd `AgentOne.exe run` while running | 2nd instance exits immediately (`single_instance_blocked`); no duplicate physical print | `[ ] PENDING` |

---

## 2. Windows Reboot & Failure Recovery Checklist (Mandatory)

| # | Test Case | Exact Action | Expected Result | Status |
|---|---|---|---|---|
| W1 | Windows reboot auto-start | Reboot shop PC and log in without opening Antigravity IDE | Agent One starts automatically via `HKCU\...\Run` (verify at `http://127.0.0.1:8787/`) | `[ ] PENDING` |
| W2 | Single instance after reboot | Check `agent_events.jsonl` and Task Manager | Only **1** `AgentOne.exe run` process exists | `[ ] PENDING` |
| W3 | Internet disconnect/reconnect | Unplug Ethernet / turn off Wi-Fi 30s while order is queued → reconnect | Logs `connection_lost` then `connection_restored`; processes queued order automatically | `[ ] PENDING` |
| W4 | Pending job survives reboot | Queue order while printer off → reboot PC → power printer on | Queued order prints automatically in FIFO order after reboot | `[ ] PENDING` |
| W5 | Uncertain job safety | Simulate power/cable yank mid-print | Marked `failed` with `outcome_uncertain = true`; **PDF retained**; **NO auto-reprint** | `[ ] PENDING` |
| W6 | Daily local backup | Run `AgentOne.exe backup-full --keep 7` | Creates checksummed JSON in `%LOCALAPPDATA%\AgentOne\backups\daily\` with `db_included: true` and zero secrets | `[ ] PENDING` |

---

## 3. Production Website Launch Checklist

| # | Check | Status |
|---|---|---|
| S1 | Vercel / Netlify deployed with `VITE_SUPABASE_URL` & `VITE_SUPABASE_PUBLISHABLE_KEY` only (no service-role key) | `[ ] PENDING APPROVAL` |
| S2 | Final shop printing rates set (`isTestRates: false` in `src/config/pricingConfig.ts`) | `[ ] PENDING` |
| S3 | Student can upload & submit without login and receives `TRK-...` Tracking ID | `[ ] VERIFIED ON LOCAL + CLOUD` |
| S4 | Tracking ID returns only its own order; invalid IDs return generic `404` | `[ ] VERIFIED ON CLOUD` |
| S5 | Uploaded PDF resides in private bucket `print-documents` and deletes ONLY after confirmed completion | `[ ] VERIFIED (SIMULATED)` |
| S6 | Mobile phone test (iOS/Android real device): upload, configure, review, track | `[ ] PENDING` |
| S7 | Supabase Dashboard → Database → Backups verified (or daily local backup task registered) | `[ ] PENDING` |

---

## Sign-Off

- Tester Name: `___________________________`
- Xerox Model & Connection (`USB / LAN / Wi-Fi / BT`): `___________________________`
- Date Completed: `___________________________`
- Physical Launch Decision: `[ ] GO   [ ] NO-GO`
