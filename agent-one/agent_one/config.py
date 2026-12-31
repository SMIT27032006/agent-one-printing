"""Configuration loader, Windows AppData paths, and Credential Manager token helpers."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any

VALID_ENVIRONMENTS = frozenset({"development", "testing", "production"})

_PLACEHOLDER_MARKERS = ("<YOUR-", "YOUR-PROD-PROJECT-REF", "YOUR-PROJECT")


def is_placeholder_gateway_url(url: str) -> bool:
    """Returns True when agent_gateway_url is blank or still an unedited template placeholder."""
    cleaned = str(url or "").strip()
    if not cleaned:
        return True
    upper = cleaned.upper()
    return any(marker in upper for marker in _PLACEHOLDER_MARKERS)


def derive_pair_device_url(gateway_url: str, configured_pair_url: str = "") -> str:
    """Derives the `pair-device` Edge Function URL from the configured backend URL."""
    explicit = str(configured_pair_url or "").strip().rstrip("/")
    if explicit:
        return explicit
    gw = str(gateway_url or "").strip().rstrip("/")
    if not gw or is_placeholder_gateway_url(gw):
        return ""
    if gw.endswith("/functions/v1/agent-gateway"):
        return gw[: -len("/agent-gateway")] + "/pair-device"
    if "/functions/v1/" in gw:
        return gw.split("/functions/v1/", 1)[0] + "/functions/v1/pair-device"
    return gw + "/functions/v1/pair-device"


def load_public_backend_defaults() -> dict[str, str]:
    """
    Loads OPTIONAL non-secret backend locator defaults bundled at build time
    (Supabase project URL and publishable/anon key ONLY).
    Refuses any secret key prefix (`sb_secret_`, JWT service_role) defensively.
    """
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / "configs" / "public_backend.json")
        candidates.append(exe_dir / "configs" / "public_backend.json")
    else:
        repo_cfg = Path(__file__).resolve().parent.parent / "configs" / "public_backend.json"
        candidates.append(repo_cfg)

    for path in candidates:
        if not path.exists() or not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if not isinstance(raw, dict):
            continue
        supa_url = str(raw.get("supabase_url", "")).strip().rstrip("/")
        gw_url = str(raw.get("agent_gateway_url", "")).strip().rstrip("/")
        pair_url = str(raw.get("pair_device_url", "")).strip().rstrip("/")
        pub_key = str(raw.get("supabase_publishable_key", "")).strip()

        # Defense-in-depth: NEVER load a secret/service_role key even if misplaced
        if pub_key.startswith("sb_secret_") or pub_key.lower().startswith("eyj"):
            pub_key = ""

        if supa_url and not gw_url:
            gw_url = f"{supa_url}/functions/v1/agent-gateway"
        if supa_url and not pair_url:
            pair_url = f"{supa_url}/functions/v1/pair-device"

        return {
            "supabase_url": supa_url,
            "agent_gateway_url": gw_url,
            "pair_device_url": pair_url,
            "supabase_publishable_key": pub_key,
        }
    return {}

WINDOWS_SUMATRA_CANDIDATES = (
    r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
    r"C:\Program Files (x86)\SumatraPDF\SumatraPDF.exe",
)


def find_sumatra_pdf(configured_path: str = "") -> str | None:
    """
    Auto-detects SumatraPDF.exe across configured path (only if valid),
    PATH, standard Program Files folders, and per-user LocalAppData installs.
    """
    candidates: list[str] = []
    if configured_path and configured_path.strip():
        candidates.append(configured_path.strip())

    for cmd_name in ("SumatraPDF", "SumatraPDF.exe"):
        found = shutil.which(cmd_name)
        if found:
            candidates.append(found)

    candidates.extend(WINDOWS_SUMATRA_CANDIDATES)

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        base = Path(local_app_data)
        candidates.append(str(base / "SumatraPDF" / "SumatraPDF.exe"))
        candidates.append(str(base / "Programs" / "SumatraPDF" / "SumatraPDF.exe"))

    # Bundled offline fallback inside Agent One installation (or dev repo)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(str(exe_dir / "deps" / "SumatraPDF" / "SumatraPDF.exe"))
    else:
        repo_deps = Path(__file__).resolve().parent.parent / "deps" / "SumatraPDF" / "SumatraPDF.exe"
        candidates.append(str(repo_deps))

    for cand in candidates:
        p = Path(cand)
        if p.exists() and p.is_file():
            return str(p)
    return None


def get_default_app_data_dir() -> Path:
    """Returns %LOCALAPPDATA%\\AgentOne on Windows (never inside Program Files)."""
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data) / "AgentOne"
        return Path.home() / "AppData" / "Local" / "AgentOne"
    return Path.home() / ".local" / "share" / "AgentOne"


def get_default_config_path() -> Path:
    """
    When running as a packaged frozen executable (AgentOne.exe), defaults to
    %LOCALAPPDATA%\\AgentOne\\agent_config.json. In dev mode, uses ./agent_config.json.
    """
    if getattr(sys, "frozen", False):
        return get_default_app_data_dir() / "agent_config.json"
    return Path("agent_config.json")


DEFAULT_CONFIG_PATH = get_default_config_path()


@dataclass(frozen=True)
class AgentConfig:
    agent_gateway_url: str
    printer_name: str
    sumatra_pdf_path: str
    libreoffice_path: str = ""
    max_printable_pages: int = 200
    environment: str = "development"  # development | testing | production
    poll_interval_seconds: float = 5.0
    heartbeat_interval_seconds: float = 30.0
    spool_poll_interval_seconds: float = 2.0
    spool_timeout_seconds: float = 300.0
    temp_dir: Path = Path("temp_jobs")
    log_dir: Path = Path("logs")
    test_output_dir: Path = Path("test_output")
    backup_dir: Path = Path("backups")
    backup_retention_days: int = 7
    backup_interval_hours: float = 24.0
    allow_virtual_test_printer: bool = False
    max_pdf_bytes: int = 25 * 1024 * 1024
    credential_service: str = "AgentOneXeroxPrintAgent"
    credential_account: str = "default_agent"
    pair_device_url: str = ""
    supabase_publishable_key: str = ""

    @property
    def base_dir(self) -> Path:
        return self.log_dir.parent


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> AgentConfig:
    if not config_path.exists():
        raise FileNotFoundError(
            f"Config file not found: {config_path}. "
            "Run `init-config` (or copy an environment example config) first."
        )

    raw: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
    url = str(raw.get("agent_gateway_url", "")).strip()
    if not url.startswith("https://") and not url.startswith("http://localhost"):
        raise ValueError(
            "agent_gateway_url must be a valid https:// Edge Function URL "
            "(or http://localhost for local testing)."
        )

    environment = str(raw.get("environment", "development")).strip().lower()
    if environment not in VALID_ENVIRONMENTS:
        raise ValueError(
            f"Invalid environment '{environment}'. Must be development, testing, or production."
        )

    allow_virtual = bool(raw.get("allow_virtual_test_printer", False))
    if environment == "production" and allow_virtual:
        raise ValueError(
            "Production config refuses allow_virtual_test_printer=true to prevent "
            "simulated PDFs from being mistaken for physical prints."
        )

    base = config_path.resolve().parent
    temp_dir = Path(str(raw.get("temp_dir", "temp_jobs")))
    log_dir = Path(str(raw.get("log_dir", "logs")))
    test_output_dir = Path(str(raw.get("test_output_dir", "test_output")))
    backup_dir = Path(str(raw.get("backup_dir", "backups")))
    if not temp_dir.is_absolute():
        temp_dir = base / temp_dir
    if not log_dir.is_absolute():
        log_dir = base / log_dir
    if not test_output_dir.is_absolute():
        test_output_dir = base / test_output_dir
    if not backup_dir.is_absolute():
        backup_dir = base / backup_dir

    raw_sumatra = str(raw.get("sumatra_pdf_path", "")).strip()
    resolved_sumatra = find_sumatra_pdf(raw_sumatra) or raw_sumatra

    defaults = load_public_backend_defaults()
    resolved_gateway = url.rstrip("/")
    if is_placeholder_gateway_url(resolved_gateway) and defaults.get("agent_gateway_url"):
        resolved_gateway = defaults["agent_gateway_url"].rstrip("/")

    raw_pair_url = str(raw.get("pair_device_url", "")).strip()
    resolved_pair_url = derive_pair_device_url(
        resolved_gateway,
        raw_pair_url or defaults.get("pair_device_url", ""),
    )

    raw_pub_key = str(raw.get("supabase_publishable_key", "")).strip()
    if raw_pub_key.startswith("sb_secret_") or raw_pub_key.lower().startswith("eyj"):
        raw_pub_key = ""
    resolved_pub_key = raw_pub_key or defaults.get("supabase_publishable_key", "")

    return AgentConfig(
        agent_gateway_url=resolved_gateway,
        printer_name=str(raw.get("printer_name", "")).strip(),
        sumatra_pdf_path=resolved_sumatra,
        libreoffice_path=str(raw.get("libreoffice_path", "")).strip(),
        max_printable_pages=max(1, min(1000, int(raw.get("max_printable_pages", 200)))),
        environment=environment,
        poll_interval_seconds=max(2.0, float(raw.get("poll_interval_seconds", 5.0))),
        heartbeat_interval_seconds=max(10.0, float(raw.get("heartbeat_interval_seconds", 30.0))),
        spool_poll_interval_seconds=max(1.0, float(raw.get("spool_poll_interval_seconds", 2.0))),
        spool_timeout_seconds=max(30.0, float(raw.get("spool_timeout_seconds", 300.0))),
        temp_dir=temp_dir,
        log_dir=log_dir,
        test_output_dir=test_output_dir,
        backup_dir=backup_dir,
        backup_retention_days=max(1, min(90, int(raw.get("backup_retention_days", 7)))),
        backup_interval_hours=max(1.0, min(168.0, float(raw.get("backup_interval_hours", 24.0)))),
        allow_virtual_test_printer=allow_virtual,
        max_pdf_bytes=int(raw.get("max_pdf_bytes", 25 * 1024 * 1024)),
        credential_service=str(raw.get("credential_service", "AgentOneXeroxPrintAgent")),
        credential_account=str(raw.get("credential_account", "default_agent")),
        pair_device_url=resolved_pair_url,
        supabase_publishable_key=resolved_pub_key,
    )


def save_config(config_path: Path, data: dict[str, Any]) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def store_agent_token(service: str, account: str, token: str) -> None:
    """Stores the scoped per-device agent token in Windows Credential Manager (DPAPI)."""
    import keyring

    cleaned = token.strip()
    if len(cleaned) < 24:
        raise ValueError("Agent token must be at least 24 characters.")
    keyring.set_password(service, account, cleaned)


def load_agent_token(config: AgentConfig) -> str:
    """
    Loads the scoped per-device agent token from Windows Credential Manager.
    Falls back to AGENT_ONE_TOKEN env var ONLY for headless CI/testing.
    Never reads or expects a Supabase service_role key.
    """
    env_token = os.environ.get("AGENT_ONE_TOKEN", "").strip()
    if env_token:
        return env_token

    try:
        import keyring

        token = keyring.get_password(config.credential_service, config.credential_account)
    except Exception as exc:
        raise RuntimeError(f"Could not access OS credential store: {exc}") from exc

    if not token:
        raise RuntimeError(
            "No Agent One device token found in Windows Credential Manager. "
            "Pair this PC using the First-Time Setup screen or run: AgentOne pair"
        )
    return token.strip()


def has_agent_token(config: AgentConfig) -> bool:
    """Returns True when a device credential exists (never returns or logs its value)."""
    try:
        return bool(load_agent_token(config))
    except Exception:
        return False


def require_windows() -> None:
    if sys.platform != "win32":
        raise RuntimeError("Windows printer operations are only supported on Windows.")
