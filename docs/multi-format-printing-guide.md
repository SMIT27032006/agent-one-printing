# Agent One — Multi-Format Document Printing Guide

Agent One accepts common college document formats and converts them locally on the Windows printing PC into printable A4 PDFs before sending them through the existing **SumatraPDF → Windows Print Spooler → Xerox Driver** pipeline.

## Supported Formats

| Format | Pipeline | Notes |
| --- | --- | --- |
| `.pdf` | Direct validation → SumatraPDF | Exact page count checked in browser & Agent One |
| `.jpg`, `.jpeg`, `.png` | Pillow + ReportLab → A4 PDF → SumatraPDF | EXIF orientation normalized, aspect ratio preserved, auto portrait/landscape A4, alpha flattened onto white |
| `.txt` | ReportLab → paginated A4 PDF → SumatraPDF | UTF-8 / UTF-16 / CP1252, tabs expanded, word-wrapped, page numbers, rejects binary files |
| `.doc`, `.docx`, `.ppt`, `.pptx`, `.xls`, `.xlsx` | Local LibreOffice headless → PDF → SumatraPDF | Requires **LibreOffice** installed on the Windows shop PC |

## Security Protections

- Validates **both** file extension and actual file header / container bytes (never trusts filenames or browser MIME types alone).
- Blocks empty files, files over **25 MB**, documents over **200 pages** (`max_printable_pages`), and password-protected PDFs or Office files.
- Blocks macro-enabled Office documents (`vbaProject.bin`), ZIP path traversal, zip bombs (`> 150 MB` uncompressed / `> 2000` entries), and decompression-bomb images (`> 40 MP`).
- Executes LibreOffice with `shell=False`, `--headless --nologo --nodefault --nofirststartwizard --norestore`, an isolated temporary user profile (`-env:UserInstallation=`), and a `120s` timeout.
- Deletes downloaded source files, temporary LibreOffice profiles, and converted PDFs immediately in `finally:` (and cleans stale leftovers on restart).

## Why LibreOffice Is NOT Bundled in `AgentOneSetup-1.0.0.exe`

- `AgentOneSetup-1.0.0.exe` stays lightweight (~16–20 MB including Pillow + ReportLab).
- LibreOffice's Windows installer adds **~300–350 MB** download (~1.2 GB installed), ships under MPL 2.0, and receives frequent security updates separately.
- **Recommended shop PC setup (one-time):**

```powershell
winget install TheDocumentFoundation.LibreOffice
```

Or download from https://www.libreoffice.org/download/.

Agent One auto-detects `soffice.exe` from `config.libreoffice_path`, `PATH`, `C:\Program Files\LibreOffice\program\soffice.exe`, `C:\Program Files (x86)\LibreOffice\program\soffice.exe`, and `%LOCALAPPDATA%\Programs\LibreOffice\program\soffice.exe`.

Verify converters anytime:

```powershell
AgentOne check-converters
```

## Required Cloud Updates (Supabase)

Before non-PDF uploads work against the live cloud backend:

1. Run [202612240003_multi_format_storage_mimes.sql](file:///C:/Users/Smit/OneDrive/Desktop/XEROX%20PRINTING%20PROJECT/supabase/migrations/202612240003_multi_format_storage_mimes.sql) in Supabase SQL Editor (widens private `print-documents` bucket MIME allowlist while keeping `public = false`).
2. Redeploy Edge Functions:
   - `supabase/functions/submit-test-order/index.ts`
   - `supabase/functions/agent-gateway/index.ts`
