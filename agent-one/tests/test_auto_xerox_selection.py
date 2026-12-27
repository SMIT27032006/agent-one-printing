"""Tests for plug-and-play automatic Xerox printer discovery, selection, pause & recovery."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_one.config import AgentConfig
from agent_one.printer_windows import (
    PrinterCapabilities,
    PrinterInfo,
    auto_select_xerox_printer,
    is_suitable_physical_printer,
)
from agent_one.service import AgentOneService


def _mk_printer(
    name: str,
    driver: str = "Generic PCL6 Driver",
    port: str = "USB001",
    conn_type: str = "usb",
    conn_label: str = "USB",
    conn_status: str = "online",
    display_status: str = "Ready",
) -> PrinterInfo:
    return PrinterInfo(
        name=name,
        driver_name=driver,
        port_name=port,
        connection_type=conn_type,
        connection_label=conn_label,
        connection_status=conn_status,
        display_status=display_status,
        status_flags=[],
        queued_jobs=0,
        capabilities=PrinterCapabilities(
            supports_color=True,
            supports_duplex=True,
            max_copies=99,
            supports_collate=True,
            supports_a4=True,
            source="win32_device_capabilities",
        ),
    )


def _virtual_list() -> list[PrinterInfo]:
    return [
        _mk_printer("Microsoft Print to PDF", "Microsoft Print To PDF", "PORTPROMPT:", "virtual", "Virtual / File Printer"),
        _mk_printer("OneNote (Desktop)", "Send to Microsoft OneNote 16 Driver", "nul:", "virtual", "Virtual / File Printer"),
        _mk_printer("Microsoft XPS Document Writer", "Microsoft XPS Document Writer v4", "PORTPROMPT:", "virtual", "Virtual / File Printer"),
    ]


class AutoXeroxSelectionTests(unittest.TestCase):
    def test_single_xerox_auto_selected_ignoring_virtual_printers(self) -> None:
        xerox = _mk_printer("Xerox WorkCentre 3345", "Xerox Global Print Driver PCL6")
        printers = _virtual_list() + [xerox]
        res = auto_select_xerox_printer(printers, configured_name="", production_mode=True)
        self.assertEqual(res.status, "auto_selected")
        self.assertTrue(res.auto_selected)
        self.assertEqual(res.printer, xerox)

    def test_matches_xerox_by_driver_name_even_if_printer_name_generic(self) -> None:
        xerox = _mk_printer("Main Shop Counter", "Xerox Global Print Driver PCL6", port="IP_192.168.1.50", conn_type="network", conn_label="Network (Wi-Fi / Ethernet)")
        other = _mk_printer("Receipt Printer", "Generic Text Only", port="USB002")
        res = auto_select_xerox_printer(_virtual_list() + [xerox, other], "", True)
        self.assertEqual(res.status, "auto_selected")
        self.assertEqual(res.printer, xerox)

    def test_multiple_xerox_printers_return_ambiguous(self) -> None:
        x1 = _mk_printer("Xerox B205", "Xerox B205 PCL6", "USB001")
        x2 = _mk_printer("Xerox C235", "Xerox C235 PCL6", "USB002")
        res = auto_select_xerox_printer(_virtual_list() + [x1, x2], "", True)
        self.assertEqual(res.status, "ambiguous")
        self.assertIsNone(res.printer)
        self.assertEqual(len(res.candidates), 2)
        self.assertIn("Xerox B205", res.message)
        self.assertIn("Xerox C235", res.message)

    def test_single_non_xerox_physical_printer_auto_selected(self) -> None:
        hp = _mk_printer("HP LaserJet Pro", "HP Universal Printing PCL 6")
        res = auto_select_xerox_printer(_virtual_list() + [hp], "", True)
        self.assertEqual(res.status, "auto_selected")
        self.assertEqual(res.printer, hp)

    def test_multiple_non_xerox_physical_printers_return_ambiguous(self) -> None:
        p1 = _mk_printer("HP LaserJet", "HP PCL6", "USB001")
        p2 = _mk_printer("Canon MF", "Canon Generic Plus", "USB002")
        res = auto_select_xerox_printer(_virtual_list() + [p1, p2], "", True)
        self.assertEqual(res.status, "ambiguous")
        self.assertIsNone(res.printer)

    def test_virtual_only_pc_returns_none_found_never_picks_pdf_or_onenote(self) -> None:
        res = auto_select_xerox_printer(_virtual_list(), "", True)
        self.assertEqual(res.status, "none_found")
        self.assertIsNone(res.printer)
        self.assertIn("never auto-selected", res.message.lower())

    def test_configured_virtual_printer_rejected_in_production(self) -> None:
        res = auto_select_xerox_printer(_virtual_list(), "Microsoft Print to PDF", True)
        self.assertEqual(res.status, "virtual_rejected")
        self.assertFalse(is_suitable_physical_printer(_virtual_list()[0]))

    def test_service_auto_selects_persists_pauses_offline_and_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_path = base / "agent_config.json"
            cfg_path.write_text(
                json.dumps({
                    "agent_gateway_url": "https://example.supabase.co/functions/v1/agent-gateway",
                    "printer_name": "",
                    "environment": "production",
                }),
                encoding="utf-8",
            )
            cfg = AgentConfig(
                agent_gateway_url="https://example.supabase.co/functions/v1/agent-gateway",
                printer_name="",
                sumatra_pdf_path=r"C:\SumatraPDF.exe",
                environment="production",
                temp_dir=base / "temp_jobs",
                log_dir=base / "logs",
                test_output_dir=base / "test_output",
                backup_dir=base / "backups",
                allow_virtual_test_printer=False,
            )
            logger = logging.getLogger("auto_xerox.test")
            logger.handlers.clear()
            logger.addHandler(logging.NullHandler())
            logger.propagate = False

            service = AgentOneService(cfg, logger, config_path=cfg_path)

            class _FakeClient:
                def __init__(self) -> None:
                    self.heartbeats: list[str] = []
                    self.claims = 0

                def heartbeat(self, connection_status: str, **_kw: object) -> None:
                    self.heartbeats.append(connection_status)

                def claim_next_job(self, **_kw: object):
                    self.claims += 1
                    return None

                def retry_pending_cleanups(self, **_kw: object) -> list[dict[str, object]]:
                    return []

                def export_backup(self) -> dict[str, object]:
                    return {"ok": True, "data": {}}

            client = _FakeClient()
            xerox_offline = _mk_printer(
                "Xerox WorkCentre 3345",
                "Xerox Global Print Driver PCL6",
                conn_status="offline",
                display_status="Offline",
            )
            xerox_ready = _mk_printer(
                "Xerox WorkCentre 3345",
                "Xerox Global Print Driver PCL6",
                conn_status="online",
                display_status="Ready",
            )

            # Cycle 1: unconfigured -> auto-selects Xerox, persists name, sees Offline -> PAUSES claiming!
            with (
                patch("agent_one.service.list_windows_printers", return_value=_virtual_list() + [xerox_offline]),
                patch("agent_one.service.find_printer", return_value=xerox_offline),
            ):
                service._run_iteration(client)

            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["printer_name"], "Xerox WorkCentre 3345")
            self.assertEqual(saved["agent_gateway_url"], "https://example.supabase.co/functions/v1/agent-gateway")
            self.assertEqual(client.claims, 0)  # paused safely — no job lost or duplicated!

            # Cycle 2: Xerox comes back Ready -> AUTOMATICALLY RESUMES claiming!
            service._last_heartbeat = 0.0
            with patch("agent_one.service.find_printer", return_value=xerox_ready):
                service._run_iteration(client)

            self.assertEqual(client.claims, 1)
            self.assertEqual(client.heartbeats[-1], "online")

    def test_service_virtual_only_in_production_pauses_claiming(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = AgentConfig(
                agent_gateway_url="https://example.supabase.co/functions/v1/agent-gateway",
                printer_name="",
                sumatra_pdf_path=r"C:\SumatraPDF.exe",
                environment="production",
                temp_dir=base / "temp_jobs",
                log_dir=base / "logs",
                test_output_dir=base / "test_output",
                backup_dir=base / "backups",
                allow_virtual_test_printer=False,
            )
            logger = logging.getLogger("auto_xerox.virt")
            logger.handlers.clear()
            logger.addHandler(logging.NullHandler())
            logger.propagate = False
            service = AgentOneService(cfg, logger)

            class _FakeClient:
                def __init__(self) -> None:
                    self.claims = 0

                def heartbeat(self, **_kw: object) -> None:
                    pass

                def claim_next_job(self, **_kw: object):
                    self.claims += 1
                    return None

            client = _FakeClient()
            with patch("agent_one.service.list_windows_printers", return_value=_virtual_list()):
                service._run_iteration(client)
            self.assertEqual(client.claims, 0)


if __name__ == "__main__":
    unittest.main()
