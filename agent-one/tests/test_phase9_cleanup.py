"""Phase 9 Automatic PDF Cleanup & Supabase Storage Management test suite."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

from agent_one.api_client import ClaimedJob
from agent_one.config import AgentConfig
from agent_one.pdf_printer import PrintExecutionResult
from agent_one.printer_windows import PrinterCapabilities, PrinterInfo
from agent_one.service import AgentOneService


def _make_sample_pdf(path: Path, pages: int = 2) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    with path.open("wb") as handle:
        writer.write(handle)


def _make_printer(
    name: str = "Microsoft Print to PDF",
    connection_type: str = "virtual",
    port_name: str = "PORTPROMPT:",
) -> PrinterInfo:
    return PrinterInfo(
        name=name,
        driver_name=name,
        port_name=port_name,
        connection_type=connection_type,
        connection_label="Virtual / File Printer" if connection_type == "virtual" else "USB",
        connection_status="online",
        display_status="Ready",
        status_flags=[],
        queued_jobs=0,
        capabilities=PrinterCapabilities(
            supports_color=True,
            supports_duplex=False,
            max_copies=1,
            supports_collate=False,
            supports_a4=True,
            source="test_fixture",
        ),
    )


class _CleanupSimGatewayClient:
    """In-memory simulation matching Phase 9 SQL + agent-gateway cleanup rules."""

    def __init__(
        self,
        orders: dict[str, dict[str, object]],
        storage_objects: dict[str, bytes],
        jobs: list[ClaimedJob],
    ) -> None:
        self.orders = orders
        self.storage_objects = storage_objects
        self.queue_jobs = list(jobs)
        self.fail_next_delete_with: str | None = None
        self.print_claims_by_order: dict[str, int] = {}
        self.deleted_calls: list[str] = []

    def close(self) -> None:
        pass

    def heartbeat(
        self,
        connection_status: str,
        driver_name: str | None = None,
        capabilities: dict[str, object] | None = None,
    ) -> None:
        pass

    def renew_lease(
        self,
        queue_id: str,
        claim_token: str,
        lease_seconds: int = 180,
    ) -> bool:
        return True

    def claim_next_job(
        self,
        agent_instance_id: str | None = None,
        lease_seconds: int = 180,
    ) -> ClaimedJob | None:
        if not self.queue_jobs:
            return None
        job = self.queue_jobs.pop(0)
        self.print_claims_by_order[job.order_number] = (
            self.print_claims_by_order.get(job.order_number, 0) + 1
        )
        order = self.orders[job.order_id]
        order["order_status"] = "processing"
        order["queue_status"] = "processing"
        return job

    def download_private_pdf(
        self,
        signed_url: str,
        destination: Path,
        max_bytes: int,
    ) -> None:
        path = signed_url.split("path=")[-1]
        data = self.storage_objects[path]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    def _attempt_delete_for_order(self, order_id: str, queue_id: str | None = None) -> dict[str, object]:
        order = self.orders.get(order_id)
        if not order:
            return {"order_id": order_id, "cleanup_status": "skipped", "error": "Order not found."}
        if order["storage_cleanup_status"] == "deleted":
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "deleted",
                "already_deleted": True,
            }
        # Mirror strict Phase 9 SQL + Edge Function safety checks
        if order["order_status"] != "completed" or order["queue_status"] != "completed":
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "skipped",
                "error": "Order is not completed.",
            }
        if order.get("outcome_uncertain") is True:
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "skipped",
                "error": "Outcome is uncertain.",
            }
        if queue_id is not None and order.get("queue_id") != queue_id:
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "skipped",
                "error": "Queue ID mismatch.",
            }

        path = order.get("storage_object_path")
        if not isinstance(path, str) or not path.endswith(".pdf") or ".." in path or "/" not in path:
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "failed",
                "error": "Invalid storage_object_path.",
            }

        # Refuse if shared with any other order
        shared = sum(
            1 for oid, row in self.orders.items() if oid != order_id and row.get("storage_object_path") == path
        )
        if shared > 0:
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "skipped",
                "error": "Path shared with another order.",
            }

        order["storage_cleanup_attempts"] = int(order["storage_cleanup_attempts"]) + 1
        if self.fail_next_delete_with is not None:
            err = self.fail_next_delete_with
            self.fail_next_delete_with = None
            order["storage_cleanup_status"] = "failed"
            order["storage_cleanup_error"] = err
            return {
                "order_id": order_id,
                "order_number": order["order_number"],
                "cleanup_status": "failed",
                "error": err,
            }

        # Delete strictly ONLY this order's verified PDF
        self.deleted_calls.append(path)
        self.storage_objects.pop(path, None)
        order["storage_cleanup_status"] = "deleted"
        order["storage_deleted_object_path"] = path
        order["storage_object_path"] = None
        order["storage_cleanup_error"] = None
        return {
            "order_id": order_id,
            "order_number": order["order_number"],
            "cleanup_status": "deleted",
            "deleted_path": path,
        }

    def report_status(
        self,
        queue_id: str,
        claim_token: str,
        next_status: str,
        failure_reason: str | None = None,
        windows_print_job_id: int | None = None,
        windows_printer_name: str | None = None,
        outcome_uncertain: bool = False,
    ) -> dict[str, object]:
        order = next(o for o in self.orders.values() if o["queue_id"] == queue_id)
        if next_status == "completed" and outcome_uncertain:
            raise ValueError("Cannot complete uncertain job")

        order["order_status"] = next_status
        order["queue_status"] = next_status
        if next_status == "failed":
            order["outcome_uncertain"] = bool(outcome_uncertain)
            order["failure_reason"] = failure_reason
            return {"ok": True, "cleanup": None}

        if next_status == "completed":
            order["outcome_uncertain"] = False
            if order.get("storage_object_path"):
                order["storage_cleanup_status"] = "pending"
            cleanup = self._attempt_delete_for_order(str(order["order_id"]), queue_id)
            return {"ok": True, "cleanup": cleanup}

        return {"ok": True, "cleanup": None}

    def retry_pending_cleanups(
        self,
        limit: int = 5,
        max_attempts: int = 5,
    ) -> list[dict[str, object]]:
        results: list[dict[str, object]] = []
        for oid, order in self.orders.items():
            if len(results) >= limit:
                break
            if (
                order["order_status"] == "completed"
                and order["queue_status"] == "completed"
                and order.get("outcome_uncertain") is not True
                and order.get("storage_object_path") is not None
                and order["storage_cleanup_status"] in ("pending", "failed")
                and int(order["storage_cleanup_attempts"]) < max_attempts
            ):
                results.append(self._attempt_delete_for_order(oid, str(order["queue_id"])))
        return results


class Phase9PdfCleanupTests(unittest.TestCase):
    def _make_config(self, base: Path) -> AgentConfig:
        return AgentConfig(
            agent_gateway_url="https://example.supabase.co/functions/v1/agent-gateway",
            printer_name="Microsoft Print to PDF",
            sumatra_pdf_path=r"C:\nonexistent\SumatraPDF.exe",
            poll_interval_seconds=2.0,
            heartbeat_interval_seconds=30.0,
            temp_dir=base / "temp_jobs",
            log_dir=base / "logs",
            test_output_dir=base / "test_output",
            allow_virtual_test_printer=True,
        )

    def _make_logger(self, name: str) -> logging.Logger:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.addHandler(logging.NullHandler())
        logger.propagate = False
        return logger

    def _make_order_and_job(
        self,
        idx: int,
        order_number: str,
        storage_path: str,
        pages: int = 2,
        copies: int = 1,
        page_range: str = "all",
    ) -> tuple[dict[str, object], ClaimedJob]:
        oid = f"order-{idx}"
        qid = f"queue-{idx}"
        order: dict[str, object] = {
            "order_id": oid,
            "order_number": order_number,
            "queue_id": qid,
            "order_status": "queued",
            "queue_status": "queued",
            "outcome_uncertain": False,
            "storage_object_path": storage_path,
            "storage_deleted_object_path": None,
            "storage_cleanup_status": "not_required",
            "storage_cleanup_attempts": 0,
            "storage_cleanup_error": None,
        }
        job = ClaimedJob(
            queue_id=qid,
            order_id=oid,
            order_number=order_number,
            queue_number=idx,
            claim_token=f"tok-{idx}",
            printer_device_id="dev-1",
            document_name=f"{order_number}.pdf",
            document_page_count=pages,
            print_mode="black_white",
            print_sides="single",
            copies=copies,
            page_range=page_range,
            signed_download_url=f"https://example.local/download?path={storage_path}",
        )
        return order, job

    def test_successful_simulated_print_deletes_only_completed_order_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = base / "sample.pdf"
            _make_sample_pdf(pdf, pages=2)
            pdf_bytes = pdf.read_bytes()

            o1, j1 = self._make_order_and_job(1, "XP-000901", "direct-test/xp-901.pdf", pages=2, copies=2)
            o2, _j2 = self._make_order_and_job(2, "XP-000902", "direct-test/xp-902.pdf", pages=2, copies=1)
            storage = {
                "direct-test/xp-901.pdf": pdf_bytes,
                "direct-test/xp-902.pdf": pdf_bytes,
            }
            client = _CleanupSimGatewayClient(
                {"order-1": o1, "order-2": o2},
                storage,
                [j1],
            )
            service = AgentOneService(self._make_config(base), self._make_logger("p9.ok"))

            with patch("agent_one.service.find_printer", return_value=_make_printer()):
                service._run_iteration(client)

            # Simulated print output PDF verified locally
            out_pdf = PdfReader(str(base / "test_output" / "XP-000901.pdf"))
            self.assertEqual(len(out_pdf.pages), 4)

            # Order 1 metadata kept intact, PDF deleted, audit path preserved
            self.assertEqual(o1["order_status"], "completed")
            self.assertEqual(o1["storage_cleanup_status"], "deleted")
            self.assertIsNone(o1["storage_object_path"])
            self.assertEqual(o1["storage_deleted_object_path"], "direct-test/xp-901.pdf")
            self.assertNotIn("direct-test/xp-901.pdf", storage)

            # Unrelated queued order 2 and its PDF remain completely untouched
            self.assertEqual(o2["order_status"], "queued")
            self.assertEqual(o2["storage_cleanup_status"], "not_required")
            self.assertIn("direct-test/xp-902.pdf", storage)
            self.assertEqual(client.deleted_calls, ["direct-test/xp-901.pdf"])

            events = [
                json.loads(line)["event"]
                for line in (base / "logs" / "agent_events.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertIn("pdf_cleanup_deleted", events)

    def test_failed_print_preserves_pdf_in_storage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            o1, j1 = self._make_order_and_job(1, "XP-000903", "direct-test/xp-903.pdf", pages=2)
            storage = {"direct-test/xp-903.pdf": b"CORRUPTED_NOT_A_PDF"}
            client = _CleanupSimGatewayClient({"order-1": o1}, storage, [j1])
            service = AgentOneService(self._make_config(base), self._make_logger("p9.fail"))

            with patch("agent_one.service.find_printer", return_value=_make_printer()):
                service._run_iteration(client)

            self.assertEqual(o1["order_status"], "failed")
            self.assertEqual(o1["storage_cleanup_status"], "not_required")
            self.assertIn("direct-test/xp-903.pdf", storage)
            self.assertEqual(client.deleted_calls, [])

    def test_uncertain_print_preserves_pdf_in_storage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = base / "sample.pdf"
            _make_sample_pdf(pdf, pages=2)
            o1, j1 = self._make_order_and_job(1, "XP-000904", "direct-test/xp-904.pdf", pages=2)
            storage = {"direct-test/xp-904.pdf": pdf.read_bytes()}
            client = _CleanupSimGatewayClient({"order-1": o1}, storage, [j1])
            service = AgentOneService(self._make_config(base), self._make_logger("p9.uncertain"))

            uncertain_result = PrintExecutionResult(
                outcome="failed",
                windows_print_job_id=None,
                windows_printer_name="Xerox Shop USB",
                outcome_uncertain=True,
                error_message="Spooler outcome uncertain after submission.",
            )
            with (
                patch("agent_one.service.find_printer", return_value=_make_printer("Xerox Shop USB", "usb", "USB001")),
                patch("agent_one.service.print_pdf_and_track", return_value=uncertain_result),
            ):
                service._run_iteration(client)

            self.assertEqual(o1["order_status"], "failed")
            self.assertTrue(o1["outcome_uncertain"])
            self.assertEqual(o1["storage_cleanup_status"], "not_required")
            self.assertIn("direct-test/xp-904.pdf", storage)
            self.assertEqual(client.deleted_calls, [])

    def test_deletion_failure_keeps_order_completed_and_retry_deletes_without_reprinting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = base / "sample.pdf"
            _make_sample_pdf(pdf, pages=1)
            pdf_bytes = pdf.read_bytes()

            o1, j1 = self._make_order_and_job(1, "XP-000905", "direct-test/xp-905.pdf", pages=1)
            o2, _j2 = self._make_order_and_job(2, "XP-000906", "direct-test/xp-906.pdf", pages=1)
            storage = {
                "direct-test/xp-905.pdf": pdf_bytes,
                "direct-test/xp-906.pdf": pdf_bytes,
            }
            client = _CleanupSimGatewayClient(
                {"order-1": o1, "order-2": o2},
                storage,
                [j1],
            )
            client.fail_next_delete_with = "Temporary Storage 503 error"
            service = AgentOneService(self._make_config(base), self._make_logger("p9.retry"))

            with patch("agent_one.service.find_printer", return_value=_make_printer()):
                # Cycle 1: prints successfully, deletion fails
                service._run_iteration(client)
                self.assertEqual(o1["order_status"], "completed")
                self.assertEqual(o1["queue_status"], "completed")
                self.assertEqual(o1["storage_cleanup_status"], "failed")
                self.assertEqual(o1["storage_cleanup_error"], "Temporary Storage 503 error")
                self.assertIn("direct-test/xp-905.pdf", storage)
                self.assertEqual(client.print_claims_by_order["XP-000905"], 1)

                # Cycle 2: idle poll triggers cleanup retry ONLY (never re-prints!)
                service._last_cleanup_retry = 0.0
                service._run_iteration(client)

            self.assertEqual(o1["order_status"], "completed")
            self.assertEqual(o1["storage_cleanup_status"], "deleted")
            self.assertEqual(o1["storage_cleanup_attempts"], 2)
            self.assertEqual(o1["storage_deleted_object_path"], "direct-test/xp-905.pdf")
            self.assertNotIn("direct-test/xp-905.pdf", storage)
            # Crucially: printed EXACTLY ONCE!
            self.assertEqual(client.print_claims_by_order["XP-000905"], 1)
            # Unrelated order 2 PDF still intact
            self.assertIn("direct-test/xp-906.pdf", storage)

            events = [
                json.loads(line)["event"]
                for line in (base / "logs" / "agent_events.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertIn("pdf_cleanup_failed", events)
            self.assertIn("pdf_cleanup_deleted", events)

    def test_phase9_sql_and_edge_function_static_safety(self) -> None:
        root = Path(__file__).resolve().parents[2]
        sql = (
            root / "supabase" / "migrations" / "202612230008_phase9_pdf_cleanup.sql"
        ).read_text(encoding="utf-8")
        gw = (
            root / "supabase" / "functions" / "agent-gateway" / "index.ts"
        ).read_text(encoding="utf-8")

        # SQL safety assertions
        self.assertEqual(sql.count("$$") % 2, 0)
        self.assertIn("CREATE TYPE public.storage_cleanup_status AS ENUM", sql)
        self.assertIn("chk_cleanup_only_on_completed", sql)
        self.assertIn("storage_deleted_object_path", sql)
        self.assertIn("shared_path_count", sql)
        for fn in (
            "transition_print_job_status(uuid, public.queue_status, uuid, text, integer, text, boolean)",
            "get_verified_cleanup_target(uuid, uuid)",
            "list_pending_pdf_cleanups(integer, integer)",
            "record_pdf_cleanup_result(uuid, boolean, text, text)",
        ):
            self.assertIn(
                f"REVOKE ALL ON FUNCTION public.{fn} FROM PUBLIC, anon, authenticated;",
                sql,
            )
            self.assertIn(f"GRANT EXECUTE ON FUNCTION public.{fn} TO service_role;", sql)

        # Edge Function safety assertions
        self.assertIn("validateStoragePathForSingleFile", gw)
        self.assertIn(".remove([objectPath])", gw)
        self.assertIn("target.order_status !== 'completed'", gw)
        self.assertIn("target.queue_status !== 'completed'", gw)
        self.assertIn("target.outcome_uncertain === true", gw)
        self.assertIn("action === 'cleanup_pending'", gw)
        self.assertIn("action === 'cleanup_order'", gw)


if __name__ == "__main__":
    unittest.main()

