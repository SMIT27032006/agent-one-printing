"""Physical Xerox Printing Reliability & Failure-Mode test suite."""

from __future__ import annotations

import logging
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfWriter

from agent_one.api_client import ClaimedJob
from agent_one.config import AgentConfig
from agent_one.pdf_printer import (
    PrintJobSpec,
    build_capability_warnings,
    build_sumatra_print_settings,
    print_pdf_and_track,
)
from agent_one.pdf_validator import validate_pdf_file
from agent_one.printer_windows import PrinterCapabilities, PrinterInfo, SpoolJobInfo
from agent_one.service import AgentOneService, _record_dispatched_job


def _make_pdf(path: Path, pages: int = 3) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with path.open("wb") as handle:
        writer.write(handle)


def _xerox_printer(
    display_status: str = "Ready",
    conn_status: str = "online",
    status_flags: list[str] | None = None,
    supports_a4: bool | None = True,
    supports_color: bool | None = True,
    supports_duplex: bool | None = True,
    max_copies: int | None = 999,
) -> PrinterInfo:
    return PrinterInfo(
        name="Xerox WorkCentre 3345",
        driver_name="Xerox Global Print Driver PCL6",
        port_name="USB001",
        connection_type="usb",
        connection_label="USB",
        connection_status=conn_status,
        display_status=display_status,
        status_flags=status_flags or [],
        queued_jobs=0,
        capabilities=PrinterCapabilities(
            supports_color=supports_color,
            supports_duplex=supports_duplex,
            max_copies=max_copies,
            supports_collate=True,
            supports_a4=supports_a4,
            source="win32_device_capabilities",
        ),
        is_usb_priority=True,
    )


def _virtual_printer() -> PrinterInfo:
    return PrinterInfo(
        name="Microsoft Print to PDF",
        driver_name="Microsoft Print To PDF",
        port_name="PORTPROMPT:",
        connection_type="virtual",
        connection_label="Virtual / File Printer",
        connection_status="online",
        display_status="Ready",
        status_flags=[],
        queued_jobs=0,
        capabilities=PrinterCapabilities(
            supports_color=True,
            supports_duplex=False,
            max_copies=1,
            supports_a4=True,
            source="win32_device_capabilities",
        ),
    )


class PhysicalXeroxReliabilityTests(unittest.TestCase):
    def test_sumatra_settings_include_fit_and_paper_a4(self) -> None:
        spec = PrintJobSpec(
            order_number="XP-001001",
            print_mode="black_white",
            print_sides="double",
            copies=3,
            page_range="2-3, 5",
            actual_page_count=5,
        )
        settings, _ = build_sumatra_print_settings(spec, supports_a4=True)
        self.assertEqual(settings, "fit,monochrome,duplex,3x,2-3,5,paper=A4")

        # When A4 support is not confirmed, omit paper=A4 safely
        settings_no_a4, _ = build_sumatra_print_settings(spec, supports_a4=None)
        self.assertEqual(settings_no_a4, "fit,monochrome,duplex,3x,2-3,5")

    def test_toner_low_warning_surfaced_without_blocking(self) -> None:
        printer = _xerox_printer(status_flags=["toner_low"])
        spec = PrintJobSpec("XP-001002", "black_white", "single", 1, "1", 1)
        warnings = build_capability_warnings(printer, spec)
        self.assertTrue(any("low toner" in w.lower() for w in warnings))

    def test_production_mode_refuses_virtual_printer_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "doc.pdf"
            _make_pdf(pdf, pages=1)
            spec = PrintJobSpec("XP-001003", "black_white", "single", 1, "1", 1)
            res = print_pdf_and_track(
                sumatra_path=r"C:\SumatraPDF.exe",
                pdf_path=pdf,
                printer=_virtual_printer(),
                spec=spec,
                allow_virtual_test_printer=True,
                test_output_dir=Path(tmp),
                production_mode=True,
            )
            self.assertEqual(res.outcome, "failed")
            self.assertFalse(res.outcome_uncertain)
            self.assertIn("production mode", (res.error_message or "").lower())

    def test_stopped_windows_spooler_fails_cleanly_before_sumatra(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "doc.pdf"
            _make_pdf(pdf, pages=1)
            spec = PrintJobSpec("XP-001004", "black_white", "single", 1, "1", 1)

            with patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Stopped"):
                res = print_pdf_and_track(
                    sumatra_path=str(fake_sumatra),
                    pdf_path=pdf,
                    printer=_xerox_printer(),
                    spec=spec,
                )
            self.assertEqual(res.outcome, "failed")
            self.assertFalse(res.outcome_uncertain)
            self.assertIn("spooler service is 'stopped'", (res.error_message or "").lower())

    def test_physical_spooler_stages_and_never_claims_physical_verified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "XP-001005_q5.pdf"
            _make_pdf(pdf, pages=2)
            spec = PrintJobSpec("XP-001005", "colour", "double", 2, "1-2", 2)

            # Sequence of EnumJobs snapshots: before -> accepted/printing -> cleared
            job_row = SpoolJobInfo(
                job_id=42,
                document="Xerox Print - XP-001005",  # tests prefix/order_number match
                status_code=0x10,
                status_flags=["printing"],
                total_pages=2,
                pages_printed=0,
            )
            with (
                patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Running"),
                patch(
                    "agent_one.pdf_printer.list_spooler_jobs",
                    side_effect=[[], [job_row], [job_row], []],
                ),
                patch(
                    "agent_one.pdf_printer.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 0, "", ""),
                ) as mock_run,
            ):
                res = print_pdf_and_track(
                    sumatra_path=str(fake_sumatra),
                    pdf_path=pdf,
                    printer=_xerox_printer(),
                    spec=spec,
                    spool_poll_interval=0.01,
                    spool_timeout=5.0,
                )

            called_cmd = mock_run.call_args[0][0]
            self.assertIn("-silent", called_cmd)
            self.assertIn("-print-to", called_cmd)
            self.assertIn("Xerox WorkCentre 3345", called_cmd)
            self.assertIn("fit,color,duplex,2x,1-2,paper=A4,collate", called_cmd)

            self.assertEqual(res.outcome, "completed")
            self.assertEqual(res.windows_print_job_id, 42)
            self.assertEqual(
                res.stages_reached,
                ("command_submitted", "spooler_accepted", "spooler_completed"),
            )
            self.assertFalse(res.physical_verified)
            self.assertIn("NOT independently confirmed", res.spooler_status_note or "")

    def test_spooler_paper_out_or_timeout_marks_uncertain_no_auto_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "doc.pdf"
            _make_pdf(pdf, pages=1)
            spec = PrintJobSpec("XP-001006", "black_white", "single", 1, "1", 1)

            fault_job = SpoolJobInfo(
                job_id=77,
                document="XP-001006",
                status_code=0x40,
                status_flags=["paper_out"],
                total_pages=1,
                pages_printed=0,
            )
            with (
                patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Running"),
                patch("agent_one.pdf_printer.list_spooler_jobs", side_effect=[[], [fault_job], [fault_job]]),
                patch("agent_one.pdf_printer.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")),
            ):
                res = print_pdf_and_track(
                    sumatra_path=str(fake_sumatra),
                    pdf_path=pdf,
                    printer=_xerox_printer(),
                    spec=spec,
                    spool_poll_interval=0.01,
                    spool_timeout=5.0,
                )
            self.assertEqual(res.outcome, "failed")
            self.assertTrue(res.outcome_uncertain)
            self.assertEqual(res.windows_print_job_id, 77)
            self.assertIn("paper_out", res.error_message or "")

    def test_local_dispatched_ledger_blocks_duplicate_physical_reprint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = base / "doc.pdf"
            _make_pdf(pdf, pages=1)
            pdf_bytes = pdf.read_bytes()

            cfg = AgentConfig(
                agent_gateway_url="https://example.supabase.co/functions/v1/agent-gateway",
                printer_name="Xerox WorkCentre 3345",
                sumatra_pdf_path=r"C:\SumatraPDF.exe",
                environment="production",
                temp_dir=base / "temp_jobs",
                log_dir=base / "logs",
                test_output_dir=base / "test_output",
                backup_dir=base / "backups",
                allow_virtual_test_printer=False,
            )
            logger = logging.getLogger("p_xerox.dup")
            logger.handlers.clear()
            logger.addHandler(logging.NullHandler())
            logger.propagate = False

            # Simulate queue_id already sent before crash/restart
            _record_dispatched_job(cfg.log_dir, "q-already-printed")

            class _FakeClient:
                def __init__(self) -> None:
                    self.reports: list[dict[str, object]] = []

                def renew_lease(self, *_a: object, **_k: object) -> bool:
                    return True

                def download_private_pdf(
                    self,
                    signed_url: str,
                    destination: Path,
                    max_bytes: int,
                ) -> None:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(pdf_bytes)

                def report_status(self, **kwargs: object) -> dict[str, object]:
                    self.reports.append(kwargs)
                    return {"ok": True}

            client = _FakeClient()
            job = ClaimedJob(
                queue_id="q-already-printed",
                order_id="o-1",
                order_number="XP-001007",
                queue_number=1,
                claim_token="tok-1",
                printer_device_id="dev-1",
                document_name="doc.pdf",
                document_page_count=1,
                print_mode="black_white",
                print_sides="single",
                copies=1,
                page_range="1",
                signed_download_url="https://example.local/doc.pdf",
            )
            service = AgentOneService(cfg, logger)

            with (
                patch("agent_one.service.find_printer", return_value=_xerox_printer()),
                patch("agent_one.service.print_pdf_and_track") as mock_print,
            ):
                service._process_claimed_job(client, job)
                mock_print.assert_not_called()

            self.assertEqual(client.reports[-1]["next_status"], "failed")
            self.assertTrue(client.reports[-1]["outcome_uncertain"])
            self.assertIn("duplicate physical print blocked", str(client.reports[-1]["failure_reason"]).lower())

    def test_pdf_validator_checks_header_without_full_read_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "sample.pdf"
            _make_pdf(pdf, pages=2)
            with patch.object(Path, "read_bytes", side_effect=AssertionError("Must stream header, not read_bytes()")):
                res = validate_pdf_file(pdf, expected_page_count=2)
            self.assertTrue(res.valid)
            self.assertEqual(res.page_count, 2)


if __name__ == "__main__":
    unittest.main()
