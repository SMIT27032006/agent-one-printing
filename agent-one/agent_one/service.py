"""Main resilient background daemon loop for Agent One (Phase 8)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import platform
import re
import sys
import time
import uuid

from .api_client import AgentAuthError, AgentGatewayClient, ClaimedJob
from .backup_recovery import create_full_local_backup
from .config import AgentConfig, is_placeholder_gateway_url, load_agent_token
from .document_converter import (
    SUPPORTED_EXTENSIONS,
    check_sufficient_disk_space,
    get_extension,
    prepare_document_for_printing,
)
from .error_catalog import classify_printer_reason, get_error_info
from .logging_utils import record_structured_event
from .pdf_printer import (
    PrintJobSpec,
    build_capability_warnings,
    print_pdf_and_track,
)
from .printer_windows import (
    PrinterInfo,
    auto_select_xerox_printer,
    find_printer,
    is_suitable_physical_printer,
    list_windows_printers,
)
from .status_store import AgentRuntimeStatus, utc_now_iso, write_runtime_status
from .test_output_verifier import (
    format_simulated_printer_label,
    verify_simulated_output_pdf,
)

UNAVAILABLE_PRINTER_STATES = frozenset({"Offline", "Paused", "Error"})
DEFAULT_CLAIM_LEASE_SECONDS = 180
DEFAULT_CLEANUP_RETRY_INTERVAL_SECONDS = 60.0
DEFAULT_CONFIG_BACKUP_INTERVAL_SECONDS = 86_400.0


def load_or_create_instance_id(log_dir: Path) -> str:
    """Returns a stable host-scoped Agent One instance ID persisted across restarts."""
    log_dir.mkdir(parents=True, exist_ok=True)
    id_file = log_dir / "agent_instance_id.txt"
    if id_file.exists():
        existing = id_file.read_text(encoding="utf-8", errors="replace").strip()
        if existing and len(existing) <= 80:
            return existing
    raw_host = re.sub(r"[^A-Za-z0-9._-]+", "-", platform.node() or "win-host").strip("-")
    host = (raw_host or "win-host")[:32]
    instance_id = f"{host}-{uuid.uuid4().hex[:8]}"
    id_file.write_text(instance_id + "\n", encoding="utf-8")
    return instance_id


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not handle:
            # Error 5 (ACCESS_DENIED) means the process exists but belongs to another user/elevation
            return ctypes.windll.kernel32.GetLastError() == 5
        try:
            exit_code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            if not ok:
                return True
            return exit_code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def acquire_instance_lock(log_dir: Path) -> tuple[bool, int | None]:
    """
    Creates logs/agent_one.lock holding this process PID.
    Automatically replaces stale lockfiles left by crashed/killed processes.
    Returns (acquired, blocking_pid).
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    lock_file = log_dir / "agent_one.lock"
    my_pid = os.getpid()

    for _ in range(2):
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{my_pid}\n".encode("ascii"))
            finally:
                os.close(fd)
            return True, None
        except FileExistsError:
            try:
                content = lock_file.read_text(encoding="ascii", errors="replace").strip()
                existing_pid = int(content) if content.isdigit() else 0
            except Exception:
                existing_pid = 0

            if existing_pid == my_pid:
                return True, None
            if existing_pid > 0 and _is_pid_alive(existing_pid):
                return False, existing_pid

            # Stale lockfile from crashed/terminated process - reclaim safely
            try:
                lock_file.unlink()
            except OSError:
                return False, existing_pid or None

    return False, None


def release_instance_lock(log_dir: Path) -> None:
    lock_file = log_dir / "agent_one.lock"
    try:
        if not lock_file.exists():
            return
        content = lock_file.read_text(encoding="ascii", errors="replace").strip()
        if content == str(os.getpid()):
            lock_file.unlink()
    except OSError:
        pass


def cleanup_stale_temp_files(temp_dir: Path, logger: logging.Logger | None = None) -> int:
    """Removes abandoned source/converted temp files and LibreOffice dirs after crashes."""
    import shutil

    if not temp_dir.exists():
        return 0
    removed = 0
    for path in temp_dir.iterdir():
        try:
            if path.is_dir() and path.name.startswith("lo_"):
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
            elif path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                path.unlink()
                removed += 1
        except OSError as exc:
            if logger:
                logger.warning("Could not remove stale temp item %s: %s", path.name, exc)
    return removed


def _load_dispatched_jobs(log_dir: Path) -> set[str]:
    """Reads queue_ids already dispatched to a printer by this PC (prevents duplicate reprints)."""
    ledger = log_dir / "dispatched_jobs.json"
    if not ledger.exists():
        return set()
    try:
        data = json.loads(ledger.read_text(encoding="utf-8"))
        return set(str(x) for x in data) if isinstance(data, list) else set()
    except Exception:
        return set()


def _record_dispatched_job(log_dir: Path, queue_id: str) -> None:
    """Atomically records queue_id immediately BEFORE invoking SumatraPDF/spooler."""
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        existing = list(_load_dispatched_jobs(log_dir))
        if queue_id not in existing:
            existing.append(queue_id)
        trimmed = existing[-500:]
        ledger = log_dir / "dispatched_jobs.json"
        tmp = log_dir / "dispatched_jobs.json.tmp"
        tmp.write_text(json.dumps(trimmed), encoding="utf-8")
        os.replace(tmp, ledger)
    except Exception:
        pass


class AgentOneService:
    def __init__(
        self,
        config: AgentConfig,
        logger: logging.Logger,
        instance_id: str | None = None,
        lease_seconds: int = DEFAULT_CLAIM_LEASE_SECONDS,
        config_path: Path | None = None,
    ) -> None:
        self._config = config
        self._config_path = config_path
        self._logger = logger
        self._instance_id = instance_id or load_or_create_instance_id(config.log_dir)
        self._lease_seconds = max(30, min(900, lease_seconds))
        self._stop_requested = False
        self._last_heartbeat = 0.0
        self._last_cleanup_retry = 0.0
        self._last_config_backup = 0.0
        self._backoff_seconds = 2.0
        self._was_disconnected = False
        self._last_printer_unavailable_reason: str | None = None
        self._last_printer_warning_at = 0.0
        self._active_printer_name: str = config.printer_name
        self._status = AgentRuntimeStatus(
            state="stopped",
            pid=os.getpid(),
            agent_instance_id=self._instance_id,
            printer_name=config.printer_name,
        )

    @property
    def instance_id(self) -> str:
        return self._instance_id

    def _flush_status(self) -> None:
        try:
            write_runtime_status(self._config.log_dir, self._status)
        except Exception:
            pass

    def _emit(self, event: str, level: str = "INFO", **fields: object) -> None:
        record_structured_event(
            self._config.log_dir,
            event=event,
            level=level,
            instance_id=self._instance_id,
            **fields,
        )

    def request_stop(self) -> None:
        self._stop_requested = True

    def _persist_auto_selected_printer(self, printer_name: str) -> None:
        if self._config_path is None or not self._config_path.exists():
            return
        try:
            data = json.loads(self._config_path.read_text(encoding="utf-8"))
            if str(data.get("printer_name", "")).strip():
                return
            data["printer_name"] = printer_name
            tmp = self._config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self._config_path)
        except Exception as exc:
            self._logger.warning("Could not persist auto-selected printer '%s': %s", printer_name, exc)

    def _resolve_active_printer(self) -> tuple[PrinterInfo | None, str]:
        """
        Resolves the active printer:
          - Uses the configured printer name if present & detected.
          - When unconfigured (plug-and-play first run), auto-selects a single
            suitable Xerox/physical printer without ever picking virtual devices.
        """
        target_name = self._active_printer_name or self._config.printer_name
        production_mode = self._config.environment == "production"

        if target_name:
            found = find_printer(target_name)
            if found is not None:
                if production_mode and not is_suitable_physical_printer(found):
                    return (
                        None,
                        f"Production mode refuses virtual printer '{found.name}'. Configure the physical Xerox printer.",
                    )
                return found, ""
            return (
                None,
                (
                    f"Configured Windows printer '{target_name}' is not detected "
                    "(disconnected, powered off, or renamed in Windows). "
                    "If renamed, run 'AgentOne select-printer'."
                ),
            )

        printers = list_windows_printers()
        sel = auto_select_xerox_printer(
            printers=printers,
            configured_name="",
            production_mode=production_mode,
        )
        if sel.status == "auto_selected" and sel.printer is not None:
            self._active_printer_name = sel.printer.name
            self._status.printer_name = sel.printer.name
            self._persist_auto_selected_printer(sel.printer.name)
            self._logger.info("%s", sel.message)
            self._emit(
                "printer_auto_selected",
                printer=sel.printer.name,
                connection_type=sel.printer.connection_type,
                driver=sel.printer.driver_name,
                capabilities=sel.printer.capabilities.to_dict(),
            )
            return sel.printer, ""

        return None, sel.message

    def _check_printer_ready(self) -> tuple[bool, PrinterInfo | None, str]:
        printer, resolve_error = self._resolve_active_printer()
        if printer is None:
            return False, None, resolve_error
        if printer.display_status in UNAVAILABLE_PRINTER_STATES:
            return (
                False,
                printer,
                f"Configured printer '{printer.name}' is currently {printer.display_status}.",
            )
        if (
            self._config.environment == "production"
            and not is_suitable_physical_printer(printer)
        ):
            return (
                False,
                printer,
                f"Production mode refuses virtual printer '{printer.name}'. Configure the physical Xerox printer.",
            )
        return True, printer, ""

    def _safe_send_heartbeat(self, client: AgentGatewayClient) -> PrinterInfo | None:
        printer, _err = self._resolve_active_printer()
        if printer is None:
            client.heartbeat(connection_status="offline")
            self._status.printer_detected = False
            self._status.printer_status = "Not Detected"
            self._status.printer_connection_label = ""
            self._status.is_simulated_printer = False
            self._status.supabase_connected = True
            self._status.supabase_last_ok_at = utc_now_iso()
            self._status.supabase_error = None
            self._flush_status()
            self._last_heartbeat = time.monotonic()
            return None

        client.heartbeat(
            connection_status=printer.connection_status,
            driver_name=printer.driver_name,
            capabilities=printer.capabilities.to_dict(),
        )
        self._status.printer_detected = True
        self._status.printer_status = printer.display_status
        self._status.printer_connection_label = printer.connection_label
        self._status.is_simulated_printer = printer.connection_type == "virtual"
        self._status.supabase_connected = True
        self._status.supabase_last_ok_at = utc_now_iso()
        self._status.supabase_error = None
        self._flush_status()
        self._last_heartbeat = time.monotonic()
        return printer

    def _mark_reconnected_if_needed(self) -> None:
        if self._was_disconnected:
            self._was_disconnected = False
            self._backoff_seconds = 2.0
            self._logger.info("Reconnected to Supabase successfully.")
            self._emit("connection_restored", level="INFO")

    def _process_claimed_job(self, client: AgentGatewayClient, job: ClaimedJob) -> None:
        self._status.current_job = {
            "order_number": job.order_number,
            "queue_number": job.queue_number,
            "document_page_count": job.document_page_count,
            "print_mode": job.print_mode,
            "print_sides": job.print_sides,
            "copies": job.copies,
            "page_range": job.page_range,
            "stage": "processing",
        }
        self._status.pending_orders_count = None
        self._status.pending_orders_note = "Processing current job; queue count refreshes when idle"
        self._flush_status()

        self._logger.info(
            "Claimed order=%s queue=#%d (pages=%d, mode=%s, sides=%s, copies=%d, range=%s, instance=%s)",
            job.order_number,
            job.queue_number,
            job.document_page_count,
            job.print_mode,
            job.print_sides,
            job.copies,
            job.page_range,
            self._instance_id,
        )
        self._emit(
            "job_claimed",
            order_number=job.order_number,
            queue_id=job.queue_id,
            queue_number=job.queue_number,
            pages=job.document_page_count,
            copies=job.copies,
            print_mode=job.print_mode,
            print_sides=job.print_sides,
            page_range=job.page_range,
        )

        raw_ext = get_extension(job.document_name)
        source_ext = raw_ext if raw_ext in SUPPORTED_EXTENSIONS else ".pdf"
        temp_source = self._config.temp_dir / f"{job.order_number}_{job.queue_id}{source_ext}"
        temp_pdf = temp_source
        converted_temp_pdf: Path | None = None
        try:
            ready, printer, unavailable_reason = self._check_printer_ready()
            if not ready or printer is None:
                self._logger.error(
                    "Printer unavailable after claiming order=%s: %s",
                    job.order_number,
                    unavailable_reason,
                )
                self._emit(
                    "job_print_failed",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    stage="pre_download_printer_check",
                    outcome_uncertain=False,
                    reason=unavailable_reason,
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=unavailable_reason,
                    windows_printer_name=printer.name if printer else self._config.printer_name,
                    outcome_uncertain=False,
                )
                return

            is_virtual = printer.connection_type == "virtual"
            reported_printer_name = (
                format_simulated_printer_label(printer.name)
                if is_virtual
                else printer.name
            )
            if is_virtual:
                self._logger.warning(
                    "[SIMULATED PRINTING] order=%s targeting virtual printer '%s' (NOT a physical Xerox print).",
                    job.order_number,
                    printer.name,
                )

            before_outputs: dict[Path, float] = {}
            if is_virtual:
                self._config.test_output_dir.mkdir(parents=True, exist_ok=True)
                for p in self._config.test_output_dir.glob("*.pdf"):
                    before_outputs[p] = p.stat().st_mtime

            # Disk space safety check before downloading or converting
            disk_ok, _free_bytes, disk_err = check_sufficient_disk_space(self._config.temp_dir)
            if not disk_ok:
                err_info = get_error_info("AO_DISK_LOW")
                self._status.operator_state = err_info.operator_state
                self._status.error_code = err_info.code
                self._status.error_action = err_info.action
                self._flush_status()
                self._logger.error("Disk space check failed for order=%s: %s", job.order_number, disk_err)
                self._emit(
                    "job_disk_low",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    error_code=err_info.code,
                    reason=disk_err,
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=disk_err or err_info.summary,
                    windows_printer_name=reported_printer_name,
                    outcome_uncertain=False,
                )
                return

            # Refresh lease before downloading (safe no-op on pre-Phase-8 gateways)
            client.renew_lease(job.queue_id, job.claim_token, self._lease_seconds)

            self._status.operator_state = "Processing document"
            self._status.current_job["stage"] = "downloading"
            self._flush_status()
            client.report_status(
                queue_id=job.queue_id,
                claim_token=job.claim_token,
                next_status="downloading",
                windows_printer_name=reported_printer_name,
            )

            try:
                client.download_private_pdf(
                    signed_url=job.signed_download_url,
                    destination=temp_pdf,
                    max_bytes=self._config.max_pdf_bytes,
                )
            except Exception as exc:
                self._logger.error("PDF download failed for order=%s: %s", job.order_number, exc)
                self._emit(
                    "job_download_failed",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    reason=str(exc),
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=f"Failed to download PDF securely: {exc}",
                    windows_printer_name=reported_printer_name,
                    outcome_uncertain=False,
                )
                return

            self._emit("pdf_downloaded", order_number=job.order_number, queue_id=job.queue_id)

            prepared = prepare_document_for_printing(
                source_path=temp_source,
                document_name=job.document_name,
                work_dir=self._config.temp_dir,
                max_bytes=self._config.max_pdf_bytes,
                max_pages=self._config.max_printable_pages,
                expected_page_count=job.document_page_count,
                libreoffice_path=self._config.libreoffice_path,
            )
            if not prepared.ok or prepared.pdf_path is None or prepared.page_count is None:
                self._logger.error(
                    "Document preparation failed for order=%s (%s): %s",
                    job.order_number,
                    job.document_name,
                    prepared.error,
                )
                self._emit(
                    "job_validation_failed",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    source_format=prepared.source_extension,
                    reason=prepared.error or "Document preparation failed.",
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=prepared.error or "Document preparation failed.",
                    windows_printer_name=reported_printer_name,
                    outcome_uncertain=False,
                )
                return

            temp_pdf = prepared.pdf_path
            if prepared.converted:
                converted_temp_pdf = prepared.pdf_path
                self._logger.info(
                    "Converted order=%s from %s to PDF (%d page(s)).",
                    job.order_number,
                    prepared.source_extension.upper().lstrip("."),
                    prepared.page_count,
                )

            self._emit(
                "pdf_validated",
                order_number=job.order_number,
                queue_id=job.queue_id,
                source_format=prepared.source_extension,
                converted=prepared.converted,
                pages=prepared.page_count,
            )

            # Local duplicate-dispatch protection: if this exact queue_id was already
            # sent to a printer before a crash/restart, NEVER silently reprint it!
            if job.queue_id in _load_dispatched_jobs(self._config.log_dir):
                dup_msg = (
                    f"Duplicate physical print blocked: queue_id={job.queue_id} was already "
                    "dispatched on this PC. Verify physical output manually before retrying."
                )
                self._logger.error(dup_msg)
                self._emit(
                    "duplicate_print_blocked",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    outcome_uncertain=True,
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=dup_msg,
                    windows_printer_name=reported_printer_name,
                    outcome_uncertain=True,
                )
                return

            # Refresh lease before entering spooler submission stage
            client.renew_lease(job.queue_id, job.claim_token, self._lease_seconds)

            # Refresh lease immediately after slow document conversion (e.g. LibreOffice)
            if prepared.converted:
                client.renew_lease(job.queue_id, job.claim_token, self._lease_seconds)

            # Final readiness check immediately before marking 'printing' (prevents false uncertain state)
            ready, printer, unavailable_reason = self._check_printer_ready()
            if not ready or printer is None:
                self._logger.error(
                    "Printer went unavailable before spool submission for order=%s: %s",
                    job.order_number,
                    unavailable_reason,
                )
                self._emit(
                    "job_print_failed",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    stage="pre_submit_printer_check",
                    outcome_uncertain=False,
                    reason=unavailable_reason,
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=unavailable_reason,
                    windows_printer_name=printer.name if printer else reported_printer_name,
                    outcome_uncertain=False,
                )
                return

            self._status.current_job["stage"] = "printing"
            self._flush_status()
            client.report_status(
                queue_id=job.queue_id,
                claim_token=job.claim_token,
                next_status="printing",
                windows_printer_name=reported_printer_name,
            )

            spec = PrintJobSpec(
                order_number=job.order_number,
                print_mode=job.print_mode,
                print_sides=job.print_sides,
                copies=job.copies,
                page_range=job.page_range,
                actual_page_count=prepared.page_count,
            )

            for warning in build_capability_warnings(printer, spec):
                self._logger.warning("Order %s capability note: %s", job.order_number, warning)

            # Record dispatch intent locally RIGHT before invoking SumatraPDF/spooler
            # so a crash mid-print can never trigger an automatic duplicate reprint.
            if not is_virtual:
                _record_dispatched_job(self._config.log_dir, job.queue_id)

            result = print_pdf_and_track(
                sumatra_path=self._config.sumatra_pdf_path,
                pdf_path=temp_pdf,
                printer=printer,
                spec=spec,
                spool_poll_interval=self._config.spool_poll_interval_seconds,
                spool_timeout=self._config.spool_timeout_seconds,
                allow_virtual_test_printer=self._config.allow_virtual_test_printer,
                test_output_dir=self._config.test_output_dir,
                production_mode=(self._config.environment == "production"),
            )

            if result.simulated_output_path:
                self._logger.info(
                    "[SIMULATED PRINTING] Verified output PDF for order=%s: path='%s' pages=%s physical_xerox_printed=False",
                    job.order_number,
                    result.simulated_output_path,
                    result.simulated_output_pages,
                )
            elif is_virtual:
                updated_pdfs = [
                    p
                    for p in self._config.test_output_dir.glob("*.pdf")
                    if p not in before_outputs or p.stat().st_mtime > before_outputs[p]
                ]
                if updated_pdfs:
                    newest = max(updated_pdfs, key=lambda p: p.stat().st_mtime)
                    verification = verify_simulated_output_pdf(
                        output_path=newest,
                        source_page_count=prepared.page_count,
                        page_range=job.page_range,
                        copies=job.copies,
                    )
                    self._logger.info(
                        "[SIMULATED PRINTING] output verification for order=%s: valid=%s pages=%s expected=%s match=%s physical_xerox_printed=False",
                        job.order_number,
                        verification.valid_pdf,
                        verification.actual_output_pages,
                        verification.expected_total_output_pages,
                        verification.pages_match,
                    )
                else:
                    self._logger.info(
                        "[SIMULATED PRINTING] No new output PDF detected in '%s' automatically.",
                        self._config.test_output_dir,
                    )

            if result.outcome == "completed":
                if result.is_simulated:
                    self._logger.warning(
                        "[SIMULATED PRINTING] order=%s spool_job_id=%s printer='%s' note='%s' - NOT a physical Xerox print.",
                        job.order_number,
                        result.windows_print_job_id,
                        result.windows_printer_name,
                        result.spooler_status_note,
                    )
                else:
                    self._logger.info(
                        "Completed order=%s spool_job_id=%s printer='%s' note='%s'",
                        job.order_number,
                        result.windows_print_job_id,
                        result.windows_printer_name,
                        result.spooler_status_note,
                    )
                self._emit(
                    "job_print_completed",
                    level="WARNING" if result.is_simulated else "INFO",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    queue_number=job.queue_number,
                    spool_job_id=result.windows_print_job_id,
                    printer=result.windows_printer_name,
                    simulated=result.is_simulated,
                    stages_reached=list(result.stages_reached),
                    physical_verified=result.physical_verified,
                    output_pages=result.simulated_output_pages,
                )
                status_resp = client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="completed",
                    windows_print_job_id=result.windows_print_job_id,
                    windows_printer_name=result.windows_printer_name,
                    outcome_uncertain=False,
                )
                self._log_cleanup_outcome(
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    cleanup=status_resp.get("cleanup") if isinstance(status_resp, dict) else None,
                )
            else:
                self._logger.error(
                    "Failed order=%s spool_job_id=%s uncertain=%s reason=%s",
                    job.order_number,
                    result.windows_print_job_id,
                    result.outcome_uncertain,
                    result.error_message,
                )
                self._emit(
                    "job_print_failed",
                    level="ERROR",
                    order_number=job.order_number,
                    queue_id=job.queue_id,
                    queue_number=job.queue_number,
                    spool_job_id=result.windows_print_job_id,
                    printer=result.windows_printer_name,
                    outcome_uncertain=result.outcome_uncertain,
                    reason=result.error_message or "Unknown printing failure",
                )
                client.report_status(
                    queue_id=job.queue_id,
                    claim_token=job.claim_token,
                    next_status="failed",
                    failure_reason=result.error_message,
                    windows_print_job_id=result.windows_print_job_id,
                    windows_printer_name=result.windows_printer_name,
                    outcome_uncertain=result.outcome_uncertain,
                )
        finally:
            self._status.current_job = None
            self._flush_status()
            if converted_temp_pdf is not None and converted_temp_pdf != temp_source:
                self._cleanup_temp_file(converted_temp_pdf)
            self._cleanup_temp_file(temp_source)

    def _log_cleanup_outcome(
        self,
        order_number: str,
        queue_id: str | None,
        cleanup: object,
    ) -> None:
        if not isinstance(cleanup, dict):
            return
        status = str(cleanup.get("cleanup_status") or "").lower()
        error = cleanup.get("error")
        deleted_path = cleanup.get("deleted_path")
        already_deleted = bool(cleanup.get("already_deleted"))

        if status == "deleted":
            if already_deleted:
                self._logger.info(
                    "PDF cleanup for completed order=%s: already deleted earlier.",
                    order_number,
                )
            else:
                self._logger.info(
                    "PDF cleanup deleted for completed order=%s path='%s'.",
                    order_number,
                    deleted_path,
                )
            self._emit(
                "pdf_cleanup_deleted",
                order_number=order_number,
                queue_id=queue_id,
                deleted_path=deleted_path,
                already_deleted=already_deleted,
            )
        elif status == "failed":
            self._logger.warning(
                "PDF cleanup failed for completed order=%s (order remains completed; will retry cleanup only): %s",
                order_number,
                error,
            )
            self._emit(
                "pdf_cleanup_failed",
                level="WARNING",
                order_number=order_number,
                queue_id=queue_id,
                error=str(error or "Unknown cleanup failure"),
            )
        elif status == "skipped":
            self._logger.info(
                "PDF cleanup skipped for order=%s: %s",
                order_number,
                error,
            )
            self._emit(
                "pdf_cleanup_skipped",
                order_number=order_number,
                queue_id=queue_id,
                reason=str(error or "Not eligible"),
            )

    def _safe_backup_config(
        self,
        source: str = "scheduled",
        client: AgentGatewayClient | None = None,
    ) -> None:
        if self._config_path is None:
            return
        db_export = None
        db_error = None
        if client is not None:
            try:
                db_export = client.export_backup()
            except Exception as exc:
                db_error = str(exc)

        result = create_full_local_backup(
            config_path=self._config_path,
            backup_dir=self._config.backup_dir,
            instance_id=self._instance_id,
            db_export=db_export,
            db_error=db_error,
            keep_count=self._config.backup_retention_days,
        )
        self._last_config_backup = time.monotonic()
        if result.ok:
            self._logger.info(
                "Local backup created (%s): %s db=%s pruned=%d sha256=%s",
                source,
                result.backup_path,
                result.db_included,
                result.pruned_count,
                (result.sha256 or "")[:12],
            )
            self._emit(
                "backup_created",
                source=source,
                backup_path=result.backup_path,
                db_included=result.db_included,
                record_counts=result.record_counts,
                db_warning=result.db_warning,
                sha256=result.sha256,
                pruned_count=result.pruned_count,
            )
        else:
            self._logger.error(
                "Local backup failed (%s): %s",
                source,
                result.error,
            )
            self._emit(
                "backup_failed",
                level="ERROR",
                source=source,
                error=result.error or "Unknown backup error",
            )

    def _safe_retry_pending_cleanups(self, client: AgentGatewayClient) -> None:
        try:
            results = client.retry_pending_cleanups(limit=5, max_attempts=5)
        except Exception as exc:
            self._logger.warning("Pending PDF cleanup retry call failed: %s", exc)
            return
        for item in results:
            if not isinstance(item, dict):
                continue
            order_number = str(item.get("order_number") or item.get("order_id") or "unknown")
            self._log_cleanup_outcome(order_number=order_number, queue_id=None, cleanup=item)

    def _cleanup_temp_file(self, path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except Exception as exc:
            self._logger.warning("Could not delete temp file %s: %s", path.name, exc)

    def _run_iteration(self, client: AgentGatewayClient) -> float:
        """
        Executes a single heartbeat + printer-readiness-gate + claim + process cycle.
        Returns the recommended sleep delay (seconds) before the next cycle.
        """
        now = time.monotonic()
        if now - self._last_heartbeat >= self._config.heartbeat_interval_seconds:
            self._safe_send_heartbeat(client)

        self._mark_reconnected_if_needed()

        ready, printer, reason = self._check_printer_ready()
        if not ready:
            err_info = classify_printer_reason(reason)
            self._status.printer_detected = printer is not None
            self._status.printer_status = printer.display_status if printer else "Not Detected"
            self._status.printer_connection_label = printer.connection_label if printer else ""
            self._status.is_simulated_printer = (
                (printer.connection_type == "virtual") if printer else False
            )
            self._status.operator_state = err_info.operator_state
            self._status.error_code = err_info.code
            self._status.error_action = err_info.action
            self._status.supabase_connected = True
            self._status.supabase_last_ok_at = utc_now_iso()
            self._status.supabase_error = None
            self._status.pending_orders_note = f"Claiming paused: {reason}"
            self._flush_status()

            if (
                reason != self._last_printer_unavailable_reason
                or (now - self._last_printer_warning_at) >= 60.0
            ):
                self._logger.warning("Printer unavailable - pausing job claims: %s", reason)
                self._emit("printer_unavailable", level="WARNING", reason=reason)
                self._last_printer_unavailable_reason = reason
                self._last_printer_warning_at = now
            return self._config.poll_interval_seconds

        if self._last_printer_unavailable_reason is not None:
            self._logger.info("Printer '%s' is ready again - resuming job claims.", printer.name if printer else "")
            self._emit("printer_recovered", printer=printer.name if printer else "")
            self._last_printer_unavailable_reason = None

        self._status.operator_state = "Ready"
        self._status.error_code = None
        self._status.error_action = None

        job = client.claim_next_job(
            agent_instance_id=self._instance_id,
            lease_seconds=self._lease_seconds,
        )
        self._backoff_seconds = 2.0
        self._status.supabase_connected = True
        self._status.supabase_last_ok_at = utc_now_iso()
        self._status.supabase_error = None

        if job is not None:
            self._process_claimed_job(client, job)
            # Check immediately for the next FIFO job without waiting full poll interval
            return 0.2

        self._status.pending_orders_count = 0
        self._status.pending_orders_note = "Queue returned no eligible jobs on last poll"
        self._flush_status()

        # Retry pending/failed Storage PDF deletions only for completed orders (never re-prints)
        if time.monotonic() - self._last_cleanup_retry >= DEFAULT_CLEANUP_RETRY_INTERVAL_SECONDS:
            self._last_cleanup_retry = time.monotonic()
            self._safe_retry_pending_cleanups(client)

        backup_interval_seconds = self._config.backup_interval_hours * 3600.0
        if (
            self._config_path is not None
            and time.monotonic() - self._last_config_backup >= backup_interval_seconds
        ):
            self._safe_backup_config(source="daily", client=client)

        return self._config.poll_interval_seconds

    def run_forever(self) -> None:
        acquired, blocking_pid = acquire_instance_lock(self._config.log_dir)
        if not acquired:
            msg = (
                f"Another Agent One instance is already running (lock PID={blocking_pid}). "
                "Exiting cleanly to prevent duplicate claims."
            )
            self._logger.warning(msg)
            self._emit("single_instance_blocked", level="WARNING", blocking_pid=blocking_pid)
            return

        client: AgentGatewayClient | None = None
        startup_failed = False
        try:
            cleaned = cleanup_stale_temp_files(self._config.temp_dir, self._logger)
            if cleaned > 0:
                self._logger.info("Removed %d stale temp PDF file(s) from prior run.", cleaned)
                self._emit("stale_temp_cleaned", count=cleaned)

            self._emit(
                "startup_recovery_check",
                stale_temp_removed=cleaned,
                uncertain_jobs_auto_reprinted=False,
                printer=self._config.printer_name or "(not set)",
            )

            if is_placeholder_gateway_url(self._config.agent_gateway_url):
                raise RuntimeError(
                    "First-time setup incomplete: server URL is not configured yet. "
                    "Open Agent One Status UI -> First-Time Setup and pair this PC."
                )

            token = load_agent_token(self._config)
            client = AgentGatewayClient(self._config.agent_gateway_url, token)
            self._safe_backup_config(source="startup", client=client)
            self._status.state = "running"
            self._status.pid = os.getpid()
            self._status.agent_instance_id = self._instance_id
            self._status.started_at = utc_now_iso()
            self._flush_status()
            self._logger.info(
                "Agent One started. instance=%s printer='%s' poll=%.1fs lease=%ds",
                self._instance_id,
                self._config.printer_name or "(not set)",
                self._config.poll_interval_seconds,
                self._lease_seconds,
            )
            self._emit(
                "agent_started",
                printer=self._config.printer_name or "(not set)",
                poll_interval_seconds=self._config.poll_interval_seconds,
                lease_seconds=self._lease_seconds,
            )

            while not self._stop_requested:
                try:
                    sleep_for = self._run_iteration(client)
                    if not self._stop_requested and sleep_for > 0:
                        time.sleep(sleep_for)
                except AgentAuthError as exc:
                    err_info = get_error_info("AO_AUTH_INVALID")
                    self._was_disconnected = True
                    self._status.supabase_connected = False
                    self._status.operator_state = err_info.operator_state
                    self._status.error_code = err_info.code
                    self._status.error_action = err_info.action
                    self._status.supabase_error = str(exc)
                    self._status.last_error = str(exc)
                    self._flush_status()
                    self._logger.error("[%s] %s Action: %s", err_info.code, exc, err_info.action)
                    self._emit(
                        "auth_failed",
                        level="ERROR",
                        error_code=err_info.code,
                        error=str(exc),
                        action=err_info.action,
                    )
                    time.sleep(30.0)
                except Exception as exc:
                    err_info = get_error_info("AO_NET_LOST")
                    self._was_disconnected = True
                    self._status.supabase_connected = False
                    self._status.operator_state = err_info.operator_state
                    self._status.error_code = err_info.code
                    self._status.error_action = err_info.action
                    self._status.supabase_error = str(exc)
                    self._status.last_error = str(exc)
                    self._flush_status()
                    self._logger.warning(
                        "Connection/loop error (retrying in %.0fs): %s",
                        self._backoff_seconds,
                        exc,
                    )
                    self._emit(
                        "connection_lost",
                        level="WARNING",
                        error=str(exc),
                        retry_in_seconds=self._backoff_seconds,
                    )
                    time.sleep(self._backoff_seconds)
                    self._backoff_seconds = min(60.0, self._backoff_seconds * 2)
        except Exception as exc:
            startup_failed = True
            self._status.state = "error"
            self._status.operator_state = (
                "Setup required"
                if ("token" in str(exc).lower() or "setup incomplete" in str(exc).lower())
                else "Startup error"
            )
            self._status.last_error = str(exc)
            self._flush_status()
            self._logger.error("Agent One failed to start: %s", exc)
            raise
        finally:
            if not startup_failed:
                self._status.state = "stopped"
            self._status.current_job = None
            self._flush_status()
            if client is not None:
                client.close()
            release_instance_lock(self._config.log_dir)
            self._emit("agent_stopped")
            self._logger.info("Agent One stopped cleanly.")
