"""Phase 8 Reliability & Automatic Order Processing test suite."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import httpx
from pypdf import PdfReader, PdfWriter

from agent_one.api_client import ClaimedJob
from agent_one.config import AgentConfig
from agent_one.logging_utils import record_structured_event
from agent_one.printer_windows import PrinterCapabilities, PrinterInfo
from agent_one.service import (
    AgentOneService,
    acquire_instance_lock,
    cleanup_stale_temp_files,
    load_or_create_instance_id,
    release_instance_lock,
)


def _make_sample_pdf(path: Path, pages: int = 3) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    with path.open("wb") as handle:
        writer.write(handle)


def _make_printer(
    name: str = "Microsoft Print to PDF",
    connection_type: str = "virtual",
    port_name: str = "PORTPROMPT:",
    display_status: str = "Ready",
) -> PrinterInfo:
    conn_status = (
        "online"
        if display_status == "Ready"
        else ("offline" if display_status == "Offline" else "error")
    )
    return PrinterInfo(
        name=name,
        driver_name=name,
        port_name=port_name,
        connection_type=connection_type,
        connection_label="Virtual / File Printer" if connection_type == "virtual" else "USB",
        connection_status=conn_status,
        display_status=display_status,
        status_flags=[] if display_status == "Ready" else [display_status.lower()],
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


class _FakeGatewayClient:
    """Thread-safe in-memory FIFO fake mirroring agent-gateway contract."""

    def __init__(self, jobs: list[ClaimedJob], pdf_bytes_by_url: dict[str, bytes]) -> None:
        self._lock = threading.Lock()
        self._queue = list(jobs)
        self._pdf_bytes_by_url = pdf_bytes_by_url
        self.claimed_by: list[tuple[str, str | None]] = []
        self.lease_renewals: list[tuple[str, str]] = []
        self.status_updates: list[dict[str, object]] = []
        self.heartbeats: list[str] = []
        self.fail_next_claim_with: Exception | None = None
        self.active_job_id: str | None = None

    def close(self) -> None:
        pass

    def heartbeat(
        self,
        connection_status: str,
        driver_name: str | None = None,
        capabilities: dict[str, object] | None = None,
    ) -> None:
        self.heartbeats.append(connection_status)

    def claim_next_job(
        self,
        agent_instance_id: str | None = None,
        lease_seconds: int = 180,
    ) -> ClaimedJob | None:
        if self.fail_next_claim_with is not None:
            exc = self.fail_next_claim_with
            self.fail_next_claim_with = None
            raise exc
        with self._lock:
            if self.active_job_id is not None or not self._queue:
                return None
            # Always pop lowest queue_number first (FIFO)
            self._queue.sort(key=lambda j: j.queue_number)
            job = self._queue.pop(0)
            self.active_job_id = job.queue_id
            self.claimed_by.append((job.order_number, agent_instance_id))
            return job

    def renew_lease(
        self,
        queue_id: str,
        claim_token: str,
        lease_seconds: int = 180,
    ) -> bool:
        self.lease_renewals.append((queue_id, claim_token))
        return True

    def download_private_pdf(
        self,
        signed_url: str,
        destination: Path,
        max_bytes: int,
    ) -> None:
        data = self._pdf_bytes_by_url[signed_url]
        if len(data) > max_bytes:
            raise ValueError("Exceeded max_pdf_bytes")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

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
        with self._lock:
            self.status_updates.append(
                {
                    "queue_id": queue_id,
                    "claim_token": claim_token,
                    "next_status": next_status,
                    "failure_reason": failure_reason,
                    "windows_print_job_id": windows_print_job_id,
                    "windows_printer_name": windows_printer_name,
                    "outcome_uncertain": outcome_uncertain,
                }
            )
            if next_status in ("completed", "failed"):
                self.active_job_id = None
        return {"ok": True, "cleanup": None}

    def retry_pending_cleanups(
        self,
        limit: int = 5,
        max_attempts: int = 5,
    ) -> list[dict[str, object]]:
        return []


class Phase8ReliabilityTests(unittest.TestCase):
    def _make_config(self, base: Path, allow_virtual: bool = True) -> AgentConfig:
        return AgentConfig(
            agent_gateway_url="https://example.supabase.co/functions/v1/agent-gateway",
            printer_name="Microsoft Print to PDF",
            sumatra_pdf_path=r"C:\nonexistent\SumatraPDF.exe",
            poll_interval_seconds=2.0,
            heartbeat_interval_seconds=30.0,
            temp_dir=base / "temp_jobs",
            log_dir=base / "logs",
            test_output_dir=base / "test_output",
            allow_virtual_test_printer=allow_virtual,
        )

    def _make_logger(self, name: str) -> logging.Logger:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.addHandler(logging.NullHandler())
        logger.propagate = False
        return logger

    def _make_job(
        self,
        order_number: str,
        queue_number: int,
        pages: int = 3,
        copies: int = 1,
        page_range: str = "all",
    ) -> ClaimedJob:
        return ClaimedJob(
            queue_id=f"q-{queue_number}",
            order_id=f"o-{queue_number}",
            order_number=order_number,
            queue_number=queue_number,
            claim_token=f"tok-{queue_number}",
            printer_device_id="dev-1",
            document_name=f"{order_number}.pdf",
            document_page_count=pages,
            print_mode="black_white",
            print_sides="single",
            copies=copies,
            page_range=page_range,
            signed_download_url=f"https://example.supabase.co/storage/v1/object/sign/print-docs/{order_number}.pdf?token=secret123",
        )

    def test_automatic_fifo_processing_multiple_orders_with_simulated_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_pdf = base / "sample.pdf"
            _make_sample_pdf(src_pdf, pages=3)
            pdf_bytes = src_pdf.read_bytes()

            # Deliberately insert out of order to verify strict FIFO queue_number ordering
            jobs = [
                self._make_job("XP-000103", 3, pages=3, copies=1, page_range="1"),
                self._make_job("XP-000101", 1, pages=3, copies=2, page_range="1-2"),
                self._make_job("XP-000102", 2, pages=3, copies=1, page_range="all"),
            ]
            client = _FakeGatewayClient(
                jobs,
                {j.signed_download_url: pdf_bytes for j in jobs},
            )
            service = AgentOneService(self._make_config(base), self._make_logger("p8.fifo"))

            with patch("agent_one.service.find_printer", return_value=_make_printer()):
                # Drain burst
                delay1 = service._run_iteration(client)
                delay2 = service._run_iteration(client)
                delay3 = service._run_iteration(client)
                delay_idle = service._run_iteration(client)

            self.assertEqual([o for o, _ in client.claimed_by], ["XP-000101", "XP-000102", "XP-000103"])
            self.assertTrue(all(inst == service.instance_id for _, inst in client.claimed_by))
            self.assertEqual(delay1, 0.2)
            self.assertEqual(delay2, 0.2)
            self.assertEqual(delay3, 0.2)
            self.assertEqual(delay_idle, 2.0)

            # Verify lease renewals occurred before download and before printing (2 per job)
            self.assertEqual(len(client.lease_renewals), 6)

            # Verify real generated simulated output PDFs and exact page counts
            out1 = PdfReader(str(base / "test_output" / "XP-000101.pdf"))
            out2 = PdfReader(str(base / "test_output" / "XP-000102.pdf"))
            out3 = PdfReader(str(base / "test_output" / "XP-000103.pdf"))
            self.assertEqual(len(out1.pages), 4)  # pages 1-2 x 2 copies
            self.assertEqual(len(out2.pages), 3)  # all 3 pages x 1 copy
            self.assertEqual(len(out3.pages), 1)  # page 1 x 1 copy

            completed = [u for u in client.status_updates if u["next_status"] == "completed"]
            self.assertEqual(len(completed), 3)
            self.assertTrue(
                all("[SIMULATED PRINTING]" in str(u["windows_printer_name"]) for u in completed)
            )
            self.assertTrue(all(u["outcome_uncertain"] is False for u in completed))

            # Verify temp PDFs were cleaned up after completion
            self.assertEqual(list((base / "temp_jobs").glob("*.pdf")), [])

            # Verify structured JSONL logs exist and redact signed query tokens
            events_raw = (base / "logs" / "agent_events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("secret123", events_raw)
            events = [json.loads(line) for line in events_raw.splitlines()]
            self.assertEqual(sum(1 for e in events if e["event"] == "job_print_completed"), 3)

    def test_duplicate_claim_prevention_across_two_concurrent_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_pdf = base / "single.pdf"
            _make_sample_pdf(src_pdf, pages=1)
            pdf_bytes = src_pdf.read_bytes()
            job = self._make_job("XP-000201", 1, pages=1, copies=1, page_range="1")
            client = _FakeGatewayClient([job], {job.signed_download_url: pdf_bytes})

            results: list[ClaimedJob | None] = []
            barrier = threading.Barrier(2)

            def worker(inst_id: str) -> None:
                barrier.wait()
                results.append(client.claim_next_job(agent_instance_id=inst_id))

            t1 = threading.Thread(target=worker, args=("agent-pc-a",))
            t2 = threading.Thread(target=worker, args=("agent-pc-b",))
            t1.start()
            t2.start()
            t1.join()
            t2.join()

            claimed = [r for r in results if r is not None]
            self.assertEqual(len(claimed), 1)
            self.assertEqual(len(client.claimed_by), 1)

    def test_printer_unavailable_pauses_claiming_and_resumes_when_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_pdf = base / "sample.pdf"
            _make_sample_pdf(src_pdf, pages=1)
            job = self._make_job("XP-000301", 1, pages=1, copies=1, page_range="1")
            client = _FakeGatewayClient([job], {job.signed_download_url: src_pdf.read_bytes()})
            service = AgentOneService(self._make_config(base), self._make_logger("p8.printer"))

            for bad_printer in (
                None,
                _make_printer(display_status="Offline"),
                _make_printer(display_status="Paused"),
                _make_printer(display_status="Error"),
            ):
                with patch("agent_one.service.find_printer", return_value=bad_printer):
                    service._run_iteration(client)

            # Job must NOT have been claimed or failed while printer was unavailable
            self.assertEqual(client.claimed_by, [])
            self.assertEqual(client.status_updates, [])

            # Once printer becomes Ready, the waiting job processes automatically
            with patch("agent_one.service.find_printer", return_value=_make_printer(display_status="Ready")):
                service._run_iteration(client)

            self.assertEqual([o for o, _ in client.claimed_by], ["XP-000301"])
            self.assertTrue(any(u["next_status"] == "completed" for u in client.status_updates))

    def test_corrupted_pdf_fails_cleanly_without_uncertain_outcome(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            job = self._make_job("XP-000401", 1, pages=2, copies=1, page_range="1-2")
            client = _FakeGatewayClient(
                [job],
                {job.signed_download_url: b"NOT_A_VALID_PDF_CORRUPTED_BYTES"},
            )
            service = AgentOneService(self._make_config(base), self._make_logger("p8.corrupt"))

            with patch("agent_one.service.find_printer", return_value=_make_printer()):
                service._run_iteration(client)

            failures = [u for u in client.status_updates if u["next_status"] == "failed"]
            self.assertEqual(len(failures), 1)
            self.assertFalse(failures[0]["outcome_uncertain"])
            self.assertTrue(bool(failures[0]["failure_reason"]))
            self.assertEqual(list((base / "temp_jobs").glob("*.pdf")), [])

    def test_internet_disconnect_and_reconnect_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_pdf = base / "sample.pdf"
            _make_sample_pdf(src_pdf, pages=1)
            job = self._make_job("XP-000501", 1, pages=1, copies=1, page_range="1")
            client = _FakeGatewayClient([job], {job.signed_download_url: src_pdf.read_bytes()})
            service = AgentOneService(self._make_config(base), self._make_logger("p8.net"))
            client.fail_next_claim_with = httpx.ConnectError("Network unreachable")

            with patch("agent_one.service.find_printer", return_value=_make_printer()):
                with self.assertRaises(httpx.ConnectError):
                    service._run_iteration(client)
                service._was_disconnected = True
                service._status.supabase_connected = False

                # Next iteration reconnects and processes waiting job automatically
                service._run_iteration(client)

            self.assertTrue(service._status.supabase_connected)
            self.assertFalse(service._was_disconnected)
            self.assertEqual([o for o, _ in client.claimed_by], ["XP-000501"])
            events = [
                json.loads(line)["event"]
                for line in (base / "logs" / "agent_events.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertIn("connection_restored", events)

    def test_single_instance_lock_and_stale_recovery_and_temp_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            log_dir = base / "logs"
            temp_dir = base / "temp_jobs"
            temp_dir.mkdir(parents=True)

            # Instance ID persists across restarts
            id1 = load_or_create_instance_id(log_dir)
            id2 = load_or_create_instance_id(log_dir)
            self.assertEqual(id1, id2)

            # Stale lockfile holding non-existent PID is reclaimed automatically
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "agent_one.lock").write_text("999999\n", encoding="ascii")
            acquired, blocker = acquire_instance_lock(log_dir)
            self.assertTrue(acquired)
            self.assertIsNone(blocker)
            self.assertEqual((log_dir / "agent_one.lock").read_text(encoding="ascii").strip(), str(os.getpid()))

            # Release removes own lockfile cleanly
            release_instance_lock(log_dir)
            self.assertFalse((log_dir / "agent_one.lock").exists())

            # Alive PID other than self blocks duplicate instance startup
            (log_dir / "agent_one.lock").write_text("42424\n", encoding="ascii")
            with patch("agent_one.service._is_pid_alive", return_value=True):
                acquired_dup, blocker_dup = acquire_instance_lock(log_dir)
            self.assertFalse(acquired_dup)
            self.assertEqual(blocker_dup, 42424)
            (log_dir / "agent_one.lock").unlink()

            # Stale temp PDFs from crashes are removed on startup
            stale_pdf = temp_dir / "XP-000999_abandoned.pdf"
            stale_pdf.write_bytes(b"%PDF-1.4 stale")
            removed = cleanup_stale_temp_files(temp_dir)
            self.assertEqual(removed, 1)
            self.assertFalse(stale_pdf.exists())

    def test_structured_event_redacts_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            record_structured_event(
                log_dir,
                event="test_redaction",
                detail="Authorization: Bearer super_secret_token_value_123456 url=https://x.supabase.co/storage/v1/object/sign/print-docs/a.pdf?token=abc999",
            )
            raw = (log_dir / "agent_events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("super_secret_token_value_123456", raw)
            self.assertNotIn("abc999", raw)
            self.assertIn("[REDACTED]", raw)
            self.assertIn("[REDACTED_SIGNED_QUERY]", raw)

    def test_phase8_sql_migration_static_safety(self) -> None:
        sql_path = (
            Path(__file__).resolve().parents[2]
            / "supabase"
            / "migrations"
            / "202612230007_phase8_claim_lease_recovery.sql"
        )
        sql = sql_path.read_text(encoding="utf-8")

        # Balanced dollar quoting
        self.assertEqual(sql.count("$$") % 2, 0)
        # Drops old 1-arg signature to prevent PostgREST PGRST203 overload ambiguity
        self.assertIn("DROP FUNCTION IF EXISTS public.claim_next_print_job(uuid);", sql)
        # Never auto-retries jobs whose lease expired while 'printing'
        self.assertIn("IF v_stale.queue_status = 'printing' THEN", sql)
        self.assertIn("outcome_uncertain = true", sql)
        self.assertIn("failed_uncertain_no_retry", sql)
        # Requeues safe pre-print stages bounded by attempt_count
        self.assertIn("requeued_before_print", sql)
        # Locks down EXECUTE permissions from PUBLIC, anon, and authenticated
        for fn in (
            "recover_stale_print_claims(integer)",
            "renew_print_job_lease(uuid, uuid, integer)",
            "claim_next_print_job(uuid, text, integer)",
        ):
            self.assertIn(
                f"REVOKE ALL ON FUNCTION public.{fn} FROM PUBLIC, anon, authenticated;",
                sql,
            )
            self.assertIn(f"GRANT EXECUTE ON FUNCTION public.{fn} TO service_role;", sql)


if __name__ == "__main__":
    unittest.main()
