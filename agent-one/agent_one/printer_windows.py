"""Windows printer detection, status flags, capability probing, and spooler job queries."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import subprocess
import sys
from typing import Any

# Win32 Printer Status Bitmask Constants (winspool.h)
PRINTER_STATUS_PAUSED = 0x00000001
PRINTER_STATUS_ERROR = 0x00000002
PRINTER_STATUS_PENDING_DELETION = 0x00000004
PRINTER_STATUS_PAPER_JAM = 0x00000008
PRINTER_STATUS_PAPER_OUT = 0x00000010
PRINTER_STATUS_MANUAL_FEED = 0x00000020
PRINTER_STATUS_PAPER_PROBLEM = 0x00000040
PRINTER_STATUS_OFFLINE = 0x00000080
PRINTER_STATUS_IO_ACTIVE = 0x00000100
PRINTER_STATUS_BUSY = 0x00000200
PRINTER_STATUS_PRINTING = 0x00000400
PRINTER_STATUS_OUTPUT_BIN_FULL = 0x00000800
PRINTER_STATUS_NOT_AVAILABLE = 0x00001000
PRINTER_STATUS_WAITING = 0x00002000
PRINTER_STATUS_PROCESSING = 0x00004000
PRINTER_STATUS_USER_INTERVENTION = 0x00100000
PRINTER_STATUS_NO_TONER = 0x00040000
PRINTER_STATUS_TONER_LOW = 0x00020000
PRINTER_STATUS_DOOR_OPEN = 0x00400000
PRINTER_ATTRIBUTE_WORK_OFFLINE = 0x00000400

# Win32 Job Status Bitmask Constants
JOB_STATUS_PAUSED = 0x00000001
JOB_STATUS_ERROR = 0x00000002
JOB_STATUS_DELETING = 0x00000004
JOB_STATUS_SPOOLING = 0x00000008
JOB_STATUS_PRINTING = 0x00000010
JOB_STATUS_OFFLINE = 0x00000020
JOB_STATUS_PAPEROUT = 0x00000040
JOB_STATUS_PRINTED = 0x00000080
JOB_STATUS_DELETED = 0x00000100
JOB_STATUS_BLOCKED_DEVQ = 0x00000200
JOB_STATUS_USER_INTERVENTION = 0x00000400
JOB_STATUS_COMPLETE = 0x00001000

DC_DUPLEX = 7
DC_COPIES = 18
DC_COLLATE = 22
DC_PAPERNAMES = 16
DC_COLORDEVICE = 32


@dataclass(frozen=True)
class PrinterCapabilities:
    supports_color: bool | None
    supports_duplex: bool | None
    source: str
    max_copies: int | None = None
    supports_collate: bool | None = None
    supports_a4: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PrinterInfo:
    name: str
    driver_name: str
    port_name: str
    connection_type: str  # usb | network | shared_network | bluetooth | virtual | unknown
    connection_label: str
    connection_status: str  # DB enum: online | offline | busy | error
    display_status: str  # Operator-facing: Ready | Offline | Paused | Error | Busy
    status_flags: list[str]
    queued_jobs: int
    capabilities: PrinterCapabilities
    is_usb_priority: bool = False


@dataclass(frozen=True)
class PrinterDiagnosticReport:
    configured_name: str
    found: bool
    printer: PrinterInfo | None
    spooler_service_status: str
    sumatra_pdf_found: bool
    sumatra_pdf_path: str
    fuzzy_matches: list[str]
    issues: list[str]
    recommendations: list[str]


_CONNECTION_LABELS: dict[str, str] = {
    "usb": "USB",
    "network": "Network (Wi-Fi / Ethernet)",
    "shared_network": "Shared Network Printer",
    "bluetooth": "Bluetooth (Windows driver)",
    "virtual": "Virtual / File Printer",
    "unknown": "Unknown (check Windows Ports tab)",
}


def classify_connection_type(port_name: str, printer_name: str = "", driver_name: str = "") -> tuple[str, str]:
    """
    Infers Windows printer connection type from port & metadata without guessing.
    Note: Windows spooler ports do not reliably distinguish Wi-Fi from wired
    Ethernet by port name alone, so both are honestly labelled Network.
    """
    port = port_name.strip()
    port_lower = port.lower()
    combined_lower = f"{port_lower} {printer_name.lower()} {driver_name.lower()}"

    if port.startswith("\\\\"):
        return "shared_network", _CONNECTION_LABELS["shared_network"]

    if (
        port_lower in ("nul:", "file:", "portprompt:", "xpsport:", "shrfax:")
        or "virtualprint" in port_lower
        or "onenote" in port_lower
        or "print to pdf" in driver_name.lower()
        or "xps document writer" in driver_name.lower()
    ):
        return "virtual", _CONNECTION_LABELS["virtual"]

    if port_lower.startswith(("usb", "dot4")):
        return "usb", _CONNECTION_LABELS["usb"]

    if port_lower.startswith(("bth", "bluetooth")) or "bluetooth" in combined_lower:
        return "bluetooth", _CONNECTION_LABELS["bluetooth"]

    if (
        port_lower.startswith(("wsd-", "ip_", "ipp://", "ipps://", "http://", "https://", "lpd://", "tcp_"))
        or port_lower.endswith(":9100")
        or any(ch.isdigit() for ch in port_lower) and "." in port_lower and len(port_lower.split(".")) >= 4
    ):
        return "network", _CONNECTION_LABELS["network"]

    return "unknown", _CONNECTION_LABELS["unknown"]


def decode_display_status(connection_status: str, status_flags: list[str]) -> str:
    """Maps raw status & flags into clear operator labels: Ready, Offline, Paused, Error, Busy."""
    flag_set = {f.lower() for f in status_flags}
    if "paused" in flag_set:
        return "Paused"
    if connection_status == "error":
        return "Error"
    if connection_status == "offline":
        return "Offline"
    if connection_status == "busy":
        return "Busy"
    return "Ready"


@dataclass(frozen=True)
class SpoolJobInfo:
    job_id: int
    document: str
    status_code: int
    status_flags: list[str]
    total_pages: int
    pages_printed: int


def decode_printer_status(status_code: int, attributes: int = 0) -> tuple[str, list[str]]:
    flags: list[str] = []
    checks = [
        (PRINTER_STATUS_PAUSED, "paused"),
        (PRINTER_STATUS_ERROR, "error"),
        (PRINTER_STATUS_PAPER_JAM, "paper_jam"),
        (PRINTER_STATUS_PAPER_OUT, "paper_out"),
        (PRINTER_STATUS_PAPER_PROBLEM, "paper_problem"),
        (PRINTER_STATUS_NO_TONER, "no_toner"),
        (PRINTER_STATUS_TONER_LOW, "toner_low"),
        (PRINTER_STATUS_DOOR_OPEN, "door_open"),
        (PRINTER_STATUS_USER_INTERVENTION, "user_intervention"),
        (PRINTER_STATUS_OUTPUT_BIN_FULL, "output_bin_full"),
        (PRINTER_STATUS_OFFLINE, "offline"),
        (PRINTER_STATUS_NOT_AVAILABLE, "not_available"),
        (PRINTER_STATUS_PRINTING, "printing"),
        (PRINTER_STATUS_BUSY, "busy"),
        (PRINTER_STATUS_PROCESSING, "processing"),
        (PRINTER_STATUS_IO_ACTIVE, "io_active"),
        (PRINTER_STATUS_WAITING, "waiting"),
    ]
    for bit, name in checks:
        if status_code & bit:
            flags.append(name)

    if attributes & PRINTER_ATTRIBUTE_WORK_OFFLINE and "offline" not in flags:
        flags.append("work_offline")

    error_flags = {
        "error",
        "paper_jam",
        "paper_out",
        "paper_problem",
        "no_toner",
        "door_open",
        "user_intervention",
        "output_bin_full",
        "paused",
    }
    if any(f in error_flags for f in flags):
        return "error", flags
    if "offline" in flags or "work_offline" in flags or "not_available" in flags:
        return "offline", flags
    if "printing" in flags or "busy" in flags or "processing" in flags:
        return "busy", flags
    return "online", flags


def decode_job_status(status_code: int) -> list[str]:
    flags: list[str] = []
    checks = [
        (JOB_STATUS_PAUSED, "paused"),
        (JOB_STATUS_ERROR, "error"),
        (JOB_STATUS_DELETING, "deleting"),
        (JOB_STATUS_SPOOLING, "spooling"),
        (JOB_STATUS_PRINTING, "printing"),
        (JOB_STATUS_OFFLINE, "offline"),
        (JOB_STATUS_PAPEROUT, "paper_out"),
        (JOB_STATUS_PRINTED, "printed"),
        (JOB_STATUS_DELETED, "deleted"),
        (JOB_STATUS_BLOCKED_DEVQ, "blocked"),
        (JOB_STATUS_USER_INTERVENTION, "user_intervention"),
        (JOB_STATUS_COMPLETE, "complete"),
    ]
    for bit, name in checks:
        if status_code & bit:
            flags.append(name)
    return flags


def _probe_capabilities_win32(printer_name: str, port_name: str) -> PrinterCapabilities:
    try:
        import win32print

        def _safe_cap(cap_id: int) -> Any:
            try:
                return win32print.DeviceCapabilities(printer_name, port_name, cap_id)
            except Exception:
                return None

        duplex_val = _safe_cap(DC_DUPLEX)
        color_val = _safe_cap(DC_COLORDEVICE)
        copies_val = _safe_cap(DC_COPIES)
        collate_val = _safe_cap(DC_COLLATE)
        papers_val = _safe_cap(DC_PAPERNAMES)

        supports_a4: bool | None = None
        if isinstance(papers_val, (list, tuple)):
            supports_a4 = any("a4" in str(name).lower() for name in papers_val)

        max_copies: int | None = None
        if isinstance(copies_val, int) and copies_val >= 1:
            max_copies = copies_val

        return PrinterCapabilities(
            supports_color=bool(color_val) if isinstance(color_val, int) and color_val >= 0 else None,
            supports_duplex=bool(duplex_val) if isinstance(duplex_val, int) and duplex_val >= 0 else None,
            source="win32_device_capabilities",
            max_copies=max_copies,
            supports_collate=bool(collate_val) if isinstance(collate_val, int) and collate_val >= 0 else None,
            supports_a4=supports_a4,
        )
    except Exception:
        return PrinterCapabilities(
            supports_color=None,
            supports_duplex=None,
            source="unavailable",
        )


def classify_compatibility_profile(printer: PrinterInfo) -> tuple[str, list[str]]:
    """
    Summarizes verified driver compatibility and surfaces legacy Xerox / PCL /
    PostScript notes honestly without using brand-specific printing paths.
    """
    notes: list[str] = []
    caps = printer.capabilities
    combined = f"{printer.name} {printer.driver_name}".lower()

    if printer.connection_type == "virtual":
        notes.append("Virtual printer — use only for SIMULATED PRINTING, never physical shop output.")
        return "simulated_virtual", notes

    if "xerox" in combined or "workcentre" in combined or "phaser" in combined or "docuprint" in combined:
        notes.append("Xerox-family printer detected — uses standard Windows Print Spooler & installed driver.")
    if any(tok in combined for tok in ("pcl", "global print driver", "universal print")):
        notes.append("PCL / Universal Print Driver detected — strong compatibility with older office/USB printers.")
    if "bluetooth" in combined or printer.connection_type == "bluetooth":
        notes.append("Bluetooth printing relies on Windows exposing a standard document-printing driver.")
    if caps.max_copies is not None and caps.max_copies == 1:
        notes.append("Driver reports max_copies=1; multi-copy orders will be flagged instead of silently printing 1 copy.")
    if caps.supports_a4 is False:
        notes.append("Driver did not list A4 paper size — verify paper tray configuration before printing.")

    if caps.supports_color is None and caps.supports_duplex is None:
        return "capabilities_unknown", notes
    if caps.supports_color and caps.supports_duplex:
        return "full_color_duplex", notes
    if caps.supports_color and not caps.supports_duplex:
        return "color_simplex", notes
    if not caps.supports_color and caps.supports_duplex:
        return "bw_duplex", notes
    return "basic_bw_simplex", notes


def build_compatibility_report(printers: list[PrinterInfo]) -> dict[str, Any]:
    """Produces a structured Windows printer compatibility report across all detected devices."""
    entries: list[dict[str, Any]] = []
    for p in printers:
        profile, notes = classify_compatibility_profile(p)
        entries.append(
            {
                "name": p.name,
                "connection_type": p.connection_type,
                "connection_label": p.connection_label,
                "display_status": p.display_status,
                "status_flags": p.status_flags,
                "driver_name": p.driver_name,
                "port_name": p.port_name,
                "queued_jobs": p.queued_jobs,
                "compatibility_profile": profile,
                "capabilities": p.capabilities.to_dict(),
                "notes": notes,
            }
        )

    physical_count = sum(1 for p in printers if p.connection_type != "virtual")
    usb_count = sum(1 for p in printers if p.connection_type == "usb")
    network_count = sum(1 for p in printers if p.connection_type in ("network", "shared_network"))
    bluetooth_count = sum(1 for p in printers if p.connection_type == "bluetooth")

    return {
        "total_detected": len(printers),
        "physical_printers": physical_count,
        "usb_printers": usb_count,
        "network_printers": network_count,
        "bluetooth_printers": bluetooth_count,
        "virtual_printers": len(printers) - physical_count,
        "hardware_verified": False,
        "disclaimer": (
            "Driver capability flags come from Windows Print Spooler APIs. "
            "Simulated virtual tests do not certify physical printer compatibility; "
            "verify each USB, Wi-Fi, Ethernet, or Bluetooth device with a real test print."
        ),
        "printers": entries,
    }


def _list_printers_powershell() -> list[PrinterInfo]:
    """Read-only fallback when pywin32 is not yet installed (inspection only)."""
    if sys.platform != "win32":
        return []
    cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-Printer | Select-Object Name,DriverName,PortName,PrinterStatus,JobCount | ConvertTo-Json -Compress",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=15)
    if result.returncode != 0 or not result.stdout.strip():
        return []

    parsed = json.loads(result.stdout)
    items = parsed if isinstance(parsed, list) else [parsed]
    printers: list[PrinterInfo] = []
    for item in items:
        raw_status = str(item.get("PrinterStatus", "")).strip()
        raw_lower = raw_status.lower()
        # PowerShell Win32 PrinterStatus enum 0 = Normal (Ready)
        if raw_lower in ("0", "normal", "idle", ""):
            conn_status = "online"
            flags = ["normal"]
        elif "paused" in raw_lower:
            conn_status = "error"
            flags = ["paused"]
        elif "error" in raw_lower or "jam" in raw_lower or "paperout" in raw_lower or "toner" in raw_lower:
            conn_status = "error"
            flags = [raw_lower]
        elif "offline" in raw_lower or "notavailable" in raw_lower:
            conn_status = "offline"
            flags = [raw_lower]
        elif "print" in raw_lower or "busy" in raw_lower or "processing" in raw_lower:
            conn_status = "busy"
            flags = [raw_lower]
        else:
            conn_status = "online"
            flags = [raw_lower]

        name = str(item.get("Name", ""))
        driver_name = str(item.get("DriverName", ""))
        port_name = str(item.get("PortName", ""))
        conn_type, conn_label = classify_connection_type(port_name, name, driver_name)
        printers.append(
            PrinterInfo(
                name=name,
                driver_name=driver_name,
                port_name=port_name,
                connection_type=conn_type,
                connection_label=conn_label,
                connection_status=conn_status,
                display_status=decode_display_status(conn_status, flags),
                status_flags=flags,
                queued_jobs=int(item.get("JobCount") or 0),
                capabilities=PrinterCapabilities(
                    supports_color=None,
                    supports_duplex=None,
                    source="powershell_inspection_only",
                ),
                is_usb_priority=conn_type == "usb",
            )
        )
    return printers


def list_windows_printers() -> list[PrinterInfo]:
    """Enumerates all printers installed in Windows."""
    if sys.platform != "win32":
        return []

    try:
        import win32print
    except ImportError:
        return _list_printers_powershell()

    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    raw_printers = win32print.EnumPrinters(flags, None, 2)
    printers: list[PrinterInfo] = []
    for entry in raw_printers:
        name = str(entry.get("pPrinterName", ""))
        driver_name = str(entry.get("pDriverName", ""))
        port_name = str(entry.get("pPortName", ""))
        status_code = int(entry.get("Status", 0))
        attributes = int(entry.get("Attributes", 0))
        queued_jobs = int(entry.get("cJobs", 0))
        conn_status, status_flags = decode_printer_status(status_code, attributes)
        conn_type, conn_label = classify_connection_type(port_name, name, driver_name)
        caps = _probe_capabilities_win32(name, port_name)
        printers.append(
            PrinterInfo(
                name=name,
                driver_name=driver_name,
                port_name=port_name,
                connection_type=conn_type,
                connection_label=conn_label,
                connection_status=conn_status,
                display_status=decode_display_status(conn_status, status_flags),
                status_flags=status_flags,
                queued_jobs=queued_jobs,
                capabilities=caps,
                is_usb_priority=conn_type == "usb",
            )
        )
    return printers


def check_spooler_service_status() -> str:
    """Checks the Windows Print Spooler service status safely."""
    if sys.platform != "win32":
        return "not_windows"
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-Service -Name Spooler).Status"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        status = res.stdout.strip()
        return status if res.returncode == 0 and status else "unknown"
    except Exception:
        return "unknown"


def build_printer_diagnostics(
    configured_name: str,
    sumatra_pdf_path: str,
) -> PrinterDiagnosticReport:
    """
    Produces a practical troubleshooting report when a printer cannot be
    detected, is offline/paused/errored, or lacks required capabilities.
    """
    from .config import find_sumatra_pdf

    printers = list_windows_printers()
    spooler_status = check_spooler_service_status()
    resolved_sumatra = find_sumatra_pdf(sumatra_pdf_path)
    sumatra_found = bool(resolved_sumatra)
    sumatra_display = resolved_sumatra or sumatra_pdf_path or "(not detected)"
    issues: list[str] = []
    recommendations: list[str] = []

    if spooler_status.lower() not in ("running", "not_windows"):
        issues.append(f"Windows Print Spooler service status is '{spooler_status}'.")
        recommendations.append("Start or restart the 'Print Spooler' service in services.msc.")

    if not sumatra_found:
        issues.append(f"SumatraPDF not found at '{sumatra_display}' or standard/per-user install folders.")
        recommendations.append(
            "Install SumatraPDF for silent PDF printing (supports legacy USB/Xerox drivers)."
        )

    target = configured_name.strip()
    matched = next((p for p in printers if p.name.lower() == target.lower()), None) if target else None

    if not target:
        issues.append("No default printer is configured in agent_config.json yet.")
        recommendations.append("Run `python -m agent_one.cli select-printer` to pick a printer.")
        return PrinterDiagnosticReport(
            configured_name="",
            found=False,
            printer=None,
            spooler_service_status=spooler_status,
            sumatra_pdf_found=sumatra_found,
            sumatra_pdf_path=sumatra_pdf_path,
            fuzzy_matches=[p.name for p in suggest_xerox_printers(printers)],
            issues=issues,
            recommendations=recommendations,
        )

    if matched is None:
        fuzzy = [
            p.name
            for p in printers
            if target.lower() in p.name.lower() or p.name.lower() in target.lower()
        ]
        issues.append(f"Configured printer '{target}' was not found in Windows.")
        recommendations.extend(
            [
                "Verify the printer is powered on and appears in Windows Settings > Printers & scanners.",
                "For USB printers (including older Xerox models), check the USB cable and driver installation.",
                "For Wi-Fi/Ethernet printers, confirm the PC and printer share the same network.",
                "For Bluetooth printers, ensure pairing succeeded and Windows exposes a standard print driver.",
            ]
        )
        return PrinterDiagnosticReport(
            configured_name=target,
            found=False,
            printer=None,
            spooler_service_status=spooler_status,
            sumatra_pdf_found=sumatra_found,
            sumatra_pdf_path=sumatra_pdf_path,
            fuzzy_matches=fuzzy,
            issues=issues,
            recommendations=recommendations,
        )

    if matched.display_status == "Offline":
        issues.append(f"Printer '{matched.name}' is Offline.")
        recommendations.append("Check power/cable/Wi-Fi connection and disable 'Use Printer Offline' in Windows.")
    elif matched.display_status == "Paused":
        issues.append(f"Printer '{matched.name}' is Paused.")
        recommendations.append("Open the Windows print queue and uncheck 'Pause Printing'.")
    elif matched.display_status == "Error":
        issues.append(
            f"Printer '{matched.name}' reports Error state ({', '.join(matched.status_flags) or 'unspecified'})."
        )
        recommendations.append("Check paper tray, toner, jam door, or Windows printer queue alerts.")

    if matched.connection_type == "virtual":
        issues.append(
            f"'{matched.name}' is a virtual/file printer ({matched.port_name}), not physical hardware."
        )
        recommendations.append("Select a physical USB, Wi-Fi/Ethernet, or supported Bluetooth printer for shop output.")

    caps = matched.capabilities
    if caps.supports_color is False:
        recommendations.append("Driver reports monochrome only — colour jobs will be rejected instead of silently downgraded.")
    if caps.supports_duplex is False:
        recommendations.append("Driver reports simplex only — double-sided jobs will be rejected instead of silently flattened.")
    if caps.source == "powershell_inspection_only":
        recommendations.append("Install pywin32 (via scripts\\install_agent.ps1) to probe full driver colour/duplex capabilities.")

    return PrinterDiagnosticReport(
        configured_name=target,
        found=True,
        printer=matched,
        spooler_service_status=spooler_status,
        sumatra_pdf_found=sumatra_found,
        sumatra_pdf_path=sumatra_pdf_path,
        fuzzy_matches=[],
        issues=issues,
        recommendations=recommendations,
    )


def find_printer(configured_name: str) -> PrinterInfo | None:
    target = configured_name.strip().lower()
    if not target:
        return None
    for printer in list_windows_printers():
        if printer.name.lower() == target:
            return printer
    return None


def suggest_xerox_printers(printers: list[PrinterInfo]) -> list[PrinterInfo]:
    xerox_tokens = ("xerox", "workcentre", "phaser", "docuprint", "versalink", "altalink")
    return [
        p
        for p in printers
        if any(tok in p.name.lower() or tok in p.driver_name.lower() for tok in xerox_tokens)
    ]


_VIRTUAL_NAME_TOKENS = (
    "microsoft print to pdf",
    "onenote",
    "xps document writer",
    "fax",
)


def is_suitable_physical_printer(printer: PrinterInfo) -> bool:
    """Returns True only for real physical printers — never PDF/OneNote/XPS/Fax virtual devices."""
    if printer.connection_type == "virtual":
        return False
    combined = f"{printer.name} {printer.driver_name}".lower()
    if any(tok in combined for tok in _VIRTUAL_NAME_TOKENS):
        return False
    return True


@dataclass(frozen=True)
class AutoSelectionResult:
    status: str  # selected_configured | auto_selected | ambiguous | none_found | virtual_rejected
    printer: PrinterInfo | None
    candidates: list[PrinterInfo]
    message: str
    auto_selected: bool = False


def auto_select_xerox_printer(
    printers: list[PrinterInfo],
    configured_name: str = "",
    production_mode: bool = True,
) -> AutoSelectionResult:
    """
    Plug-and-play Xerox printer resolver:
      1. Honors an explicit configured printer (blocking virtual printers in production).
      2. When unconfigured, auto-selects when exactly one suitable Xerox printer exists
         (or one suitable physical printer when no Xerox name/driver matches).
      3. Returns 'ambiguous' when multiple suitable physical printers exist so the customer chooses.
      4. Never auto-selects Microsoft Print to PDF, OneNote, XPS, or Fax in production.
    """
    target = configured_name.strip()
    if target:
        matched = next((p for p in printers if p.name.lower() == target.lower()), None)
        if matched is not None:
            if production_mode and not is_suitable_physical_printer(matched):
                return AutoSelectionResult(
                    status="virtual_rejected",
                    printer=matched,
                    candidates=[p for p in printers if is_suitable_physical_printer(p)],
                    message=(
                        f"Configured printer '{matched.name}' is a virtual printer and cannot be used "
                        "in production mode. Connect and select your physical Xerox printer."
                    ),
                    auto_selected=False,
                )
            return AutoSelectionResult(
                status="selected_configured",
                printer=matched,
                candidates=[matched],
                message=f"Using configured printer '{matched.name}'.",
                auto_selected=False,
            )

    physical = [p for p in printers if is_suitable_physical_printer(p)]
    xerox = suggest_xerox_printers(physical)

    if len(xerox) == 1:
        chosen = xerox[0]
        return AutoSelectionResult(
            status="auto_selected",
            printer=chosen,
            candidates=xerox,
            message=f"Automatically selected Xerox printer '{chosen.name}' ({chosen.connection_label}).",
            auto_selected=True,
        )

    if len(xerox) > 1:
        names = ", ".join(p.name for p in xerox)
        return AutoSelectionResult(
            status="ambiguous",
            printer=None,
            candidates=xerox,
            message=(
                f"Multiple Xerox printers detected ({names}). "
                "Please select the intended printer with 'AgentOne select-printer'."
            ),
            auto_selected=False,
        )

    if len(physical) == 1:
        chosen = physical[0]
        return AutoSelectionResult(
            status="auto_selected",
            printer=chosen,
            candidates=physical,
            message=f"Automatically selected single physical printer '{chosen.name}' ({chosen.connection_label}).",
            auto_selected=True,
        )

    if len(physical) > 1:
        names = ", ".join(p.name for p in physical)
        return AutoSelectionResult(
            status="ambiguous",
            printer=None,
            candidates=physical,
            message=(
                f"Multiple physical printers detected ({names}). "
                "Please select your Xerox printer with 'AgentOne select-printer'."
            ),
            auto_selected=False,
        )

    return AutoSelectionResult(
        status="none_found",
        printer=None,
        candidates=[],
        message=(
            "No physical Xerox printer detected. Connect your Xerox printer via USB, Wi-Fi, "
            "or Ethernet and install its official Windows driver. Microsoft Print to PDF and "
            "OneNote are never auto-selected in production mode."
        ),
        auto_selected=False,
    )


def list_spooler_jobs(printer_name: str) -> list[SpoolJobInfo]:
    """Reads active Windows Print Spooler jobs for a specific printer."""
    if sys.platform != "win32":
        return []
    import win32print

    handle = win32print.OpenPrinter(printer_name)
    try:
        raw_jobs = win32print.EnumJobs(handle, 0, -1, 1)
        return [
            SpoolJobInfo(
                job_id=int(j.get("JobId", 0)),
                document=str(j.get("pDocument", "")),
                status_code=int(j.get("Status", 0)),
                status_flags=decode_job_status(int(j.get("Status", 0))),
                total_pages=int(j.get("TotalPages", 0)),
                pages_printed=int(j.get("PagesPrinted", 0)),
            )
            for j in raw_jobs
        ]
    finally:
        win32print.ClosePrinter(handle)

