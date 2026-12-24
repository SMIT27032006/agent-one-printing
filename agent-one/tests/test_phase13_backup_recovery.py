"""Phase 13 Automatic Backup & Disaster Recovery test suite."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_one.backup_recovery import (
    create_config_backup,
    list_config_backups,
    restore_config_backup,
    verify_backup_file,
)
from agent_one.config import AgentConfig
from agent_one.service import AgentOneService


class Phase13BackupRecoveryTests(unittest.TestCase):
    def _write_sample_config(self, path: Path, extra: dict[str, object] | None = None) -> None:
        data: dict[str, object] = {
            "agent_gateway_url": "https://example.supabase.co/functions/v1/agent-gateway",
            "printer_name": "Xerox WorkCentre USB",
            "sumatra_pdf_path": r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
            "poll_interval_seconds": 5.0,
            "heartbeat_interval_seconds": 30.0,
            "spool_poll_interval_seconds": 2.0,
            "spool_timeout_seconds": 300.0,
            "allow_virtual_test_printer": False,
            "credential_service": "AgentOneXeroxPrintAgent",
            "credential_account": "default_agent",
        }
        if extra:
            data.update(extra)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def test_backup_excludes_secret_keys_and_blocks_secret_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"

            # Unknown secret keys are stripped by strict allowlist
            self._write_sample_config(
                cfg,
                extra={
                    "device_token": "super_secret_should_never_be_backed_up",
                    "supabase_service_role_key": "sb_secret_should_never_appear",
                },
            )
            res = create_config_backup(cfg, backup_dir=bk_dir, instance_id="pc-test-1")
            self.assertTrue(res.ok)
            assert res.backup_path is not None

            raw = Path(res.backup_path).read_text(encoding="utf-8")
            self.assertNotIn("super_secret_should_never_be_backed_up", raw)
            self.assertNotIn("sb_secret_should_never_appear", raw)
            self.assertNotIn("device_token", raw)
            self.assertNotIn("supabase_service_role_key", raw)

            ok, bundle, err = verify_backup_file(Path(res.backup_path))
            self.assertTrue(ok, err)
            assert bundle is not None
            self.assertFalse(bundle["contains_secrets"])
            self.assertEqual(bundle["config"]["printer_name"], "Xerox WorkCentre USB")

            # Secret-like string inside an allowlisted field MUST fail backup safely
            self._write_sample_config(
                cfg,
                extra={"printer_name": "Bad sb_secret_embedded_value"},
            )
            bad_res = create_config_backup(cfg, backup_dir=bk_dir, instance_id="pc-test-1")
            self.assertFalse(bad_res.ok)
            self.assertIn("secret pattern", bad_res.error or "")

    def test_restore_after_reinstall_and_pre_restore_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"
            self._write_sample_config(cfg)

            res = create_config_backup(cfg, backup_dir=bk_dir, instance_id="pc-1")
            self.assertTrue(res.ok)
            assert res.backup_path is not None

            # Simulate clean reinstall (config file deleted)
            cfg.unlink()
            restored = restore_config_backup(Path(res.backup_path), cfg)
            self.assertTrue(restored.ok)
            self.assertTrue(cfg.exists())
            self.assertIsNone(restored.pre_restore_backup_path)
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["printer_name"], "Xerox WorkCentre USB")

            # Overwrite restore saves existing config into .pre_restore.bak first
            self._write_sample_config(cfg, extra={"printer_name": "Old Printer"})
            restored2 = restore_config_backup(Path(res.backup_path), cfg)
            self.assertTrue(restored2.ok)
            self.assertIsNotNone(restored2.pre_restore_backup_path)
            assert restored2.pre_restore_backup_path is not None
            bak_data = json.loads(Path(restored2.pre_restore_backup_path).read_text(encoding="utf-8"))
            self.assertEqual(bak_data["printer_name"], "Old Printer")
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["printer_name"], "Xerox WorkCentre USB")

    def test_corrupted_or_tampered_backup_is_rejected_without_touching_live_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"
            self._write_sample_config(cfg)
            res = create_config_backup(cfg, backup_dir=bk_dir)
            self.assertTrue(res.ok)
            assert res.backup_path is not None

            # Tamper with backup printer_name without updating SHA-256
            bk_path = Path(res.backup_path)
            tampered = json.loads(bk_path.read_text(encoding="utf-8"))
            tampered["config"]["printer_name"] = "Attacker Printer"
            bk_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

            restore_res = restore_config_backup(bk_path, cfg)
            self.assertFalse(restore_res.ok)
            self.assertIn("checksum mismatch", (restore_res.error or "").lower())
            # Live config must remain untouched
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["printer_name"], "Xerox WorkCentre USB")

    def test_retention_pruning_keeps_recent_and_ignores_unrelated_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "agent_config.json"
            bk_dir = base / "backups"
            bk_dir.mkdir(parents=True)
            self._write_sample_config(cfg)

            # Seed 4 older backups + 1 unrelated file
            for i in range(1, 5):
                (bk_dir / f"agent_config_backup_2026010{i}T000000Z.json").write_text("{}", encoding="utf-8")
            unrelated = bk_dir / "keep_me_unrelated.txt"
            unrelated.write_text("safe", encoding="utf-8")

            res = create_config_backup(cfg, backup_dir=bk_dir, keep_count=2)
            self.assertTrue(res.ok)
            self.assertEqual(res.pruned_count, 3)
            self.assertTrue(unrelated.exists())
            remaining = list(bk_dir.glob("agent_config_backup_*.json"))
            self.assertEqual(len(remaining), 2)

            listed = list_config_backups(bk_dir)
            self.assertEqual(len(listed), 2)

    def test_service_logs_backup_failure_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            missing_cfg = base / "does_not_exist.json"
            config = AgentConfig(
                agent_gateway_url="https://example.supabase.co/functions/v1/agent-gateway",
                printer_name="Microsoft Print to PDF",
                sumatra_pdf_path=r"C:\nonexistent\SumatraPDF.exe",
                temp_dir=base / "temp_jobs",
                log_dir=base / "logs",
                test_output_dir=base / "test_output",
                backup_dir=base / "backups",
                allow_virtual_test_printer=True,
            )
            logger = logging.getLogger("p13.fail")
            logger.handlers.clear()
            logger.addHandler(logging.NullHandler())
            logger.propagate = False

            service = AgentOneService(config, logger, config_path=missing_cfg)
            service._safe_backup_config(source="startup")

            events_file = base / "logs" / "agent_events.jsonl"
            self.assertTrue(events_file.exists())
            events = [json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(e["event"] == "backup_failed" and e["level"] == "ERROR" for e in events))

    def test_phase13_runbook_exists_and_does_not_assume_backups_enabled(self) -> None:
        runbook = (
            Path(__file__).resolve().parents[2]
            / "docs"
            / "backup-and-disaster-recovery.md"
        )
        self.assertTrue(runbook.exists())
        text = runbook.read_text(encoding="utf-8")
        self.assertIn("cannot** protect against physical damage", text)
        self.assertIn("backup-full", text)
        self.assertIn("restore-full", text)
        self.assertIn("outcome_uncertain = true", text)


if __name__ == "__main__":
    unittest.main()
