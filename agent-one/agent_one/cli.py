"""Operator CLI for installing, configuring, testing, and running Agent One."""

from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path
import signal
import sys

from .config import (
    DEFAULT_CONFIG_PATH,
    find_sumatra_pdf,
    is_placeholder_gateway_url,
    load_agent_token,
    load_config,
    load_public_backend_defaults,
    save_config,
    store_agent_token,
)
from .logging_utils import configure_logging
from .pdf_validator import validate_pdf_file
from .printer_windows import (
    build_compatibility_report,
    build_printer_diagnostics,
    find_printer,
    list_windows_printers,
    suggest_xerox_printers,
)
from .test_output_verifier import verify_simulated_output_pdf


def cmd_list_printers(_args: argparse.Namespace) -> int:
    printers = list_windows_printers()
    if not printers:
        print("No Windows printers detected.")
        return 1

    suggested = {p.name for p in suggest_xerox_printers(printers)}
    # Prioritize USB and Xerox printers first for quick shop setup
    ordered = sorted(
        printers,
        key=lambda p: (
            0 if p.name in suggested else 1,
            0 if p.connection_type == "usb" else (1 if p.connection_type in ("network", "shared_network", "bluetooth") else 2),
            p.name.lower(),
        ),
    )

    print(f"Detected {len(ordered)} Windows printer(s):\n")
    for idx, p in enumerate(ordered, start=1):
        tags: list[str] = []
        if p.name in suggested:
            tags.append("XEROX MATCH")
        if p.connection_type == "usb":
            tags.append("USB PRIORITY")
        tag_str = f" [{' | '.join(tags)}]" if tags else ""
        print(f"{idx}. {p.name}{tag_str}")
        print(f"   Connection : {p.connection_label}")
        print(f"   Status     : {p.display_status} (flags={p.status_flags}, queued={p.queued_jobs})")
        print(f"   Driver     : {p.driver_name}")
        print(f"   Port       : {p.port_name}")
        print(
            f"   Caps       : color={p.capabilities.supports_color}, "
            f"duplex={p.capabilities.supports_duplex} ({p.capabilities.source})"
        )
    if not suggested:
        print("\nNote: No Xerox printer name/driver matched automatically.")
    return 0


def _persist_selected_printer(config_path: Path, printer_name: str) -> None:
    """Persists the selected printer into agent_config.json without rebuilding."""
    example_path = Path("agent_config.example.json")
    if config_path.exists():
        data = json.loads(config_path.read_text(encoding="utf-8"))
    elif example_path.exists():
        data = json.loads(example_path.read_text(encoding="utf-8"))
    else:
        data = {}

    data["printer_name"] = printer_name
    save_config(config_path, data)


def cmd_select_printer(args: argparse.Namespace) -> int:
    printers = list_windows_printers()
    if not printers:
        print("No Windows printers detected. Connect a printer and install its Windows driver first.")
        return 1

    config_path = Path(args.config)

    if args.name:
        matched = next((p for p in printers if p.name.lower() == args.name.strip().lower()), None)
        if matched is None:
            print(f"Printer '{args.name}' not found among installed Windows printers.")
            print("Available printers:")
            for p in printers:
                print(f"  - {p.name} ({p.connection_label}, {p.display_status})")
            return 1
        _persist_selected_printer(config_path, matched.name)
        print(
            f"Saved default printer '{matched.name}' "
            f"({matched.connection_label}, {matched.display_status}) to {config_path}."
        )
        if matched.connection_type == "virtual":
            print(
                "\n[SIMULATED PRINTING] This is a virtual test printer (NOT a physical Xerox printer).\n"
                "Set \"allow_virtual_test_printer\": true in agent_config.json only while testing at home,\n"
                "and set it back to false before deploying at the stationery shop."
            )
        return 0

    print("Select default Windows printer:\n")
    for idx, p in enumerate(printers, start=1):
        print(f"  {idx}. {p.name} — {p.connection_label} [{p.display_status}]")

    raw_choice = input("\nEnter printer number (or blank to cancel): ").strip()
    if not raw_choice:
        print("Selection cancelled.")
        return 0
    if not raw_choice.isdigit():
        print("Invalid selection.")
        return 1
    choice = int(raw_choice)
    if choice < 1 or choice > len(printers):
        print("Selection out of range.")
        return 1

    chosen = printers[choice - 1]
    _persist_selected_printer(config_path, chosen.name)
    print(
        f"Saved default printer '{chosen.name}' "
        f"({chosen.connection_label}, {chosen.display_status}) to {config_path}."
    )
    if chosen.connection_type == "virtual":
        print(
            "\n[SIMULATED PRINTING] This is a virtual test printer (NOT a physical Xerox printer).\n"
            "Set \"allow_virtual_test_printer\": true in agent_config.json only while testing at home,\n"
            "and set it back to false before deploying at the stationery shop."
        )
    return 0


def cmd_diagnose_printer(args: argparse.Namespace) -> int:
    config_path = Path(args.config)
    configured_name = ""
    sumatra_path = ""
    if config_path.exists():
        cfg = load_config(config_path)
        configured_name = cfg.printer_name
        sumatra_path = cfg.sumatra_pdf_path
    else:
        sumatra_path = find_sumatra_pdf() or ""
    if args.name:
        configured_name = args.name.strip()

    report = build_printer_diagnostics(configured_name, sumatra_path)
    print(
        json.dumps(
            {
                "configured_name": report.configured_name,
                "found": report.found,
                "spooler_service_status": report.spooler_service_status,
                "sumatra_pdf_found": report.sumatra_pdf_found,
                "sumatra_pdf_path": report.sumatra_pdf_path,
                "printer": (
                    {
                        "name": report.printer.name,
                        "connection_type": report.printer.connection_type,
                        "connection_label": report.printer.connection_label,
                        "display_status": report.printer.display_status,
                        "driver_name": report.printer.driver_name,
                        "port_name": report.printer.port_name,
                        "capabilities": report.printer.capabilities.to_dict(),
                    }
                    if report.printer
                    else None
                ),
                "fuzzy_matches": report.fuzzy_matches,
                "issues": report.issues,
                "recommendations": report.recommendations,
            },
            indent=2,
        )
    )
    return 0 if report.found and not report.issues else 1


def cmd_xerox_preflight(args: argparse.Namespace) -> int:
    """Dedicated physical Xerox hardware readiness check before going live."""
    config_path = Path(args.config)
    config = load_config(config_path)
    report = build_printer_diagnostics(config.printer_name, config.sumatra_pdf_path)

    is_physical = report.printer is not None and report.printer.connection_type != "virtual"
    is_ready = report.printer is not None and report.printer.display_status == "Ready"
    toner_low = (
        report.printer is not None
        and "toner_low" in {f.lower() for f in report.printer.status_flags}
    )
    blockers: list[str] = list(report.issues)
    if config.environment == "production" and config.allow_virtual_test_printer:
        blockers.append("allow_virtual_test_printer must be false in production.")
    if not is_physical:
        blockers.append("No physical Xerox printer selected (virtual printer cannot certify production printing).")

    passed = (
        report.found
        and is_physical
        and is_ready
        and report.sumatra_pdf_found
        and report.spooler_service_status.lower() in ("running", "not_windows")
        and not blockers
    )
    payload = {
        "environment": config.environment,
        "ready_for_physical_test": passed,
        "physical_print_verified": False,
        "note": "Windows APIs cannot confirm ink on paper. Complete a real physical Xerox test print after preflight passes.",
        "spooler_service_status": report.spooler_service_status,
        "sumatra_pdf_found": report.sumatra_pdf_found,
        "sumatra_pdf_path": report.sumatra_pdf_path,
        "configured_printer": config.printer_name,
        "printer_is_physical": is_physical,
        "printer_status": report.printer.display_status if report.printer else "Not Detected",
        "connection_label": report.printer.connection_label if report.printer else None,
        "driver_name": report.printer.driver_name if report.printer else None,
        "port_name": report.printer.port_name if report.printer else None,
        "toner_low": toner_low,
        "capabilities": report.printer.capabilities.to_dict() if report.printer else None,
        "blockers": blockers,
        "recommendations": report.recommendations,
    }
    print(json.dumps(payload, indent=2))
    return 0 if passed else 1


def cmd_compatibility_report(args: argparse.Namespace) -> int:
    printers = list_windows_printers()
    report = build_compatibility_report(printers)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print(
        f"Agent One Compatibility Report "
        f"(total={report['total_detected']}, physical={report['physical_printers']}, "
        f"usb={report['usb_printers']}, network={report['network_printers']}, "
        f"bluetooth={report['bluetooth_printers']}, virtual={report['virtual_printers']})\n"
    )
    for item in report["printers"]:
        caps = item["capabilities"]
        print(f"- {item['name']} [{item['display_status']}]")
        print(f"  Connection : {item['connection_label']} ({item['port_name']})")
        print(f"  Driver     : {item['driver_name']}")
        print(f"  Profile    : {item['compatibility_profile']}")
        print(
            f"  Caps       : color={caps['supports_color']}, duplex={caps['supports_duplex']}, "
            f"max_copies={caps['max_copies']}, collate={caps['supports_collate']}, a4={caps['supports_a4']}"
        )
        for note in item["notes"]:
            print(f"  Note       : {note}")
    print(f"\nDisclaimer: {report['disclaimer']}")
    return 0


def cmd_check_printer(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    printer = find_printer(config.printer_name)
    if printer is None:
        print(f"Configured printer not found: '{config.printer_name}'")
        print("Run `python -m agent_one.cli diagnose-printer` for troubleshooting steps.")
        return 1
    print(
        json.dumps(
            {
                "name": printer.name,
                "connection_type": printer.connection_type,
                "connection_label": printer.connection_label,
                "display_status": printer.display_status,
                "connection_status": printer.connection_status,
                "driver_name": printer.driver_name,
                "port_name": printer.port_name,
                "status_flags": printer.status_flags,
                "queued_jobs": printer.queued_jobs,
                "capabilities": printer.capabilities.to_dict(),
            },
            indent=2,
        )
    )
    return 0


def cmd_set_token(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    token = getpass.getpass("Enter per-device Agent One bearer token (hidden): ").strip()
    store_agent_token(config.credential_service, config.credential_account, token)
    print(
        f"Token stored securely in OS credential store "
        f"(service='{config.credential_service}', account='{config.credential_account}')."
    )
    return 0


def cmd_test_connection(args: argparse.Namespace) -> int:
    from .api_client import AgentGatewayClient

    config = load_config(Path(args.config))
    token = load_agent_token(config)
    client = AgentGatewayClient(config.agent_gateway_url, token)
    try:
        data = client.health()
        print("Connection OK:", json.dumps(data, indent=2))
        return 0
    finally:
        client.close()


def cmd_verify_test_output(args: argparse.Namespace) -> int:
    result = verify_simulated_output_pdf(
        output_path=Path(args.output_pdf),
        source_page_count=args.source_pages,
        page_range=args.page_range,
        copies=args.copies,
    )
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.valid_pdf and result.pages_match else 1


def cmd_validate_pdf(args: argparse.Namespace) -> int:
    result = validate_pdf_file(Path(args.pdf))
    print(
        json.dumps(
            {
                "valid": result.valid,
                "page_count": result.page_count,
                "error": result.error,
            },
            indent=2,
        )
    )
    return 0 if result.valid else 1


def cmd_init_config(args: argparse.Namespace) -> int:
    """Creates a clean environment config file in AppData (never contains secrets)."""
    from .config import get_default_app_data_dir

    env = str(args.env or "production").strip().lower()
    target = Path(args.config)
    if target.exists() and not args.force:
        print(f"Config already exists at {target}. Use --force to overwrite.")
        return 0

    app_data = get_default_app_data_dir()
    app_data.mkdir(parents=True, exist_ok=True)
    defaults = load_public_backend_defaults()
    default_gw = defaults.get("agent_gateway_url") or (
        "https://<YOUR-PROD-PROJECT-REF>.supabase.co/functions/v1/agent-gateway"
    )
    template = {
        "environment": env,
        "agent_gateway_url": default_gw,
        "printer_name": "",
        "sumatra_pdf_path": find_sumatra_pdf() or "",
        "poll_interval_seconds": 5,
        "heartbeat_interval_seconds": 30,
        "spool_poll_interval_seconds": 2,
        "spool_timeout_seconds": 300,
        "temp_dir": "temp_jobs",
        "log_dir": "logs",
        "test_output_dir": "test_output",
        "backup_dir": "backups",
        "backup_retention_days": 7,
        "backup_interval_hours": 24,
        "allow_virtual_test_printer": env != "production",
        "max_pdf_bytes": 26214400,
        "credential_service": f"AgentOneXeroxPrintAgent-{env.capitalize()}",
        "credential_account": "default_agent",
    }
    if defaults.get("pair_device_url"):
        template["pair_device_url"] = defaults["pair_device_url"]
    if defaults.get("supabase_publishable_key"):
        template["supabase_publishable_key"] = defaults["supabase_publishable_key"]
    save_config(target, template)
    print(f"Initialized {env} config template at: {target}")
    if is_placeholder_gateway_url(default_gw):
        print("Next: open Agent One Status UI -> First-Time Setup, or configure URL and run `pair`.")
    else:
        print("Next: open Agent One Status UI -> enter your one-time pairing code (or run `pair`).")
    return 0


def cmd_version(_args: argparse.Namespace) -> int:
    import sys as _sys

    print(json.dumps({"app": "Agent One", "version": "1.0.1", "frozen": bool(getattr(_sys, "frozen", False))}, indent=2))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from .status_ui import collect_status_snapshot

    config = load_config(Path(args.config))
    print(json.dumps(collect_status_snapshot(config), indent=2))
    return 0


def cmd_status_ui(args: argparse.Namespace) -> int:
    from .status_ui import run_status_server

    config_path = Path(args.config)
    if not config_path.exists():
        cmd_init_config(argparse.Namespace(config=str(config_path), env="production", force=False))
    config = load_config(config_path)
    run_status_server(
        config=config,
        config_path=config_path,
        port=args.port,
        open_browser=not bool(getattr(args, "no_browser", False)),
    )
    return 0


def cmd_backup_config(args: argparse.Namespace) -> int:
    from .backup_recovery import create_config_backup
    from .logging_utils import record_structured_event
    from .service import load_or_create_instance_id

    config_path = Path(args.config)
    log_dir = config_path.resolve().parent / "logs"
    backup_dir = Path(args.output_dir) if args.output_dir else None
    if config_path.exists():
        try:
            cfg = load_config(config_path)
            log_dir = cfg.log_dir
        except Exception:
            pass

    instance_id = load_or_create_instance_id(log_dir)
    result = create_config_backup(
        config_path=config_path,
        backup_dir=backup_dir,
        instance_id=instance_id,
    )
    if result.ok:
        record_structured_event(
            log_dir,
            event="backup_created",
            instance_id=instance_id,
            backup_path=result.backup_path,
            sha256=result.sha256,
            source="cli",
        )
    else:
        record_structured_event(
            log_dir,
            event="backup_failed",
            level="ERROR",
            instance_id=instance_id,
            error=result.error,
            source="cli",
        )
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.ok else 1


def cmd_list_backups(args: argparse.Namespace) -> int:
    from .backup_recovery import list_config_backups

    config_path = Path(args.config)
    backup_dir = (
        Path(args.backup_dir)
        if args.backup_dir
        else config_path.resolve().parent / "backups"
    )
    items = list_config_backups(backup_dir)
    print(json.dumps({"backup_dir": str(backup_dir), "count": len(items), "backups": items}, indent=2))
    return 0


def cmd_backup_full(args: argparse.Namespace) -> int:
    from .api_client import AgentGatewayClient
    from .backup_recovery import create_full_local_backup
    from .logging_utils import record_structured_event
    from .service import load_or_create_instance_id

    config_path = Path(args.config)
    config = load_config(config_path)
    backup_dir = Path(args.output_dir) if args.output_dir else config.backup_dir
    keep_count = max(1, int(args.keep)) if args.keep is not None else config.backup_retention_days
    instance_id = load_or_create_instance_id(config.log_dir)

    db_export = None
    db_error = None
    try:
        token = load_agent_token(config)
        client = AgentGatewayClient(config.agent_gateway_url, token)
        try:
            db_export = client.export_backup()
        finally:
            client.close()
    except Exception as exc:
        db_error = str(exc)

    result = create_full_local_backup(
        config_path=config_path,
        backup_dir=backup_dir,
        instance_id=instance_id,
        db_export=db_export,
        db_error=db_error,
        keep_count=keep_count,
    )
    if result.ok:
        record_structured_event(
            config.log_dir,
            event="backup_created",
            instance_id=instance_id,
            source="cli_full",
            backup_path=result.backup_path,
            db_included=result.db_included,
            record_counts=result.record_counts,
            db_warning=result.db_warning,
            sha256=result.sha256,
            pruned_count=result.pruned_count,
        )
    else:
        record_structured_event(
            config.log_dir,
            event="backup_failed",
            level="ERROR",
            instance_id=instance_id,
            source="cli_full",
            error=result.error,
        )
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.ok else 1


def cmd_backup_history(args: argparse.Namespace) -> int:
    from .backup_recovery import read_backup_history

    config_path = Path(args.config)
    backup_dir = (
        Path(args.backup_dir)
        if args.backup_dir
        else config_path.resolve().parent / "backups"
    )
    entries = read_backup_history(backup_dir, limit=args.limit)
    print(json.dumps({"backup_dir": str(backup_dir), "count": len(entries), "history": entries}, indent=2))
    return 0


def cmd_verify_backup(args: argparse.Namespace) -> int:
    from .backup_recovery import verify_backup_file

    valid, bundle, err = verify_backup_file(Path(args.backup_file))
    print(
        json.dumps(
            {
                "valid": valid,
                "backup_version": bundle.get("backup_version") if bundle else None,
                "created_at": bundle.get("created_at") if bundle else None,
                "database_included": bool(bundle.get("database_included")) if bundle else False,
                "record_counts": bundle.get("record_counts") if bundle else None,
                "contains_secrets": bundle.get("contains_secrets") if bundle else None,
                "error": err,
            },
            indent=2,
        )
    )
    return 0 if valid else 1


def cmd_restore_full(args: argparse.Namespace) -> int:
    from .backup_recovery import restore_full_backup, verify_backup_file
    from .logging_utils import record_structured_event

    config_path = Path(args.config)
    backup_path = Path(args.backup_file)
    valid, bundle, err = verify_backup_file(backup_path)
    if not valid or bundle is None:
        print(json.dumps({"ok": False, "error": err or "Backup verification failed."}, indent=2))
        return 1

    print(
        f"Verified backup: {backup_path.name} "
        f"(created={bundle.get('created_at')}, db_included={bundle.get('database_included')}, "
        f"counts={bundle.get('record_counts')})"
    )

    confirmed = bool(args.yes)
    if not confirmed:
        answer = input("Type RESTORE to overwrite local agent_config.json (a .pre_restore.bak copy is saved first): ").strip()
        confirmed = answer == "RESTORE"

    result = restore_full_backup(
        backup_path=backup_path,
        target_config_path=config_path,
        confirm=confirmed,
    )
    log_dir = config_path.resolve().parent / "logs"
    record_structured_event(
        log_dir,
        event="config_restored" if result.ok else "config_restore_failed",
        level="INFO" if result.ok else "ERROR",
        backup_source=str(backup_path),
        error=result.error,
    )
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.ok else 1


def cmd_restore_config(args: argparse.Namespace) -> int:
    from .backup_recovery import restore_config_backup
    from .logging_utils import record_structured_event

    config_path = Path(args.config)
    backup_path = Path(args.backup_file)
    result = restore_config_backup(backup_path=backup_path, target_config_path=config_path)

    log_dir = config_path.resolve().parent / "logs"
    if result.ok:
        record_structured_event(
            log_dir,
            event="config_restored",
            restored_path=result.restored_path,
            backup_source=str(backup_path),
            pre_restore_backup_path=result.pre_restore_backup_path,
        )
        print(json.dumps(result.to_dict(), indent=2))
        print(
            "\nNote: Secrets are never stored in backups. Re-enter the device token with:\n"
            "  python -m agent_one.cli set-token"
        )
        return 0

    record_structured_event(
        log_dir,
        event="config_restore_failed",
        level="ERROR",
        backup_source=str(backup_path),
        error=result.error,
    )
    print(json.dumps(result.to_dict(), indent=2))
    return 1


def cmd_check_converters(args: argparse.Namespace) -> int:
    from .document_converter import find_libreoffice

    config_path = Path(args.config)
    lo_cfg = ""
    sumatra_path = ""
    if config_path.exists():
        cfg = load_config(config_path)
        lo_cfg = cfg.libreoffice_path
        sumatra_path = cfg.sumatra_pdf_path

    resolved_sumatra = find_sumatra_pdf(sumatra_path)
    pillow_ok = False
    reportlab_ok = False
    try:
        import PIL  # noqa: F401
        pillow_ok = True
    except Exception:
        pass
    try:
        import reportlab  # noqa: F401
        reportlab_ok = True
    except Exception:
        pass

    lo_path = find_libreoffice(lo_cfg)
    sumatra_ok = bool(resolved_sumatra)
    result = {
        "direct_pdf_sumatra": {"available": sumatra_ok, "path": resolved_sumatra},
        "images_jpg_png_pillow": {"available": pillow_ok},
        "text_and_pdf_reportlab": {"available": reportlab_ok},
        "office_libreoffice": {
            "available": bool(lo_path),
            "path": lo_path,
            "required_for": ["DOC", "DOCX", "PPT", "PPTX", "XLS", "XLSX"],
            "install_hint": None
            if lo_path
            else "Install LibreOffice from https://www.libreoffice.org/download/ or run: winget install TheDocumentFoundation.LibreOffice",
        },
    }
    print(json.dumps(result, indent=2))
    return 0 if (sumatra_ok and pillow_ok and reportlab_ok) else 1


def cmd_first_time_setup(args: argparse.Namespace) -> int:
    """Interactive beginner-friendly setup wizard for customer Windows PCs."""
    from .api_client import AgentGatewayClient
    from .document_converter import find_libreoffice
    from .printer_windows import build_printer_diagnostics, list_windows_printers, suggest_xerox_printers

    config_path = Path(args.config)
    print("=" * 64)
    print("  AGENT ONE — FIRST-TIME CUSTOMER PC SETUP")
    print("=" * 64)
    print()

    # 1. Verify SumatraPDF
    sumatra = find_sumatra_pdf()
    if sumatra:
        print(f"[OK]   1. SumatraPDF ready      : {sumatra}")
    else:
        print("[FAIL] 1. SumatraPDF NOT found. Re-run AgentOneSetup-1.0.0.exe.")

    # 2. Verify LibreOffice
    lo = find_libreoffice()
    if lo:
        print(f"[OK]   2. LibreOffice ready     : {lo}")
    else:
        print("[WARN] 2. LibreOffice NOT found (needed for DOC/DOCX/PPT/PPTX/XLS/XLSX).")
        print("          Run: powershell -ExecutionPolicy Bypass -File scripts\\setup_office_support.ps1")

    # 3. Verify Pillow & ReportLab
    try:
        import PIL  # noqa: F401
        import reportlab  # noqa: F401
        print("[OK]   3. Image & TXT converters: Ready (Pillow + ReportLab)")
    except Exception as exc:
        print(f"[FAIL] 3. Converter runtime missing: {exc}")

    # 4. Initialize production config if absent
    if not config_path.exists():
        print(f"[INFO] 4. Creating production config at: {config_path}")
        init_ns = argparse.Namespace(config=str(config_path), env="production", force=False)
        cmd_init_config(init_ns)
    else:
        print(f"[OK]   4. Config file found     : {config_path}")

    # 5. Detect & automatically select physical Xerox printer (NEVER auto-select virtual PDF/OneNote)
    from .printer_windows import auto_select_xerox_printer

    printers = list_windows_printers()
    print(f"\n[INFO] 5. Detected {len(printers)} Windows printer(s):")
    xerox_hits = suggest_xerox_printers(printers)
    for idx, p in enumerate(printers, start=1):
        tag = " [XEROX MATCH]" if p in xerox_hits else (" [VIRTUAL - TEST ONLY]" if p.connection_type == "virtual" else "")
        print(f"          {idx}. {p.name} — {p.connection_label} [{p.display_status}]{tag}")

    cfg = load_config(config_path)
    if not cfg.printer_name:
        sel = auto_select_xerox_printer(
            printers=printers,
            configured_name="",
            production_mode=(cfg.environment == "production"),
        )
        if sel.status == "auto_selected" and sel.printer is not None:
            _persist_selected_printer(config_path, sel.printer.name)
            cfg = load_config(config_path)
            print(f"[OK]   6. {sel.message}")
            caps = sel.printer.capabilities
            print(f"          Status={sel.printer.display_status} | A4={caps.supports_a4} | Colour={caps.supports_color} | Duplex={caps.supports_duplex} | Collate={caps.supports_collate}")
            if caps.supports_a4 is not True:
                print("          [ACTION] Open Windows Settings -> Printers & scanners -> select this Xerox printer ->")
                print("                   Printing preferences / Printer properties -> set default Paper Size to A4.")
        elif sel.status == "ambiguous" and sys.stdin.isatty():
            print(f"\n[NEXT] {sel.message}")
            cmd_select_printer(argparse.Namespace(config=str(config_path), name=None))
            cfg = load_config(config_path)
        else:
            print(f"\n[WARN] {sel.message}")
    else:
        print(f"[OK]   6. Selected printer      : {cfg.printer_name}")
        diag = build_printer_diagnostics(cfg.printer_name, cfg.sumatra_pdf_path)
        if diag.printer:
            caps = diag.printer.capabilities
            print(f"          Status={diag.printer.display_status} | A4={caps.supports_a4} | Colour={caps.supports_color} | Duplex={caps.supports_duplex} | Collate={caps.supports_collate}")
            if caps.supports_a4 is not True:
                print("          [ACTION] Open Windows Settings -> Printers & scanners -> select this Xerox printer ->")
                print("                   Printing preferences / Printer properties -> set default Paper Size to A4.")
                print("                   (Agent One never modifies Windows driver defaults silently.)")
            else:
                print("          [TIP] Confirm Windows driver default Paper Size is set to A4 for consistent scaling.")
        for issue in diag.issues:
            print(f"          [WARN] {issue}")

    # 7. Check Gateway URL & Credential Manager token (NEVER print secret values!)
    if is_placeholder_gateway_url(cfg.agent_gateway_url):
        print(f"\n[NEXT] 7. Server URL not configured yet inside:\n          {config_path}")
        print("          Open Agent One Status UI -> First-Time Setup.")
    else:
        print(f"\n[OK]   7. Cloud gateway URL     : configured")

    try:
        token = load_agent_token(cfg)
        client = AgentGatewayClient(cfg.agent_gateway_url, token, timeout=15.0)
        try:
            health = client.health()
            print(f"[OK]   8. Cloud connection      : OK (device authenticated={bool(health.get('ok'))})")
        finally:
            client.close()
    except Exception as exc:
        print(f"[NEXT] 8. Device credentials    : {exc}")
        print("          Open Agent One Status UI and enter your pairing code (or run: AgentOne pair)")

    print("\n" + "=" * 64)
    print("  NEXT STEPS:")
    print("   - Start Agent One UI : AgentOne status-ui --port 8787")
    print("   - Start background   : AgentOne run")
    print("   - Xerox preflight    : AgentOne xerox-preflight")
    print("   - Check converters   : AgentOne check-converters")
    print("  (Simulated printing NEVER confirms physical Xerox paper output.)")
    print("=" * 64)
    return 0


def cmd_pair(args: argparse.Namespace) -> int:
    """Pairs this PC using a one-time 10-minute admin pairing code."""
    from .api_client import PairingError, pair_device_with_code
    from .config import derive_pair_device_url

    config_path = Path(args.config)
    config = load_config(config_path)
    pair_url = derive_pair_device_url(config.agent_gateway_url, config.pair_device_url)
    if not pair_url:
        print("Server URL is not configured yet. Configure agent_gateway_url first.")
        return 1

    code = str(args.code or "").strip()
    if not code:
        code = input("Enter 8-character pairing code (e.g. ABCD-EFGH): ").strip()
    if not code:
        print("Pairing cancelled.")
        return 1

    printer_name = (args.printer or config.printer_name or "").strip()
    driver_name = ""
    if printer_name:
        pr = find_printer(printer_name)
        if pr is not None:
            driver_name = pr.driver_name

    try:
        result = pair_device_with_code(
            pair_url=pair_url,
            pairing_code=code,
            printer_name=printer_name,
            driver_name=driver_name,
            publishable_key=config.supabase_publishable_key,
        )
    except PairingError as exc:
        print(f"Pairing failed: {exc}")
        return 1

    store_agent_token(config.credential_service, config.credential_account, result.device_token)
    raw = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    if result.agent_gateway_url:
        raw["agent_gateway_url"] = result.agent_gateway_url
    if printer_name:
        raw["printer_name"] = printer_name
    save_config(config_path, raw)

    print(
        f"Paired successfully as '{result.device_label}' "
        f"(printer='{printer_name or result.printer_name}').\n"
        "Device credential stored securely in Windows Credential Manager."
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .service import AgentOneService

    config_path = Path(args.config)
    config = load_config(config_path)
    logger = configure_logging(config.log_dir)
    service = AgentOneService(config, logger, config_path=config_path)

    def _handle_stop(_signum: int, _frame: object) -> None:
        logger.info("Shutdown signal received; stopping after current cycle.")
        service.request_stop()

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    service.run_forever()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-one", description="Agent One Windows Print Agent")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to agent_config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-printers", help="Detect and list installed Windows printers")
    select_p = sub.add_parser("select-printer", help="Select and persist default printer in agent_config.json")
    select_p.add_argument("--name", help="Exact Windows printer name (non-interactive)")
    diag_p = sub.add_parser("diagnose-printer", help="Run troubleshooting diagnostics for a printer")
    diag_p.add_argument("--name", help="Optional printer name override")
    sub.add_parser("xerox-preflight", help="Run dedicated physical Xerox hardware readiness check")
    compat_p = sub.add_parser(
        "compatibility-report",
        help="Show driver compatibility report across all Windows printers",
    )
    compat_p.add_argument("--json", action="store_true", help="Emit JSON output")
    sub.add_parser("check-printer", help="Inspect the configured printer and capabilities")
    sub.add_parser("set-token", help="Store the scoped device token in Windows Credential Manager")
    pair_p = sub.add_parser("pair", help="Pair this PC using a one-time 10-minute pairing code")
    pair_p.add_argument("--code", help="8-character pairing code (e.g. ABCD-EFGH)")
    pair_p.add_argument("--printer", help="Optional Windows printer name override")
    sub.add_parser("test-connection", help="Test authenticated connectivity to agent-gateway")
    validate_p = sub.add_parser("validate-pdf", help="Validate a local PDF before printing")
    validate_p.add_argument("pdf", help="Path to PDF file")
    verify_p = sub.add_parser(
        "verify-test-output",
        help="Verify page count and copies of a SIMULATED PRINTING output PDF",
    )
    verify_p.add_argument("output_pdf", help="Path to generated output PDF")
    verify_p.add_argument("--source-pages", type=int, required=True, help="Actual page count of source PDF")
    verify_p.add_argument("--copies", type=int, default=1, help="Number of copies requested")
    verify_p.add_argument("--page-range", default="all", help="Requested page range (e.g. '1-3, 5' or 'all')")
    sub.add_parser("version", help="Print Agent One version and runtime mode")
    init_p = sub.add_parser("init-config", help="Initialize clean non-secret config in AppData")
    init_p.add_argument("--env", choices=["development", "testing", "production"], default="production")
    init_p.add_argument("--force", action="store_true", help="Overwrite existing config file")
    sub.add_parser("status", help="Print local JSON diagnostic status snapshot")
    backup_p = sub.add_parser("backup-config", help="Create a verified, secret-free backup of agent_config.json")
    backup_p.add_argument("--output-dir", help="Optional custom backup directory")
    list_bk_p = sub.add_parser("list-backups", help="List and verify saved config backups")
    list_bk_p.add_argument("--backup-dir", help="Optional custom backup directory")
    restore_p = sub.add_parser("restore-config", help="Verify checksum and restore a saved config backup")
    restore_p.add_argument("backup_file", help="Path to backup JSON file")
    bk_full_p = sub.add_parser("backup-full", help="Create a Free-Plan local backup (DB + config + pricing)")
    bk_full_p.add_argument("--keep", type=int, help="Daily backup copies to keep (default from config: 7)")
    bk_full_p.add_argument("--output-dir", help="Optional custom backup directory")
    bk_hist_p = sub.add_parser("backup-history", help="Show recorded backup dates, times, and results")
    bk_hist_p.add_argument("--backup-dir", help="Optional custom backup directory")
    bk_hist_p.add_argument("--limit", type=int, default=30, help="Number of history records to show")
    bk_ver_p = sub.add_parser("verify-backup", help="Validate backup JSON structure and SHA-256 checksum")
    bk_ver_p.add_argument("backup_file", help="Path to backup JSON file")
    rst_full_p = sub.add_parser("restore-full", help="Admin-only verified restore with explicit confirmation")
    rst_full_p.add_argument("backup_file", help="Path to backup JSON file")
    rst_full_p.add_argument("--yes", action="store_true", help="Skip interactive confirmation prompt")
    ui_p = sub.add_parser("status-ui", help="Start lightweight localhost status interface (127.0.0.1)")
    ui_p.add_argument("--port", type=int, default=8787, help="Localhost port (default: 8787)")
    ui_p.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser")
    sub.add_parser("first-time-setup", help="Beginner-friendly step-by-step setup check for customer PCs")
    sub.add_parser("check-converters", help="Check PDF, image, text, and Office (LibreOffice) converters")
    sub.add_parser("run", help="Run the continuous background print agent loop")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dispatch = {
        "list-printers": cmd_list_printers,
        "select-printer": cmd_select_printer,
        "diagnose-printer": cmd_diagnose_printer,
        "xerox-preflight": cmd_xerox_preflight,
        "compatibility-report": cmd_compatibility_report,
        "check-printer": cmd_check_printer,
        "set-token": cmd_set_token,
        "pair": cmd_pair,
        "test-connection": cmd_test_connection,
        "validate-pdf": cmd_validate_pdf,
        "verify-test-output": cmd_verify_test_output,
        "version": cmd_version,
        "init-config": cmd_init_config,
        "status": cmd_status,
        "backup-config": cmd_backup_config,
        "list-backups": cmd_list_backups,
        "restore-config": cmd_restore_config,
        "backup-full": cmd_backup_full,
        "backup-history": cmd_backup_history,
        "verify-backup": cmd_verify_backup,
        "restore-full": cmd_restore_full,
        "status-ui": cmd_status_ui,
        "first-time-setup": cmd_first_time_setup,
        "check-converters": cmd_check_converters,
        "run": cmd_run,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
