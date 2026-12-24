"""Free-Plan local database, pricing, and configuration backup & recovery for Agent One."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

BACKUP_VERSION = 1
FULL_BACKUP_VERSION = 2
DEFAULT_RETENTION_COUNT = 7

# Explicit allowlist of non-secret configuration keys safe to back up.
SAFE_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "agent_gateway_url",
        "environment",
        "printer_name",
        "sumatra_pdf_path",
        "poll_interval_seconds",
        "heartbeat_interval_seconds",
        "spool_poll_interval_seconds",
        "spool_timeout_seconds",
        "temp_dir",
        "log_dir",
        "test_output_dir",
        "backup_dir",
        "backup_retention_days",
        "backup_interval_hours",
        "allow_virtual_test_printer",
        "max_pdf_bytes",
        "credential_service",
        "credential_account",
    }
)

_FORBIDDEN_KEY_SUBSTRINGS = (
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "private",
    "bearer",
    "authorization",
    "service_role",
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"sb_secret_[A-Za-z0-9._\-]+", re.IGNORECASE),
    re.compile(r"sb_publishable_[A-Za-z0-9._\-]+", re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}", re.IGNORECASE),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
)


@dataclass(frozen=True)
class BackupResult:
    ok: bool
    backup_path: str | None = None
    latest_path: str | None = None
    sha256: str | None = None
    pruned_count: int = 0
    db_included: bool = False
    record_counts: dict[str, int] | None = None
    db_warning: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RestoreResult:
    ok: bool
    restored_path: str | None = None
    pre_restore_backup_path: str | None = None
    keys_restored: list[str] | None = None
    db_records_summary: dict[str, Any] | None = None
    recovery_log_path: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _compute_payload_sha256(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _contains_secret_value(value: Any) -> bool:
    if isinstance(value, str):
        return any(pattern.search(value) for pattern in _SECRET_VALUE_PATTERNS)
    if isinstance(value, dict):
        return any(
            any(bad in k.lower() for bad in _FORBIDDEN_KEY_SUBSTRINGS)
            or _contains_secret_value(v)
            for k, v in value.items()
        )
    if isinstance(value, list):
        return any(_contains_secret_value(item) for item in value)
    return False


def _sanitize_config_for_backup(raw_config: dict[str, Any]) -> dict[str, Any]:
    """Extracts ONLY allowlisted non-secret config keys and rejects secret-like values."""
    safe: dict[str, Any] = {}
    for key, value in raw_config.items():
        if key not in SAFE_CONFIG_KEYS:
            continue
        if any(bad in key.lower() for bad in _FORBIDDEN_KEY_SUBSTRINGS):
            raise ValueError(f"Refusing to back up forbidden secret key: '{key}'.")
        if _contains_secret_value(value):
            raise ValueError(
                f"Refusing to back up key '{key}' because its value matches a secret pattern."
            )
        safe[key] = value
    return safe


def _prune_matching_backups(backup_dir: Path, pattern: str, keep_count: int) -> int:
    keep = max(1, keep_count)
    files = sorted(backup_dir.glob(pattern), key=lambda p: p.name, reverse=True)
    removed = 0
    for old_file in files[keep:]:
        try:
            old_file.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, default=str) + "\n")
    except OSError:
        pass


def extract_pricing_snapshot(project_root: Path) -> dict[str, Any] | None:
    """Reads non-secret pricing configuration from src/config/pricingConfig.ts if present."""
    pricing_file = project_root / "src" / "config" / "pricingConfig.ts"
    if not pricing_file.exists():
        return None
    try:
        text = pricing_file.read_text(encoding="utf-8")
        block_match = re.search(
            r"export const PRICING_CONFIG:\s*PricingConfig\s*=\s*(\{[\s\S]*?\n\});",
            text,
        )
        return {
            "source_file": "src/config/pricingConfig.ts",
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "raw_config_block": block_match.group(1).strip() if block_match else None,
        }
    except Exception:
        return None


def _strip_forbidden_db_fields(rows: Any) -> list[dict[str, Any]]:
    """Defense-in-depth scrubbing removing any accidental token/secret keys from DB rows."""
    if not isinstance(rows, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        safe_row: dict[str, Any] = {}
        for k, v in row.items():
            if any(bad in k.lower() for bad in _FORBIDDEN_KEY_SUBSTRINGS):
                continue
            if isinstance(v, str) and any(p.search(v) for p in _SECRET_VALUE_PATTERNS):
                continue
            safe_row[k] = v
        cleaned.append(safe_row)
    return cleaned


def read_backup_history(backup_dir: Path, limit: int = 30) -> list[dict[str, Any]]:
    history_file = backup_dir / "backup_history.jsonl"
    if not history_file.exists():
        return []
    try:
        lines = history_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    entries: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                entries.append(obj)
        except Exception:
            continue
    return entries


def create_config_backup(
    config_path: Path,
    backup_dir: Path | None = None,
    instance_id: str | None = None,
    keep_count: int = DEFAULT_RETENTION_COUNT,
) -> BackupResult:
    """
    Creates an atomic, SHA-256-checksummed, secret-free backup of Agent One config.
    Never backs up device tokens, passwords, or Supabase service-role credentials.
    """
    try:
        if not config_path.exists():
            return BackupResult(ok=False, error=f"Config file not found: {config_path}")

        raw_data = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(raw_data, dict):
            return BackupResult(ok=False, error="Config JSON root must be an object.")

        safe_config = _sanitize_config_for_backup(raw_data)
        target_dir = backup_dir if backup_dir is not None else config_path.resolve().parent / "backups"
        target_dir.mkdir(parents=True, exist_ok=True)

        now_utc = datetime.now(timezone.utc)
        stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
        body_to_hash: dict[str, Any] = {
            "backup_version": BACKUP_VERSION,
            "created_at": now_utc.isoformat(timespec="seconds"),
            "agent_instance_id": instance_id,
            "contains_secrets": False,
            "config": safe_config,
        }
        digest = _compute_payload_sha256(body_to_hash)
        bundle = {**body_to_hash, "sha256": digest}
        serialized = json.dumps(bundle, indent=2) + "\n"

        archive_path = target_dir / f"agent_config_backup_{stamp}.json"
        tmp_archive = target_dir / f".{archive_path.name}.tmp"
        tmp_archive.write_text(serialized, encoding="utf-8")
        os.replace(tmp_archive, archive_path)

        latest_path = target_dir / "agent_config_latest.json"
        tmp_latest = target_dir / ".agent_config_latest.json.tmp"
        tmp_latest.write_text(serialized, encoding="utf-8")
        os.replace(tmp_latest, latest_path)

        pruned = _prune_matching_backups(target_dir, "agent_config_backup_*.json", keep_count)
        return BackupResult(
            ok=True,
            backup_path=str(archive_path),
            latest_path=str(latest_path),
            sha256=digest,
            pruned_count=pruned,
        )
    except Exception as exc:
        return BackupResult(ok=False, error=str(exc))


def create_full_local_backup(
    config_path: Path,
    backup_dir: Path | None = None,
    instance_id: str | None = None,
    db_export: dict[str, Any] | None = None,
    db_error: str | None = None,
    keep_count: int = DEFAULT_RETENTION_COUNT,
    project_root: Path | None = None,
) -> BackupResult:
    """
    Free-Plan daily local backup combining:
      - Non-secret Agent One configuration & printer preferences
      - Pricing configuration snapshot (src/config/pricingConfig.ts)
      - Sanitized Supabase database export (orders, queue, printer_devices)
      - Recovery metadata (no secrets, no PDFs, no passwords)

    Writes atomically to backups/daily/xerox_local_backup_YYYY-MM-DD_HHMMSSZ.json,
    appends backups/backup_history.jsonl, and keeps the latest `keep_count` daily copies.
    """
    target_dir = (
        backup_dir if backup_dir is not None else config_path.resolve().parent / "backups"
    )
    now_utc = datetime.now(timezone.utc)
    date_str = now_utc.strftime("%Y-%m-%d")
    time_str = now_utc.strftime("%H:%M:%SZ")

    try:
        if not config_path.exists():
            err = f"Config file not found: {config_path}"
            _append_jsonl(
                target_dir / "backup_history.jsonl",
                {
                    "date": date_str,
                    "time": time_str,
                    "ts": now_utc.isoformat(timespec="seconds"),
                    "backup_type": "daily_local_free_plan",
                    "ok": False,
                    "error": err,
                },
            )
            return BackupResult(ok=False, error=err)

        raw_data = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(raw_data, dict):
            raise ValueError("Config JSON root must be an object.")

        safe_config = _sanitize_config_for_backup(raw_data)
        root_dir = project_root if project_root is not None else config_path.resolve().parents[1]
        pricing_snapshot = extract_pricing_snapshot(root_dir)

        sanitized_db: dict[str, list[dict[str, Any]]] | None = None
        record_counts: dict[str, int] | None = None
        db_included = False
        if isinstance(db_export, dict) and isinstance(db_export.get("data"), dict):
            raw_db_data = db_export["data"]
            sanitized_db = {
                "print_orders": _strip_forbidden_db_fields(raw_db_data.get("print_orders")),
                "print_queue": _strip_forbidden_db_fields(raw_db_data.get("print_queue")),
                "printer_devices": _strip_forbidden_db_fields(raw_db_data.get("printer_devices")),
            }
            record_counts = {k: len(v) for k, v in sanitized_db.items()}
            db_included = True

        daily_dir = target_dir / "daily"
        daily_dir.mkdir(parents=True, exist_ok=True)

        body_to_hash: dict[str, Any] = {
            "backup_version": FULL_BACKUP_VERSION,
            "backup_type": "daily_local_free_plan",
            "created_at": now_utc.isoformat(timespec="seconds"),
            "agent_instance_id": instance_id,
            "contains_secrets": False,
            "limitations": [
                "Local backups do NOT protect against physical damage, fire, or theft of the shop PC.",
                "PDF binary files and plaintext device tokens/passwords are never stored in backups.",
                "Uncertain physical print outcomes must be verified on paper before any manual reprint.",
            ],
            "config": safe_config,
            "pricing_snapshot": pricing_snapshot,
            "recovery_info": {
                "credential_service": safe_config.get("credential_service"),
                "credential_account": safe_config.get("credential_account"),
                "configured_printer": safe_config.get("printer_name"),
                "restore_token_command": "python -m agent_one.cli set-token",
            },
            "database_included": db_included,
            "database_warning": db_error if not db_included else None,
            "record_counts": record_counts,
            "database": sanitized_db,
        }
        digest = _compute_payload_sha256(body_to_hash)
        bundle = {**body_to_hash, "sha256": digest}
        serialized = json.dumps(bundle, indent=2) + "\n"

        stamp = now_utc.strftime("%Y-%m-%d_%H%M%SZ")
        archive_path = daily_dir / f"xerox_local_backup_{stamp}.json"
        tmp_archive = daily_dir / f".{archive_path.name}.tmp"
        tmp_archive.write_text(serialized, encoding="utf-8")
        os.replace(tmp_archive, archive_path)

        latest_path = target_dir / "latest_full_backup.json"
        tmp_latest = target_dir / ".latest_full_backup.json.tmp"
        tmp_latest.write_text(serialized, encoding="utf-8")
        os.replace(tmp_latest, latest_path)

        pruned = _prune_matching_backups(daily_dir, "xerox_local_backup_*.json", keep_count)

        _append_jsonl(
            target_dir / "backup_history.jsonl",
            {
                "date": date_str,
                "time": time_str,
                "ts": now_utc.isoformat(timespec="seconds"),
                "backup_type": "daily_local_free_plan",
                "ok": True,
                "file_name": archive_path.name,
                "sha256": digest,
                "database_included": db_included,
                "record_counts": record_counts,
                "pruned_count": pruned,
                "db_warning": db_error if not db_included else None,
            },
        )

        return BackupResult(
            ok=True,
            backup_path=str(archive_path),
            latest_path=str(latest_path),
            sha256=digest,
            pruned_count=pruned,
            db_included=db_included,
            record_counts=record_counts,
            db_warning=db_error if not db_included else None,
        )
    except Exception as exc:
        err_msg = str(exc)
        _append_jsonl(
            target_dir / "backup_history.jsonl",
            {
                "date": date_str,
                "time": time_str,
                "ts": now_utc.isoformat(timespec="seconds"),
                "backup_type": "daily_local_free_plan",
                "ok": False,
                "error": err_msg,
            },
        )
        return BackupResult(ok=False, error=err_msg)


def verify_backup_file(backup_path: Path) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Verifies JSON structure, secret-free flag, forbidden keys, and SHA-256 checksum."""
    try:
        if not backup_path.exists():
            return False, None, f"Backup file not found: {backup_path}"
        bundle = json.loads(backup_path.read_text(encoding="utf-8"))
        if not isinstance(bundle, dict):
            return False, None, "Backup JSON root must be an object."

        version = bundle.get("backup_version")
        if version not in (BACKUP_VERSION, FULL_BACKUP_VERSION):
            return False, None, f"Unsupported backup_version: {version}"
        if bundle.get("contains_secrets") is not False:
            return False, None, "Backup is missing contains_secrets=false marker."

        expected_sha = bundle.get("sha256")
        if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
            return False, None, "Backup checksum is missing or invalid."

        config_section = bundle.get("config")
        if not isinstance(config_section, dict):
            return False, None, "Backup is missing valid 'config' section."

        for key in config_section:
            if key not in SAFE_CONFIG_KEYS:
                return False, None, f"Backup contains disallowed config key: '{key}'."
        if _contains_secret_value(config_section):
            return False, None, "Backup contains secret-like data and will not be restored."

        payload_only = {k: v for k, v in bundle.items() if k != "sha256"}
        actual_sha = _compute_payload_sha256(payload_only)
        if actual_sha != expected_sha:
            return False, None, "Backup SHA-256 checksum mismatch (file corrupted or tampered)."

        return True, bundle, None
    except Exception as exc:
        return False, None, f"Backup verification error: {exc}"


def list_config_backups(backup_dir: Path) -> list[dict[str, Any]]:
    if not backup_dir.exists():
        return []
    candidates = sorted(
        list(backup_dir.glob("agent_config_backup_*.json"))
        + list((backup_dir / "daily").glob("xerox_local_backup_*.json"))
        if (backup_dir / "daily").exists()
        else list(backup_dir.glob("agent_config_backup_*.json")),
        key=lambda p: p.name,
        reverse=True,
    )
    entries: list[dict[str, Any]] = []
    for path in candidates:
        valid, bundle, err = verify_backup_file(path)
        entries.append(
            {
                "path": str(path),
                "name": path.name,
                "backup_version": bundle.get("backup_version") if bundle else None,
                "size_bytes": path.stat().st_size,
                "valid": valid,
                "created_at": bundle.get("created_at") if bundle else None,
                "printer_name": (
                    bundle.get("config", {}).get("printer_name") if bundle else None
                ),
                "database_included": bool(bundle.get("database_included")) if bundle else False,
                "record_counts": bundle.get("record_counts") if bundle else None,
                "error": err,
            }
        )
    return entries


def restore_config_backup(backup_path: Path, target_config_path: Path) -> RestoreResult:
    """
    Safely verifies and restores a checksummed non-secret config backup.
    Saves any existing target config to `*.pre_restore.bak` before replacing.
    """
    valid, bundle, err = verify_backup_file(backup_path)
    if not valid or bundle is None:
        return RestoreResult(ok=False, error=err or "Backup verification failed.")

    try:
        config_data = bundle["config"]
        pre_restore_path: str | None = None
        target_config_path.parent.mkdir(parents=True, exist_ok=True)

        if target_config_path.exists():
            bak_path = target_config_path.with_name(
                f"{target_config_path.name}.pre_restore.bak"
            )
            bak_path.write_text(
                target_config_path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            pre_restore_path = str(bak_path)

        tmp_target = target_config_path.with_name(f".{target_config_path.name}.restore.tmp")
        tmp_target.write_text(json.dumps(config_data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_target, target_config_path)

        return RestoreResult(
            ok=True,
            restored_path=str(target_config_path),
            pre_restore_backup_path=pre_restore_path,
            keys_restored=sorted(config_data.keys()),
        )
    except Exception as exc:
        return RestoreResult(ok=False, error=str(exc))


def restore_full_backup(
    backup_path: Path,
    target_config_path: Path,
    confirm: bool = False,
    log_dir: Path | None = None,
) -> RestoreResult:
    """
    Administrator-only verified restore procedure:
      1. Validates JSON structure, secret-free guarantee, and SHA-256 checksum.
      2. Refuses to overwrite live config without explicit `confirm=True`.
      3. Saves `*.pre_restore.bak` before replacing `agent_config.json`.
      4. Summarizes exported database records (including uncertain jobs!) WITHOUT
         blindly overwriting live Postgres orders or triggering duplicate prints.
      5. Appends an audit entry into `backups/recovery_log.jsonl`.
    """
    recovery_dir = log_dir if log_dir is not None else target_config_path.resolve().parent / "backups"
    recovery_log = recovery_dir / "recovery_log.jsonl"
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if not confirm:
        msg = "Restore aborted: explicit confirmation required before overwriting configuration."
        _append_jsonl(
            recovery_log,
            {"ts": now_iso, "ok": False, "backup_file": str(backup_path), "reason": msg},
        )
        return RestoreResult(ok=False, recovery_log_path=str(recovery_log), error=msg)

    valid, bundle, err = verify_backup_file(backup_path)
    if not valid or bundle is None:
        _append_jsonl(
            recovery_log,
            {"ts": now_iso, "ok": False, "backup_file": str(backup_path), "reason": err},
        )
        return RestoreResult(
            ok=False,
            recovery_log_path=str(recovery_log),
            error=err or "Backup verification failed.",
        )

    res = restore_config_backup(backup_path=backup_path, target_config_path=target_config_path)

    db_summary: dict[str, Any] | None = None
    if isinstance(bundle.get("database"), dict):
        orders = bundle["database"].get("print_orders") or []
        queue = bundle["database"].get("print_queue") or []
        devices = bundle["database"].get("printer_devices") or []
        uncertain_count = sum(1 for q in queue if q.get("outcome_uncertain") is True)
        pending_count = sum(1 for q in queue if q.get("queue_status") == "queued")
        db_summary = {
            "print_orders_count": len(orders),
            "print_queue_count": len(queue),
            "printer_devices_count": len(devices),
            "pending_queued_in_snapshot": pending_count,
            "uncertain_in_snapshot_do_not_auto_reprint": uncertain_count,
            "note": (
                "Database rows are NOT auto-overwritten onto live Supabase to prevent "
                "data loss or duplicate printing. Review snapshot manually before any SQL import."
            ),
        }

    _append_jsonl(
        recovery_log,
        {
            "ts": now_iso,
            "ok": res.ok,
            "backup_file": str(backup_path),
            "restored_path": res.restored_path,
            "pre_restore_backup_path": res.pre_restore_backup_path,
            "db_summary": db_summary,
            "error": res.error,
        },
    )

    return RestoreResult(
        ok=res.ok,
        restored_path=res.restored_path,
        pre_restore_backup_path=res.pre_restore_backup_path,
        keys_restored=res.keys_restored,
        db_records_summary=db_summary,
        recovery_log_path=str(recovery_log),
        error=res.error,
    )
