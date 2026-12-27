"""Regression tests for Printing Pipeline Audit Fixes:
  1. Explicit A4 paper handling & warnings (supports_a4 = True / False / None)
  2. Explicit collation for multi-copy jobs (single-copy unchanged, no double-copy bug)
  3. Portrait (duplex) vs landscape (duplexshort) duplex orientation + /Rotate handling
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

from agent_one.pdf_printer import (
    PrintJobSpec,
    build_capability_warnings,
    build_sumatra_print_settings,
    detect_pdf_is_landscape,
    print_pdf_and_track,
)
from agent_one.printer_windows import PrinterCapabilities, PrinterInfo, SpoolJobInfo


def _make_pdf(path: Path, width: float, height: float, pages: int = 3, rotate: int = 0) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=width, height=height)
        if rotate:
            page.rotate(rotate)
    with path.open("wb") as handle:
        writer.write(handle)


def _printer(
    supports_a4: bool | None = True,
    supports_collate: bool | None = True,
    supports_duplex: bool | None = True,
) -> PrinterInfo:
    return PrinterInfo(
        name="Xerox WorkCentre 3345",
        driver_name="Xerox Global Print Driver PCL6",
        port_name="USB001",
        connection_type="usb",
        connection_label="USB",
        connection_status="online",
        display_status="Ready",
        status_flags=[],
        queued_jobs=0,
        capabilities=PrinterCapabilities(
            supports_color=True,
            supports_duplex=supports_duplex,
            max_copies=999,
            supports_collate=supports_collate,
            supports_a4=supports_a4,
            source="win32_device_capabilities",
        ),
        is_usb_priority=True,
    )


class PrintingAuditFixesTests(unittest.TestCase):
    # ── 1. A4 Paper Handling (True / False / None) ──────────────────────────
    def test_a4_supported_true_adds_paper_a4_without_warning(self) -> None:
        spec = PrintJobSpec("XP-A4-T", "black_white", "single", 1, "1-3", 3)
        settings, warnings = build_sumatra_print_settings(spec, supports_a4=True)
        self.assertEqual(settings, "fit,monochrome,simplex,1x,1-3,paper=A4")
        self.assertFalse(any("a4" in w.lower() for w in warnings))
        cap_warnings = build_capability_warnings(_printer(supports_a4=True), spec)
        self.assertFalse(any("a4" in w.lower() for w in cap_warnings))

    def test_a4_supported_false_omits_paper_a4_and_warns(self) -> None:
        spec = PrintJobSpec("XP-A4-F", "black_white", "single", 1, "1-3", 3)
        settings, warnings = build_sumatra_print_settings(spec, supports_a4=False)
        self.assertEqual(settings, "fit,monochrome,simplex,1x,1-3")
        self.assertTrue(any("a4" in w.lower() for w in warnings))
        cap_warnings = build_capability_warnings(_printer(supports_a4=False), spec)
        self.assertTrue(any("a4" in w.lower() for w in cap_warnings))

    def test_a4_supported_unknown_omits_paper_a4_and_warns(self) -> None:
        spec = PrintJobSpec("XP-A4-N", "black_white", "single", 1, "1-3", 3)
        settings, warnings = build_sumatra_print_settings(spec, supports_a4=None)
        self.assertEqual(settings, "fit,monochrome,simplex,1x,1-3")
        self.assertTrue(any("a4" in w.lower() for w in warnings))
        cap_warnings = build_capability_warnings(_printer(supports_a4=None), spec)
        self.assertTrue(any("a4" in w.lower() for w in cap_warnings))

    # ── 2. Collation & Multi-Copy (3 pages × 2 copies, zero double-copy) ────
    def test_three_pages_two_copies_collated_when_supported(self) -> None:
        spec = PrintJobSpec("XP-COL-1", "black_white", "single", 2, "1-3", 3)
        settings, warnings = build_sumatra_print_settings(
            spec, supports_a4=True, supports_collate=True
        )
        self.assertEqual(settings, "fit,monochrome,simplex,2x,1-3,paper=A4,collate")
        self.assertEqual(warnings, [])

    def test_single_copy_never_requests_collate(self) -> None:
        spec = PrintJobSpec("XP-COL-SINGLE", "black_white", "single", 1, "1-3", 3)
        settings, warnings = build_sumatra_print_settings(
            spec, supports_a4=True, supports_collate=True
        )
        self.assertEqual(settings, "fit,monochrome,simplex,1x,1-3,paper=A4")
        self.assertNotIn("collate", settings)
        self.assertEqual(warnings, [])

    def test_multi_copy_collate_false_and_unknown_warn_safely(self) -> None:
        spec = PrintJobSpec("XP-COL-2", "black_white", "single", 2, "1-3", 3)

        settings_f, warn_f = build_sumatra_print_settings(
            spec, supports_a4=True, supports_collate=False
        )
        self.assertNotIn("collate", settings_f)
        self.assertTrue(any("collat" in w.lower() for w in warn_f))
        self.assertTrue(
            any("collat" in w.lower() for w in build_capability_warnings(_printer(supports_collate=False), spec))
        )

        settings_u, warn_u = build_sumatra_print_settings(
            spec, supports_a4=True, supports_collate=None
        )
        self.assertNotIn("collate", settings_u)
        self.assertTrue(any("collat" in w.lower() for w in warn_u))
        self.assertTrue(
            any("collat" in w.lower() for w in build_capability_warnings(_printer(supports_collate=None), spec))
        )

    def test_physical_print_never_duplicates_pdf_pages_for_copies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "three_pages.pdf"
            _make_pdf(pdf, width=595, height=842, pages=3)
            spec = PrintJobSpec("XP-NODUP", "black_white", "single", 2, "1-3", 3)
            spool_job = SpoolJobInfo(101, "XP-NODUP", 0x10, ["printing"], 3, 0)

            with (
                patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Running"),
                patch("agent_one.pdf_printer.list_spooler_jobs", side_effect=[[], [spool_job], [spool_job], []]),
                patch("agent_one.pdf_printer.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as mock_run,
            ):
                res = print_pdf_and_track(
                    sumatra_path=str(fake_sumatra),
                    pdf_path=pdf,
                    printer=_printer(),
                    spec=spec,
                    spool_poll_interval=0.01,
                    spool_timeout=5.0,
                )

            self.assertEqual(res.outcome, "completed")
            # Source PDF still has strictly 3 pages (never cloned to 6)
            self.assertEqual(len(PdfReader(str(pdf)).pages), 3)
            cmd = mock_run.call_args[0][0]
            self.assertIn("fit,monochrome,simplex,2x,1-3,paper=A4,collate", cmd)

    # ── 3. Portrait vs Landscape Duplex ─────────────────────────────────────
    def test_orientation_detection_handles_normal_and_rotated_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            portrait = Path(tmp) / "portrait.pdf"
            landscape = Path(tmp) / "landscape.pdf"
            rotated = Path(tmp) / "rotated_90.pdf"
            _make_pdf(portrait, width=595, height=842, pages=2)
            _make_pdf(landscape, width=720, height=540, pages=2)
            _make_pdf(rotated, width=595, height=842, pages=2, rotate=90)

            self.assertFalse(detect_pdf_is_landscape(portrait, [1, 2]))
            self.assertTrue(detect_pdf_is_landscape(landscape, [1, 2]))
            self.assertTrue(detect_pdf_is_landscape(rotated, [1, 2]))

    def test_duplex_uses_long_edge_for_portrait_and_short_edge_for_landscape(self) -> None:
        spec = PrintJobSpec("XP-DUP-1", "colour", "double", 2, "1-2", 2)
        p_settings, _ = build_sumatra_print_settings(
            spec, supports_a4=True, supports_collate=True, is_landscape=False
        )
        l_settings, _ = build_sumatra_print_settings(
            spec, supports_a4=True, supports_collate=True, is_landscape=True
        )
        self.assertEqual(p_settings, "fit,color,duplex,2x,1-2,paper=A4,collate")
        self.assertEqual(l_settings, "fit,color,duplexshort,2x,1-2,paper=A4,collate")

        simplex_spec = PrintJobSpec("XP-SIM-L", "colour", "single", 1, "1-2", 2)
        s_settings, _ = build_sumatra_print_settings(
            simplex_spec, supports_a4=True, supports_collate=True, is_landscape=True
        )
        self.assertEqual(s_settings, "fit,color,simplex,1x,1-2,paper=A4")

    def test_end_to_end_command_uses_duplexshort_for_landscape_slides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "slides.pdf"
            _make_pdf(pdf, width=720, height=540, pages=2)
            spec = PrintJobSpec("XP-SLIDE", "colour", "double", 2, "1-2", 2)
            spool_job = SpoolJobInfo(102, "XP-SLIDE", 0x10, ["printing"], 2, 0)

            with (
                patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Running"),
                patch("agent_one.pdf_printer.list_spooler_jobs", side_effect=[[], [spool_job], [spool_job], []]),
                patch("agent_one.pdf_printer.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as mock_run,
            ):
                res = print_pdf_and_track(
                    sumatra_path=str(fake_sumatra),
                    pdf_path=pdf,
                    printer=_printer(),
                    spec=spec,
                    spool_poll_interval=0.01,
                    spool_timeout=5.0,
                )

            self.assertEqual(res.outcome, "completed")
            cmd = mock_run.call_args[0][0]
            self.assertIn("fit,color,duplexshort,2x,1-2,paper=A4,collate", cmd)


if __name__ == "__main__":
    unittest.main()
