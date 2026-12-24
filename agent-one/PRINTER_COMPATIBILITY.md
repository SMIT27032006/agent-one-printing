# Agent One — Printer Compatibility Guide (Phase 7)

Agent One uses a single, driver-agnostic printing interface: the **Windows Print Spooler** + installed Windows printer driver (PDF rendering via **SumatraPDF**). It does **not** use brand-specific printing protocols or require cloud features on the physical printer.

## Supported Connection Types (via Windows)

| Connection | Port Pattern Detected | Notes |
| :--- | :--- | :--- |
| **USB** *(priority for older Xerox)* | `USB001`, `DOT4_001` | Highest reliability for older Xerox WorkCentre / Phaser / DocuPrint & conventional USB printers. No Wi-Fi or cloud hardware required. |
| **Wi-Fi / Ethernet (LAN)** | `WSD-*`, `IP_*`, `IPP://`, TCP/IP | Uses the installed Windows network driver. Windows spooler does not reliably distinguish Wi-Fi from wired Ethernet by port name alone. |
| **Shared Network Printer** | `\\SERVER\PRINTER` | Supported when reachable from the shop Windows PC with installed driver permissions. |
| **Bluetooth** | `BTH*` / Bluetooth driver | Supported **only** where Windows and the printer vendor expose a standard document-printing driver (thermal/label-only SPP devices may not support PDFs). |
| **Virtual (`Microsoft Print to PDF`)** | `PORTPROMPT:` | **SIMULATED PRINTING only** — writes verified PDFs to `test_output\`; never represents physical Xerox printing. |

## Driver Capabilities Probed (`win32print.DeviceCapabilities`)
- **`supports_color`** (`DC_COLORDEVICE`) — colour jobs are explicitly rejected on monochrome-only drivers.
- **`supports_duplex`** (`DC_DUPLEX`) — double-sided jobs are explicitly rejected on simplex-only drivers.
- **`max_copies`** (`DC_COPIES`) — multi-copy jobs exceeding a legacy driver's `max_copies` limit (e.g. `1`) are flagged explicitly rather than silently printing only 1 copy.
- **`supports_collate`** (`DC_COLLATE`) — reported for diagnostics.
- **`supports_a4`** (`DC_PAPERNAMES`) — warns if a driver does not list A4 paper size.

## Quick Compatibility Audit

```powershell
cd agent-one
.\.venv\Scripts\python.exe -m agent_one.cli compatibility-report
```

## Older Xerox Setup Checklist
1. Connect the Xerox machine via **USB** (preferred) or LAN/Wi-Fi.
2. Install the official **Xerox Global Print Driver (PCL6)** or model-specific Windows driver.
3. Confirm it prints a Windows Test Page and shows status **`Ready`** (not `Paused` or `Offline`).
4. Run `list-printers` and `compatibility-report` to verify detected connection type, colour/duplex, `max_copies`, and A4 support.
5. Select it with `select-printer --name "<Exact Printer Name>"`.
6. Set `"allow_virtual_test_printer": false` in `agent_config.json`.
7. Run a single-page B&W test print, then test copies, page range, duplex, and colour (only if supported).

## Honest Verification Status
- **Tested live on this PC:** `Microsoft Print to PDF` (**SIMULATED PRINTING** — real end-to-end order `XP-000011`, `test_output\XP-000011.pdf`, `2 pages`, `45,360 bytes`).
- **Not yet tested on hardware:** Physical USB, Wi-Fi, Ethernet/LAN, and Bluetooth printers (none are currently attached to this PC).

