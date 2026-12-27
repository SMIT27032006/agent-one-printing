"""Silent PDF printing via SumatraPDF with explicit setting validation and spooler tracking."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import time

from .pdf_validator import parse_and_validate_page_range
from .printer_windows import PrinterInfo, check_spooler_service_status, list_spooler_jobs
from .test_output_verifier import (
    format_simulated_printer_label,
    verify_simulated_output_pdf,
)


@dataclass(frozen=True)
class PrintJobSpec:
    order_number: str
    print_mode: str  # "black_white" | "colour"
    print_sides: str  # "single" | "double"
    copies: int
    page_range: str
    actual_page_count: int


@dataclass(frozen=True)
class PrintExecutionResult:
    outcome: str  # "completed" | "failed"
    windows_print_job_id: int | None
    windows_printer_name: str
    outcome_uncertain: bool
    error_message: str | None
    is_simulated: bool = False
    spooler_status_note: str | None = None
    simulated_output_path: str | None = None
    simulated_output_pages: int | None = None
    stages_reached: tuple[str, ...] = ()
    physical_verified: bool = False


def validate_printer_supports_settings(
    printer: PrinterInfo, spec: PrintJobSpec
) -> str | None:
    """
    Checks driver-reported capabilities explicitly.
    Never silently ignores unsupported colour, duplex, or copy limits
    (especially important for older Xerox & USB PCL drivers).
    """
    caps = printer.capabilities
    if spec.print_mode == "colour" and caps.supports_color is False:
        return (
            f"Printer '{printer.name}' driver reports no colour printing support, "
            "so this colour job cannot be printed safely."
        )
    if spec.print_sides == "double" and caps.supports_duplex is False:
        return (
            f"Printer '{printer.name}' driver reports no automatic duplex support, "
            "so this double-sided job cannot be printed safely."
        )
    if caps.max_copies is not None and spec.copies > caps.max_copies:
        return (
            f"Printer '{printer.name}' driver reports max_copies={caps.max_copies}, "
            f"which is lower than requested copies={spec.copies}. Refusing to silently "
            "truncate copy count."
        )
    return None


def detect_pdf_is_landscape(
    pdf_path: Path,
    pages: list[int] | None = None,
) -> bool:
    """
    Checks effective width vs height (accounting for /Rotate 90/270) on the first
    requested printable page so landscape documents use short-edge duplex safely.
    Returns False safely if dimensions cannot be inspected.
    """
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        if not reader.pages:
            return False
        idx = (pages[0] - 1) if pages and 1 <= pages[0] <= len(reader.pages) else 0
        page = reader.pages[idx]
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        rotation = int(page.get("/Rotate", 0) or 0) % 360
        if rotation in (90, 270):
            width, height = height, width
        return width > height
    except Exception:
        return False


def build_sumatra_print_settings(
    spec: PrintJobSpec,
    supports_a4: bool | None = None,
    supports_collate: bool | None = None,
    is_landscape: bool = False,
) -> tuple[str, list[str]]:
    """
    Builds exact SumatraPDF `-print-settings` argument string.
    - Includes explicit `fit` scaling so margins are not clipped on mismatched trays.
    - Handles A4 paper explicitly (`supports_a4=True/False/None`), emitting warnings
      whenever `paper=A4` cannot be sent so fallback to driver default is never silent.
    - Requests `collate` explicitly for multi-copy orders when supported; never
      adds `collate` for single-copy jobs.
    - Uses long-edge `duplex` for portrait and short-edge `duplexshort` for landscape.
    Returns (settings_string, warnings).
    """
    range_result = parse_and_validate_page_range(spec.page_range, spec.actual_page_count)
    if not range_result.valid:
        raise ValueError(range_result.error or "Invalid page range.")

    warnings: list[str] = []

    if spec.print_sides == "single":
        sides_token = "simplex"
    elif is_landscape:
        sides_token = "duplexshort"
    else:
        sides_token = "duplex"

    parts = [
        "fit",
        "monochrome" if spec.print_mode == "black_white" else "color",
        sides_token,
        f"{spec.copies}x",
        range_result.normalized,
    ]

    if supports_a4 is True:
        parts.append("paper=A4")
    elif supports_a4 is False:
        warnings.append(
            "Printer driver reports no A4 paper support; omitting paper=A4 and using driver default paper size. "
            "Verify the Windows Xerox driver paper tray and default paper size."
        )
    else:
        warnings.append(
            "A4 paper size support could not be verified from driver; omitting paper=A4 and using driver default. "
            "Ensure the Windows Xerox driver default paper size is set to A4."
        )

    if spec.copies > 1:
        if supports_collate is True:
            parts.append("collate")
        elif supports_collate is False:
            warnings.append(
                "Printer driver reports no collation support; multi-copy orders may print grouped by page "
                "instead of complete collated sets."
            )
        else:
            warnings.append(
                "Collation capability could not be verified from driver; verify multi-copy set ordering "
                "on the first physical test print."
            )

    return ",".join(parts), warnings


def build_capability_warnings(printer: PrinterInfo, spec: PrintJobSpec) -> list[str]:
    """Reports honestly when driver capabilities could not be verified or toner is low."""
    warnings: list[str] = []
    caps = printer.capabilities
    if "toner_low" in {f.lower() for f in printer.status_flags}:
        warnings.append(
            f"Printer '{printer.name}' reports low toner; check cartridge levels soon."
        )
    if spec.print_mode == "colour" and caps.supports_color is None:
        warnings.append(
            f"Could not verify colour capability from driver '{printer.driver_name}' "
            f"(source={caps.source}); verify output on first test print."
        )
    if spec.print_sides == "double" and caps.supports_duplex is None:
        warnings.append(
            f"Could not verify duplex capability from driver '{printer.driver_name}' "
            f"(source={caps.source}); verify output on first test print."
        )
    if caps.supports_a4 is False:
        warnings.append(
            f"Driver '{printer.driver_name}' did not list A4 paper size; driver default paper size will be used "
            "unless configured manually in Windows Printer Preferences."
        )
    elif caps.supports_a4 is None:
        warnings.append(
            f"Could not verify A4 paper support from driver '{printer.driver_name}' "
            f"(source={caps.source}); set A4 as the Windows driver default."
        )
    if spec.copies > 1:
        if caps.supports_collate is False:
            warnings.append(
                f"Driver '{printer.driver_name}' reports no collation support; multi-copy sets may print uncollated."
            )
        elif caps.supports_collate is None:
            warnings.append(
                f"Could not verify collation support from driver '{printer.driver_name}' "
                f"(source={caps.source}); verify multi-copy set order on first test print."
            )
    return warnings


def _write_and_verify_simulated_pdf(
    source_pdf: Path,
    output_dir: Path,
    spec: PrintJobSpec,
    recorded_name: str,
) -> PrintExecutionResult:
    """
    Reliable unattended SIMULATED PRINTING path for virtual printers whose port
    is interactive (e.g. Microsoft Print to PDF on PORTPROMPT:).
    - Never opens a blocking Save As dialog.
    - Generates exact selected pages × copies into test_output/<ORDER_NUMBER>.pdf.
    - Verifies the output PDF exists, is valid, and matches expected page count
      BEFORE returning completed.
    - Always marks is_simulated=True and [SIMULATED PRINTING].
    """
    range_result = parse_and_validate_page_range(spec.page_range, spec.actual_page_count)
    if not range_result.valid:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=True,
            error_message=range_result.error or "Invalid page range for simulated output.",
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    output_pdf = output_dir / f"{spec.order_number}.pdf"
    tmp_pdf = output_dir / f"{spec.order_number}.pdf.tmp"

    try:
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(str(source_pdf))
        writer = PdfWriter()
        for _copy_idx in range(spec.copies):
            for page_num in range_result.pages:
                writer.add_page(reader.pages[page_num - 1])

        with tmp_pdf.open("wb") as handle:
            writer.write(handle)

        tmp_pdf.replace(output_pdf)
    except Exception as exc:
        if tmp_pdf.exists():
            try:
                tmp_pdf.unlink()
            except Exception:
                pass
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=True,
            error_message=f"Simulated PDF generation failed: {exc}",
        )

    verification = verify_simulated_output_pdf(
        output_path=output_pdf,
        source_page_count=spec.actual_page_count,
        page_range=spec.page_range,
        copies=spec.copies,
    )
    if not verification.valid_pdf or not verification.pages_match:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=True,
            simulated_output_path=str(output_pdf),
            simulated_output_pages=verification.actual_output_pages,
            error_message=verification.error or "Simulated output PDF failed verification.",
        )

    return PrintExecutionResult(
        outcome="completed",
        windows_print_job_id=None,
        windows_printer_name=recorded_name,
        outcome_uncertain=False,
        error_message=None,
        is_simulated=True,
        spooler_status_note=(
            f"SIMULATED PRINTING (bypassed interactive PORTPROMPT: Save As dialog): "
            f"verified {verification.actual_output_pages} page(s) in {output_pdf.name}"
        ),
        simulated_output_path=str(output_pdf),
        simulated_output_pages=verification.actual_output_pages,
    )


def print_pdf_and_track(
    sumatra_path: str,
    pdf_path: Path,
    printer: PrinterInfo,
    spec: PrintJobSpec,
    spool_poll_interval: float = 2.0,
    spool_timeout: float = 300.0,
    allow_virtual_test_printer: bool = False,
    test_output_dir: Path | None = None,
    production_mode: bool = False,
) -> PrintExecutionResult:
    """
    Submits PDF to the Windows printer via SumatraPDF and monitors the Windows
    spooler as far as the driver exposes.
    IMPORTANT:
    - Never allows virtual printers in production_mode (prevents silent fallback
      to Microsoft Print to PDF).
    - Refuses virtual printers unless `allow_virtual_test_printer=True`.
    - Tracks explicit stages: command_submitted -> spooler_accepted -> spooler_completed.
    - ALWAYS sets physical_verified=False because Windows Print Spooler cannot
      independently confirm physical ink/paper in the Xerox output tray.
    - Marks outcome_uncertain=True if submission exited ambiguously or timed out,
      preventing blind duplicate physical reprints.
    """
    is_virtual = printer.connection_type == "virtual"
    recorded_name = (
        format_simulated_printer_label(printer.name) if is_virtual else printer.name
    )

    if is_virtual and (production_mode or not allow_virtual_test_printer):
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=True,
            error_message=(
                f"Refusing virtual printer '{printer.name}' ({printer.port_name}) "
                + (
                    "in production mode. Configure the physical Xerox printer."
                    if production_mode
                    else "because 'allow_virtual_test_printer' is false. Enable it only for local SIMULATED PRINTING tests."
                )
            ),
        )

    # For interactive virtual ports (e.g. Microsoft Print to PDF on PORTPROMPT:),
    # avoid hanging on an unattended Save As dialog by producing a verified
    # simulated PDF in test_output_dir (still explicitly tagged SIMULATED PRINTING).
    if is_virtual and printer.port_name.strip().upper() == "PORTPROMPT:":
        target_dir = test_output_dir if test_output_dir is not None else Path("test_output")
        return _write_and_verify_simulated_pdf(
            source_pdf=pdf_path,
            output_dir=target_dir,
            spec=spec,
            recorded_name=recorded_name,
        )

    if is_virtual and printer.port_name.strip().lower() == "nul:":
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=True,
            error_message=(
                f"Virtual printer '{printer.name}' uses null port (nul:) and discards output. "
                "Select Microsoft Print to PDF or a physical printer."
            ),
        )

    sumatra_exe = Path(sumatra_path)
    if not sumatra_exe.exists():
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            error_message=(
                f"SumatraPDF executable not found at '{sumatra_exe}'. "
                "Install SumatraPDF on this Windows PC or update sumatra_pdf_path."
            ),
        )

    if printer.connection_status in ("offline", "error"):
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            error_message=(
                f"Printer '{printer.name}' is currently {printer.connection_status} "
                f"({', '.join(printer.status_flags) or 'no flags'})."
            ),
        )

    capability_error = validate_printer_supports_settings(printer, spec)
    if capability_error:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            error_message=capability_error,
        )

    spooler_svc = check_spooler_service_status()
    if spooler_svc.lower() not in ("running", "not_windows", "unknown"):
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            error_message=(
                f"Windows Print Spooler service is '{spooler_svc}'. "
                "Start or restart 'Print Spooler' in services.msc before printing."
            ),
        )

    try:
        range_for_orientation = parse_and_validate_page_range(
            spec.page_range, spec.actual_page_count
        )
        is_landscape = (
            detect_pdf_is_landscape(pdf_path, range_for_orientation.pages)
            if spec.print_sides == "double" and range_for_orientation.valid
            else False
        )
        settings_str, settings_warnings = build_sumatra_print_settings(
            spec,
            supports_a4=printer.capabilities.supports_a4,
            supports_collate=printer.capabilities.supports_collate,
            is_landscape=is_landscape,
        )
    except ValueError as exc:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            error_message=str(exc),
        )

    # Snapshot existing spooler job IDs BEFORE submission so we identify our new job
    try:
        before_ids = {job.job_id for job in list_spooler_jobs(printer.name)}
    except Exception as exc:
        err_text = str(exc)
        is_denied = isinstance(exc, PermissionError) or "access is denied" in err_text.lower()
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            error_message=(
                f"Windows denied access to printer '{printer.name}' spooler queue (check print permissions): {err_text}"
                if is_denied
                else f"Could not inspect Windows print spooler before submission: {err_text}"
            ),
        )

    cmd = [
        str(sumatra_exe),
        "-silent",
        "-print-to",
        printer.name,
        "-print-settings",
        settings_str,
        str(pdf_path),
    ]

    stages: list[str] = ["command_submitted"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=True,
            is_simulated=is_virtual,
            stages_reached=tuple(stages),
            physical_verified=False,
            error_message="SumatraPDF submission timed out; print outcome is uncertain. Do NOT blindly retry.",
        )
    except PermissionError as exc:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            stages_reached=tuple(stages),
            physical_verified=False,
            error_message=f"Permission denied invoking SumatraPDF at '{sumatra_exe}': {exc}",
        )
    except Exception as exc:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=False,
            is_simulated=is_virtual,
            stages_reached=tuple(stages),
            physical_verified=False,
            error_message=f"Failed to invoke SumatraPDF: {exc}",
        )

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().replace("\r", " ").replace("\n", " ")
        suffix = f" Output: {detail[:240]}" if detail else ""
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=True,
            is_simulated=is_virtual,
            stages_reached=tuple(stages),
            physical_verified=False,
            error_message=(
                f"SumatraPDF exited with code {proc.returncode}.{suffix} "
                "Verify output before retrying."
            ),
        )

    # Detect the newly created Windows spooler job ID
    tracked_job_id: int | None = None
    last_observed_flags: list[str] = []
    detect_deadline = time.monotonic() + 10.0
    while time.monotonic() < detect_deadline:
        try:
            current_jobs = list_spooler_jobs(printer.name)
            new_jobs = [j for j in current_jobs if j.job_id not in before_ids]
            if new_jobs:
                stem = pdf_path.name.lower()
                order_tag = spec.order_number.lower()
                matched = next(
                    (
                        j
                        for j in new_jobs
                        if stem in j.document.lower() or order_tag in j.document.lower()
                    ),
                    new_jobs[0],
                )
                tracked_job_id = matched.job_id
                last_observed_flags = matched.status_flags
                stages.append("spooler_accepted")
                break
        except Exception:
            break
        time.sleep(0.5)

    if tracked_job_id is None:
        return PrintExecutionResult(
            outcome="failed",
            windows_print_job_id=None,
            windows_printer_name=recorded_name,
            outcome_uncertain=True,
            is_simulated=is_virtual,
            stages_reached=tuple(stages),
            physical_verified=False,
            spooler_status_note="No spooler JobId observed after submission.",
            error_message=(
                "Submission exited cleanly, but Windows spooler did not expose a trackable job ID. "
                "Verify output manually before retrying."
            ),
        )

    # Track the Windows spooler job until it clears cleanly or reports an error
    error_job_flags = {
        "error",
        "paper_out",
        "user_intervention",
        "blocked",
        "deleted",
        "deleting",
        "offline",
        "paused",
    }
    deadline = time.monotonic() + spool_timeout
    saw_printing_or_printed = False

    while time.monotonic() < deadline:
        try:
            current_jobs = list_spooler_jobs(printer.name)
        except Exception as exc:
            return PrintExecutionResult(
                outcome="failed",
                windows_print_job_id=tracked_job_id,
                windows_printer_name=recorded_name,
                outcome_uncertain=True,
                is_simulated=is_virtual,
                stages_reached=tuple(stages),
                physical_verified=False,
                spooler_status_note=f"lost_spooler_access_after={last_observed_flags}",
                error_message=f"Lost spooler access while tracking job {tracked_job_id}: {exc}",
            )

        job = next((j for j in current_jobs if j.job_id == tracked_job_id), None)
        if job is None:
            if saw_printing_or_printed:
                stages.append("spooler_completed")
                note = (
                    f"SIMULATED PRINTING: spooler job {tracked_job_id} cleared after {last_observed_flags}"
                    if is_virtual
                    else (
                        f"Windows spooler completed job {tracked_job_id} (last flags={last_observed_flags}); "
                        "physical paper output is NOT independently confirmed by Windows sensors."
                    )
                )
                return PrintExecutionResult(
                    outcome="completed",
                    windows_print_job_id=tracked_job_id,
                    windows_printer_name=recorded_name,
                    outcome_uncertain=False,
                    error_message=None,
                    is_simulated=is_virtual,
                    stages_reached=tuple(stages),
                    physical_verified=False,
                    spooler_status_note=(
                        f"{note} | settings_warnings={settings_warnings}"
                        if settings_warnings
                        else note
                    ),
                )
            return PrintExecutionResult(
                outcome="failed",
                windows_print_job_id=tracked_job_id,
                windows_printer_name=recorded_name,
                outcome_uncertain=True,
                is_simulated=is_virtual,
                stages_reached=tuple(stages),
                physical_verified=False,
                spooler_status_note=f"cleared_before_printing_after={last_observed_flags}",
                error_message=(
                    f"Spooler job {tracked_job_id} left the queue before printing state could be confirmed. "
                    "Verify output before retrying."
                ),
            )

        last_observed_flags = job.status_flags
        flag_set = set(job.status_flags)
        if flag_set & error_job_flags:
            return PrintExecutionResult(
                outcome="failed",
                windows_print_job_id=tracked_job_id,
                windows_printer_name=recorded_name,
                outcome_uncertain=True,
                is_simulated=is_virtual,
                stages_reached=tuple(stages),
                physical_verified=False,
                spooler_status_note=f"fault_flags={job.status_flags}",
                error_message=(
                    f"Spooler job {tracked_job_id} reported fault flags: "
                    f"{', '.join(job.status_flags)}. Verify output before retrying."
                ),
            )

        if "printing" in flag_set or "printed" in flag_set or "complete" in flag_set:
            saw_printing_or_printed = True

        time.sleep(spool_poll_interval)

    return PrintExecutionResult(
        outcome="failed",
        windows_print_job_id=tracked_job_id,
        windows_printer_name=recorded_name,
        outcome_uncertain=True,
        is_simulated=is_virtual,
        stages_reached=tuple(stages),
        physical_verified=False,
        spooler_status_note=f"timeout_after={last_observed_flags}",
        error_message=(
            f"Timed out waiting for Windows spooler job {tracked_job_id} after {int(spool_timeout)}s. "
            "Outcome is uncertain; do NOT blindly retry."
        ),
    )

