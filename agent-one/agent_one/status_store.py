"""Lightweight local runtime status persistence & process inspection for Agent One."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from .logging_utils import redact_sensitive_text


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class AgentRuntimeStatus:
    state: str = "stopped"  # running | stopped | error
    pid: int | None = None
    agent_instance_id: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    supabase_connected: bool | None = None
    supabase_last_ok_at: str | None = None
    supabase_error: str | None = None
    printer_name: str = ""
    printer_detected: bool | None = None
    printer_status: str = "Unknown"
    printer_connection_label: str = ""
    is_simulated_printer: bool = False
    pending_orders_note: str = "Unknown"
    pending_orders_count: int | None = None
    current_job: dict[str, Any] | None = None
    operator_state: str = "Ready"
    error_code: str | None = None
    error_action: str | None = None
    last_error: str | None = None
    recent_errors: list[str] = field(default_factory=list)


def get_status_file_path(log_dir: Path) -> Path:
    return log_dir / "agent_status.json"


def write_runtime_status(log_dir: Path, status: AgentRuntimeStatus) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    status.updated_at = utc_now_iso()
    target = get_status_file_path(log_dir)
    tmp = log_dir / "agent_status.json.tmp"
    payload = asdict(status)
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def read_runtime_status(log_dir: Path) -> dict[str, Any]:
    path = get_status_file_path(log_dir)
    if not path.exists():
        return asdict(AgentRuntimeStatus())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return asdict(AgentRuntimeStatus())


def find_running_agent_pids() -> list[int]:
    """Returns PIDs of running Agent One worker processes (dev Python OR packaged AgentOne.exe)."""
    current_pid = os.getpid()
    if sys.platform != "win32":
        return []
    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            (
                "Get-CimInstance Win32_Process | "
                "Where-Object { "
                "  ($_.Name -like 'python*' -and $_.CommandLine -like '*agent_one.cli*' -and $_.CommandLine -like '* run*') -or "
                "  ($_.Name -ieq 'AgentOne.exe' -and $_.CommandLine -like '* run*') "
                "} | Select-Object -ExpandProperty ProcessId"
            ),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=8)
        if res.returncode != 0:
            return []
        pids: list[int] = []
        for line in res.stdout.splitlines():
            val = line.strip()
            if val.isdigit():
                pid = int(val)
                if pid != current_pid:
                    pids.append(pid)
        return pids
    except Exception:
        return []


def read_recent_log_lines(log_dir: Path, limit: int = 50) -> tuple[list[str], list[str]]:
    """Returns (recent_lines, recent_error_lines), safely redacted."""
    log_file = log_dir / "agent_one.log"
    if not log_file.exists():
        return [], []
    try:
        raw_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return [], []

    tail = [redact_sensitive_text(line) for line in raw_lines[-limit:]]
    errors = [line for line in tail if re.search(r"\|\s*(ERROR|WARNING)\s*\|", line)]
    return tail, errors[-10:]


def infer_last_job_from_logs(lines: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    """Fallback when reading status of an already-running process before status file existed."""
    claim_re = re.compile(
        r"Claimed order=(\S+) queue=#(\d+) \(pages=(\d+), mode=(\S+), sides=(\S+), copies=(\d+), range=([^)]+)\)"
    )
    done_re = re.compile(r"(Completed|Failed) order=(\S+)")
    active: dict[str, Any] | None = None
    last_error: str | None = None

    for line in lines:
        m_claim = claim_re.search(line)
        if m_claim:
            active = {
                "order_number": m_claim.group(1),
                "queue_number": int(m_claim.group(2)),
                "document_page_count": int(m_claim.group(3)),
                "print_mode": m_claim.group(4),
                "print_sides": m_claim.group(5),
                "copies": int(m_claim.group(6)),
                "page_range": m_claim.group(7),
                "stage": "processing",
            }
            continue
        m_done = done_re.search(line)
        if m_done:
            if active and active.get("order_number") == m_done.group(2):
                active = None
            if m_done.group(1) == "Failed":
                last_error = line
    return active, last_error

