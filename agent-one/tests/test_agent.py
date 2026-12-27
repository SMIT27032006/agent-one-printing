"""Automated unit tests for Agent One (stdlib unittest — zero external test deps)."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from agent_one.cli import _persist_selected_printer
from agent_one.logging_utils import redact_sensitive_text
from agent_one.pdf_printer import (
    PrintJobSpec,
    build_capability_warnings,
    build_sumatra_print_settings,
    print_pdf_and_track,
    validate_printer_supports_settings,
)
from agent_one.pdf_validator import has_pdf_header, parse_and_validate_page_range, validate_pdf_file
from agent_one.printer_windows import (
    PRINTER_STATUS_ERROR,
    PRINTER_STATUS_OFFLINE,
    PRINTER_STATUS_PAPER_JAM,
    PRINTER_STATUS_PAUSED,
    PRINTER_STATUS_PRINTING,
    PrinterCapabilities,
    PrinterInfo,
    classify_connection_type,
    decode_display_status,
    decode_printer_status,
)
from agent_one.test_output_verifier import (
    calculate_expected_output_pages,
    format_simulated_printer_label,
    verify_simulated_output_pdf,
)


class LoggingRedactionTests(unittest.TestCase):
    def test_redacts_bearer_token_and_signed_url(self) -> None:
        raw = (
            "Authorization: Bearer super_secret_device_token_123456 "
            "url=https://proj.supabase.co/storage/v1/object/sign/print-documents/a.pdf?token=abc.def.ghi&foo=1"
        )
        redacted = redact_sensitive_text(raw)
        self.assertNotIn("super_secret_device_token_123456", redacted)
        self.assertNotIn("abc.def.ghi", redacted)
        self.assertIn("[REDACTED]", redacted)
        self.assertIn("[REDACTED_SIGNED_QUERY]", redacted)

    def test_redacts_supabase_secret_and_publishable_keys(self) -> None:
        raw = "k1=sb_secret_abcDEF12345 k2=sb_publishable_xyz98765"
        redacted = redact_sensitive_text(raw)
        self.assertNotIn("abcDEF12345", redacted)
        self.assertNotIn("xyz98765", redacted)


class PageRangeTests(unittest.TestCase):
    def test_all_pages(self) -> None:
        res = parse_and_validate_page_range("All pages (1-5)", 5)
        self.assertTrue(res.valid)
        self.assertEqual(res.normalized, "1-5")
        self.assertEqual(res.pages, [1, 2, 3, 4, 5])

    def test_dedupes_and_normalizes_ranges(self) -> None:
        res = parse_and_validate_page_range("1-3, 2, 5, 7-8", 8)
        self.assertTrue(res.valid)
        self.assertEqual(res.normalized, "1-3,5,7-8")

    def test_rejects_out_of_bounds_and_reversed(self) -> None:
        self.assertFalse(parse_and_validate_page_range("1-9", 8).valid)
        self.assertFalse(parse_and_validate_page_range("5-2", 8).valid)
        self.assertFalse(parse_and_validate_page_range("abc", 8).valid)


class PdfHeaderTests(unittest.TestCase):
    def test_header_detection(self) -> None:
        self.assertTrue(has_pdf_header(b"%PDF-1.7\n..."))
        self.assertFalse(has_pdf_header(b"NOT A PDF FILE"))

    def test_rejects_empty_and_non_pdf_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty.pdf"
            empty.write_bytes(b"")
            self.assertFalse(validate_pdf_file(empty).valid)

            fake = Path(tmp) / "fake.pdf"
            fake.write_bytes(b"plain text pretending to be pdf")
            self.assertFalse(validate_pdf_file(fake).valid)


class PrinterStatusAndCapabilityTests(unittest.TestCase):
    def test_decode_printer_status(self) -> None:
        status, flags = decode_printer_status(0)
        self.assertEqual(status, "online")
        self.assertEqual(flags, [])

        status, flags = decode_printer_status(PRINTER_STATUS_OFFLINE)
        self.assertEqual(status, "offline")
        self.assertIn("offline", flags)

        status, flags = decode_printer_status(PRINTER_STATUS_PRINTING)
        self.assertEqual(status, "busy")
        self.assertIn("printing", flags)

        status, flags = decode_printer_status(PRINTER_STATUS_PAPER_JAM | PRINTER_STATUS_ERROR)
        self.assertEqual(status, "error")
        self.assertIn("paper_jam", flags)

    def test_refuses_unsupported_colour_or_duplex_settings(self) -> None:
        mono_simplex = PrinterInfo(
            name="Test Mono Printer",
            driver_name="Generic Mono",
            port_name="USB001",
            connection_type="usb",
            connection_label="USB",
            connection_status="online",
            display_status="Ready",
            status_flags=[],
            queued_jobs=0,
            capabilities=PrinterCapabilities(
                supports_color=False,
                supports_duplex=False,
                source="test",
            ),
            is_usb_priority=True,
        )
        colour_spec = PrintJobSpec("XP-000001", "colour", "single", 1, "1-2", 2)
        duplex_spec = PrintJobSpec("XP-000002", "black_white", "double", 1, "1-2", 2)
        bw_simplex = PrintJobSpec("XP-000003", "black_white", "single", 2, "1-2", 2)

        self.assertIsNotNone(validate_printer_supports_settings(mono_simplex, colour_spec))
        self.assertIsNotNone(validate_printer_supports_settings(mono_simplex, duplex_spec))
        self.assertIsNone(validate_printer_supports_settings(mono_simplex, bw_simplex))

    def test_sumatra_settings_format(self) -> None:
        spec = PrintJobSpec("XP-000004", "colour", "double", 3, "1-3, 5", 6)
        settings, warnings = build_sumatra_print_settings(spec)
        self.assertEqual(settings, "fit,color,duplex,3x,1-3,5")
        self.assertTrue(any("a4" in w.lower() for w in warnings))
        self.assertTrue(any("collat" in w.lower() for w in warnings))

    def test_missing_sumatra_fails_safely_without_uncertain_outcome(self) -> None:
        online_printer = PrinterInfo(
            name="Virtual Test Printer",
            driver_name="Test Driver",
            port_name="PORT:",
            connection_type="virtual",
            connection_label="Virtual / File Printer",
            connection_status="online",
            display_status="Ready",
            status_flags=[],
            queued_jobs=0,
            capabilities=PrinterCapabilities(True, True, "test"),
        )
        spec = PrintJobSpec("XP-000005", "black_white", "single", 1, "1", 1)
        result = print_pdf_and_track(
            sumatra_path=r"C:\nonexistent\SumatraPDF.exe",
            pdf_path=Path("sample.pdf"),
            printer=online_printer,
            spec=spec,
            allow_virtual_test_printer=True,
        )
        self.assertEqual(result.outcome, "failed")
        self.assertFalse(result.outcome_uncertain)
        self.assertIn("SumatraPDF", result.error_message or "")

    def test_classify_connection_types(self) -> None:
        self.assertEqual(classify_connection_type("USB001")[0], "usb")
        self.assertEqual(classify_connection_type("DOT4_001")[0], "usb")
        self.assertEqual(classify_connection_type("IP_192.168.1.40")[0], "network")
        self.assertEqual(classify_connection_type("WSD-1234-5678")[0], "network")
        self.assertEqual(classify_connection_type(r"\\print-server\xerox")[0], "shared_network")
        self.assertEqual(classify_connection_type("BTH001")[0], "bluetooth")
        self.assertEqual(classify_connection_type("PORTPROMPT:", "Microsoft Print to PDF", "Microsoft Print To PDF")[0], "virtual")
        self.assertEqual(classify_connection_type("nul:")[0], "virtual")
        self.assertEqual(classify_connection_type("LEGACY_CUSTOM_PORT")[0], "unknown")

    def test_display_status_mapping(self) -> None:
        self.assertEqual(decode_display_status("online", []), "Ready")
        self.assertEqual(decode_display_status("offline", ["offline"]), "Offline")
        self.assertEqual(decode_display_status("error", ["paused"]), "Paused")
        self.assertEqual(decode_display_status("error", ["paper_jam"]), "Error")
        self.assertEqual(decode_display_status("busy", ["printing"]), "Busy")
        st, flags = decode_printer_status(PRINTER_STATUS_PAUSED)
        self.assertEqual(decode_display_status(st, flags), "Paused")

    def test_unknown_capability_emits_honest_warning(self) -> None:
        unknown_caps_printer = PrinterInfo(
            name="Older Xerox USB",
            driver_name="Xerox Universal PCL",
            port_name="USB002",
            connection_type="usb",
            connection_label="USB",
            connection_status="online",
            display_status="Ready",
            status_flags=[],
            queued_jobs=0,
            capabilities=PrinterCapabilities(None, None, "powershell_inspection_only"),
            is_usb_priority=True,
        )
        warnings = build_capability_warnings(
            unknown_caps_printer,
            PrintJobSpec("XP-000010", "colour", "double", 1, "1", 1),
        )
        # Honest warnings for unknown colour, duplex, AND A4 paper support
        self.assertEqual(len(warnings), 3)
        bw_warnings = build_capability_warnings(
            unknown_caps_printer,
            PrintJobSpec("XP-000011", "black_white", "single", 1, "1", 1),
        )
        self.assertEqual(len(bw_warnings), 1)
        self.assertTrue("a4" in bw_warnings[0].lower())

    def test_persist_selected_printer_preserves_other_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "agent_config.json"
            cfg.write_text('{"agent_gateway_url": "https://example.supabase.co/functions/v1/agent-gateway", "poll_interval_seconds": 7}\n', encoding="utf-8")
            _persist_selected_printer(cfg, "Xerox WorkCentre 3225 (USB)")
            saved = cfg.read_text(encoding="utf-8")
            self.assertIn("Xerox WorkCentre 3225 (USB)", saved)
            self.assertIn('"poll_interval_seconds": 7', saved)


class SimulatedVirtualPrinterTests(unittest.TestCase):
    def test_virtual_printer_blocked_when_not_opted_in(self) -> None:
        pdf_printer = PrinterInfo(
            name="Microsoft Print to PDF",
            driver_name="Microsoft Print To PDF",
            port_name="PORTPROMPT:",
            connection_type="virtual",
            connection_label="Virtual / File Printer",
            connection_status="online",
            display_status="Ready",
            status_flags=["normal"],
            queued_jobs=0,
            capabilities=PrinterCapabilities(None, None, "powershell_inspection_only"),
        )
        spec = PrintJobSpec("XP-000099", "black_white", "single", 1, "1", 1)
        result = print_pdf_and_track(
            sumatra_path=r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
            pdf_path=Path("sample.pdf"),
            printer=pdf_printer,
            spec=spec,
            allow_virtual_test_printer=False,
        )
        self.assertEqual(result.outcome, "failed")
        self.assertTrue(result.is_simulated)
        self.assertIn("[SIMULATED PRINTING]", result.windows_printer_name)
        self.assertIn("allow_virtual_test_printer", result.error_message or "")

    def test_simulated_label_is_idempotent(self) -> None:
        labeled = format_simulated_printer_label("Microsoft Print to PDF")
        self.assertEqual(labeled, "Microsoft Print to PDF [SIMULATED PRINTING]")
        self.assertEqual(format_simulated_printer_label(labeled), labeled)

    def test_expected_output_page_calculation(self) -> None:
        selected, total, err = calculate_expected_output_pages(5, "1-3, 5", 2)
        self.assertIsNone(err)
        self.assertEqual(selected, 4)
        self.assertEqual(total, 8)

    def test_verify_simulated_output_always_marks_not_physical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.pdf"
            bad.write_bytes(b"not a pdf")
            res = verify_simulated_output_pdf(bad, source_page_count=2, page_range="all", copies=2)
            self.assertEqual(res.printing_mode, "SIMULATED PRINTING")
            self.assertFalse(res.physical_xerox_printed)
            self.assertFalse(res.valid_pdf)
            self.assertFalse(res.pages_match)

    def test_portprompt_virtual_printer_generates_verified_pdf_without_dialog(self) -> None:
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            src_pdf = Path(tmp) / "source.pdf"
            out_dir = Path(tmp) / "out"
            writer = PdfWriter()
            for _ in range(4):
                writer.add_blank_page(width=595, height=842)
            with src_pdf.open("wb") as handle:
                writer.write(handle)

            pdf_printer = PrinterInfo(
                name="Microsoft Print to PDF",
                driver_name="Microsoft Print To PDF",
                port_name="PORTPROMPT:",
                connection_type="virtual",
                connection_label="Virtual / File Printer",
                connection_status="online",
                display_status="Ready",
                status_flags=[],
                queued_jobs=0,
                capabilities=PrinterCapabilities(True, False, "win32_device_capabilities"),
            )
            spec = PrintJobSpec("XP-TEST-01", "black_white", "single", 2, "1-2, 4", 4)
            result = print_pdf_and_track(
                sumatra_path=r"C:\nonexistent\SumatraPDF.exe",
                pdf_path=src_pdf,
                printer=pdf_printer,
                spec=spec,
                allow_virtual_test_printer=True,
                test_output_dir=out_dir,
            )
            self.assertEqual(result.outcome, "completed")
            self.assertTrue(result.is_simulated)
            self.assertFalse(result.outcome_uncertain)
            self.assertEqual(result.simulated_output_pages, 6)
            self.assertIn("[SIMULATED PRINTING]", result.windows_printer_name)
            self.assertTrue((out_dir / "XP-TEST-01.pdf").exists())


class StatusStoreTests(unittest.TestCase):
    def test_status_roundtrip_and_log_inference(self) -> None:
        from agent_one.status_store import (
            AgentRuntimeStatus,
            infer_last_job_from_logs,
            read_runtime_status,
            write_runtime_status,
        )

        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            write_runtime_status(
                log_dir,
                AgentRuntimeStatus(
                    state="running",
                    pid=1234,
                    supabase_connected=True,
                    printer_name="Microsoft Print to PDF",
                    pending_orders_count=0,
                ),
            )
            loaded = read_runtime_status(log_dir)
            self.assertEqual(loaded["state"], "running")
            self.assertEqual(loaded["pid"], 1234)
            self.assertTrue(loaded["supabase_connected"])
            self.assertIsNotNone(loaded["updated_at"])

            active, last_err = infer_last_job_from_logs([
                "2026-12-23 14:30:12 | INFO    | agent_one | Claimed order=XP-000006 queue=#5 (pages=4, mode=black_white, sides=single, copies=1, range=1-4)",
            ])
            self.assertIsNotNone(active)
            self.assertEqual(active["order_number"], "XP-000006")
            self.assertIsNone(last_err)

            active2, last_err2 = infer_last_job_from_logs([
                "2026-12-23 14:30:12 | INFO    | agent_one | Claimed order=XP-000006 queue=#5 (pages=4, mode=black_white, sides=single, copies=1, range=1-4)",
                "2026-12-23 14:30:38 | ERROR   | agent_one | Failed order=XP-000006 reason=test",
            ])
            self.assertIsNone(active2)
            self.assertIn("Failed order=XP-000006", last_err2 or "")


class Phase7CompatibilityTests(unittest.TestCase):
    def test_max_copies_guard_prevents_silent_truncation(self) -> None:
        legacy_usb = PrinterInfo(
            name="Xerox WorkCentre Legacy",
            driver_name="Xerox Global Print Driver PCL6",
            port_name="USB001",
            connection_type="usb",
            connection_label="USB",
            connection_status="online",
            display_status="Ready",
            status_flags=[],
            queued_jobs=0,
            capabilities=PrinterCapabilities(
                supports_color=False,
                supports_duplex=False,
                source="win32_device_capabilities",
                max_copies=1,
                supports_collate=False,
                supports_a4=True,
            ),
            is_usb_priority=True,
        )
        err = validate_printer_supports_settings(
            legacy_usb,
            PrintJobSpec("XP-000050", "black_white", "single", 3, "1-2", 2),
        )
        self.assertIsNotNone(err)
        self.assertIn("max_copies=1", err or "")
        self.assertIsNone(
            validate_printer_supports_settings(
                legacy_usb,
                PrintJobSpec("XP-000051", "black_white", "single", 1, "1-2", 2),
            )
        )

    def test_compatibility_report_profiles_and_disclaimer(self) -> None:
        from agent_one.printer_windows import (
            build_compatibility_report,
            classify_compatibility_profile,
        )

        xerox_mono = PrinterInfo(
            name="Xerox WorkCentre 3225",
            driver_name="Xerox WorkCentre PCL6",
            port_name="USB001",
            connection_type="usb",
            connection_label="USB",
            connection_status="online",
            display_status="Ready",
            status_flags=[],
            queued_jobs=0,
            capabilities=PrinterCapabilities(False, False, "win32_device_capabilities", 1, False, True),
            is_usb_priority=True,
        )
        profile, notes = classify_compatibility_profile(xerox_mono)
        self.assertEqual(profile, "basic_bw_simplex")
        self.assertTrue(any("Xerox-family" in n for n in notes))
        self.assertTrue(any("max_copies=1" in n for n in notes))

        bt_printer = PrinterInfo(
            name="Shop BT Printer",
            driver_name="Generic Bluetooth Printer",
            port_name="BTH001",
            connection_type="bluetooth",
            connection_label="Bluetooth (Windows driver)",
            connection_status="offline",
            display_status="Offline",
            status_flags=["offline"],
            queued_jobs=0,
            capabilities=PrinterCapabilities(None, None, "unavailable"),
        )
        report = build_compatibility_report([xerox_mono, bt_printer])
        self.assertEqual(report["total_detected"], 2)
        self.assertEqual(report["physical_printers"], 2)
        self.assertEqual(report["usb_printers"], 1)
        self.assertEqual(report["bluetooth_printers"], 1)
        self.assertFalse(report["hardware_verified"])
        self.assertIn("do not certify physical printer compatibility", report["disclaimer"])


if __name__ == "__main__":
    unittest.main()

