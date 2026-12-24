"""Phase 13 Free-Plan Local Database & Config Backup test suite."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from agent_one.backup_recovery import (
    FULL_BACKUP_VERSION,
    create_full_local_backup,
    read_backup_history,
    restore_full_backup,
    verify_backup_file,
)


class Phase13FreeBackupTests(unittest.TestCase):
    def _write_config(self, path: Path, printer: str = "Xerox USB") -> None:
        path.write_text(
            json.dumps(
                {
                    "agent_gateway_url": "https://example.supabase.co/functions/v1/agent-gateway",
                    "printer_name": printer,
                    "sumatra_pdf_path": r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
                    "poll_interval_seconds": 5.0,
                    "backup_retention_days": 7,
                    "backup_interval_hours": 24.0,
                    "allow_virtual_test_printer": False,
                    "credential_service": "AgentOneXeroxPrintAgent",
                    "credential_account": "default_agent",
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def _sample_db_export(self) -> dict[str, object]:
        return {
            "ok": True,
            "exported_at": "2026-12-24T09:20:00Z",
            "schema_version": 1,
            "data": {
                "print_orders": [
                    {
                        "id": "ord-1",
                        "order_number": "XP-000014",
                        "order_status": "completed",
                        "storage_cleanup_status": "deleted",
                        # Simulate accidental secret key to verify scrubber strips it
                        "tracking_token_hash": "must_be_stripped",
                    }
                ],
                "print_queue": [
                    {
                        "id": "q-1",
                        "order_id": "ord-1",
                        "queue_status": "completed",
                        "outcome_uncertain": False,
                        "claim_token": "must_be_stripped",
                    },
                    {
                        "id": "q-2",
                        "order_id": "ord-2",
                        "queue_status": "failed",
                        "outcome_uncertain": True,
                    },
                ],
                "printer_devices": [
                    {
                        "id": "dev-1",
                        "printer_name": "Xerox USB",
                        "connection_status": "online",
                        "agent_token_hash": "must_be_stripped",
                    }
                ],
            },
        }

    def test_full_local_backup_includes_db_config_pricing_and_strips_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"
            pricing_dir = base / "src" / "config"
            pricing_dir.mkdir(parents=True)
            (pricing_dir / "pricingConfig.ts").write_text(
                "export const PRICING_CONFIG: PricingConfig = {\n  currencyCode: 'INR',\n};\n",
                encoding="utf-8",
            )
            self._write_config(cfg)

            res = create_full_local_backup(
                config_path=cfg,
                backup_dir=bk_dir,
                instance_id="pc-shop-1",
                db_export=self._sample_db_export(),
                keep_count=7,
                project_root=base,
            )
            self.assertTrue(res.ok)
            self.assertTrue(res.db_included)
            self.assertEqual(res.record_counts, {"print_orders": 1, "print_queue": 2, "printer_devices": 1})
            assert res.backup_path is not None

            raw = Path(res.backup_path).read_text(encoding="utf-8")
            self.assertNotIn("must_be_stripped", raw)
            self.assertNotIn("agent_token_hash", raw)
            self.assertNotIn("claim_token", raw)
            self.assertNotIn("tracking_token_hash", raw)
            self.assertIn("currencyCode", raw)

            valid, bundle, err = verify_backup_file(Path(res.backup_path))
            self.assertTrue(valid, err)
            assert bundle is not None
            self.assertEqual(bundle["backup_version"], FULL_BACKUP_VERSION)
            self.assertFalse(bundle["contains_secrets"])
            self.assertTrue(len(bundle["limitations"]) >= 1)

            hist = read_backup_history(bk_dir)
            self.assertEqual(len(hist), 1)
            self.assertTrue(hist[0]["ok"])
            self.assertTrue(hist[0]["database_included"])

    def test_7_copy_retention_and_backup_failure_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"
            daily_dir = bk_dir / "daily"
            daily_dir.mkdir(parents=True)
            self._write_config(cfg)

            # Create 8 older daily backups + 1 unrelated file
            for day in range(1, 9):
                (daily_dir / f"xerox_local_backup_2026-12-0{day}_020000Z.json").write_text("{}", encoding="utf-8")
            unrelated = daily_dir / "unrelated_note.txt"
            unrelated.write_text("keep", encoding="utf-8")

            res = create_full_local_backup(
                config_path=cfg,
                backup_dir=bk_dir,
                db_export=None,
                db_error="Offline during export",
                keep_count=7,
                project_root=base,
            )
            self.assertTrue(res.ok)
            self.assertFalse(res.db_included)
            self.assertEqual(res.pruned_count, 2)
            self.assertEqual(len(list(daily_dir.glob("xerox_local_backup_*.json"))), 7)
            self.assertTrue(unrelated.exists())

            # Failure when config file is missing must be logged in backup_history.jsonl
            missing = base / "missing_config.json"
            fail_res = create_full_local_backup(config_path=missing, backup_dir=bk_dir, project_root=base)
            self.assertFalse(fail_res.ok)
            hist = read_backup_history(bk_dir)
            self.assertEqual(len(hist), 2)
            self.assertFalse(hist[-1]["ok"])
            self.assertIn("not found", hist[-1]["error"].lower())

    def test_admin_restore_requires_confirmation_and_logs_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"
            self._write_config(cfg, printer="Xerox Primary")

            bk = create_full_local_backup(
                config_path=cfg,
                backup_dir=bk_dir,
                db_export=self._sample_db_export(),
                project_root=base,
            )
            assert bk.backup_path is not None
            bk_path = Path(bk.backup_path)

            # Mutate live config
            self._write_config(cfg, printer="Temporary Test Printer")

            # Without confirm=True -> MUST refuse overwrite and log failure
            denied = restore_full_backup(bk_path, cfg, confirm=False, log_dir=bk_dir)
            self.assertFalse(denied.ok)
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["printer_name"], "Temporary Test Printer")

            # With confirm=True -> saves .pre_restore.bak, restores config, reports uncertain count
            ok = restore_full_backup(bk_path, cfg, confirm=True, log_dir=bk_dir)
            self.assertTrue(ok.ok)
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["printer_name"], "Xerox Primary")
            self.assertIsNotNone(ok.pre_restore_backup_path)
            assert ok.db_records_summary is not None
            self.assertEqual(ok.db_records_summary["uncertain_in_snapshot_do_not_auto_reprint"], 1)

            log_lines = (bk_dir / "recovery_log.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(log_lines), 2)
            self.assertFalse(json.loads(log_lines[0])["ok"])
            self.assertTrue(json.loads(log_lines[1])["ok"])

    def test_agent_gateway_export_backup_omits_secrets(self) -> None:
        gw_path = Path(__file__).resolve().parents[2] / "supabase" / "functions" / "agent-gateway" / "index.ts"
        gw = gw_path.read_text(encoding="utf-8")
        section = gw[gw.index("if (action === 'export_backup')"):]
        self.assertIn("print_orders", section)
        self.assertIn("print_queue", section)
        self.assertIn("printer_devices", section)
        # Verify explicit .select() projections never export secret columns
        select_only = "\n".join(line for line in section.splitlines() if not line.strip().startswith("//"))
        self.assertNotIn("agent_token_hash", select_only)
        self.assertNotIn("claim_token", select_only)
        self.assertNotIn("tracking_token_hash", select_only)
        self.assertNotIn("storage_object_path", select_only)


if __name__ == "__main__":
    unittest.main()
