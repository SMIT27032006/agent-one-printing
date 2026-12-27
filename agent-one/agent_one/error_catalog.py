"""Structured error catalog & operator states for Agent One reliability diagnostics."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentErrorInfo:
    code: str
    operator_state: str
    summary: str
    action: str
    recoverable: bool
    manual_attention: bool


ERROR_CATALOG: dict[str, AgentErrorInfo] = {
    "AO_PRN_NOT_FOUND": AgentErrorInfo(
        code="AO_PRN_NOT_FOUND",
        operator_state="Printer not detected",
        summary="Configured Windows printer is not detected (disconnected, removed, or renamed).",
        action="Reconnect USB/Wi-Fi/LAN, verify power, or run 'AgentOne select-printer' if renamed.",
        recoverable=True,
        manual_attention=False,
    ),
    "AO_PRN_OFFLINE": AgentErrorInfo(
        code="AO_PRN_OFFLINE",
        operator_state="Printer offline",
        summary="Selected printer is offline, paused, or reporting a fault.",
        action="Check power, cable/network, paper tray, toner, and uncheck 'Use Printer Offline' in Windows.",
        recoverable=True,
        manual_attention=False,
    ),
    "AO_PRN_VIRTUAL_BLOCKED": AgentErrorInfo(
        code="AO_PRN_VIRTUAL_BLOCKED",
        operator_state="Manual attention required",
        summary="Virtual printer (Microsoft Print to PDF / OneNote / XPS) is blocked in production mode.",
        action="Connect and select the physical Xerox printer using 'AgentOne select-printer'.",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_PRN_AMBIGUOUS": AgentErrorInfo(
        code="AO_PRN_AMBIGUOUS",
        operator_state="Manual attention required",
        summary="Multiple suitable physical printers were detected; automatic selection paused for safety.",
        action="Run 'AgentOne select-printer' to choose the intended Xerox machine.",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_PRN_ACCESS_DENIED": AgentErrorInfo(
        code="AO_PRN_ACCESS_DENIED",
        operator_state="Driver error",
        summary="Windows denied access to the printer queue or spooler.",
        action="Verify Windows user print permissions or run Agent One under an authorized print desk account.",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_SPOOLER_STOPPED": AgentErrorInfo(
        code="AO_SPOOLER_STOPPED",
        operator_state="Waiting for printer",
        summary="Windows Print Spooler service is not running.",
        action="Open services.msc and start the 'Print Spooler' service.",
        recoverable=True,
        manual_attention=False,
    ),
    "AO_SUMATRA_MISSING": AgentErrorInfo(
        code="AO_SUMATRA_MISSING",
        operator_state="Manual attention required",
        summary="SumatraPDF printing executable was not found.",
        action="Reinstall Agent One (includes SumatraPDF) or run 'AgentOne check-converters'.",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_CONV_LIBREOFFICE_MISSING": AgentErrorInfo(
        code="AO_CONV_LIBREOFFICE_MISSING",
        operator_state="Manual attention required",
        summary="LibreOffice is not installed; Office files cannot be converted.",
        action="Run Start Menu -> Agent One -> Install Office Support (LibreOffice).",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_CONV_FAILED": AgentErrorInfo(
        code="AO_CONV_FAILED",
        operator_state="Failed",
        summary="Document validation or conversion failed before printing.",
        action="Verify the file is not corrupted, password-protected, or macro-enabled.",
        recoverable=False,
        manual_attention=False,
    ),
    "AO_DISK_LOW": AgentErrorInfo(
        code="AO_DISK_LOW",
        operator_state="Manual attention required",
        summary="Insufficient free disk space to safely download and convert this document.",
        action="Free at least 200 MB on the Windows drive and restart Agent One.",
        recoverable=True,
        manual_attention=True,
    ),
    "AO_NET_LOST": AgentErrorInfo(
        code="AO_NET_LOST",
        operator_state="Connection lost",
        summary="Lost connection to the printing cloud service. Retrying automatically.",
        action="Check internet/Wi-Fi connectivity; pending orders stay safe in the queue.",
        recoverable=True,
        manual_attention=False,
    ),
    "AO_AUTH_INVALID": AgentErrorInfo(
        code="AO_AUTH_INVALID",
        operator_state="Manual attention required",
        summary="Device credentials were rejected (expired, revoked, or invalid token).",
        action="Ask your administrator to verify the device registration and run 'AgentOne set-token'.",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_DUPLICATE_BLOCKED": AgentErrorInfo(
        code="AO_DUPLICATE_BLOCKED",
        operator_state="Manual attention required",
        summary="Duplicate print blocked because this job was already dispatched on this PC.",
        action="Inspect the Xerox output tray before deciding to manually re-print.",
        recoverable=False,
        manual_attention=True,
    ),
    "AO_PRINT_UNCERTAIN": AgentErrorInfo(
        code="AO_PRINT_UNCERTAIN",
        operator_state="Manual attention required",
        summary="Print outcome could not be verified safely; automatic retry is disabled.",
        action="Check the physical Xerox output tray before manually resolving this order.",
        recoverable=False,
        manual_attention=True,
    ),
}


def get_error_info(code: str) -> AgentErrorInfo:
    return ERROR_CATALOG.get(
        code,
        AgentErrorInfo(
            code=code or "AO_UNKNOWN",
            operator_state="Failed",
            summary="An unexpected error occurred.",
            action="Check Agent One local logs for details.",
            recoverable=False,
            manual_attention=True,
        ),
    )


def classify_printer_reason(reason: str) -> AgentErrorInfo:
    lower = reason.lower()
    if "virtual printer" in lower:
        return ERROR_CATALOG["AO_PRN_VIRTUAL_BLOCKED"]
    if "multiple" in lower:
        return ERROR_CATALOG["AO_PRN_AMBIGUOUS"]
    if "access" in lower and "denied" in lower:
        return ERROR_CATALOG["AO_PRN_ACCESS_DENIED"]
    if "spooler" in lower:
        return ERROR_CATALOG["AO_SPOOLER_STOPPED"]
    if "offline" in lower or "paused" in lower or "error" in lower:
        return ERROR_CATALOG["AO_PRN_OFFLINE"]
    return ERROR_CATALOG["AO_PRN_NOT_FOUND"]
