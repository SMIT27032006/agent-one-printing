"""Comprehensive reliability audit regression tests for Agent One."""

from __future__ import annotations

import logging
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx
from pypdf import PdfWriter

from agent_one.api_client import AgentAuthError, AgentGatewayClient, ClaimedJob
from agent_one.config import AgentConfig
from agent_one.document_converter import (
    check_sufficient_disk_space,
    convert_office_to_pdf,
)
from agent_one.error_catalog import ERROR_CATALOG, classify_printer_reason, get_error_info
from agent_one.pdf_printer import PrintJobSpec, print_pdf_and_track
from agent_one.printer_windows import PrinterCapabilities, PrinterInfo
from agent_one.service import AgentOneService


def _make_pdf(path: Path, pages: int = 1) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with path.open("wb") as handle:
        writer.write(handle)


def _xerox() -> PrinterInfo:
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
        capabilities=PrinterCapabilities(True, True, "win32_device_capabilities", 999, True, True),
        is_usb_priority=True,
    )


class ReliabilityAuditTests(unittest.TestCase):
    # 1. Error catalog completeness & classification
    def test_error_catalog_codes_have_actions_and_states(self) -> None:
        required_codes = (
            "AO_PRN_NOT_FOUND",
            "AO_PRN_OFFLINE",
            "AO_PRN_VIRTUAL_BLOCKED",
            "AO_PRN_AMBIGUOUS",
            "AO_PRN_ACCESS_DENIED",
            "AO_SPOOLER_STOPPED",
            "AO_SUMATRA_MISSING",
            "AO_CONV_LIBREOFFICE_MISSING",
            "AO_CONV_FAILED",
            "AO_DISK_LOW",
            "AO_NET_LOST",
            "AO_AUTH_INVALID",
            "AO_DUPLICATE_BLOCKED",
            "AO_PRINT_UNCERTAIN",
        )
        for code in required_codes:
            info = get_error_info(code)
            self.assertEqual(info.code, code)
            self.assertTrue(info.operator_state)
            self.assertTrue(info.summary)
            self.assertTrue(info.action)

        self.assertEqual(classify_printer_reason("Access is denied to queue").code, "AO_PRN_ACCESS_DENIED")
        self.assertEqual(classify_printer_reason("Multiple Xerox printers detected").code, "AO_PRN_AMBIGUOUS")
        self.assertEqual(classify_printer_reason("Production mode refuses virtual printer").code, "AO_PRN_VIRTUAL_BLOCKED")
        self.assertEqual(classify_printer_reason("Configured printer is currently Offline").code, "AO_PRN_OFFLINE")
        self.assertEqual(classify_printer_reason("Configured Windows printer not detected").code, "AO_PRN_NOT_FOUND")

    # 2. Disk space check blocks unsafe downloads cleanly
    def test_disk_space_check_rejects_low_free_space(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_usage = MagicMock(free=20 * 1024 * 1024)  # 20 MB < 100 MB
            with patch("agent_one.document_converter.shutil.disk_usage", return_value=fake_usage):
                ok, free, msg = check_sufficient_disk_space(Path(tmp))
            self.assertFalse(ok)
            self.assertEqual(free, 20 * 1024 * 1024)
            self.assertIn("low disk space", (msg or "").lower())

    def test_service_fails_safely_on_low_disk_without_uncertain_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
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
            logger = logging.getLogger("rel.disk")
            logger.handlers.clear()
            logger.addHandler(logging.NullHandler())
            logger.propagate = False
            service = AgentOneService(cfg, logger)

            reports: list[dict] = []

            class _FakeClient:
                def report_status(self, **kw):
                    reports.append(kw)
                    return {"ok": True}

                def renew_lease(self, *_a, **_kw):
                    return True

            job = ClaimedJob(
                "q-disk-1", "o-disk-1", "XP-9001", 1, "tok", "dev-1",
                "big.pdf", 2, "black_white", "single", 1, "1-2", "https://example.local/big.pdf",
            )
            with (
                patch("agent_one.service.find_printer", return_value=_xerox()),
                patch("agent_one.service.check_sufficient_disk_space", return_value=(False, 5_000_000, "Low disk space.")),
            ):
                service._process_claimed_job(_FakeClient(), job)

            self.assertEqual(reports[-1]["next_status"], "failed")
            self.assertFalse(reports[-1]["outcome_uncertain"])
            self.assertEqual(service._status.error_code, "AO_DISK_LOW")

    # 3. API client auth error (401/403) & safe transient retry (never retries claim!)
    def test_api_client_raises_auth_error_on_401_and_retries_transient_heartbeat(self) -> None:
        client = AgentGatewayClient("https://example.supabase.co/functions/v1/agent-gateway", "tok_" + "a" * 30)
        try:
            unauth_resp = httpx.Response(401, json={"error": "invalid token"})
            with patch.object(client._client, "post", return_value=unauth_resp) as mock_post:
                with self.assertRaises(AgentAuthError):
                    client.health()
                self.assertEqual(mock_post.call_count, 1)  # never retries 401

            ok_resp = httpx.Response(
                200,
                json={"ok": True},
                request=httpx.Request("POST", "https://example.supabase.co/functions/v1/agent-gateway"),
            )
            with (
                patch.object(client._client, "post", side_effect=[httpx.ReadTimeout("timeout"), ok_resp]) as mock_post,
                patch("agent_one.api_client.time.sleep"),
            ):
                client.heartbeat("online")
                self.assertEqual(mock_post.call_count, 2)  # retries idempotent heartbeat

            with patch.object(client._client, "post", side_effect=httpx.ReadTimeout("timeout")) as mock_post:
                with self.assertRaises(httpx.ReadTimeout):
                    client.claim_next_job()
                self.assertEqual(mock_post.call_count, 1)  # NEVER blind-retries claim!
        finally:
            client.close()

    # 4. Printer access denied before submit -> failed, NOT uncertain
    def test_spooler_access_denied_before_submit_is_not_uncertain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "doc.pdf"
            _make_pdf(pdf, pages=1)
            spec = PrintJobSpec("XP-9002", "black_white", "single", 1, "1", 1)

            with (
                patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Running"),
                patch("agent_one.pdf_printer.list_spooler_jobs", side_effect=PermissionError("Access is denied")),
            ):
                res = print_pdf_and_track(
                    sumatra_path=str(fake_sumatra),
                    pdf_path=pdf,
                    printer=_xerox(),
                    spec=spec,
                )
            self.assertEqual(res.outcome, "failed")
            self.assertFalse(res.outcome_uncertain)
            self.assertIn("denied access", (res.error_message or "").lower())

    # 5. SumatraPDF permission error handling
    def test_sumatra_permission_error_fails_cleanly_without_uncertain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_sumatra = Path(tmp) / "SumatraPDF.exe"
            fake_sumatra.write_bytes(b"MZ")
            pdf = Path(tmp) / "doc.pdf"
            _make_pdf(pdf, pages=1)
            spec = PrintJobSpec("XP-9003", "black_white", "single", 1, "1", 1)

            with (
                patch("agent_one.pdf_printer.check_spooler_service_status", return_value="Running"),
                patch("agent_one.pdf_printer.list_spooler_jobs", return_value=[]),
                patch("agent_one.pdf_printer.subprocess.run", side_effect=PermissionError("blocked by AV")),
            ):
                res = print_pdf_and_track(str(fake_sumatra), pdf, _xerox(), spec)
            self.assertEqual(res.outcome, "failed")
            self.assertFalse(res.outcome_uncertain)
            self.assertIn("permission denied", (res.error_message or "").lower())

    # 6. Broken LibreOffice binary & timeout cleanup
    def test_libreoffice_broken_binary_and_timeout_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            src = work / "test.docx"
            out = work / "out.pdf"
            src.write_bytes(b"PK\x03\x04dummy")

            with (
                patch("agent_one.document_converter.find_libreoffice", return_value=r"C:\Broken\soffice.exe"),
                patch("agent_one.document_converter.subprocess.run", side_effect=OSError("bad image")),
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    convert_office_to_pdf(src, out, work)
            self.assertIn("broken", str(ctx.exception).lower())
            self.assertEqual(list(work.glob("lo_*")), [])

            with (
                patch("agent_one.document_converter.find_libreoffice", return_value=r"C:\Fake\soffice.exe"),
                patch("agent_one.document_converter.subprocess.run", side_effect=subprocess.TimeoutExpired("soffice", 5)),
            ):
                with self.assertRaises(RuntimeError) as ctx2:
                    convert_office_to_pdf(src, out, work, timeout_seconds=5)
            self.assertIn("timed out", str(ctx2.exception).lower())
            self.assertEqual(list(work.glob("lo_*")), [])


if __name__ == "__main__":
    unittest.main()
