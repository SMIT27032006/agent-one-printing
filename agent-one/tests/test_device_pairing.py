"""Unit & security regression tests for one-time device pairing & First-Time Setup UI."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx

from agent_one.api_client import PairingError, pair_device_with_code
from agent_one.config import (
    AgentConfig,
    derive_pair_device_url,
    is_placeholder_gateway_url,
    load_public_backend_defaults,
)
from agent_one.status_ui import (
    _build_friendly_alert,
    _complete_pairing_from_ui,
    _start_agent_process,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _make_cfg(tmp: Path, url: str = "https://example.supabase.co/functions/v1/agent-gateway") -> AgentConfig:
    return AgentConfig(
        agent_gateway_url=url,
        printer_name="",
        sumatra_pdf_path="",
        temp_dir=tmp / "temp_jobs",
        log_dir=tmp / "logs",
        test_output_dir=tmp / "test_output",
        backup_dir=tmp / "backups",
        environment="production",
        allow_virtual_test_printer=False,
    )


class TestDevicePairingHelpers(unittest.TestCase):
    def test_placeholder_url_detection(self) -> None:
        self.assertTrue(is_placeholder_gateway_url(""))
        self.assertTrue(
            is_placeholder_gateway_url(
                "https://<YOUR-PROD-PROJECT-REF>.supabase.co/functions/v1/agent-gateway"
            )
        )
        self.assertTrue(
            is_placeholder_gateway_url("https://YOUR-PROJECT.supabase.co/functions/v1/agent-gateway")
        )
        self.assertFalse(
            is_placeholder_gateway_url("https://abcdefghijkl.supabase.co/functions/v1/agent-gateway")
        )

    def test_derive_pair_device_url(self) -> None:
        self.assertEqual(
            derive_pair_device_url("https://demo.supabase.co/functions/v1/agent-gateway"),
            "https://demo.supabase.co/functions/v1/pair-device",
        )
        self.assertEqual(
            derive_pair_device_url(
                "https://demo.supabase.co/functions/v1/agent-gateway",
                "https://custom.example/pair",
            ),
            "https://custom.example/pair",
        )
        self.assertEqual(
            derive_pair_device_url(
                "https://<YOUR-PROD-PROJECT-REF>.supabase.co/functions/v1/agent-gateway"
            ),
            "",
        )

    def test_public_backend_defaults_reject_secret_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "configs"
            cfg_dir.mkdir(parents=True)
            pub_file = cfg_dir / "public_backend.json"
            pub_file.write_text(
                json.dumps(
                    {
                        "supabase_url": "https://demo.supabase.co",
                        "supabase_publishable_key": "sb_" + "secret_fake_should_be_stripped",
                    }
                ),
                encoding="utf-8-sig",
            )
            with patch("agent_one.config.Path") as mock_path:
                # Directly test by patching __file__ lookup via sys.frozen path
                mock_path.side_effect = Path
                with patch("agent_one.config.sys.frozen", True, create=True), patch(
                    "agent_one.config.sys.executable", str(Path(td) / "AgentOne.exe")
                ):
                    loaded = load_public_backend_defaults()
            self.assertEqual(loaded["agent_gateway_url"], "https://demo.supabase.co/functions/v1/agent-gateway")
            self.assertEqual(loaded["pair_device_url"], "https://demo.supabase.co/functions/v1/pair-device")
            self.assertEqual(loaded["supabase_publishable_key"], "")

    def test_pair_device_validates_code_and_handles_http_errors(self) -> None:
        with self.assertRaises(PairingError) as ctx:
            pair_device_with_code("https://demo.supabase.co/functions/v1/pair-device", "123")
        self.assertIn("8-character", str(ctx.exception))

        def _mock_client(resp: httpx.Response):
            inst = MagicMock()
            inst.__enter__.return_value = inst
            inst.__exit__.return_value = False
            inst.post.return_value = resp
            return inst

        req = httpx.Request("POST", "https://demo.supabase.co/functions/v1/pair-device")

        with patch(
            "agent_one.api_client.httpx.Client",
            return_value=_mock_client(
                httpx.Response(401, json={"error": "This pairing code is invalid, expired, or has already been used."}, request=req)
            ),
        ):
            with self.assertRaises(PairingError) as ctx401:
                pair_device_with_code(
                    "https://demo.supabase.co/functions/v1/pair-device",
                    "ABCD-EFGH",
                )
            self.assertIn("expired", str(ctx401.exception).lower())

        with patch(
            "agent_one.api_client.httpx.Client",
            return_value=_mock_client(
                httpx.Response(429, json={"error": "Too many pairing attempts. Please wait 45 seconds."}, request=req)
            ),
        ):
            with self.assertRaises(PairingError) as ctx429:
                pair_device_with_code(
                    "https://demo.supabase.co/functions/v1/pair-device",
                    "ABCD-EFGH",
                )
            self.assertIn("too many", str(ctx429.exception).lower())

        good_token = "ao_dev_" + ("1a2b" * 12)
        client_mock = _mock_client(
            httpx.Response(
                200,
                json={
                    "ok": True,
                    "device_token": good_token,
                    "device_id": "11111111-1111-1111-1111-111111111111",
                    "device_label": "Shop Xerox PC",
                    "printer_name": "Xerox B230",
                    "agent_gateway_url": "https://demo.supabase.co/functions/v1/agent-gateway",
                },
                request=req,
            )
        )
        with patch("agent_one.api_client.httpx.Client", return_value=client_mock) as cls_mock:
            res = pair_device_with_code(
                "https://demo.supabase.co/functions/v1/pair-device",
                "abcd efgh",
                printer_name="Xerox B230",
                driver_name="Xerox Driver",
                publishable_key="sb_publishable_demo_public_key_1234",
            )
        self.assertEqual(res.device_token, good_token)
        self.assertEqual(res.device_label, "Shop Xerox PC")
        sent_headers = cls_mock.call_args.kwargs["headers"]
        self.assertEqual(sent_headers.get("apikey"), "sb_publishable_demo_public_key_1234")
        self.assertEqual(client_mock.post.call_args.kwargs["json"]["pairing_code"], "ABCDEFGH")

    def test_start_blocks_when_setup_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cfg_placeholder = _make_cfg(
                tmp,
                url="https://<YOUR-PROD-PROJECT-REF>.supabase.co/functions/v1/agent-gateway",
            )
            ok, msg, setup_req = _start_agent_process(cfg_placeholder, tmp / "agent_config.json")
            self.assertFalse(ok)
            self.assertTrue(setup_req)
            self.assertIn("First-Time Setup", msg)

            cfg_no_tok = _make_cfg(tmp)
            with patch("agent_one.status_ui.has_agent_token", return_value=False):
                ok2, msg2, setup_req2 = _start_agent_process(cfg_no_tok, tmp / "agent_config.json")
            self.assertFalse(ok2)
            self.assertTrue(setup_req2)
            self.assertIn("pairing code", msg2.lower())

    def test_friendly_alert_guides_setup(self) -> None:
        alert = _build_friendly_alert(
            running=False,
            supabase_connected=None,
            printer_detected=False,
            printer_status="Not Detected",
            setup_required=True,
            gateway_url_configured=True,
            token_configured=False,
        )
        self.assertIsNotNone(alert)
        assert alert is not None
        self.assertIn("pairing code", alert["message"].lower())

    def test_ui_pairing_stores_token_in_credential_manager_not_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cfg_path = tmp / "agent_config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "environment": "production",
                        "agent_gateway_url": "https://demo.supabase.co/functions/v1/agent-gateway",
                        "printer_name": "",
                        "allow_virtual_test_printer": False,
                    }
                ),
                encoding="utf-8",
            )
            cfg = _make_cfg(tmp)
            ref = [cfg]
            issued = "ao_dev_" + ("9f8e" * 12)
            fake_result = MagicMock(
                device_token=issued,
                device_id="22222222-2222-2222-2222-222222222222",
                device_label="New Shop PC",
                printer_name="Xerox B230",
                agent_gateway_url="https://demo.supabase.co/functions/v1/agent-gateway",
            )
            with patch("agent_one.status_ui.pair_device_with_code", return_value=fake_result), patch(
                "agent_one.status_ui.store_agent_token"
            ) as store_mock, patch(
                "agent_one.status_ui.find_printer", return_value=None
            ), patch(
                "agent_one.status_ui._start_agent_process", return_value=(True, "Started", False)
            ):
                ok, msg = _complete_pairing_from_ui(
                    ref,
                    cfg_path,
                    {
                        "pairing_code": "K7MP-4Q9W",
                        "printer_name": "Xerox B230",
                        "environment": "production",
                    },
                )
            self.assertTrue(ok)
            self.assertIn("New Shop PC", msg)
            store_mock.assert_called_once_with(cfg.credential_service, cfg.credential_account, issued)
            saved_text = cfg_path.read_text(encoding="utf-8")
            self.assertNotIn(issued, saved_text)
            self.assertNotIn("K7MP-4Q9W", saved_text)
            saved = json.loads(saved_text)
            self.assertEqual(saved["printer_name"], "Xerox B230")
            self.assertEqual(saved["environment"], "production")
            self.assertFalse(saved["allow_virtual_test_printer"])

    def test_sql_migration_and_edge_function_security_invariants(self) -> None:
        mig = (
            REPO_ROOT / "supabase" / "migrations" / "202612310001_device_pairing_codes.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("ENABLE ROW LEVEL SECURITY", mig)
        self.assertIn("REVOKE ALL ON TABLE public.device_pairing_codes FROM PUBLIC, anon, authenticated", mig)
        self.assertIn("REVOKE ALL ON TABLE public.pairing_rate_limits FROM PUBLIC, anon, authenticated", mig)
        self.assertIn("interval '10 minutes'", mig)
        self.assertIn("FOR UPDATE", mig)
        self.assertIn("REVOKE ALL ON FUNCTION public.generate_device_pairing_code(text) FROM PUBLIC, anon, authenticated", mig)
        self.assertIn("REVOKE ALL ON FUNCTION public.redeem_device_pairing_code(text, text, text, text) FROM PUBLIC, anon, authenticated", mig)

        fn = (REPO_ROOT / "supabase" / "functions" / "pair-device" / "index.ts").read_text(encoding="utf-8")
        self.assertIn("check_pairing_rate_limit", fn)
        self.assertIn("redeem_device_pairing_code", fn)
        self.assertIn("crypto.getRandomValues", fn)
        self.assertIn("'Cache-Control': 'no-store'", fn)
        self.assertNotIn("generate_device_pairing_code", fn)


if __name__ == "__main__":
    unittest.main()
