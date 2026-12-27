# AGENT ONE — FINAL CONNECTION & PRINTING RELIABILITY AUDIT

**Date:** 2026-12-27  
**Scope:** End-to-end engineering reliability audit of Agent One (`Student Website → Supabase → Agent One Windows Application → Document Conversion → SumatraPDF → Windows Print Spooler → Xerox Printer`).  
**Honesty note:** No physical Xerox printer is connected to this development PC. Physical paper output, physical duplex flips, toner/jam hardware events, and USB/LAN physical disconnects remain **BLOCKED** pending stationery-shop hardware testing. Agent One is **not** claimed to be 100% error-free.

---

## 1. Status Legend

- **PASS** — Tested and verified in code, automated tests, or live local/cloud execution.
- **FIXED** — Confirmed issue corrected and covered by regression tests.
- **BLOCKED** — Requires physical Xerox hardware or external customer-PC access.
- **NOT TESTED** — No reliable automated or local test was possible.

---

## 2. Issues Discovered, Root Causes & Fixes Implemented

| # | Issue | Severity | Root Cause | Fix Implemented | Status |
| --- | --- | :---: | --- | --- | :---: |
| 1 | Silent A4 paper-size omission | High | `build_sumatra_print_settings()` omitted `paper=A4` when `supports_a4` was `None`/`False` without any warning in `build_capability_warnings()`. | Handled `True`/`False`/`None` explicitly with warnings; added admin A4 default-paper guidance in `first-time-setup` without silently changing Windows driver defaults. | **FIXED** |
| 2 | Missing multi-copy collation flag | Medium | Neither `collate` nor `nocollate` was passed, leaving set order (`1-2-3, 1-2-3` vs `1-1, 2-2`) to driver default. | Added `supports_collate` handling: emits `collate` when `copies > 1` and `supports_collate=True`, never on single copy, warns when `False`/`None`. | **FIXED** |
| 3 | Landscape duplex used long-edge flip | Medium | All double-sided jobs emitted `duplex` (long-edge), flipping wide slides/images awkwardly. | Added `detect_pdf_is_landscape()` (accounts for `/Rotate` 90°/270°); emits `duplexshort` for landscape duplex and `duplex` for portrait duplex. | **FIXED** |
| 4 | Manual-only printer setup on customer PCs | Medium | Empty `printer_name` paused indefinitely until manual selection. | Added `is_suitable_physical_printer()` and `auto_select_xerox_printer()` (excludes `Microsoft Print to PDF`, `OneNote`, `XPS`, `Fax`); auto-selects only when exactly 1 suitable physical printer exists, returns `ambiguous` when multiple exist, persists atomically. | **FIXED** |
| 5 | No structured error catalog / operator states | High | Raw exception strings lacked standardized codes, operator states, or corrective actions. | Added `agent_one/error_catalog.py` (14 `AO_*` codes with `operator_state`, `summary`, `action`, `recoverable`, `manual_attention`) and optional fields on `AgentRuntimeStatus`. | **FIXED** |
| 6 | No disk-space guard before download/conversion | High | Large PDFs/Office conversions could fail mid-write when the Windows drive ran low. | Added `check_sufficient_disk_space()` (`100 MB` safety floor) before downloading; fails cleanly with `AO_DISK_LOW` and `outcome_uncertain=False`. | **FIXED** |
| 7 | Transient HTTP timeouts aborted idempotent calls & HTTP 401/403 looped like network drops | High | `AgentGatewayClient._post()` had no retry for transient timeouts and did not distinguish `401`/`403` auth rejection from offline errors. | Added `AgentAuthError` (never retried; logged as `AO_AUTH_INVALID` with `30s` backoff) and safe 3-attempt retry ONLY on `health`, `heartbeat`, and `status` (**never** blind-retries `claim`). | **FIXED** |
| 8 | Slow Office conversions risked lease expiry | Medium | Lease renewed pre-download and pre-print, not immediately after long LibreOffice runs. | Added conditional `renew_lease()` right after `prepare_document_for_printing()` **when `prepared.converted` is `True`** (zero extra calls for direct PDFs). | **FIXED** |
| 9 | Spooler/SumatraPDF `PermissionError` & renamed-printer guidance | Medium | Access denied errors lacked explicit diagnostic wording; renamed printers reported only "not detected". | Explicitly detect `PermissionError` / `"access is denied"` before submit (`outcome_uncertain=False`), handle broken LibreOffice `OSError`/`PermissionError`, and add rename guidance (`AgentOne select-printer`). | **FIXED** |
| 10 | Hardcoded `C:\Program Files\SumatraPDF\SumatraPDF.exe` | High | Failed on per-user `%LOCALAPPDATA%\SumatraPDF` installs; clean installer showed `direct_pdf_sumatra: false`. | Added `find_sumatra_pdf()` checking config → `PATH` → `Program Files` → `Program Files (x86)` → `%LOCALAPPDATA%\SumatraPDF` → `%LOCALAPPDATA%\Programs\SumatraPDF` → bundled `{app}\deps\SumatraPDF\SumatraPDF.exe`. | **FIXED** |

---

## 3. Audit Matrix by Area

### A. Printer Detection & Selection
| Check | Status | Notes |
| --- | :---: | --- |
| Windows printer discovery via `pywin32` | **PASS** | Verified live (`EnumPrinters` + `DeviceCapabilities`) |
| Xerox identification by name & driver | **PASS** | Matches `xerox`, `workcentre`, `phaser`, `docuprint`, `versalink`, `altalink` |
| Single physical auto-selection | **PASS** | Unit & service-loop tested |
| Multiple physical printers → prompt customer | **PASS** | Returns `ambiguous` with exact device names |
| Never auto-select PDF / OneNote / XPS / Fax in production | **PASS** | Verified both in unit tests and live `pywin32` check on this PC |
| Printer renamed / disconnected / reconnected recovery | **FIXED** | Clear rename hint; pauses claims (`claims: 0`) when Offline, resumes (`claims: 1`) on Ready |
| Actual USB / Wi-Fi / LAN Xerox hardware detection | **BLOCKED** | No physical Xerox printer connected to this PC |

### B. Windows Printing Communication
| Check | Status | Notes |
| --- | :---: | --- |
| Spooler stopped before submit | **PASS** | Fails cleanly, `outcome_uncertain=False` |
| Spooler `Access denied` / `PermissionError` | **FIXED** | Explicit diagnostic, `outcome_uncertain=False` before submit |
| Missing SumatraPDF / `PermissionError` | **FIXED** | Fails cleanly, `outcome_uncertain=False` |
| SumatraPDF bundled offline (`deps\SumatraPDF\`) | **PASS** | Verified inside clean install with GPLv3 notice |
| Spooler fault (`paper_out`, jam, timeout) | **PASS** | Marks `outcome_uncertain=True`; never blind-retries |
| Spooler crash mid-active-job | **NOT TESTED** | Simulated via `lost_spooler_access` / fault flags only |
| Real Xerox PCL/PostScript driver interaction | **BLOCKED** | Requires physical Xerox printer |

### C. Printing Settings
| Setting | Status | Notes |
| --- | :---: | --- |
| Copies (no double-copy bug) | **PASS** | `Nx` passed once to SumatraPDF; physical PDF never cloned |
| Collation (`collate` on multi-copy) | **FIXED** | Explicit on `copies > 1` when supported; warns on `False`/`None` |
| B&W (`monochrome`) & Colour (`color`) | **PASS** | Rejects colour when `supports_color=False`; warns on `None` |
| Page ranges (`1-3,5`, `all`) | **PASS** | Validated against real converted page count; verified in sim |
| A4 paper size & scaling (`fit`) | **FIXED** | Explicit warnings on `False`/`None`; setup guides admin default |
| Portrait (`duplex`) vs Landscape (`duplexshort`) | **FIXED** | Accounts for `/Rotate` 90°/270°; preserves `simplex` |
| Physical driver preset conflict (locked Colour/Letter) | **BLOCKED** | Must confirm on actual Xerox driver Printing Defaults |

### D. Document Conversion (All 11 Formats)
| Format | Local Conversion | Live Cloud E2E (Sim) | Physical Xerox |
| --- | :---: | :---: | :---: |
| `PDF` | **PASS** (3p A4) | **PASS** (`XP-000016`, `deleted`) | **BLOCKED** |
| `JPG` | **PASS** (1p A4 portrait) | **PASS** (`XP-000017`, `deleted`) | **BLOCKED** |
| `JPEG` | **PASS** (1p A4 landscape) | **PASS** (`XP-000018`, `deleted`) | **BLOCKED** |
| `PNG` (alpha) | **PASS** (1p A4 landscape) | **PASS** (`XP-000019`, `deleted`) | **BLOCKED** |
| `TXT` | **PASS** (4p A4 portrait) | **PASS** (`XP-000020`, `deleted`) | **BLOCKED** |
| `DOCX` | **PASS** (2p A4 portrait, LO) | **PASS** (`XP-000021`, `deleted`) | **BLOCKED** |
| `DOC` | **PASS** (2p A4 portrait, LO) | **PASS** (`XP-000022`, lease-recovered, `deleted`) | **BLOCKED** |
| `PPTX` | **PASS** (2p landscape, LO) | **PASS** (`XP-000023`, `deleted`, tracked) | **BLOCKED** |
| `PPT` | **PASS** (2p landscape, LO) | **PASS** (`XP-000024`, `deleted`, tracked) | **BLOCKED** |
| `XLSX` | **PASS** (1p A4 portrait, LO)* | **PASS** (`XP-000025`, `deleted`, tracked) | **BLOCKED** |
| `XLS` | **PASS** (1p A4 portrait, LO)* | **PASS** (`XP-000026`, `deleted`, tracked) | **BLOCKED** |

\* Unstyled synthetic spreadsheet clipped cell header text at default Excel column width (~8.4 chars).  
**Security/failure tests:** corrupted PDF, encrypted PDF, fake DOCX, corrupted PNG, macro OOXML, binary TXT, >25 MB file, >200 pages, missing LibreOffice, broken LibreOffice `OSError`, LibreOffice timeout cleanup, and low disk space all **PASS** / **FIXED**.  
**Unsupported exotic fonts:** **NOT TESTED** — LibreOffice substitutes missing system fonts using Windows defaults.

### E. Supabase, Security & Recovery
| Check | Status | Notes |
| --- | :---: | --- |
| Device auth (`401`/`403`) detection | **FIXED** | Raises `AgentAuthError` (`AO_AUTH_INVALID`), never retries `401` |
| Transient timeout retry (`health`/`heartbeat`/`status`) | **FIXED** | Retries up to 3 attempts; **never** blind-retries `claim` |
| Expired-lease recovery (Phase 8) | **PASS** | Verified live on `XP-000022` (`.doc`) |
| Duplicate physical print ledger (`dispatched_jobs.json`) | **PASS** | Blocks reprints after crash/restart |
| Automatic Storage cleanup (completed only) | **PASS** | Verified live across all 11 formats (`deleted`) |
| No secrets in frontend `dist/`, GitHub, or installer | **PASS** | `SECURITY_AUDIT_HITS=0`, `FORBIDDEN_FILE_COUNT=0` |
| Local Free-Plan daily backup & restore | **PASS** | Unit-tested & verified live (`export_backup`) |

---

## 4. Files Changed in This Audit Pass
- `agent-one/agent_one/error_catalog.py` *(new)*
- `agent-one/agent_one/status_store.py`
- `agent-one/agent_one/api_client.py`
- `agent-one/agent_one/document_converter.py`
- `agent-one/agent_one/pdf_printer.py`
- `agent-one/agent_one/printer_windows.py`
- `agent-one/agent_one/service.py`
- `agent-one/agent_one/cli.py`
- `agent-one/tests/test_printing_audit_fixes.py` *(new)*
- `agent-one/tests/test_auto_xerox_selection.py` *(new)*
- `agent-one/tests/test_reliability_audit.py` *(new)*
- `agent-one/tests/test_agent.py` & `agent-one/tests/test_physical_xerox_reliability.py` *(strict expectations updated)*

---

## 5. Automated Test Results Executed
- **Agent One Python test suite (`unittest discover -s tests -q`):** **`Ran 94 tests in 2.397s — OK`**
- **Frontend production build (`tsc --noEmit && vite build`):** **Passed (`7.76s`)**
- **Frontend tracking & security tests (`node --test tests/phase10_tracking.test.mjs`):** **`6/6 passed` (`502.6 ms`)**

---

## 6. Customer PC Readiness Status
- **Software & Cloud Pipeline:** **Ready for shop-PC installation** (after rebuilding `AgentOneSetup-1.0.0.exe` completes cleanly).
- **Mandatory On-Site Hardware Checklist (BLOCKED until at shop PC):**
  1. Connect the physical Xerox printer (USB recommended) and install the official Xerox Windows driver.
  2. Set **A4** as the default Paper Size in Windows Printer Preferences (and verify colour/B&W & duplex are not locked).
  3. Install **LibreOffice** via Start Menu → `Agent One → Install Office Support (LibreOffice)` if not already installed.
  4. Run `AgentOne first-time-setup` and `AgentOne check-converters` (all 4 converters `available: true`).
  5. Print one real paper job per format family (`PDF`, `JPG/PNG`, `TXT`, `DOCX`, `PPTX`, `XLSX`) including **3p × 2 copies collated** and **landscape double-sided (`duplexshort`)**.
  6. Test physical USB disconnect/reconnect and Windows reboot auto-start once.
