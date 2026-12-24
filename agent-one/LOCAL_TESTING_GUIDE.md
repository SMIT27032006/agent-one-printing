# Agent One — Local Testing Guide (Without Physical Printer Hardware)

> **Important:** Output produced with `Microsoft Print to PDF` is **SIMULATED PRINTING**. It verifies the Windows Print Spooler submission pipeline and Supabase job lifecycle, **NOT** physical Xerox paper output, ink/toner rendering, or hardware duplex folding.

---

## Step 1 — Install Agent One Dependencies & SumatraPDF

1. Install **SumatraPDF** (64-bit) from the official website to the default path:
   `C:\Program Files\SumatraPDF\SumatraPDF.exe`
2. Open PowerShell in `agent-one\` and run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_agent.ps1
   ```

## Step 2 — Detect & Select `Microsoft Print to PDF`

```powershell
.\.venv\Scripts\python.exe -m agent_one.cli list-printers
.\.venv\Scripts\python.exe -m agent_one.cli select-printer --name "Microsoft Print to PDF"
```

Then open `agent_config.json` and explicitly enable simulated virtual testing:

```json
{
  "agent_gateway_url": "https://YOUR_PROJECT_REF.supabase.co/functions/v1/agent-gateway",
  "printer_name": "Microsoft Print to PDF",
  "sumatra_pdf_path": "C:\\Program Files\\SumatraPDF\\SumatraPDF.exe",
  "test_output_dir": "test_output",
  "allow_virtual_test_printer": true
}
```

> **Shop Deployment Reminder:** Always set `"allow_virtual_test_printer": false` and select your real Xerox printer before deploying at the stationery shop.

## Step 3 — (Optional) Silent Fixed-Path Output Folder

By default, `Microsoft Print to PDF` uses port `PORTPROMPT:`, which opens a **Save Print Output As** dialog whenever a job prints.
- **Interactive option:** When the dialog appears, save the PDF inside `agent-one\test_output\<ORDER_NUMBER>.pdf`.
- **Silent option (for unattended background tests):** In **Windows Printers & Scanners** → add a second printer using the **Microsoft Print To PDF** driver bound to a **Local Port** whose exact port name is:
  `C:\Users\Smit\OneDrive\Desktop\XEROX PRINTING PROJECT\agent-one\test_output\agent_one_output.pdf`
  Name it e.g. `AgentOne Test PDF Output` and select it with `select-printer`. Every job then saves silently through the real Windows Print Spooler without popups.

## Step 4 — Connect to Your Real Supabase Project

1. Apply migration `supabase/migrations/202612230003_agent_one_support.sql` in **Supabase SQL Editor**.
2. Deploy `supabase/functions/agent-gateway/index.ts` using the Supabase CLI:
   ```powershell
   supabase functions deploy agent-gateway
   ```
3. Generate a strong random per-device token (32+ bytes), insert its **SHA-256 hex digest** into `public.printer_devices.agent_token_hash`, and store the raw token securely on this PC:
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli set-token
   .\.venv\Scripts\python.exe -m agent_one.cli test-connection
   ```

## Step 5 — Run a Real End-to-End Test Order

1. Upload a real multi-page test PDF to the private `print-documents` Storage bucket (e.g. `test-orders/sample.pdf`).
2. Insert a real `print_orders` row with `storage_object_path = 'test-orders/sample.pdf'`, real `document_page_count`, `print_mode`, `print_sides`, `copies`, and `page_range`, then mark it `paid` and admit it via `SELECT public.admit_paid_order_to_queue('<ORDER_UUID>');` *(SQL Editor, privileged test only)*.
3. Start Agent One:
   ```powershell
   .\.venv\Scripts\python.exe -m agent_one.cli run
   ```
4. Watch the console / `logs\agent_one.log`:
   - Logs explicitly show **`[SIMULATED PRINTING]`** on every virtual job step.
   - Claims order → moves `downloading` → downloads real PDF → validates `%PDF-` & page count → moves `printing` → submits via SumatraPDF to Windows Print Spooler → tracks `JobId`.
   - Saves output PDF inside `agent-one\test_output\`.
   - Records `windows_printer_name` as **`Microsoft Print to PDF [SIMULATED PRINTING]`** in `public.print_queue` so it is never confused with physical Xerox output.

## Step 6 — Verify Output Pages & Copies

If you saved the file manually via the Save As dialog (or want to double-check any generated output PDF):

```powershell
.\.venv\Scripts\python.exe -m agent_one.cli verify-test-output test_output\XP-000001.pdf --source-pages 4 --copies 2 --page-range "1-3"
```

Expected JSON output always explicitly confirms:
- `"printing_mode": "SIMULATED PRINTING"`
- `"physical_xerox_printed": false`
- `"actual_output_pages": 6` (`3 selected × 2 copies`)
- `"pages_match": true`

> **Note on Duplex:** Virtual PDF writers (`Microsoft Print to PDF`) output 1 logical PDF page per printed side and cannot simulate physical double-sided paper folding. Verify physical duplex and colour/monochrome toner fidelity on the real Xerox printer at the stationery shop.

