"""HTTPS client for the restricted Supabase `agent-gateway` Edge Function."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any

import httpx


class AgentAuthError(RuntimeError):
    """Raised when agent-gateway rejects device credentials (HTTP 401/403)."""


_TRANSIENT_HTTP_ERRORS = (
    httpx.ReadTimeout,
    httpx.ConnectTimeout,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.ConnectError,
)


@dataclass(frozen=True)
class ClaimedJob:
    queue_id: str
    order_id: str
    order_number: str
    queue_number: int
    claim_token: str
    printer_device_id: str
    document_name: str
    document_page_count: int
    print_mode: str
    print_sides: str
    copies: int
    page_range: str
    signed_download_url: str


class AgentGatewayClient:
    """
    Communicates exclusively with `agent-gateway` using a scoped per-device
    bearer token. Never stores or uses a Supabase service_role key.
    """

    def __init__(self, gateway_url: str, device_token: str, timeout: float = 20.0) -> None:
        self._gateway_url = gateway_url.rstrip("/")
        self._client = httpx.Client(
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {device_token}",
                "Content-Type": "application/json",
            },
        )

    def close(self) -> None:
        self._client.close()

    def _post(self, payload: dict[str, Any], retry_transient: bool = False) -> dict[str, Any]:
        attempts = 3 if retry_transient else 1
        last_exc: Exception | None = None
        for attempt in range(attempts):
            try:
                response = self._client.post(self._gateway_url, json=payload)
                if response.status_code in (401, 403):
                    raise AgentAuthError(
                        f"Device authentication failed (HTTP {response.status_code}). "
                        "Verify device registration and run 'AgentOne set-token'."
                    )
                response.raise_for_status()
                return response.json()
            except AgentAuthError:
                raise
            except _TRANSIENT_HTTP_ERRORS as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def health(self) -> dict[str, Any]:
        return self._post({"action": "health"}, retry_transient=True)

    def heartbeat(
        self,
        connection_status: str,
        driver_name: str | None = None,
        capabilities: dict[str, Any] | None = None,
    ) -> None:
        self._post(
            {
                "action": "heartbeat",
                "connection_status": connection_status,
                "driver_name": driver_name,
                "capabilities": capabilities,
            },
            retry_transient=True,
        )

    def claim_next_job(
        self,
        agent_instance_id: str | None = None,
        lease_seconds: int = 180,
    ) -> ClaimedJob | None:
        payload: dict[str, Any] = {
            "action": "claim",
            "lease_seconds": lease_seconds,
        }
        if agent_instance_id:
            payload["agent_instance_id"] = agent_instance_id
        data = self._post(payload)
        raw = data.get("job")
        if not raw:
            return None
        return ClaimedJob(
            queue_id=str(raw["queue_id"]),
            order_id=str(raw["order_id"]),
            order_number=str(raw["order_number"]),
            queue_number=int(raw["queue_number"]),
            claim_token=str(raw["claim_token"]),
            printer_device_id=str(raw["printer_device_id"]),
            document_name=str(raw["document_name"]),
            document_page_count=int(raw["document_page_count"]),
            print_mode=str(raw["print_mode"]),
            print_sides=str(raw["print_sides"]),
            copies=int(raw["copies"]),
            page_range=str(raw["page_range"]),
            signed_download_url=str(raw["signed_download_url"]),
        )

    def renew_lease(
        self,
        queue_id: str,
        claim_token: str,
        lease_seconds: int = 180,
    ) -> bool:
        try:
            data = self._post(
                {
                    "action": "renew_lease",
                    "queue_id": queue_id,
                    "claim_token": claim_token,
                    "lease_seconds": lease_seconds,
                }
            )
            return bool(data.get("ok"))
        except Exception:
            return False

    def report_status(
        self,
        queue_id: str,
        claim_token: str,
        next_status: str,
        failure_reason: str | None = None,
        windows_print_job_id: int | None = None,
        windows_printer_name: str | None = None,
        outcome_uncertain: bool = False,
    ) -> dict[str, Any]:
        return self._post(
            {
                "action": "status",
                "queue_id": queue_id,
                "claim_token": claim_token,
                "next_status": next_status,
                "failure_reason": failure_reason,
                "windows_print_job_id": windows_print_job_id,
                "windows_printer_name": windows_printer_name,
                "outcome_uncertain": outcome_uncertain,
            },
            retry_transient=True,
        )

    def export_backup(self) -> dict[str, Any]:
        """
        Requests a Free-Plan non-secret logical database export from `agent-gateway`
        using the scoped device bearer token. Never uses or exposes service_role.
        """
        return self._post({"action": "export_backup"})

    def retry_pending_cleanups(self, limit: int = 5, max_attempts: int = 5) -> list[dict[str, Any]]:
        """
        Requests server-side retry of pending/failed Storage PDF deletions for
        already-completed orders. Never triggers re-printing.
        Returns an empty list cleanly if the remote gateway does not support
        `cleanup_pending` yet.
        """
        try:
            data = self._post(
                {
                    "action": "cleanup_pending",
                    "limit": limit,
                    "max_attempts": max_attempts,
                }
            )
            results = data.get("results")
            return results if isinstance(results, list) else []
        except Exception:
            return []

    def download_private_pdf(
        self,
        signed_url: str,
        destination: Path,
        max_bytes: int,
    ) -> None:
        """
        Downloads a PDF using a short-lived signed URL into a local temp path.
        Never logs the signed URL or PDF contents.
        """
        destination.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        with httpx.stream("GET", signed_url, timeout=60.0) as response:
            response.raise_for_status()
            with destination.open("wb") as handle:
                for chunk in response.iter_bytes(chunk_size=65536):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(
                            f"Downloaded stream exceeded max_pdf_bytes ({max_bytes})."
                        )
                    handle.write(chunk)

